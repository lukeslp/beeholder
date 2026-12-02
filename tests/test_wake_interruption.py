"""Wake completion metadata remains owner-visible across retry, recovery and history."""
import asyncio
import base64
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from freebee.engine import Engine
from freebee.server import App, _WAKE_INTERRUPTED, _WAKE_NORMAL_END
from test_composition import FakeEngine, cfg, headers
from test_aac_decode_resilience import _encode_adts


def batch(reason, raw=b'synthetic retained prefix'):
    return {'session':{'id':'wake-prefix','kind':'command','trigger':'wake_word','started_at':1},
            'offset':0,'final':True,'reason':reason,
            'frames':[{'seq':0,'captured_at_ms':1,'data':base64.b64encode(raw).decode()}]}


def ingest(app, payload):
    return app.route('POST','/freebee/api/ingest',headers(),json.dumps(payload).encode())


@pytest.mark.parametrize('reason', sorted(_WAKE_INTERRUPTED | _WAKE_NORMAL_END))
def test_wake_end_reason_is_allowlisted_and_actual_failures_are_incomplete(tmp_path, reason):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        assert ingest(app,batch(reason)).status==200
        owner=app.route('GET','/api/entries/wake-prefix',headers(),b'')
        entry=json.loads(owner.body)
        assert entry['capture']=={'end_reason':reason,'incomplete':reason in _WAKE_INTERRUPTED}
        assert entry['interrupted'] is (reason in _WAKE_INTERRUPTED)
        assert app.store.audio_bytes('wake-prefix')==b'synthetic retained prefix'
        assert app.route('GET','/api/entries/wake-prefix',headers(authorization='Bearer scoped'),b'').status==401
        before=app.vault.journal('wake-prefix').path.read_bytes()
        assert ingest(app,batch(reason)).status==200
        assert app.vault.journal('wake-prefix').path.read_bytes()==before
        assert ingest(app,batch('limit' if reason!='limit' else 'audio_gap')).status==409
        assert app.store.get('wake-prefix')['capture']==entry['capture']
        # Existing raw-journal digest and acknowledgement shape remain intact.
        record=list(app.vault.journal('wake-prefix').records())[0]
        assert set(record)=={'offset','frames','final','digest'}
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.parametrize('reason',[None,'private sentinel',{'raw':'private sentinel'}])
def test_unknown_or_legacy_reason_never_enters_capture_metadata(tmp_path, reason):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        assert ingest(app,batch(reason)).status==200
        entry=app.store.get('wake-prefix')
        assert not entry.get('capture') and 'private sentinel' not in str(entry)
        assert ingest(app,batch(reason)).status==200
        await asyncio.sleep(0)
    asyncio.run(run())


def test_final_reason_recovers_when_audio_commits_before_catalog_checkpoint(tmp_path,monkeypatch):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        write=app.store.update
        def fail_final(id,**fields):
            if fields.get('durable_finalized'):raise OSError('Synthetic checkpoint failure')
            return write(id,**fields)
        monkeypatch.setattr(app.store,'update',fail_final)
        with pytest.raises(OSError,match='checkpoint'):
            app.ingest(batch('not_connected'))
        assert app.vault.journal('wake-prefix').finalized
        saved=app.vault.read_json('catalog')['entries']['wake-prefix']
        assert saved['ingest_final_pending'] and saved['ingest_final_reason']=='not_connected'
        restarted=App(cfg(),tmp_path,engine_factory=FakeEngine)
        entry=restarted.store.get('wake-prefix')
        assert entry['capture']=={'end_reason':'not_connected','incomplete':True}
        assert not entry['ingest_final_pending'] and entry['interrupted']
        assert ingest(restarted,batch('not_connected')).status==200
        assert len(restarted.engine.finished)==1
        await asyncio.sleep(0)
    asyncio.run(run())


def test_interrupted_prefix_survives_transcription_reprocess_history_and_ui(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine);raw=_encode_adts()
        assert ingest(app,batch('audio_gap',raw)).status==200
        engine=Engine.__new__(Engine)
        engine.store,engine.playback,engine.index=app.store,app.playback,app.index
        engine.ready,engine.closed,engine.config=True,False,{}
        engine.emit=lambda _:None
        engine.notes=SimpleNamespace(submit=lambda *args:None)
        utterance=['Retained synthetic beginning']
        engine.speech=SimpleNamespace(pcm=lambda pcm,offset:[dict(start=offset,end=offset+.3,text=utterance[0])])
        def transcribe():
            engine._final('wake-prefix','vault:wake-prefix',{},app.store.gen['wake-prefix'])
            app.store.update('wake-prefix',status='done')
        transcribe()
        first=json.loads(app.route('GET','/api/entries/wake-prefix',headers(),b'').body)
        assert first['capture']['incomplete'] and first['capture']['end_reason']=='audio_gap'
        assert first['capture']['timeline']=='retained-framed-audio'
        assert app.playback.wav_response('wake-prefix').status==200
        assert ingest(app,batch('audio_gap',raw)).status==200
        assert app.store.get('wake-prefix')['capture']==first['capture']
        assert app.store.reprocess('wake-prefix')
        utterance[0]='Reprocessed synthetic beginning';transcribe()
        current=json.loads(app.route('GET','/api/entries/wake-prefix',headers(),b'').body)
        assert current['capture']['incomplete'] and current['capture']['end_reason']=='audio_gap'
        versions=app.history.list('wake-prefix','transcript')
        texts=set()
        for version in versions:
            payload=app.history.get('wake-prefix',version['version_id'])['payload']
            assert payload['capture']['incomplete'] and payload['capture']['end_reason']=='audio_gap'
            texts.add(payload['transcript']['segments'][0]['text'])
        assert texts=={'Retained synthetic beginning','Reprocessed synthetic beginning'}
        if shutil.which('node'):
            script=r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('function captureWarning('),end=source.indexOf('\nasync function loadNote(',start);
const warning=vm.runInNewContext(source.slice(start,end)+';captureWarning');
const entry=JSON.parse(process.argv[2]);
assert.match(warning(entry),/^Incomplete request: audio was interrupted/);
assert.match(warning(entry),/retained beginning; the rest may be missing/);
assert.equal(warning({capture:{end_reason:'muted',incomplete:false}}),'');
assert.equal(warning({}),'');
assert(source.includes('text("captureWarning", captureNotice)'));
assert(source.includes('capture: entry.capture'));
'''
            result=subprocess.run(['node','-e',script,str(Path(__file__).parents[1]/'src/freebee/web.js'),json.dumps(current)],capture_output=True,text=True,timeout=5)
            assert result.returncode==0,result.stderr
        assert app.store.audio_bytes('wake-prefix')==raw
        await asyncio.sleep(0)
    asyncio.run(run())
