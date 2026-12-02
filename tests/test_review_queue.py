"""Exercise shipped queue behavior against delayed synthetic API responses."""
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(not shutil.which('node'), reason='Node required for shipped UI handlers')
def test_review_queue_uses_metadata_only_stable_order_and_rejects_late_refresh():
    script=r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('async function reviewListing('),end=source.indexOf('function clearEpisodePreview()',start);
let pending=[],paths=[],opened=[];
const state={listMode:'review',listRequest:0,query:'',taskEditing:'draft-a',taskDirty:true};
function node(){return {children:[],dataset:{},scrollTop:33,append(...x){this.children.push(...x)},
 replaceChildren(){this.children=[]},setAttribute(){},focus(){}}}
const list=node();const c={state,Map,Promise,Number,String,URLSearchParams,
 document:{activeElement:{closest(){return null}},body:{}},window:{scrollY:50},
 $:()=>list,text(){},element:(tag,text)=>({tag,text}),button:(text,onclick)=>Object.assign(node(),{text,onclick}),
 listDate:String,time:String,hasDraft:()=>true,notice(){},failure:()=>assert.fail(),
 openSourceLink:async(fragment)=>opened.push(fragment),
 api:path=>{paths.push(path);return new Promise(resolve=>pending.push(resolve))}};
vm.runInNewContext(source.slice(start,end)+';globalThis.load=reviewListing',c);
const tasks=[{id:'b',entry_id:'old',approved:0,text:'old'},
 {id:'z',entry_id:'new',approved:0,text:'new z'},
 {id:'a',entry_id:'new',approved:1,source_changed:true,text:'new a'},
 {id:'done',entry_id:'new',approved:1,text:'done'},
 {id:'gone',entry_id:'deleted',approved:0,text:'gone'}];
const entries=[{id:'old',started_at:1},{id:'new',started_at:2}];
(async()=>{
 const first=c.load();const second=c.load();
 pending[2]({tasks});pending[3]({entries});await second;
 assert.deepEqual(Array.from(state.reviewTasks,t=>t.id),['a','z','b']);
 const rendered=list.children;
 pending[0]({tasks:[]});pending[1]({entries:[]});await first;
 assert.equal(list.children,rendered);assert.equal(list.scrollTop,33);
 assert.equal(state.taskEditing,'draft-a');assert.equal(state.taskDirty,true);
 assert.deepEqual(paths,['/freebee/api/tasks','/api/entries','/freebee/api/tasks','/api/entries']);
 await list.children[0].onclick();assert.equal(opened.length,0);
})().catch(e=>{process.stderr.write(e.stack);process.exitCode=1});
'''
    result=subprocess.run(['node','-e',script,str(Path(__file__).parents[1]/'src/freebee/web.js')],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
