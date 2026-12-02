"""Run the shipped episode handlers without claiming browser/AT acceptance."""
from pathlib import Path
import shutil
import subprocess

import pytest


SOURCE = Path(__file__).parents[1] / 'src/freebee/web.js'


def node_check(script):
    if not shutil.which('node'):
        pytest.skip('Node is required for shipped-handler checks')
    result = subprocess.run(['node', '-e', script, str(SOURCE)], capture_output=True, text=True, timeout=8)
    assert result.returncode == 0, result.stderr


def test_episode_save_owns_its_draft_and_preserves_source_and_playback():
    node_check(r'''
const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1], 'utf8');
const start=source.indexOf('async function saveEpisodes('), end=source.indexOf('\nasync function previewEpisodes(',start);
assert(start>=0 && end>start);
let pending, reject, calls=[], cancels=0, controls=[{disabled:false}], body;
const row={dataset:{episodeId:'range-one'},querySelectorAll:()=>[
  {dataset:{episodeField:'start_s'},value:'1'},
  {dataset:{episodeField:'end_s'},value:'9'},
  {dataset:{episodeField:'label'},value:' Garden '},
  {dataset:{episodeField:'purpose'},value:' Plan '},
  {dataset:{episodeField:'companions'},value:''}
]};
const attrs={}, elements={episodeForm:{getAttribute:k=>attrs[k],setAttribute:(k,v)=>attrs[k]=v,
  removeAttribute:k=>delete attrs[k],querySelectorAll:()=>controls},episodeRows:{children:[row]},
  tripLabel:{value:' Outing '},episodeConflict:{hidden:true},addEpisode:{disabled:false}};
const originalEntry={id:'one',duration_s:12,revision:'unchanged-source'};
const state={selected:'one',entry:originalEntry,episodeDocument:null,episodeDirty:true};
const edit={recordingId:'one',document:{source_revision:'s1',revision:'e1',stale:true}};
state.episodeEditing=edit;
const c={state,Number,Array,Boolean,encodeURIComponent,$:id=>elements[id],text:()=>{},
 cancelEpisodeEdit:()=>{cancels++;state.episodeEditing=null;state.episodeDirty=false;},
 api:(path,method,data)=>{calls.push([path,method,data]);body=data;return new Promise((a,b)=>{pending=a;reject=b});},
 loadNote:()=>{throw new Error('metadata save must not reload audio')}};
const save=vm.runInNewContext(source.slice(start,end)+';saveEpisodes',c);
(async()=>{
  const p=save({preventDefault(){}});
  assert.equal(controls[0].disabled,true);
  assert.equal(body.expected_revision,'e1');assert.equal(body.source_revision,'s1');
  assert.equal(body.reviewed_source,true);assert.equal(body.trip_label,'Outing');
  assert.equal(body.episodes[0].start_s,1);assert.equal(body.episodes[0].label,'Garden');
  // A late save can complete server-side, but cannot cancel or replace a newer draft.
  const newer={recordingId:'two',document:{source_revision:'s2',revision:'e2'}};
  state.selected='two';state.episodeEditing=newer;
  pending({recording_id:'one',revision:'saved-old'});await p;
  assert.equal(state.episodeEditing,newer);assert.equal(cancels,0);assert.equal(state.episodeDocument,null);
  delete attrs['aria-busy'];state.selected='one';state.episodeEditing=edit;
  const failed=save({preventDefault(){}});reject(new Error('Source changed'));await failed;
  assert.equal(state.episodeEditing,edit);assert.equal(state.episodeDirty,true);
  assert.equal(elements.episodeConflict.hidden,false);assert.equal(controls[0].disabled,false);
  assert.equal(state.entry,originalEntry);
  const good=save({preventDefault(){}});const saved={recording_id:'one',revision:'e3'};pending(saved);await good;
  assert.equal(cancels,1);assert.equal(state.episodeDocument,saved);assert.equal(state.entry,originalEntry);
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
''')


def test_context_preview_has_explicit_scope_and_rejects_late_results():
    node_check(r'''
const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1], 'utf8');
const begin=source.indexOf('function clearEpisodePreview('), clearEnd=source.indexOf('\nasync function loadEpisodes(',begin);
const start=source.indexOf('async function previewEpisodes('), end=source.indexOf('\nasync function loadNote(',start);
assert(begin>=0&&clearEnd>begin&&start>=0&&end>start);
let pending,calls=[],focuses=0,messages=[];
const elements={episodePreview:{hidden:true},episodeQuestion:{value:' What did we plan? ',focus(){}},
 episodeWholeSession:{checked:false},episodeChoices:{querySelectorAll:()=>[]},
 episodeContexts:{querySelectorAll:()=>[]},episodeIncludeLabels:{checked:false},
 previewEpisodes:{disabled:false},episodePreviewTitle:{focus:()=>focuses++},episodeExactInput:{open:true},
 recallAnswer:{hidden:true},recallEvidence:{replaceChildren(){}},recallReviewed:{},recallRemoteConsent:{},recallSubmit:{}};
const doc={recording_id:'one',source_revision:'s1',revision:'e1',stale:false};
const state={selected:'one',episodeDocument:doc,episodeEditing:null,episodePreviewRequest:0};
const c={state,Array,Boolean,JSON,encodeURIComponent,$:id=>elements[id],hasDraft:()=>Boolean(state.episodeEditing),notice:()=>{},
 rememberRecallDraft(){},clearTimeout(){},acceptRecallPreview(){},
 text:(id,value)=>{messages.push([id,value])},
 api:(path,method,body)=>{calls.push({path,method,body});return new Promise(resolve=>pending=resolve)}};
vm.runInNewContext(source.slice(begin,clearEnd)+'\n'+source.slice(start,end)+';globalThis.preview=previewEpisodes;globalThis.clear=clearEpisodePreview',c);
(async()=>{
  await c.preview({preventDefault(){}});assert.equal(calls.length,0);
  assert(messages.some(([id,value])=>id==='episodeStatus'&&value.includes('Select at least one')));
  elements.episodeWholeSession.checked=true;
  const p=c.preview({preventDefault(){}});assert.equal(calls.length,1);
  assert.equal(calls[0].body.episode_ids.length,0);assert.equal(calls[0].body.context_ids.length,0);
  assert.equal(calls[0].body.include_labels,false);assert.equal(calls[0].body.question,'What did we plan?');
  // Changing an input invalidates a pending preview as well as a displayed one.
  c.clear();pending({messages:[{content:'old evidence'}],manifest:{},coverage:{},omissions:{},profile:{model:'synthetic'}});await p;
  assert.equal(elements.episodePreview.hidden,true);assert.equal(focuses,0);
  elements.episodeWholeSession.checked=false;
  elements.episodeChoices.querySelectorAll=()=>[{value:'range-one'}];
  elements.episodeContexts.querySelectorAll=()=>[{value:'context-one'}];elements.episodeIncludeLabels.checked=true;
  const q=c.preview({preventDefault(){}});assert.equal(calls[1].body.episode_ids[0],'range-one');
  assert.equal(calls[1].body.context_ids[0],'context-one');assert.equal(calls[1].body.include_labels,true);
  pending({messages:[{role:'user',content:'synthetic evidence'}],manifest:{version:1},coverage:{scope:'selected-ranges'},omissions:{},profile:{model:'synthetic'}});await q;
  assert.equal(elements.episodePreview.hidden,false);assert.equal(focuses,1);
  assert(messages.some(([id,value])=>id==='episodeMessages'&&value.includes('synthetic evidence')));
  assert(messages.some(([id,value])=>id==='episodePreviewStatus'&&value.includes('no model request')));
  assert.equal(elements.episodeExactInput.open,false);
  assert(messages.some(([id,value])=>id==='episodeCoverage'&&value.includes('Selected ranges')));
  doc.stale=true;await c.preview({preventDefault(){}});assert.equal(calls.length,2);
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
''')


def test_episode_draft_blocks_session_navigation_and_unload_loss():
    node_check(r'''
const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1], 'utf8');
const start=source.indexOf('const hasDraft = '),end=source.indexOf('\nfunction announce(',start);
const state={editing:false,taskEditing:null,dirty:false,taskDirty:false,episodeEditing:{recordingId:'one'},episodeDirty:true};
const c={state,Boolean};
vm.runInNewContext(source.slice(start,end)+';globalThis.draft=hasDraft;globalThis.unsaved=hasUnsaved',c);
assert.equal(c.draft(),true);assert.equal(c.unsaved(),true);
state.episodeEditing=null;state.episodeDirty=false;assert.equal(c.draft(),false);assert.equal(c.unsaved(),false);
''')
