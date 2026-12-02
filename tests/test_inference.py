"""Synthetic protocol and failure checks; no model, provider account or real library."""
import asyncio
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import uuid
import wave

import numpy as np
import pytest

from freebee import inference as inf
from freebee import runtime
from freebee.engine import Engine
from freebee.server import App
from test_composition import FakeEngine, cfg, create, headers
from test_aac_decode_resilience import _encode_adts

KEY=bytes(range(32))
SECRET='synthetic-inference-key-only'


def settings(role='speech',base='http://127.0.0.1:12345/v1',**extra):
    return dict(backend='openai',model='test-speech' if role=='speech' else 'test-chat',base_url=base,**extra)


def configured(role='speech',**extra):
    return dict(cfg(),inference={role:settings(role,**extra)})


def remote(role='speech',**extra):
    return configured(role,base='https://example.invalid/v1',allow_remote=True,remote_since=1,**extra)


def replace_audio(app, seconds):
    """Replace only synthetic fixtures with real framed AAC for the streaming path."""
    import base64
    raw = _encode_adts(seconds)
    app.vault.delete_audio('recording-1')
    journal = app.vault.journal('recording-1')
    for start in range(0, len(raw), 65536):
        journal.append(start, [{'seq': 0, 'captured_at_ms': 0,
                               'data': base64.b64encode(raw[start:start + 65536]).decode()}])
    journal.append(len(raw), [], True)


@pytest.fixture
def http_endpoint():
    seen=[];reply={'status':200,'body':b'{"ok":true}','headers':{}}
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path,dict(self.headers),self.rfile.read(int(self.headers.get('Content-Length',0)))))
            self.send_response(reply['status'])
            for name,value in reply['headers'].items():self.send_header(name,value)
            self.end_headers();self.wfile.write(reply['body'])
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:yield 'http://127.0.0.1:'+str(server.server_port),seen,reply
    finally:server.shutdown();server.server_close();thread.join()


def test_defaults_independent_profiles_and_no_implicit_key_discovery(monkeypatch):
    assert inf.profile({},'speech').backend=='mlx' and inf.profile({},'speech').live
    assert inf.profile({},'summary').base_url=='http://127.0.0.1:11435'==inf.TUNNEL_SUMMARY_URL
    current=configured();monkeypatch.setenv('OPENAI_API_KEY',SECRET)
    assert inf.profile(current,'speech').backend=='openai' and not inf.profile(current,'speech').live
    assert inf.profile(current,'summary').backend=='ollama'
    assert inf.api_key(current,inf.profile(current,'speech')) is None
    assert SECRET not in json.dumps(inf.describe(current))


@pytest.mark.parametrize('base',[
    'http://example.com/v1','https://user:secret@example.com/v1','https://example.com/v1?key=secret',
    'https://example.com/#secret','https://example.com?','https://example.com#',
    'https://example.com/a/../v1','https://example.com/%2e%2e/v1','https://example.com\\@localhost/v1',
    'https://example.com/\nv1','https://example.com:secret/v1','https://example.com:99999/v1',
    'file:///tmp/model','https://%65xample.com/v1',
])
def test_ambiguous_or_insecure_destinations_rejected(base):
    with pytest.raises(ValueError):inf.endpoint(base)


def test_remote_requires_permission_date_and_role_specific_binding():
    with pytest.raises(ValueError):inf.profile(configured(base='https://example.invalid/v1'),'speech')
    with pytest.raises(ValueError):inf.profile(configured(base='https://example.invalid/v1',allow_remote=True),'speech')
    current=remote();selected=inf.profile(current,'speech')
    entry={'inference_permissions':inf.recording_permissions(current,int(time.time()*1000))}
    inf.require_recording_permission(selected,entry)
    with pytest.raises(inf.InferenceError):inf.require_recording_permission(selected,{})
    changed=remote();changed['inference']['speech']['model']='different-model'
    with pytest.raises(inf.InferenceError):inf.require_recording_permission(inf.profile(changed,'speech'),entry)
    summary=remote('summary')
    with pytest.raises(inf.InferenceError):inf.require_recording_permission(inf.profile(summary,'summary'),entry)
    assert not inf.recording_permissions(current,0)
    assert not inf.recording_permissions(current,4102444800000)


def test_key_store_roundtrip_endpoint_binding_rotation_and_dormant_removal(tmp_path):
    path=tmp_path/'config.json'
    runtime.configure_inference('speech',settings(),path,KEY)
    runtime.inference_key('speech',SECRET,path=path,key=KEY)
    loaded=runtime.config(path,KEY)
    assert inf.api_key(loaded,inf.profile(loaded,'speech'))==SECRET
    assert SECRET not in path.read_text() and SECRET not in json.dumps(inf.describe(loaded))
    for file in tmp_path.rglob('*'):
        if file.is_file():assert SECRET.encode() not in file.read_bytes()
    runtime.inference_key('speech',SECRET+'-rotated',path=path,key=KEY)
    loaded=runtime.config(path,KEY);assert inf.api_key(loaded,inf.profile(loaded,'speech'))==SECRET+'-rotated'
    runtime.configure_inference('speech',settings(base='http://localhost:12345/v1'),path,KEY)
    loaded=runtime.config(path,KEY);assert inf.api_key(loaded,inf.profile(loaded,'speech')) is None
    runtime.configure_inference('speech',{'backend':'mlx'},path,KEY)
    runtime.inference_key('speech',remove=True,path=path,key=KEY)
    assert not runtime.config(path,KEY)['_inference_keys']


def test_public_configuration_refuses_secret_fields_and_named_env_is_explicit(tmp_path,monkeypatch):
    path=tmp_path/'config.json'
    path.write_text(json.dumps({'speech_api_key':SECRET}))
    with pytest.raises(ValueError):runtime.config(path,KEY)
    assert not (tmp_path/'config-vault').exists()
    with pytest.raises(ValueError):inf.profile({'inference':{'speech':dict(settings(),api_key=SECRET)}},'speech')
    current=configured(key_env='BEE_TEST_KEY');selected=inf.profile(current,'speech')
    with pytest.raises(inf.InferenceError):inf.ApiSpeech(current).warm()
    monkeypatch.setenv('BEE_TEST_KEY',SECRET);assert inf.api_key(current,selected)==SECRET
    assert SECRET not in json.dumps(inf.describe(current))
    monkeypatch.setenv('BEE_TEST_KEY','bad\r\nheader')
    with pytest.raises(ValueError):inf.api_key(current,selected)


def test_setup_status_and_http_warmup_make_no_provider_request(tmp_path,monkeypatch):
    monkeypatch.setattr(inf,'post',lambda *a,**k:pytest.fail('Unexpected inference request'))
    path=tmp_path/'config.json'
    runtime.configure_inference('speech',settings(),path,KEY)
    current=runtime.config(path,KEY);inf.describe(current);inf.ApiSpeech(current).warm()


def test_transport_uses_only_selected_key_ignores_proxies_and_never_redirects(http_endpoint,monkeypatch):
    base,seen,reply=http_endpoint
    current=configured(base=base+'/v1');current['_inference_keys']={'speech':{'base_url':base+'/v1','key':SECRET}}
    monkeypatch.setenv('HTTP_PROXY','http://127.0.0.1:1');monkeypatch.setenv('ALL_PROXY','http://127.0.0.1:1')
    monkeypatch.delenv('NO_PROXY',raising=False);monkeypatch.delenv('no_proxy',raising=False)
    selected=inf.profile(current,'speech')
    assert inf.post(current,selected,'/audio/transcriptions',b'synthetic','application/json')=={'ok':True}
    assert len(seen)==1 and seen[0][0]=='/v1/audio/transcriptions' and seen[0][1]['Authorization']=='Bearer '+SECRET
    reply.update(status=302,headers={'Location':base+'/unselected'})
    with pytest.raises(inf.InferenceError,match='redirect'):inf.post(current,selected,'/source',b'','application/json')
    assert len(seen)==2


@pytest.mark.parametrize('status,body',[(401,SECRET.encode()),(200,b'not json'),(200,b'[]'),(200,b'x'*(inf.MAX_RESPONSE+1))])
def test_transport_failures_are_bounded_and_redacted(http_endpoint,status,body):
    base,seen,reply=http_endpoint;reply.update(status=status,body=body)
    current=configured(base=base+'/v1')
    with pytest.raises(inf.InferenceError) as error:inf.post(current,inf.profile(current,'speech'),'/audio/transcriptions',b'','application/json')
    assert SECRET not in str(error.value) and len(seen)==1


def test_transcription_sends_in_memory_wav_and_preserves_offsets(monkeypatch):
    seen=[]
    def post(config,selected,path,body,content_type):
        message=BytesParser(policy=policy.default).parsebytes(('Content-Type: '+content_type+'\r\n\r\n').encode()+body)
        parts={part.get_param('name',header='content-disposition'):part.get_payload(decode=True) for part in message.iter_parts()}
        assert parts['model']==b'test-speech' and parts['response_format']==b'verbose_json'
        assert parts['timestamp_granularities[]']==b'segment'
        with wave.open(io.BytesIO(parts['file'])) as audio:
            assert audio.getframerate()==16000 and audio.getnchannels()==1 and audio.getsampwidth()==2
            seen.append(audio.getnframes())
        return {'segments':[{'start':0,'end':1,'text':'Synthetic speech'}]}
    monkeypatch.setattr(inf,'post',post)
    speech=inf.ApiSpeech(configured())
    assert speech.pcm(np.ones(16000,dtype=np.float32)*.1,30)==[{'start':30,'end':31,'text':'Synthetic speech'}]
    assert speech.pcm(np.zeros(16000))==[] and seen==[16000]


@pytest.mark.parametrize('result',[
    {'text':'No timestamps'}, {'text':'No timestamps','segments':[]}, {'segments':[{'start':True,'end':1,'text':'x'}]},
    {'segments':[{'start':float('nan'),'end':1,'text':'x'}]}, {'segments':[{'start':0,'end':5,'text':'x'}]},
    {'segments':[{'start':.5,'end':.8,'text':'x'},{'start':.1,'end':.2,'text':'y'}]},
    {'segments':[{'start':0,'end':1,'text':'x'*10001}]}, {'segments':[{}]*2049},
])
def test_text_only_or_invalid_alignment_never_becomes_source_text(monkeypatch,result):
    monkeypatch.setattr(inf,'post',lambda *a,**k:result)
    with pytest.raises(inf.InferenceError):inf.ApiSpeech(configured()).pcm(np.ones(16000)*.1)


def test_long_audio_windows_recheck_authorization_before_each_upload(monkeypatch):
    raw = _encode_adts(61)
    calls=[];checks=[]
    monkeypatch.setattr(inf,'post',lambda *a,**k:(calls.append(1) or {'segments':[{'start':0,'end':1,'text':'Synthetic'}]}))
    speech=inf.ApiSpeech(configured())
    segments,_,_=speech.bytes(raw,authorize=lambda:checks.append(1))
    assert [s['start'] for s in segments]==[0,30,60] and len(calls)==3 and len(checks)>=3
    calls.clear()
    def authorize():
        if calls:raise inf.InferenceError('Source removed')
    with pytest.raises(inf.InferenceError):speech.bytes(raw,authorize=authorize)
    assert len(calls)==1


def test_summary_adapters_validate_json_and_retain_requested_provenance(monkeypatch):
    seen=[];note={'title':'Synthetic','summary':'A synthetic note','action_items':[]}
    def post(config,selected,path,body,*args):
        seen.append((path,json.loads(body)))
        return {'choices':[{'message':{'content':json.dumps(note)}}]}
    monkeypatch.setattr(inf,'post',post)
    result,provenance=inf.summarize(configured('summary'),[{'role':'user','content':'Synthetic'}],{})
    assert result==note and provenance['requested_model']=='test-chat'
    assert seen[0][0]=='/chat/completions' and seen[0][1]['response_format']=={'type':'json_object'}
    monkeypatch.setattr(inf,'post',lambda *a,**k:{'message':{'content':json.dumps(note)}})
    assert inf.summarize(cfg(),[],{})[0]==note
    monkeypatch.setattr(inf,'post',lambda *a,**k:{'choices':[{'message':{'content':json.dumps({'title':SECRET})}}]})
    with pytest.raises(inf.InferenceError) as error:inf.summarize(configured('summary'),[],{})
    assert SECRET not in str(error.value)


def test_http_new_capture_import_and_retained_backlog_permissions(tmp_path):
    async def run():
        current=remote();current['inference']['speech']['remote_since']=int(time.time()*1000)-100
        app=App(current,tmp_path,engine_factory=FakeEngine)
        now=int(time.time()*1000)
        for stamp,permitted in [(now,True),(now-10000,False)]:
            identity=str(uuid.uuid4())
            body={'session':{'id':identity,'started_at':stamp,'kind':'summary'},'offset':0,'frames':[],'final':False}
            assert app.ingest(body,'collector').status==200
            assert bool(app.store.get(identity)['inference_permissions']) is permitted
            # A resumed recording never receives a new permission merely from a later request.
            old=dict(app.store.get(identity)['inference_permissions'])
            assert app.ingest(body,'collector').status==200 and app.store.get(identity)['inference_permissions']==old
        source=tmp_path/'selected.aac';source.write_bytes(b'synthetic selected import')
        identity=app.import_file(source)
        inf.require_recording_permission(inf.profile(current,'speech'),app.store.get(identity))
        create(app)
        with pytest.raises(inf.InferenceError):inf.require_recording_permission(inf.profile(current,'speech'),app.store.get('recording-1'))
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.parametrize('action',['delete','reopen','shutdown'])
def test_source_change_during_http_window_stops_later_uploads_and_result(tmp_path,monkeypatch,action):
    async def run():
        current=remote();app=App(current,tmp_path,engine_factory=FakeEngine);create(app)
        app.store.update('recording-1',inference_permissions=inf.recording_permissions(current,int(time.time()*1000)))
        generation=app.store.gen['recording-1'];calls=[]
        replace_audio(app, 61)
        def post(*args,**kwargs):
            calls.append(1)
            if action=='shutdown':engine.closed=True
            else:getattr(app.store,action)('recording-1')
            return {'segments':[{'start':0,'end':1,'text':'Synthetic replacement'}]}
        monkeypatch.setattr(inf,'post',post)
        engine=Engine.__new__(Engine);engine.store=app.store;engine.index=app.index;engine.config=current
        engine.ready=True;engine.closed=False;engine.speech=inf.ApiSpeech(current);engine.emit=lambda *a:None
        engine._final('recording-1','vault:recording-1',{},generation)
        assert len(calls)==1
        saved=app.store.get('recording-1')
        if action=='delete':assert saved is None
        else:assert saved['transcript']['segments'][0]['text']=='Bring seeds to the garden'
        await asyncio.sleep(0)
    asyncio.run(run())


def test_retained_recording_cannot_be_uploaded_after_selecting_remote_backend(tmp_path,monkeypatch):
    async def run():
        current=remote();app=App(current,tmp_path,engine_factory=FakeEngine);create(app)
        before=app.store.audio_bytes('recording-1')
        monkeypatch.setattr(inf,'post',lambda *a,**k:pytest.fail('Retained audio disclosed'))
        engine=Engine.__new__(Engine);engine.store=app.store;engine.index=app.index;engine.config=current
        engine.ready=True;engine.closed=False;engine.speech=inf.ApiSpeech(current);engine.emit=lambda *a:None
        engine._final('recording-1','vault:recording-1',{},app.store.gen['recording-1'])
        assert app.store.get('recording-1')['status']=='error' and app.store.audio_bytes('recording-1')==before
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.parametrize('counter_semantics', ['ble_notification', 'aac_frame_origin'])
def test_api_speech_final_only_does_not_decode_or_submit_live_chunks(counter_semantics):
    engine=Engine.__new__(Engine);engine.closed=False;engine.store=SimpleNamespace(is_deleted=lambda id:False)
    engine.speech_profile=inf.profile(configured(),'speech')
    live=SimpleNamespace(frames=0,counter_semantics=counter_semantics,
        counter=SimpleNamespace(feed=lambda *a:None),decoder=SimpleNamespace(decode=lambda *a:pytest.fail('Live decode')))
    engine.live={'one':live};engine.open=lambda *a:None
    engine.audio('one',b'synthetic',0)
    assert live.frames==1


def test_cli_inference_configuration_and_hidden_key_entry_are_offline(tmp_path,monkeypatch,capsys):
    from freebee import cli
    import getpass
    path=tmp_path/'config.json';configure=runtime.configure_inference;save=runtime.inference_key
    monkeypatch.setattr(runtime,'configure_inference',lambda role,settings:configure(role,settings,path,KEY))
    monkeypatch.setattr(runtime,'inference_key',lambda role,value=None,remove=False:save(role,value,remove,path,KEY))
    monkeypatch.setattr(cli,'config',lambda:runtime.config(path,KEY))
    monkeypatch.setattr(getpass,'getpass',lambda prompt:SECRET)
    monkeypatch.setattr('sys.stdin',SimpleNamespace(isatty=lambda:True))
    monkeypatch.setattr(inf,'post',lambda *a,**k:pytest.fail('Setup called a provider'))
    commands=[['set','speech','--backend','openai','--base-url','http://localhost:12345/v1','--model','synthetic-whisper'],['key','speech'],['status'],['remove-key','speech']]
    for command in commands:
        monkeypatch.setattr('sys.argv',['freebee','inference',*command]);cli.main()
    output=capsys.readouterr().out
    assert SECRET not in output and 'synthetic-whisper' in output and 'key_present' in output
    assert not runtime.config(path,KEY)['_inference_keys']


def test_explicit_reprocess_cli_uses_active_receiver_without_new_remote_permission(monkeypatch,capsys):
    from freebee import cli
    calls=[];monkeypatch.setattr(cli,'config',cfg)
    monkeypatch.setattr(cli,'request',lambda *a:(calls.append(a) or {'status':'queued'}))
    monkeypatch.setattr('sys.argv',['freebee','reprocess','synthetic-recording']);cli.main()
    assert calls[0][:3]==('/api/entries/synthetic-recording/reprocess','POST',{})
    assert 'queued' in capsys.readouterr().out


def test_hidden_key_input_cannot_fall_back_to_echo(monkeypatch,capsys):
    from freebee import cli
    import getpass
    import warnings
    def unavailable(prompt):
        warnings.warn('Synthetic terminal echo control failed',getpass.GetPassWarning)
        return SECRET
    monkeypatch.setattr('sys.stdin',SimpleNamespace(isatty=lambda:True))
    monkeypatch.setattr(getpass,'getpass',unavailable)
    monkeypatch.setattr(runtime,'inference_key',lambda *a,**k:pytest.fail('Echoed key was saved'))
    monkeypatch.setattr('sys.argv',['freebee','inference','key','speech'])
    with pytest.raises(SystemExit):cli.main()
    output=capsys.readouterr()
    assert 'Hidden input is unavailable' in output.err and SECRET not in output.out+output.err


def test_authorized_remote_final_and_summary_keep_provenance_and_unapproved_tasks(tmp_path,monkeypatch):
    async def run():
        current=remote();current['inference']['summary']=remote('summary')['inference']['summary']
        app=App(current,tmp_path,engine_factory=FakeEngine);create(app)
        app.store.update('recording-1',inference_permissions=inf.recording_permissions(current,int(time.time()*1000)))
        replace_audio(app, 5)
        calls=[]
        spoken='I need to bring the seed packets. '+ 'This synthetic session exercises the configured processing contract. '*5
        note={'title':'Synthetic source','summary':'Bring the seed packets.','action_items':['bring the seed packets']}
        def post(config,selected,path,*args):
            calls.append((selected.role,path))
            if selected.role=='speech':return {'segments':[{'start':0,'end':5,'text':spoken}]}
            return {'choices':[{'message':{'content':json.dumps(note)}}]}
        monkeypatch.setattr(inf,'post',post)
        engine=Engine.__new__(Engine);engine.store=app.store;engine.index=app.index;engine.config=current
        engine.ready=True;engine.closed=False;engine.speech=inf.ApiSpeech(current);engine.emit=lambda *a:None
        engine.notes=SimpleNamespace(submit=lambda fn,*args:fn(*args))
        engine._final('recording-1','vault:recording-1',{},app.store.gen['recording-1'])
        result=app.store.get('recording-1')
        assert result['status']=='done' and result['transcript']['inference']['requested_model']=='test-speech'
        assert result['summary_inference']['requested_model']=='test-chat' and result['summary']==note['summary']
        assert len(app.index.tasks())==1 and not app.index.tasks()[0]['approved']
        assert calls==[('speech','/audio/transcriptions'),('summary','/chat/completions')]
        await asyncio.sleep(0)
    asyncio.run(run())
