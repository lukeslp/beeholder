"""Exercise the shipped fetch helper; this is not a browser/AT acceptance test."""
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(not shutil.which('node'),reason='Node is required for this JavaScript unit check')
def test_same_document_access_links_strip_all_tickets_before_login():
    script=r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('async function consumeBrowserTicket('),end=source.indexOf('\nfunction ensurePolling(',start);
assert(start>=0&&end>start);
let replaced,calls=0,fail=false;
const context={demo:false,URLSearchParams,Error,location:{pathname:'/freebee/',search:'',hash:''},
  history:{replaceState:(a,b,url)=>{replaced=url}},api:async(path,method,body)=>{
    calls++;assert(!replaced.includes('ticket='));assert.equal(path,'/freebee/login');assert.equal(method,'POST');
    assert.equal(body.ticket,'synthetic-one-use-ticket');if(fail)throw new Error('synthetic rejected login');
  }};
const consume=vm.runInNewContext(source.slice(start,end)+';consumeBrowserTicket',context);
(async()=>{
  let fragment=await consume(new URLSearchParams('recording=synthetic&ticket=synthetic-one-use-ticket&at=6'));
  assert.equal(fragment.has('ticket'),false);assert.equal(fragment.get('recording'),'synthetic');assert.equal(calls,1);
  fail=true;await assert.rejects(consume(new URLSearchParams('ticket=synthetic-one-use-ticket')),/rejected login/);
  assert.equal(replaced,'/freebee/');assert.equal(calls,2);
  await assert.rejects(consume(new URLSearchParams('ticket=one&ticket=two')),/Invalid access link/);
  assert.equal(replaced,'/freebee/');assert.equal(calls,2);
})();
'''
    result=subprocess.run(['node','-e',script,str(Path(__file__).parents[1]/'src/freebee/web.js')],capture_output=True,text=True)
    assert result.returncode==0,result.stderr


@pytest.mark.skipif(not shutil.which('node'),reason='Node is required for this JavaScript unit check')
def test_headers_do_not_end_the_body_timeout_and_invalid_json_is_not_success():
    script=r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('async function api('),end=source.indexOf('\nfunction demoHealth(',start);
assert(start>=0&&end>start);
function helper(fetch,onTimer=()=>{}){
  let timer,cleared=false;
  const context={demo:false,fetch,AbortController,Error,
    setTimeout:fn=>(timer=fn,1),clearTimeout:()=>{cleared=true}};
  return {api:vm.runInNewContext(source.slice(start,end)+';api',context),
    fire:()=>timer(),cleared:()=>cleared};
}
(async()=>{
  let bodyStarted=false;
  const h=helper(async(path,options)=>({ok:true,json:()=>new Promise((resolve,reject)=>{
    bodyStarted=true;options.signal.addEventListener('abort',()=>{const error=new Error('aborted');error.name='AbortError';reject(error)});
  })}));
  const pending=h.api('/synthetic');
  while(!bodyStarted)await new Promise(resolve=>setImmediate(resolve));
  assert.equal(h.cleared(),false);h.fire();
  await assert.rejects(pending,/did not reply in time/);assert.equal(h.cleared(),true);
  const malformed=helper(async()=>({ok:true,json:async()=>{throw new SyntaxError('incomplete')}}));
  await assert.rejects(malformed.api('/synthetic'),/incomplete response/);
  const denied=helper(async()=>({ok:false,status:401,json:async()=>({error:'synthetic'})}));
  await assert.rejects(denied.api('/synthetic'),/freebee open/);
  const success=helper(async()=>({ok:true,json:async()=>({ok:true})}));
  assert.equal((await success.api('/synthetic')).ok,true);
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
'''
    source=Path(__file__).parents[1]/'src/freebee/web.js'
    result=subprocess.run(['node','-e',script,str(source)],capture_output=True,text=True,timeout=5)
    assert result.returncode==0,result.stderr


@pytest.mark.skipif(not shutil.which('node'),reason='Node is required for this JavaScript unit check')
def test_task_review_requires_the_displayed_source_revision_and_preserves_drafts():
    script=r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('async function saveTask('),end=source.indexOf('\nfunction editTask(',start);
assert(start>=0&&end>start);
let calls=[],loads=0,focused=0,rejectSave=false;
const conflict={hidden:true},state={selected:'one',entry:{id:'one',revision:'r1'},taskEditing:'task-one',taskDirty:true};
const task={id:'task-one',entry_id:'one',text:'Synthetic task',approved:0,current_source_revision:'r2'};
const context={state,Error,$:id=>id==='conflict'?conflict:{focus:()=>focused++},loadTasks:async()=>loads++,
  api:async(path,method,body)=>{calls.push({path,method,body});if(rejectSave)throw new Error('Source changed on server');}};
const save=vm.runInNewContext(source.slice(start,end)+';saveTask',context);
(async()=>{
  // The task response advanced to r2 after the visible note loaded r1.
  await assert.rejects(save(task,{approved:true}),/source changed/i);
  assert.equal(calls.length,0);assert.equal(loads,0);assert.equal(focused,0);
  assert.equal(state.taskEditing,'task-one');assert.equal(state.taskDirty,true);assert.equal(conflict.hidden,false);
  // An old row cannot borrow a different selected session's revision.
  state.entry={id:'two',revision:'r2'};state.selected='two';
  await assert.rejects(save(task,{text:'Edited synthetic task'}),/source changed/i);assert.equal(calls.length,0);
  state.entry=null;await assert.rejects(save(task,{approved:true}),/source changed/i);assert.equal(calls.length,0);
  // Matching current source remains reviewable, even if the proposal came from an older revision.
  state.entry={id:'one',revision:'r2'};state.selected='one';task.source_revision='r0';
  await save(task,{approved:true,source_revision:'untrusted-override'});
  assert.equal(calls.length,1);assert.equal(calls[0].body.source_revision,'r2');assert.equal(calls[0].body.approved,true);
  assert.equal(state.taskEditing,null);assert.equal(state.taskDirty,false);assert.equal(loads,1);assert.equal(focused,1);
  // If the source changes again after the client check, the server's refusal keeps the draft.
  state.taskEditing=task.id;state.taskDirty=true;rejectSave=true;
  await assert.rejects(save(task,{text:'Retained draft'}),/Source changed on server/);
  assert.equal(state.taskEditing,task.id);assert.equal(state.taskDirty,true);assert.equal(loads,1);
  // Dismiss and Undo are independent of source review and still work without an open source.
  rejectSave=false;state.entry=null;state.selected=null;
  await save(task,{dismissed:true});await save(task,{dismissed:false});
  assert.equal(calls.at(-2).body.dismissed,true);assert.equal(calls.at(-1).body.dismissed,false);
})().catch(error=>{process.stderr.write(error.stack);process.exitCode=1});
'''
    result=subprocess.run(['node','-e',script,str(Path(__file__).parents[1]/'src/freebee/web.js')],capture_output=True,text=True,timeout=5)
    assert result.returncode==0,result.stderr
