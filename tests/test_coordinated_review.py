"""Failure cases reproduced by the independent coordinated-run review."""
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from freebee.engine import Engine
from freebee.storage import source_revision
from test_composition import make_app, create, headers


def test_task_reapproval_cannot_reauthorize_an_old_audio_offset(tmp_path):
    async def run():
        app=make_app(tmp_path);create(app)
        def aligned(at):return {'audio_timeline':'retained-framed-audio','segments':[{'start':at,'end':at+1,'text':'Bring seeds'}]}
        app.store.update('recording-1',transcript=aligned(1),notify=True)
        app.index.propose('recording-1',['Bring seeds'],aligned(1)['segments'])
        task=app.current_tasks()[0]
        assert task['source_timing_available'] and task['source_start']==1
        app.store.update('recording-1',transcript=aligned(10),notify=True)
        changed=app.current_tasks()[0]
        assert changed['source_changed'] and not changed['source_timing_available']
        app.index.review(task['id'],task['text'],True,expected_revision=app.store.get('recording-1')['revision'])
        reviewed=app.current_tasks()[0]
        assert reviewed['approved'] and not reviewed['source_changed'] and not reviewed['source_timing_available']
        markdown=app.route('GET','/freebee/export/tasks.md',headers(),b'').body
        assert b'source timing unavailable' in markdown and b'1.0s' not in markdown
        # A note-only revision does not change the actual transcript clock.
        app.index.propose('recording-1',['Another seeds task'],aligned(10)['segments'])
        fresh=next(t for t in app.current_tasks() if t['text']=='Another seeds task')
        app.store.update('recording-1',title='Renamed note',notify=True)
        app.index.review(fresh['id'],fresh['text'],True,expected_revision=app.store.get('recording-1')['revision'])
        assert next(t for t in app.current_tasks() if t['id']==fresh['id'])['source_timing_available']
        app.close_recall();app.backups.close()
    asyncio.run(run())


@pytest.mark.parametrize('operation',['delete','correct'])
def test_failed_index_write_cannot_expose_deleted_or_authorize_old_source(tmp_path,monkeypatch,operation):
    async def run():
        app=make_app(tmp_path);create(app)
        original=app.store.get('recording-1');revision=original['revision']
        app.index.propose('recording-1',['Bring seeds'],original['transcript']['segments'])
        task=app.index.tasks()[0]
        app.index.review(task['id'],task['text'],True,expected_revision=revision)
        write=app.vault.write
        def broken(name,data):
            if name=='search':raise OSError('Synthetic index persistence failure')
            return write(name,data)
        monkeypatch.setattr(app.vault,'write',broken)
        if operation=='delete':
            with pytest.raises(OSError):app.route('DELETE','/api/entries/recording-1',headers(),b'')
        else:
            body={'revision':revision,'segments':[{'start':0,'end':5,'text':'Bring plums'}]}
            assert app.route('POST','/freebee/api/entries/recording-1/correct',headers(),json.dumps(body).encode()).status==200
        assert json.loads(app.route('GET','/freebee/api/search?q=seeds',headers(),b'').body)['results']==[]
        assert json.loads(app.route('GET','/freebee/export/tasks.json',headers(),b'').body)==[]
        review={'text':task['text'],'approved':True,'source_revision':revision}
        assert app.route('PATCH','/freebee/api/tasks/'+task['id'],headers(),json.dumps(review).encode()).status==(404 if operation=='delete' else 409)
        if operation=='correct':
            current=json.loads(app.route('GET','/freebee/api/tasks',headers(),b'').body)['tasks'][0]
            assert current['source_changed'] and not current['approved']
        monkeypatch.setattr(app.vault,'write',write)
        if operation=='delete':
            assert app.route('DELETE','/api/entries/recording-1',headers(),b'').status==200
            assert not app.index.history_list('recording-1')
        else:
            assert json.loads(app.route('GET','/freebee/api/search?q=plums',headers(),b'').body)['results']
        assert not app._derived_pending
        await asyncio.sleep(0)
    asyncio.run(run())


def test_failed_summary_after_new_transcript_keeps_prior_analysis_stale(tmp_path,monkeypatch):
    async def run():
        app=make_app(tmp_path);create(app)
        app.store.update('recording-1',summary='Obsolete analysis',summary_stale=False,notify=True)
        engine=Engine.__new__(Engine)
        engine.store,engine.index,engine.config=app.store,app.index,{}
        engine.closed=False;engine.ready=True;engine.speech=object();engine.emit=lambda *a:None
        engine.playback=SimpleNamespace(ensure=lambda *a:{'info':{'duration_seconds':5,'timeline':'retained-framed-audio','decoder_version':'synthetic'}},iter_pcm=lambda *a:iter(()))
        engine.notes=SimpleNamespace(submit=lambda fn,*a:fn(*a))
        segments=[{'start':0,'end':5,'text':'Fresh factual source for the new plan. '*8}]
        monkeypatch.setattr('freebee.engine.transcribe_windows',lambda *a:(segments,.1))
        monkeypatch.setattr('freebee.engine.generate_note',lambda *a,**k:(_ for _ in ()).throw(RuntimeError('synthetic model failure')))
        engine._final('recording-1','vault:recording-1',{},app.store.gen['recording-1'])
        current=app.store.get('recording-1')
        assert current['status']=='done' and current['summary_stale']
        assert current['summary_source_revision']!=source_revision(current)
        assert not app.index.search('Obsolete')
        await asyncio.sleep(0)
    asyncio.run(run())


def test_extractive_note_clears_previous_model_provenance_in_current_and_history(tmp_path):
    async def run():
        app=make_app(tmp_path);create(app)
        app.store.update('recording-1',summary='Prior model note',summary_method='inference-model',summary_inference={'requested_model':'old-synthetic-model'})
        engine=Engine.__new__(Engine)
        engine.store,engine.index=app.store,app.index
        engine.closed=False;engine.config={'inference':{'summary':{'backend':'none'}}}
        engine.summarize('recording-1',app.store.gen['recording-1'])
        current=app.store.get('recording-1')
        assert current['summary_method']=='extractive' and current['summary_inference'] is None
        versions=app.history.list('recording-1','analysis')
        assert app.history.get('recording-1',versions[0]['version_id'])['payload']['summary_inference'] is None
        assert any(app.history.get('recording-1',v['version_id'])['payload'].get('summary_inference') for v in versions[1:])
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.skipif(not shutil.which('node'),reason='Node required for shipped-handler regression')
@pytest.mark.parametrize('change',['typing','editor','recording'])
def test_delayed_correction_preserves_newer_draft(change):
    script=r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8'),change=process.argv[2];
const start=source.indexOf('async function saveCorrections('),end=source.indexOf('function chooseLines()',start);
let resolve,loaded=0;
const state={selected:'one',entry:{revision:'r1',transcript:{segments:[{start:0,end:1,text:'Original'}]}},
 editing:true,dirty:true,editorGeneration:1,transcriptEditVersion:1,correctionRequest:0};
const field={dataset:{index:'0'},value:'Submitted draft'},conflict={hidden:true};
const c={state,encodeURIComponent,clearError(){},notice(){},text(){},failure(){throw new Error('unexpected failure')},
 $:id=>id==='segments'?{querySelectorAll:()=>[field]}:conflict,
 api:()=>new Promise(r=>resolve=r),loadNote:async()=>loaded++,hasDraft:()=>state.editing};
vm.runInNewContext(source.slice(start,end)+';globalThis.save=saveCorrections',c);
(async()=>{
 const pending=c.save();field.value='Later draft';
 if(change==='typing')state.transcriptEditVersion++;
 if(change==='editor')state.editorGeneration++;
 if(change==='recording')state.selected='two';
 resolve({ok:true});await pending;
 assert.equal(state.editing,true);assert.equal(state.dirty,true);assert.equal(field.value,'Later draft');assert.equal(loaded,0);
 if(change==='typing')assert.equal(conflict.hidden,false);
})().catch(e=>{process.stderr.write(e.stack);process.exitCode=1});
'''
    result=subprocess.run(['node','-e',script,str(Path(__file__).parents[1]/'src/freebee/web.js'),change],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
