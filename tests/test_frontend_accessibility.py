"""Narrow source/behavior regressions, not browser or assistive-technology acceptance."""
from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.skipif(not shutil.which('node'),reason='Node required for shipped keyboard handler')
def test_composition_never_dispatches_console_shortcuts():
    script=r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync(process.argv[1],'utf8');
const a=src.indexOf('document.addEventListener("keydown",'),b=src.indexOf('window.addEventListener("beforeunload",',a);
assert(a>=0&&b>a);let handler,clicks=[],prevented=0,dialog=false,typing=false,queries=0;
const controls=new Proxy({}, {get:(_,id)=>({checked:true,disabled:false,hidden:false,click:()=>clicks.push(id),focus:()=>clicks.push('focus:'+id)})});
const context={document:{addEventListener:(type,fn)=>{assert.equal(type,'keydown');handler=fn},querySelector:()=>{queries++;return dialog}},
 $:id=>controls[id],state:{page:'notebook',selected:'synthetic',entries:[{id:'synthetic'}]},hasDraft:()=>false,page:()=>clicks.push('page'),loadNote:()=>Promise.resolve(),failure:()=>{},notice:()=>{}};
vm.runInNewContext(src.slice(a,b),context);
const event=(key,extra={})=>({key,isComposing:false,defaultPrevented:false,repeat:false,metaKey:false,ctrlKey:false,altKey:false,
 target:{closest:()=>typing},preventDefault:()=>{prevented++},...extra});
for(const key of ['r','m','c','d','l','?','/','j','k','Escape']){
 const before=queries;handler(event(key,{isComposing:true}));assert.equal(queries,before);assert.equal(clicks.length,0);assert.equal(prevented,0);
}
handler(event('r'));handler(event('m'));assert.deepEqual(clicks,['record','mute']);
clicks=[];typing=true;handler(event('r'));typing=false;dialog=true;handler(event('r'));dialog=false;
for(const extra of [{repeat:true},{defaultPrevented:true},{metaKey:true},{ctrlKey:true},{altKey:true}])handler(event('r',extra));
assert.deepEqual(clicks,[]);
'''
    result=subprocess.run(['node','-e',script,str(ROOT/'src/freebee/web.js')],capture_output=True,text=True,timeout=5)
    assert result.returncode==0,result.stderr

class Markup(HTMLParser):
    def __init__(self):super().__init__();self.nodes=[]
    def handle_starttag(self,tag,attrs):self.nodes.append((tag,dict(attrs)))

def test_dialog_names_and_status_regions_remain_explicit():
    markup=Markup();markup.feed((ROOT/'src/freebee/web.html').read_text())
    ids=[attrs['id'] for _,attrs in markup.nodes if 'id' in attrs]
    assert len(ids)==len(set(ids))
    dialogs=[attrs for tag,attrs in markup.nodes if tag=='dialog']
    assert dialogs
    for attrs in dialogs:
        assert attrs.get('aria-labelledby')
        assert all(target in ids for target in attrs['aria-labelledby'].split())
    notice=next(attrs for _,attrs in markup.nodes if attrs.get('id')=='notice')
    assert notice.get('role')=='status' and notice.get('aria-live')=='polite'
    assert all(attrs.get('aria-live')!='assertive' for _,attrs in markup.nodes)

def test_focus_and_motion_source_hooks_remain_present():
    css=(ROOT/'src/freebee/web.css').read_text()
    assert ':focus-visible' in css
    assert 'scroll-padding-block-start:' in css
    assert '@media (prefers-reduced-motion: reduce)' in css


def test_watch_open_names_the_full_recording_and_describes_the_consequence():
    markup=Markup();markup.feed((ROOT/'src/freebee/web.html').read_text())
    ids=[attrs['id'] for _,attrs in markup.nodes if 'id' in attrs]
    open_button=next(attrs for _,attrs in markup.nodes if attrs.get('id')=='watchOpen')
    assert open_button.get('aria-describedby')=='watchOpenNote'
    assert 'watchOpenNote' in ids
    html=(ROOT/'src/freebee/web.html').read_text()
    assert 'Open full recording' in html
    assert 'including lines outside' in html
