"""Synthetic task save/response boundaries; no receiver, model or device access."""
import asyncio
from pathlib import Path
import shutil
import subprocess

import pytest

from freebee.engine import Engine
from test_composition import create, make_app


@pytest.mark.parametrize('generated', [False, True])
def test_new_tasks_bind_the_saved_note_revision_and_keep_reviewed_tasks(tmp_path, monkeypatch, generated):
    async def run():
        app = make_app(tmp_path); create(app)
        identity = 'recording-1'
        segs = [{'start': 0, 'end': 5, 'text': 'I need to bring the seed packets.'}]
        if generated:
            segs[0]['text'] += ' This fictional conversation supplies enough words for a generated summary.' * 4
        app.store.update(identity, status='summarizing', transcript={'segments': segs}, notify=True)
        app.index.propose(identity, ['Keep this reviewed task'], segs)
        reviewed = app.index.tasks()[0]
        app.index.review(reviewed['id'], reviewed['text'], True,
                         expected_revision=app.store.get(identity)['revision'])
        monkeypatch.setattr('freebee.engine.generate_note', lambda *a, **k: (
            {'title': 'Fictional seed plan', 'summary': 'Bring the seed packets.',
             'action_items': ['bring the seed packets']}, {'requested_model': 'synthetic-only'}))
        engine = Engine.__new__(Engine)
        engine.store, engine.index, engine.closed = app.store, app.index, False
        engine.config = {} if generated else {'inference': {'summary': {'backend': 'none'}}}
        engine.summarize(identity, app.store.gen[identity])
        entry = app.store.get(identity)
        tasks = app.index.tasks(identity)
        task = next(t for t in tasks if t['id'] != reviewed['id'])
        assert entry['summary_method'] == ('inference-model' if generated else 'extractive')
        assert task['source_revision'] == entry['revision'] == task['current_source_revision']
        assert not task['source_changed'] and not task['approved']
        # Keep approval history without weakening revision invalidation on older tasks.
        retained = next(t for t in tasks if t['id'] == reviewed['id'])
        assert retained['previously_approved'] == 1 and retained['user_edited'] == 1
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['write-error', 'rejected-generation'])
def test_unsaved_note_cannot_replace_existing_task_proposals(tmp_path, monkeypatch, failure):
    async def run():
        app = make_app(tmp_path); create(app)
        entry = app.store.get('recording-1')
        app.index.propose(entry['id'], ['Keep the existing draft'], entry['transcript']['segments'])
        before = app.index.tasks()
        engine = Engine.__new__(Engine); engine.store, engine.index = app.store, app.index
        if failure == 'write-error':
            write = app.vault.write_json
            def fail_catalog(name, data):
                if name == 'catalog': raise OSError('Synthetic catalog failure')
                return write(name, data)
            monkeypatch.setattr(app.vault, 'write_json', fail_catalog)
        else:
            monkeypatch.setattr(app.store, 'update', lambda *a, **k: False)
        args = (entry['id'], app.store.gen[entry['id']], ['Unsaved replacement'], entry['transcript']['segments'])
        if failure == 'write-error':
            with pytest.raises(OSError): engine._save_note(*args, title='Unsaved note', notify=True)
        else:
            assert not engine._save_note(*args, title='Unsaved note', notify=True)
        assert app.index.tasks() == before
        await asyncio.sleep(0)
    asyncio.run(run())


def test_note_task_source_sync_does_not_depend_on_push_notifications(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        entry = app.store.get('recording-1')
        app.store.on_change = None
        engine = Engine.__new__(Engine); engine.store, engine.index = app.store, app.index
        assert engine._save_note(entry['id'], app.store.gen[entry['id']], ['Bring seeds'],
                                 entry['transcript']['segments'], title='Updated fictional note')
        task = app.index.tasks()[0]
        assert task['source_revision'] == app.store.get(entry['id'])['revision'] == task['current_source_revision']
        assert not task['source_changed']
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.skipif(not shutil.which('node'), reason='Node is required for shipped-handler checks')
@pytest.mark.parametrize('change', ['task', 'same-task-reopened', 'transcript', 'episode', 'during-reload'])
@pytest.mark.parametrize('operation', ['undo', 'approve'])
def test_late_task_mutation_preserves_new_editor(change, operation):
    script = r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8'),change=process.argv[2],operation=process.argv[3];
const start=source.indexOf('async function saveTask('),end=source.indexOf('\nasync function saveCorrections(',start);
assert(start>=0&&end>start);
let pending,finishReload,loads=0,focused=0;
const state={selected:'one',entry:{id:'one',revision:'r1'},taskEditing:null,taskDirty:false,
 editing:false,dirty:false,episodeEditing:null,episodeDirty:false,editorGeneration:0,taskMutationRequest:0};
const task={id:'task-a',entry_id:'one',text:'Fictional task',current_source_revision:'r1'},
 other={...task,id:'task-b'};
function node(tag){return {tag,children:[],value:'',attrs:{},append(...items){this.children.push(...items)},
 setAttribute(k,v){this.attrs[k]=v},getAttribute(k){return this.attrs[k]},removeAttribute(k){delete this.attrs[k]},
 remove(){},focus(){focused++}};}
const conflict={hidden:true};
const c={state,Error,Date,Boolean,encodeURIComponent,
 $:id=>id==='conflict'?conflict:{focus(){focused++}},
 document:{querySelectorAll:()=>[]},element:tag=>node(tag),button:(label,onclick)=>Object.assign(node('button'),{onclick}),
 hasDraft:()=>state.editing||state.taskEditing!==null||Boolean(state.episodeEditing),notice(){},failure(){},
 api:()=>new Promise(resolve=>pending=resolve),
 loadTasks:async()=>{loads++;if(change==='during-reload')await new Promise(resolve=>finishReload=resolve)}};
vm.runInNewContext(source.slice(start,end)+';globalThis.save=saveTask;globalThis.edit=editTask',c);
(async()=>{
 let row=node('div');
 if(change==='same-task-reopened')c.edit(task,row);
 const old=c.save(task,operation==='undo'?{dismissed:false}:{approved:true});
 if(change==='during-reload'){
   pending({ok:true});while(!finishReload)await new Promise(resolve=>setImmediate(resolve));
 }
 if(change==='task'||change==='during-reload'){
   c.edit(other,node('div'));state.taskDirty=true;
 }else if(change==='same-task-reopened'){
   row.children[0].children.at(-1).onclick();c.edit(task,node('div'));state.taskDirty=true;
 }else if(change==='transcript'){
   state.editing=true;state.dirty=true;state.editorGeneration++;
 }else{
   state.episodeEditing={recordingId:'one'};state.episodeDirty=true;state.editorGeneration++;
 }
 const before={task:state.taskEditing,taskDirty:state.taskDirty,editing:state.editing,dirty:state.dirty,
   episode:state.episodeEditing,episodeDirty:state.episodeDirty},focusBefore=focused;
 if(change==='during-reload')finishReload();else pending({ok:true});
 await old;
 assert.equal(state.taskEditing,before.task);assert.equal(state.taskDirty,before.taskDirty);
 assert.equal(state.editing,before.editing);assert.equal(state.dirty,before.dirty);
 assert.equal(state.episodeEditing,before.episode);assert.equal(state.episodeDirty,before.episodeDirty);
 assert.equal(loads,change==='during-reload'?1:0);assert.equal(focused,focusBefore);
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
'''
    result = subprocess.run(['node', '-e', script, str(Path(__file__).parents[1] / 'src/freebee/web.js'), change, operation],
                            capture_output=True, text=True, timeout=8)
    assert result.returncode == 0, result.stderr
