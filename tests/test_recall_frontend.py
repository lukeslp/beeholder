"""Exercise shipped recall handlers with fiction, without models or browser claims."""
from pathlib import Path
import shutil
import subprocess

import pytest


SOURCE = Path(__file__).parents[1] / 'src/freebee/web.js'
HARNESS = r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('function rememberRecallDraft('),end=source.indexOf('\nasync function loadEpisodes(',start);
assert(start>=0&&end>start);
let focuses=[],plays=[],calls=[],notices=[],storage={},storageFails=false,dirty=false;
const nodes={};
function node(tag='div',value='') {
  return {tag,textContent:value||'',children:[],dataset:{},hidden:false,disabled:false,checked:false,value:'',
    append(...items){this.children.push(...items)},replaceChildren(...items){this.children=[...items]},
    focus(){focuses.push(this.id||this.tag);document.activeElement=this},scrollIntoView(){},
    closest(selector){return ['input','textarea','select'].includes(this.tag)?this:null},
    querySelectorAll(selector){return selector==='input:checked'?this.children.filter(n=>n.checked):this.children},
    setAttribute(){}};
}
function $(id){return nodes[id]||(nodes[id]=Object.assign(node(),{id}));}
const document={body:node('body')};document.activeElement=document.body;
const state={selected:'one',entry:{id:'one',revision:'r1'},recallInputRecord:'one',
  recallPreview:null,recallDrafts:{},recallJobs:[],recallJobsRequest:0,recallAnswerRequest:0,
  recallRequestBusy:new Set(),recallRequests:null,recallExpiryTimer:null,episodePreviewRequest:0};
const c={state,document,$,Date,JSON,Number,Boolean,Array,Object,Error,Set,encodeURIComponent,
  text:(id,value)=>$(id).textContent=value,element:node,
  button:(label,action)=>Object.assign(node('button',label),{onclick:action}),
  time:value=>value+'s',date:value=>'date:'+value,hasDraft:()=>dirty,
  notice:value=>notices.push(value),playFrom:value=>plays.push(value),
  setTimeout:()=>1,clearTimeout(){},crypto:{randomUUID:()=> 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'},
  sessionStorage:{getItem:key=>storage[key]||null,setItem:(key,value)=>{if(storageFails)throw new Error('blocked');storage[key]=value}},
  api:async(path,method='GET',body)=>{calls.push({path,method,body});return {jobs:[]}}};
vm.createContext(c);vm.runInContext(source.slice(start,end),c);
function preview({enabled=false,remote=false,labels=[],contexts=[],timing=true,id='p1'}={}) {
 return {preview_id:id,preview_digest:'digest-'+id,expires_in_seconds:120,
  generated_answers_enabled:enabled,quality_gate:{enabled},profile:{model:'Synthetic',remote,base_url:'http://synthetic.invalid'},
  manifest:{labels,contexts},messages:[{role:'user',content:JSON.stringify({recording:{id:'one',timing_available:timing},
    transcript:[{id:'S0',text:'Return the blue notebook on Friday.',start_s:6,end_s:9}],labels:[],observations:[]})}]};
}
const event={preventDefault(){}};
function flatten(root){return [root,...(root.children||[]).flatMap(child=>typeof child==='object'?flatten(child):[])];}
function receipt(){return {id:'job-one',recording_id:'one',state:'queued'};}
'''


def check(script):
    if not shutil.which('node'):
        pytest.skip('Node is required for shipped-handler checks')
    result = subprocess.run(['node', '-e', HARNESS + '\n' + script, str(SOURCE)],
                            capture_output=True, text=True, timeout=8)
    assert result.returncode == 0, result.stderr


def test_gate_closed_keeps_verbatim_evidence_and_never_seeks_legacy_times():
    check(r'''
(async()=>{
 c.acceptRecallPreview(preview({timing:false}),'one');$('recallReviewed').checked=true;
 await c.submitRecall(event);assert.equal(calls.length,0);assert.equal($('recallSubmit').disabled,true);
 let evidence=flatten($('recallEvidence'));
 assert(evidence.some(n=>n.textContent==='Return the blue notebook on Friday.'));
 const legacy=evidence.find(n=>n.tag==='button');assert.equal(legacy.textContent,'View source text');
 legacy.onclick();assert.equal(plays.length,0);assert(focuses.includes('segment-0'));
 c.acceptRecallPreview(preview({timing:true}),'one');
 flatten($('recallEvidence')).find(n=>n.tag==='button').onclick();assert.deepEqual(plays,[6]);
 state.entry.revision='r2';flatten($('recallEvidence')).find(n=>n.tag==='button').onclick();
 assert.deepEqual(plays,[6]);assert(notices.at(-1).includes('Source changed'));
 assert($('recallQuality').textContent.includes('disabled'));
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
''')


def test_remote_label_consent_expiry_and_input_changes_bind_the_review():
    check(r'''
const p=preview({enabled:true,remote:true,labels:[{id:'L:trip'}]});
c.acceptRecallPreview(p,'one');$('recallReviewed').checked=true;c.updateRecallSubmit();
assert.equal($('recallRemoteChoice').hidden,false);assert.equal($('recallSubmit').disabled,true);
$('recallRemoteConsent').checked=true;c.updateRecallSubmit();assert.equal($('recallSubmit').disabled,false);
assert($('recallDestination').textContent.includes('remote'));
dirty=true;c.updateRecallSubmit();assert.equal($('recallSubmit').disabled,true);dirty=false;
state.recallPreview.expiresAt=0;c.updateRecallSubmit();assert.equal($('recallSubmit').disabled,true);
assert($('recallSubmitStatus').textContent.includes('expired'));
$('episodeQuestion').value='A newer question';$('episodeWholeSession').checked=false;
$('episodeChoices').children=[{value:'range-one',checked:true}];$('episodeContexts').children=[{value:'context-one',checked:true}];
c.clearEpisodePreview();assert.equal(state.recallPreview,null);assert.equal($('recallReviewed').checked,false);
assert.equal(state.recallDrafts.one.question,'A newer question');
$('episodeQuestion').value='';$('episodeChoices').children=[{value:'range-one',checked:false},{value:'new-range',checked:true}];
c.restoreRecallDraft('one');assert.equal($('episodeQuestion').value,'A newer question');
assert.equal($('episodeChoices').children[0].checked,true);assert.equal($('episodeChoices').children[1].checked,false);
''')


def test_uncertain_submit_persists_exact_uuid_and_only_explicit_check_reuses_it():
    check(r'''
(async()=>{
 c.acceptRecallPreview(preview({enabled:true}),'one');$('recallReviewed').checked=true;
 c.api=async(path,method,body)=>{calls.push({path,method,body});throw new Error('connection lost')};
 await c.submitRecall(event);assert.equal(calls.length,1);const original=JSON.stringify(calls[0].body);
 assert.equal($('recallSubmit').disabled,true);assert.equal($('recallUncertain').hidden,false);
 assert.equal(JSON.stringify(JSON.parse(storage['bee.recallRequests']).one.body),original);
 assert(!storage['bee.recallRequests'].includes('Return the blue'));
 // A tab reload restores only an opaque receipt; it never dispatches by itself.
 state.recallRequests=null;const pending=c.recallRequests().one;c.renderRecallPending();assert.equal(calls.length,1);
 assert.equal(JSON.stringify(pending.body),original);
 c.api=async(path,method,body)=>{calls.push({path,method,body});return method==='POST'?receipt():{jobs:[]}};
 await c.sendRecallRequest('one',pending);
 assert.equal(JSON.stringify(calls[1].body),original);assert.equal(calls.filter(x=>x.method==='POST').length,2);
 assert.equal(c.recallRequests().one,undefined);assert.equal($('recallUncertain').hidden,true);
 // A storage failure blocks dispatch rather than losing the durable request identity.
 storageFails=true;c.acceptRecallPreview(preview({enabled:true,id:'p2'}),'one');$('recallReviewed').checked=true;
 await c.submitRecall(event);assert.equal(calls.filter(x=>x.method==='POST').length,2);
 assert.equal(c.recallRequests().one,undefined);assert($('recallSubmitStatus').textContent.includes('storage'));
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
''')


def test_delayed_submit_and_incomplete_receipts_preserve_newer_question_and_preview():
    check(r'''
(async()=>{
 let resolve;c.api=(path,method,body)=>{calls.push({path,method,body});return method==='POST'?new Promise(r=>resolve=r):Promise.resolve({jobs:[]})};
 c.acceptRecallPreview(preview({enabled:true}),'one');$('recallReviewed').checked=true;
 const pending=c.submitRecall(event);await c.submitRecall(event);assert.equal(calls.length,1);
 $('episodeQuestion').value='Keep this newer question';c.clearEpisodePreview();
 c.acceptRecallPreview(preview({enabled:true,id:'p2'}),'one');$('recallSubmitStatus').textContent='New preview ready';
 resolve(receipt());await pending;
 assert.equal(state.recallPreview.preview.preview_id,'p2');assert.equal($('episodeQuestion').value,'Keep this newer question');
 assert.equal($('recallSubmitStatus').textContent,'New preview ready');
 $('recallReviewed').checked=true;const second=c.submitRecall(event);
 resolve({});await second;assert(c.recallRequests().one);assert.equal($('recallUncertain').hidden,false);
 // Auth loss cannot prove an earlier attempt failed; retain its exact retry identity.
 const identity=c.recallRequests().one;c.api=async()=>{throw Object.assign(new Error('denied'),{status:403})};
 await c.sendRecallRequest('one',identity);assert.equal(c.recallRequests().one,identity);
 // Switching recordings keeps the new view untouched when the old receipt arrives.
 c.api=()=>new Promise(r=>resolve=r);const third=c.sendRecallRequest('one',identity);
 state.selected='two';state.entry={id:'two',revision:'r2'};$('recallSubmitStatus').textContent='Second recording';
 resolve(receipt());await third;assert.equal($('recallSubmitStatus').textContent,'Second recording');
 assert.equal(state.selected,'two');assert.equal(c.recallRequests().one,undefined);
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
''')


def test_job_refresh_is_read_only_and_answer_responses_are_source_bound():
    check(r'''
(async()=>{
 c.api=async(path,method='GET')=>{calls.push({path,method});return {jobs:[{id:'old',state:'interrupted',question:'Old question'}]}};
 $('episodeQuestion').value='Preserve my new question';await c.loadRecallJobs();
 flatten($('recallJobs')).find(n=>n.tag==='button').onclick();
 assert.equal($('episodeQuestion').value,'Preserve my new question');assert.equal(calls.length,1);assert.equal(calls[0].method,'GET');
 let resolve;c.api=()=>new Promise(r=>resolve=r);
 const answer={state:'completed',answer:{authority_revision:'r1',question:'Earlier reviewed question',status:'answered',claims:[
  {text:'The transcript says to return the notebook on Friday.',support:[{evidence_id:'S0',recording_id:'one',timing_available:false,
    excerpt:{text:'Return the blue notebook on Friday.'}}]}]}};
 const stale=c.loadRecallAnswer('one','old');state.entry.revision='r2';resolve(answer);await stale;
 assert.equal($('recallAnswer').hidden,true);
 state.entry.revision='r1';const moved=c.loadRecallAnswer('one','old');state.selected='two';resolve(answer);await moved;
 assert.equal($('recallAnswer').hidden,true);
 state.selected='one';document.activeElement=node('input');const current=c.loadRecallAnswer('one','old');resolve(answer);await current;
 assert.equal($('recallAnswer').hidden,false);assert.equal($('episodeQuestion').value,'Preserve my new question');
 assert.equal($('recallAnswerQuestion').textContent,'Earlier reviewed question');
 assert(flatten($('recallClaims')).some(n=>n.textContent==='Return the blue notebook on Friday.'));
 assert(!focuses.includes('recallAnswerTitle'));flatten($('recallClaims')).find(n=>n.tag==='button').onclick();assert.equal(plays.length,0);
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
''')


def test_task_links_and_playback_need_verified_current_source_timing():
    check(r'''
vm.runInContext(source.slice(source.indexOf('async function loadTasks('),source.indexOf('\nasync function saveTask(')),c);
vm.runInContext(source.slice(source.indexOf('async function reviewListing('),source.indexOf('\nfunction listMode(')),c);
state.taskRequest=0;state.editorGeneration=0;state.listRequest=0;state.listMode='review';state.query='';
let opened=[];c.openSourceLink=async fragment=>opened.push(fragment);c.window={scrollY:0};c.URLSearchParams=URLSearchParams;c.listDate=String;
c.failure=error=>assert.fail(error.message);state.entry.transcript={segments:[{start:6,end:10,text:'A task source'}]};
(async()=>{
 for(const [flag,changed,timed] of [[false,false,false],[undefined,false,false],[true,true,false],[true,false,true]]) {
  const task={id:'task-one',entry_id:'one',text:'Bring the notebook',source_start:6,source_timing_available:flag,source_changed:changed};
  c.api=async path=>path==='/api/entries'?{entries:[{id:'one',title:'Fictional session'}]}:{tasks:[task]};
  await c.loadTasks();const control=$('tasks').children[0].children[1];
  assert.equal(control.disabled,!timed);assert.equal(control.textContent,timed?'6s':'Source timing unavailable');
  await c.reviewListing();await $('recordings').children[0].onclick();
  assert.equal(opened.at(-1).get('recording'),'one');assert.equal(opened.at(-1).has('at'),timed);
  assert($('recordings').children[0].children[0].textContent.includes(timed?'6s':'Source timing unavailable'));
 }
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
''')


def test_backup_status_is_read_only_and_surfaces_stale_or_unsaved_metadata():
    check(r'''
vm.runInContext(source.slice(source.indexOf('function renderBackup('),source.indexOf('\nfunction renderStatus(')),c);
c.renderBackup({last_verified_at:null,last_result:'deferred',warning:true,metadata_persisted:true});
assert.equal($('backupVerified').textContent,'No verified recovery point');assert($('backupState').textContent.includes('Deferred'));
assert.equal($('backupWarning').hidden,false);assert($('backupWarning').textContent.includes('24 hours'));
c.renderBackup({last_verified_at:'2026-11-04T08:00:00Z',last_result:'verified',warning:false,metadata_persisted:true});
assert($('backupVerified').textContent.startsWith('Last verified recovery point:'));assert.equal($('backupWarning').hidden,true);
c.renderBackup({last_result:'verified',metadata_persisted:false,running:true});
assert.equal($('backupState').textContent,'Snapshot running');assert($('backupWarning').textContent.includes('could not be saved'));
c.renderBackup({last_result:'interrupted'});assert($('backupState').textContent.includes('Interrupted'));
c.renderBackup(undefined);assert.equal($('backupState').textContent,'Backup status unavailable');assert.equal(calls.length,0);
''')
