"""Synthetic shipped-module regressions; DOM doubles do not establish browser/AT acceptance."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "src/freebee/native_reader_web.js"

HARNESS = r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
class Node {
  constructor(tag,doc){this.tagName=tag.toUpperCase();this.ownerDocument=doc;this.children=[];this.parentNode=null;this.listeners={};this.attributes={};this.dataset={};this.value='';this.checked=false;this.hidden=false;this.open=false;this._text='';this._disabled=false;}
  set textContent(v){this.replaceChildren();this._text=String(v??'');}
  get textContent(){return this._text+this.children.map(n=>n.textContent).join('');}
  set disabled(value){this._disabled=Boolean(value);if(value&&this.ownerDocument.activeElement===this)this.ownerDocument.activeElement=this.ownerDocument.body;}
  get disabled(){return this._disabled;}
  get firstChild(){return this.children[0]||null;}
  get isConnected(){return this===this.ownerDocument.body||Boolean(this.parentNode?.isConnected);}
  append(...nodes){for(const n of nodes){if(n.parentNode)n.remove();n.parentNode=this;this.children.push(n);}}
  replaceChildren(...nodes){for(const child of this.children){if(child.contains(this.ownerDocument.activeElement))this.ownerDocument.activeElement=this.ownerDocument.body;child.parentNode=null;}this.children=[];this._text='';this.append(...nodes);}
  remove(){if(!this.parentNode)return;if(this.contains(this.ownerDocument.activeElement))this.ownerDocument.activeElement=this.ownerDocument.body;this.parentNode.children=this.parentNode.children.filter(n=>n!==this);this.parentNode=null;}
  contains(node){return Boolean(node)&&(node===this||this.children.some(c=>c.contains(node)));}
  setAttribute(k,v){this.attributes[k]=String(v);}
  getAttribute(k){return this.attributes[k]??null;}
  addEventListener(type,fn){(this.listeners[type]??=[]).push(fn);}
  focus(){if(this.isConnected&&!this.disabled)this.ownerDocument.activeElement=this;}
  showModal(){this.open=true;}
  close(){this.open=false;this.fire('close');}
  fire(type){const event={type,target:this,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},results:[]};for(const fn of this.listeners[type]||[])event.results.push(fn(event));if(type==='cancel'&&!event.defaultPrevented)this.close();return event;}
  click(){if(this.disabled)return {results:[]};const event=this.fire('click');if(this.tagName==='BUTTON'&&this.type==='submit'&&!event.defaultPrevented){let parent=this.parentNode;while(parent&&parent.tagName!=='FORM')parent=parent.parentNode;if(parent)event.results.push(...parent.fire('submit').results);}return event;}
}
class Document {
  constructor(){this.body=new Node('body',this);this.activeElement=this.body;}
  createElement(tag){return new Node(tag,this);}
}
const walk=node=>[node,...node.children.flatMap(walk)];
const clean=value=>value===undefined?undefined:JSON.parse(JSON.stringify(value));
const ID='11111111-1111-4111-8111-111111111111',EPOCH='22222222-2222-4222-8222-222222222222';
const TOKEN='synthetic-reader-file-only';
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function fixture(mode="reader"){
  const reviewer=mode==="reviewer";
  const doc=new Document(),root=doc.createElement('div'),origin=doc.createElement('button');doc.body.append(origin,root);origin.focus();
  let clock=1000,nextTimer=0,lastDraft=null;const epochNow=Math.floor(Date.now()/1000),timers=new Map(),calls=[],downloads=[],notices=[];
  const records=[{id:'record-a',title:'Synthetic garden',status:'done',revision:'a'.repeat(64),source_revision:'b'.repeat(64)}];
  const reader=draft=>({id:ID,epoch:EPOCH,base_url:'https://synthetic.invalid',label:draft.label,fields:[...draft.fields],audio:draft.audio,recording_ids:[...draft.recording_ids],expires_at:epochNow+draft.expires_in_seconds,active:true,revoked:false,...(reviewer?{capabilities:[...draft.capabilities]}:{})});
  const preview=draft=>({preview_id:'c'.repeat(64),preview_digest:'d'.repeat(64),preview_expires_in_seconds:60,base_url:'https://synthetic.invalid',expires_at:epochNow+draft.expires_in_seconds,...clean(draft),recordings:draft.recording_ids.map(id=>({id,revision:'a'.repeat(64),source_revision:'b'.repeat(64),started_at:0,duration_s:12,audio_available:true,...(draft.fields.includes('title')?{title:'Synthetic garden'}:{})}))});
  const result=draft=>{const publicReader=reader(draft);return {reader:publicReader,credential:{version:1,kind:reviewer?'beeholder-native-reviewer':'beeholder-native-reader',id:ID,epoch:EPOCH,token:TOKEN,base_url:'https://synthetic.invalid',expires_at:publicReader.expires_at,fields:[...draft.fields],audio:draft.audio,...(reviewer?{capabilities:[...draft.capabilities]}:{})}};};
  const f={doc,root,origin,records,calls,downloads,notices,preview,reader,result,hasDraft:false};
  f.handler=async(path,method,body)=>{if(path.endsWith('/preview')){lastDraft=clean(body);return preview(body);}if(method==='POST')return result(lastDraft);return {readers:[]};};
  const context={document:doc,performance:{now:()=>clock},Date,URL,Blob,Map,Set,Number,JSON,Object,Array,TypeError,Error,
    setInterval:fn=>{timers.set(++nextTimer,fn);return nextTimer;},clearInterval:id=>timers.delete(id),setTimeout:()=>1};context.window=context;
  vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),context);
  f.component=context.BeeholderNativeReaders.mount({root,mode,idPrefix:'test-native',getRecordings:()=>records,hasDraft:()=>f.hasDraft,
    api:async(path,method='GET',body)=>{calls.push({path,method,body:clean(body)});return f.handler(path,method,body);},
    notice:message=>notices.push(message),downloadFile:async(name,data,type)=>downloads.push({name,data:JSON.parse(data),type})});
  f.get=suffix=>walk(doc.body).find(n=>n.id==='test-native-'+suffix);
  f.click=async suffix=>{const node=typeof suffix==='string'?f.get(suffix):suffix;assert(node,'Missing control '+suffix);const event=node.click();await Promise.all(event.results);return event;};
  f.change=(suffix,value)=>{const n=f.get(suffix);assert(n);if(n.type==='checkbox')n.checked=value;else n.value=value;n.fire(n.type==='text'?'input':'change');};
  f.tick=ms=>{clock+=ms;for(const fn of [...timers.values()])fn();};
  f.revoke=()=>walk(root).find(n=>n.dataset.nativeRevoke==='true');
  f.open=()=>f.component.open({origin});
  return f;
}
function choose(f,{audio=false}={}){f.change('recording-0',true);f.change('field-title',true);f.change('audio',audio);f.change('label','Synthetic phone');f.change('expiry','3600');}
async function review(f,options){choose(f,options);await f.click('prepare');f.change('reviewed',true);assert.equal(f.get('create').disabled,false);}
const publicRow=(f,index)=>({...f.reader({label:'Synthetic phone '+index,fields:['title'],audio:false,recording_ids:['record-a'],expires_in_seconds:3600}),id:index.toString(16).padStart(8,'0')+'-1111-4111-8111-111111111111'});
async function initialRow(f){const row=publicRow(f,1);f.handler=async()=>({readers:[row]});await f.component.refresh();return row;}
const scenarios={
  async reviewer_requires_explicit_permissions_and_exports_separate_kind(){
    const f=fixture('reviewer');f.open();choose(f);
    await f.click('prepare');assert.equal(f.calls.length,0);assert.match(f.get('error').textContent,/at least one native review permission/);
    f.change('capability-corrections',true);f.change('capability-history',true);
    await f.click('prepare');f.change('reviewed',true);assert.equal(f.get('create').disabled,false);
    assert.deepEqual(f.calls[0],{path:'/freebee/api/native-reviewers/preview',method:'POST',body:{recording_ids:['record-a'],fields:['title','summary','transcript'],audio:false,expires_in_seconds:3600,label:'Synthetic phone',capabilities:['corrections','history']}});
    assert.match(f.get('preview-content').textContent,/Correct current transcripts/);assert.match(f.get('preview-content').textContent,/Read previous versions/);
    assert.match(f.get('preview-content').textContent,/Audio EXCLUDED/);assert.equal(f.get('capability-tasks').checked,false);
    await f.click('create');assert.equal(f.downloads.length,1);assert.equal(f.downloads[0].name,'beeholder-native-reviewer.json');
    assert.equal(f.downloads[0].data.kind,'beeholder-native-reviewer');assert.equal(f.downloads[0].data.audio,false);assert.deepEqual(f.downloads[0].data.capabilities,['corrections','history']);
    assert.equal(f.doc.body.textContent.includes(TOKEN),false);
  },
  async changing_review_permissions_invalidates_old_preview(){
    const f=fixture('reviewer');f.open();choose(f);f.change('capability-context',true);
    await f.click('prepare');f.change('reviewed',true);assert.equal(f.get('create').disabled,false);
    f.change('capability-watch',true);assert.equal(f.get('create').disabled,true);assert.equal(f.get('reviewed').checked,false);
    await f.click('create');assert.equal(f.downloads.length,0);
  },
  async reviewer_rejects_broader_or_wrong_kind_credentials(){
    for(const alteration of ['broader','wrong-kind','audio','missing-caps']){
      const f=fixture('reviewer');f.open();choose(f);f.change('capability-history',true);await f.click('prepare');f.change('reviewed',true);
      const scope=f.calls[0].body;f.handler=async(path,method)=>{
        if(method!=='POST')return {readers:[]};const result=f.result(scope);
        if(alteration==='broader')result.credential.capabilities.push('corrections');
        if(alteration==='wrong-kind')result.credential.kind='beeholder-native-reader';
        if(alteration==='audio')result.credential.audio=true;
        if(alteration==='missing-caps')delete result.reader.capabilities;
        return result;
      };
      await f.click('create');assert.equal(f.downloads.length,0);assert.match(f.get('error').textContent,/could not be exported safely/);
    }
  },
  async readonly_reader_rejects_review_permissions(){
    const f=fixture();f.open();await review(f);const scope=f.calls[0].body;
    f.handler=async(path,method)=>method==='POST'?{...f.result(scope),reader:{...f.reader(scope),capabilities:['history']}}:{readers:[]};
    await f.click('create');assert.equal(f.downloads.length,0);assert.match(f.get('error').textContent,/could not be exported safely/);
  },
  async empty_defaults(){
    const f=fixture();assert.equal(f.calls.length,0);assert.equal(f.open(),true);
    for(const id of ['recording-0','field-title','field-summary','field-transcript','audio','reviewed'])assert.equal(f.get(id).checked,false,id);
    assert.equal(f.get('expiry').value,'');assert.equal(f.get('label').value,'');assert.equal(f.get('create').disabled,true);
    await f.click('prepare');assert.equal(f.calls.length,0);assert.match(f.get('error').textContent,/Select at least/);assert.equal(f.doc.activeElement,f.get('error'));
    await f.click('cancel');assert.equal(f.doc.activeElement,f.origin);assert.equal(f.get('dialog').open,false);
  },
  async exact_scope_and_one_time_export(){
    const f=fixture();f.open();await review(f,{audio:true});
    assert.deepEqual(f.calls[0],{path:'/freebee/api/native-readers/preview',method:'POST',body:{recording_ids:['record-a'],fields:['title'],audio:true,expires_in_seconds:3600,label:'Synthetic phone'}});
    assert.match(f.get('preview-content').textContent,/Whole recording audio INCLUDED/);assert.match(f.get('preview-content').textContent,/Source revision/);assert.match(f.get('preview-content').textContent,/Offline copies/);
    await f.click('create');assert.equal(f.downloads.length,1);assert.equal(f.downloads[0].name,'beeholder-native-reader.json');assert.equal(f.downloads[0].data.token,TOKEN);
    assert.deepEqual(f.calls[1].body,{preview_id:'c'.repeat(64),preview_digest:'d'.repeat(64),reviewed:true});
    assert.equal(f.doc.body.textContent.includes(TOKEN),false);assert.equal(f.doc.activeElement,f.origin);
    await f.click('create');assert.equal(f.downloads.length,1);assert.equal(f.calls.filter(c=>c.method==='POST'&&!c.path.endsWith('/preview')).length,1);
  },
  async stale_preview_keeps_drafts(){
    const f=fixture();f.open();await review(f);
    f.change('field-summary',true);assert.equal(f.get('create').disabled,true);assert.equal(f.get('reviewed').checked,false);assert.equal(f.get('recording-0').checked,true);assert.equal(f.get('label').value,'Synthetic phone');
    assert.match(f.get('preview-title').textContent,/no longer current/);
    await f.click('prepare');f.change('reviewed',true);f.records[0].revision='e'.repeat(64);f.component.sourcesChanged();
    assert.equal(f.get('create').disabled,true);assert.equal(f.get('field-summary').checked,true);assert.equal(f.get('recording-0').checked,true);
    await f.click('create');assert.equal(f.downloads.length,0);
  },
  async expired_preview_needs_new_review(){
    const f=fixture();f.open();await review(f);f.tick(60000);
    assert.equal(f.get('create').disabled,true);assert.equal(f.get('reviewed').checked,false);assert.equal(f.get('recording-0').checked,true);assert.equal(f.get('prepare').disabled,false);
    assert.match(f.get('status').textContent,/expired/);await f.click('create');assert.equal(f.calls.length,1);
  },
  async unrelated_sources_do_not_invalidate_selected_review(){
    const f=fixture();f.open();await review(f);f.records.push({id:'other',title:'Another source',revision:'e'.repeat(64),status:'done'});
    f.component.sourcesChanged(['other']);assert.equal(f.get('create').disabled,false);assert.equal(f.get('reviewed').checked,true);assert.equal(f.get('recording-1').checked,false);
    f.records[0].revision='f'.repeat(64);f.component.sourcesChanged(['record-a']);assert.equal(f.get('create').disabled,true);assert.equal(f.get('reviewed').checked,false);
  },
  async late_preview_and_error_preserve_input(){
    const f=fixture(),wait=deferred();f.open();choose(f);
    f.handler=()=>wait.promise;const task=f.click('prepare');assert.equal(f.get('field-title').disabled,true);
    f.records[0].revision='f'.repeat(64);f.component.sourcesChanged();wait.resolve(f.preview(f.calls[0].body));await task;
    assert.equal(f.get('create').disabled,true);assert.equal(f.get('recording-0').checked,true);assert.equal(f.get('field-title').disabled,false);
    f.handler=async()=>{throw new Error('must-not-display-'+TOKEN);};await f.click('prepare');
    assert.equal(f.get('label').value,'Synthetic phone');assert.equal(f.doc.activeElement,f.get('error'));assert.equal(f.doc.body.textContent.includes(TOKEN),false);
  },
  async lost_response_retries_same_nonce(){
    const f=fixture();f.open();await review(f);let attempts=0;
    const scope=f.calls[0].body;f.handler=async(path,method)=>{if(method==='POST'){if(++attempts===1)throw new Error('network');return {reader:f.reader(scope),credential:null,credential_already_issued:true};}return {readers:[]};};
    await f.click('create');assert.equal(f.get('create').disabled,false);assert.equal(f.get('field-title').disabled,true);assert.match(f.get('create').textContent,/Retry same/);
    f.tick(120000);await f.click('cancel');f.open();assert.equal(f.get('recording-0').checked,true);assert.equal(f.get('field-title').disabled,true);
    await f.click('create');const requests=f.calls.filter(c=>c.method==='POST'&&!c.path.endsWith('/preview'));assert.deepEqual(requests[0].body,requests[1].body);assert.equal(f.downloads.length,0);assert.match(f.get('error').textContent,/one-time enrollment file is unavailable/);assert(f.revoke());
  },
  async owner_list_reconciles_a_committed_lost_response(){
    const f=fixture();f.open();await review(f);const scope=f.calls[0].body;
    f.handler=async(path,method)=>{if(method==='POST')throw new Error('network');return {readers:[{...f.reader(scope),request_id:'c'.repeat(64)}]};};
    await f.click('create');await Promise.resolve();await Promise.resolve();
    assert.equal(f.downloads.length,0);assert.equal(f.get('field-title').disabled,false);assert.match(f.get('error').textContent,/earlier reader was created/);assert(f.revoke());
    assert.equal(f.calls.filter(c=>c.method==='POST'&&!c.path.endsWith('/preview')).length,1);
  },
  async in_flight_create_cannot_be_canceled_or_export_changed_source(){
    const f=fixture();f.open();await review(f);const scope=f.calls[0].body,wait=deferred();f.handler=()=>wait.promise;
    const task=f.click('create');assert.equal(f.get('cancel').disabled,true);assert.equal(f.get('dialog').fire('cancel').defaultPrevented,true);
    f.records[0].revision='e'.repeat(64);f.component.sourcesChanged();wait.resolve(f.result(scope));await task;
    assert.equal(f.downloads.length,0);assert.match(f.get('status').textContent,/No enrollment file was exported/);assert(f.revoke());assert.equal(f.get('cancel').disabled,false);
  },
  async revoke_restores_focus_without_claiming_offline_erasure(){
    const f=fixture(),scope={label:'Synthetic phone',fields:['title'],audio:true,recording_ids:['record-a'],expires_in_seconds:3600};
    f.handler=async(path,method)=>method==='DELETE'?{ok:true}:{readers:[{...f.reader(scope),active:false}]};await f.component.refresh();const control=f.revoke();assert(control);control.focus();await f.click(control);
    assert.equal(f.revoke(),undefined);assert.equal(f.doc.activeElement.tagName,'H4');assert.equal(f.doc.activeElement.textContent,'Synthetic phone');
    assert.match(f.get('list-status').textContent,/Reader revoked/);assert.match(f.get('list-status').textContent,/Offline copies/);assert.match(f.get('list').textContent,/Revoked/);
  },
  async revoke_error_retains_reader_and_control(){
    const f=fixture(),scope={label:'Synthetic phone',fields:['title'],audio:false,recording_ids:['record-a'],expires_in_seconds:3600};
    f.handler=async(path,method)=>{if(method==='DELETE')throw new Error(TOKEN);return {readers:[f.reader(scope)]};};await f.component.refresh();const control=f.revoke();control.focus();await f.click(control);
    assert.equal(control.disabled,false);assert.equal(f.doc.activeElement,control);assert.match(f.get('list-status').textContent,/not confirmed/);assert.equal(f.doc.body.textContent.includes(TOKEN),false);
  },
  async no_implicit_future_sources_or_dirty_edits(){
    const f=fixture();f.hasDraft=true;assert.equal(f.open(),false);assert.equal(f.calls.length,0);f.hasDraft=false;f.open();choose(f);f.records[0].status='deleted';f.component.sourcesChanged();
    await f.click('prepare');assert.equal(f.calls.length,0);assert.match(f.get('error').textContent,/no longer available/);assert.equal(f.get('recording-0').checked,true);
  },
  async scope_mismatch_never_exports_a_credential(){
    const f=fixture();f.open();await review(f);const scope=f.calls[0].body;f.handler=async()=>{const result=f.result(scope);result.reader.audio=true;return result;};
    await f.click('create');assert.equal(f.downloads.length,0);assert.match(f.get('error').textContent,/could not be exported safely/);assert.equal(f.doc.body.textContent.includes(TOKEN),false);
  },
  async preview_rejects_embedded_url_credentials(){
    const f=fixture();f.open();choose(f);f.handler=async(path,method,body)=>({...f.preview(body),base_url:'https://synthetic.invalid/?token='+TOKEN});
    await f.click('prepare');assert.equal(f.get('create').disabled,true);assert.equal(f.doc.body.textContent.includes(TOKEN),false);assert.match(f.get('error').textContent,/could not be prepared/);
  },
  async source_refresh_preserves_checkbox_focus_and_closing_restores_origin(){
    const f=fixture();f.open();choose(f);f.get('recording-0').focus();f.component.sourcesChanged();assert.equal(f.doc.activeElement,f.get('recording-0'));
    assert.equal(f.doc.activeElement.checked,true);await f.click('cancel');assert.equal(f.doc.activeElement,f.origin);f.open();assert.equal(f.get('recording-0').checked,false);
  },
  async two_owner_pages_publish_one_complete_snapshot_and_keep_focus(){
    const f=fixture(),old=await initialRow(f),second=publicRow(f,2),third=publicRow(f,3),wait=deferred();f.revoke().focus();
    f.handler=async path=>path.includes('cursor=')?wait.promise:{readers:[old,second],next_cursor:'page+two/='};
    const task=f.component.refresh();await flush();assert.equal(f.get('list').textContent.includes(second.label),false);assert.equal(f.get('refresh').disabled,true);
    wait.resolve({readers:[third],next_cursor:null});await task;
    assert.equal(f.get('list').textContent.includes(second.label),true);assert.equal(f.get('list').textContent.includes(third.label),true);
    assert.equal(f.doc.activeElement.dataset.readerId,old.id);assert.equal(f.get('refresh').disabled,false);
    assert.equal(f.calls.at(-2).path,'/freebee/api/native-readers?limit=25');assert.equal(f.calls.at(-1).path,'/freebee/api/native-readers?limit=25&cursor=page%2Btwo%2F%3D');
  },
  async stale_owner_page_cannot_replace_a_newer_complete_refresh(){
    const f=fixture();await initialRow(f);const oldPage=deferred(),newer=publicRow(f,4);
    f.handler=async path=>path.includes('cursor=')?oldPage.promise:{readers:[publicRow(f,2)],next_cursor:'old-page'};
    const oldTask=f.component.refresh();await flush();f.handler=async()=>({readers:[newer],next_cursor:null});await f.component.refresh();
    oldPage.resolve({readers:[publicRow(f,3)],next_cursor:null});await oldTask;
    assert.equal(f.get('list').textContent.includes(newer.label),true);assert.equal(f.get('list').textContent.includes('Synthetic phone 2'),false);assert.equal(f.get('refresh').disabled,false);
  },
  async repeated_cursor_rejects_partial_list_without_losing_old_focus(){
    const f=fixture(),old=await initialRow(f),control=f.revoke();control.focus();let page=0;
    f.handler=async()=>({readers:[publicRow(f,++page+1)],next_cursor:'loop'});const before=f.calls.length;await f.component.refresh();
    assert.equal(f.calls.length-before,2);assert.equal(f.revoke(),control);assert.equal(f.doc.activeElement,control);assert.equal(f.get('list').textContent.includes(old.label),true);assert.match(f.get('list-status').textContent,/Existing rows are retained/);
  },
  async duplicate_identity_or_unexpected_scope_rejects_the_whole_snapshot(){
    for(const invalid of ['duplicate','scope']){
      const f=fixture(),old=await initialRow(f),control=f.revoke();control.focus();let page=0;
      f.handler=async()=>++page===1?{readers:[publicRow(f,2)],next_cursor:'second'}:invalid==='duplicate'?{readers:[publicRow(f,2)],next_cursor:null}:{readers:[publicRow(f,3)],next_cursor:null,scope:{id:ID,epoch:EPOCH}};
      await f.component.refresh();assert.equal(f.revoke(),control);assert.equal(f.doc.activeElement,control);assert.equal(f.get('list').textContent.includes(old.label),true);assert.equal(f.get('list').textContent.includes('Synthetic phone 2'),false);
    }
  },
  async changed_owner_id_set_retains_rows_and_offers_explicit_refresh(){
    const f=fixture(),old=await initialRow(f),control=f.revoke();control.focus();
    f.handler=async path=>{if(path.includes('cursor=')){const e=new Error('synthetic stale cursor');e.status=409;throw e;}return {readers:[publicRow(f,2)],next_cursor:'old-ids'};};
    await f.component.refresh();assert.equal(f.revoke(),control);assert.equal(f.doc.activeElement,control);assert.equal(f.get('list').textContent.includes(old.label),true);assert.match(f.get('list-status').textContent,/list changed while loading/);assert.equal(f.get('refresh').disabled,false);
  },
  async all_256_readers_fit_11_pages_but_expansion_is_rejected(){
    for(const count of [256,257]){
      const f=fixture(),old=await initialRow(f);let offset=0;
      f.handler=async()=>{const end=Math.min(count,offset+25),readers=Array.from({length:end-offset},(_,i)=>publicRow(f,offset+i+2));offset=end;return {readers,next_cursor:end<count?'page-'+end:null};};
      const before=f.calls.length;await f.component.refresh();assert.equal(f.calls.length-before,11);
      if(count===256){assert.equal(f.get('list').children.length,256);assert.match(f.get('list-status').textContent,/refreshed/);}
      else {assert.equal(f.get('list').children.length,1);assert.equal(f.get('list').textContent.includes(old.label),true);assert.match(f.get('list-status').textContent,/Existing rows are retained/);}
    }
  },
  async paginated_refresh_cannot_revive_an_acknowledged_revocation(){
    const f=fixture(),old=await initialRow(f),wait=deferred();
    f.handler=async(path,method)=>method==='DELETE'?{ok:true}:path.includes('cursor=')?wait.promise:{readers:[old],next_cursor:'older-snapshot'};
    const task=f.component.refresh();await flush();f.revoke().focus();await f.click(f.revoke());
    wait.resolve({readers:[publicRow(f,2)],next_cursor:null});await task;
    assert.equal(f.revoke(),undefined);assert.match(f.get('list').textContent,/Revoked/);assert.equal(f.get('list').textContent.includes('Synthetic phone 2'),false);
  },
  async lost_create_reconciles_only_after_the_complete_owner_snapshot(){
    const f=fixture();f.open();await review(f);const scope=f.calls[0].body,wait=deferred();
    f.handler=async(path,method)=>{if(method==='POST')throw new Error('network');return path.includes('cursor=')?wait.promise:{readers:[{...f.reader(scope),request_id:'c'.repeat(64)}],next_cursor:'finish'};};
    await f.click('create');await flush();assert.equal(f.get('field-title').disabled,true);assert.equal(f.revoke(),undefined);
    wait.resolve({readers:[],next_cursor:null});await flush();assert.equal(f.get('field-title').disabled,false);assert.match(f.get('error').textContent,/earlier reader was created/);assert(f.revoke());assert.equal(f.downloads.length,0);
  },
};
Promise.resolve(scenarios[process.argv[2]]()).catch(error=>{process.stderr.write(error.stack);process.exitCode=1;});
'''


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for shipped component regressions")
@pytest.mark.parametrize("scenario", [
    "reviewer_requires_explicit_permissions_and_exports_separate_kind", "changing_review_permissions_invalidates_old_preview",
    "reviewer_rejects_broader_or_wrong_kind_credentials", "readonly_reader_rejects_review_permissions",
    "empty_defaults", "exact_scope_and_one_time_export", "stale_preview_keeps_drafts",
    "expired_preview_needs_new_review", "unrelated_sources_do_not_invalidate_selected_review", "late_preview_and_error_preserve_input",
    "lost_response_retries_same_nonce", "owner_list_reconciles_a_committed_lost_response", "in_flight_create_cannot_be_canceled_or_export_changed_source",
    "revoke_restores_focus_without_claiming_offline_erasure", "revoke_error_retains_reader_and_control",
    "no_implicit_future_sources_or_dirty_edits", "scope_mismatch_never_exports_a_credential", "preview_rejects_embedded_url_credentials",
    "source_refresh_preserves_checkbox_focus_and_closing_restores_origin",
    "two_owner_pages_publish_one_complete_snapshot_and_keep_focus", "stale_owner_page_cannot_replace_a_newer_complete_refresh",
    "repeated_cursor_rejects_partial_list_without_losing_old_focus", "duplicate_identity_or_unexpected_scope_rejects_the_whole_snapshot",
    "changed_owner_id_set_retains_rows_and_offers_explicit_refresh", "all_256_readers_fit_11_pages_but_expansion_is_rejected",
    "paginated_refresh_cannot_revive_an_acknowledged_revocation", "lost_create_reconciles_only_after_the_complete_owner_snapshot",
])
def test_native_reader_component_behavior(scenario):
    result = subprocess.run(["node", "-e", HARNESS, str(MODULE), scenario], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr


def test_component_keeps_credentials_out_of_browser_state_and_reuses_native_dialogs():
    source = MODULE.read_text()
    assert 'el("dialog"' in source and '"aria-labelledby"' in source
    assert 'el("fieldset"' in source and 'el("legend"' in source
    for forbidden in ("innerHTML", "localStorage", "sessionStorage", "console.", "fetch(", "location.hash", "location.search"):
        assert forbidden not in source
    assert '"/freebee/api/native-readers"' in source
    assert "/freebee/api/shares" not in source
    css = (ROOT / "src/freebee/native_reader_web.css").read_text()
    assert "min-height: 3rem" in css and ":focus-visible" in css and "overflow-wrap: anywhere" in css
