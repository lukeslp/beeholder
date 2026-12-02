import asyncio
import json
from pathlib import Path

import pytest

from freebee import cli
from freebee.server import App
from test_composition import FakeEngine,cfg,headers,create


def test_import_retries_commit_exact_audio_once_without_plaintext_inbox(tmp_path,monkeypatch):
    async def run():
        app=App(cfg(),tmp_path/'library',engine_factory=FakeEngine)
        source=tmp_path/'source.aac';raw=bytes(range(256))*600;source.write_bytes(raw)
        calls=[0]
        def request(path,method,body,config):
            response=app.route(method,path,headers(),json.dumps(body).encode())
            assert response.status==200
            calls[0]+=1
            if calls[0]==2:raise ConnectionError('Acknowledgement lost after commit')
            return json.loads(response.body)
        monkeypatch.setattr(cli,'request',request)
        with pytest.raises(ConnectionError):cli.import_recording(source,cfg())
        result=cli.import_recording(source,cfg())
        assert app.store.audio_bytes(result['id'])==raw
        assert len(app.engine.finished)==1 and source.read_bytes()==raw
        assert not (tmp_path/'library'/'inbox').exists()
        assert cli.import_recording(source,cfg())['id']==result['id']
        assert len(app.engine.finished)==1
        app.store.delete(result['id'])
        with pytest.raises(PermissionError):cli.import_recording(source,cfg())
        assert not app.store.get(result['id'])
        await asyncio.sleep(0)
    asyncio.run(run())


def test_stop_refuses_to_claim_success_while_port_is_open(monkeypatch):
    monkeypatch.setattr(cli,'receiver_listening',lambda cfg:True)
    monkeypatch.setattr(cli,'request',lambda *a,**k:{'ok':True})
    with pytest.raises(RuntimeError):cli.stop_receiver(cfg(),timeout=0)
    monkeypatch.setattr(cli,'request',lambda *a,**k:(_ for _ in ()).throw(ConnectionError()))
    with pytest.raises(ConnectionError):cli.stop_receiver(cfg())


def test_sharing_create_uses_the_digest_actually_reviewed(monkeypatch,tmp_path,capsys):
    seen=[]
    monkeypatch.setattr(cli,'config',cfg)
    def request(path,method,body,config):
        seen.append((path,body))
        raise ValueError('Old preview no longer matches')
    monkeypatch.setattr(cli,'request',request)
    monkeypatch.setattr('sys.argv',['freebee','sharing','create','--record','one','--reviewed','--preview-digest','earlier-reviewed-digest'])
    with pytest.raises(SystemExit):cli.main()
    assert len(seen)==1 and seen[0][0]=='/freebee/api/shares'
    assert seen[0][1]['preview_digest']=='earlier-reviewed-digest'
    assert not list(tmp_path.iterdir())


def test_correction_conflict_and_old_worker_cannot_overwrite(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine);create(app)
        original=app.store.get('recording-1');old_gen=app.store.gen['recording-1']
        body={'revision':original['revision'],'segments':[{'start':0,'end':5,'text':'Corrected orchard words'}]}
        response=app.route('POST','/freebee/api/entries/recording-1/correct',headers(),json.dumps(body).encode())
        assert response.status==200
        assert not app.store.update('recording-1',gen=old_gen,transcript={'segments':[]})
        for changed in (body,dict(body,revision=None)):
            response=app.route('POST','/freebee/api/entries/recording-1/correct',headers(),json.dumps(changed).encode())
            assert response.status==409
        assert app.store.get('recording-1')['transcript']['segments'][0]['text']=='Corrected orchard words'
        assert app.index.search('orchard')
        await asyncio.sleep(0)
    asyncio.run(run())
