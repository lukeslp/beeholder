import asyncio
import base64
import json
import struct
from types import SimpleNamespace
from threading import Event,Thread

import pytest

from freebee.engine import Engine
from freebee.server import App
from freebee.storage import Store
from freebee.vault import Vault,CorruptVault
from freebee.sharing import Shares
from test_private_storage import saved,selection
from test_status import status
from test_composition import cfg,headers,FakeEngine,create

UPLOAD='11111111-1111-4111-8111-111111111111'


def payload(id=UPLOAD,final=False,discard=False):
    return {'session':{'id':id,'started_at':1},'offset':0,'frames':[],'final':final,'discard':discard}


def test_collector_cannot_discard_owner_or_finalized_sources(tmp_path):
    async def run():
        config=dict(cfg(),collector_token='synthetic-collector');app=App(config,tmp_path,engine_factory=FakeEngine)
        create(app,'owner-import')
        auth=headers(authorization='Bearer synthetic-collector')
        call=lambda body:app.route('POST','/freebee/api/ingest',auth,json.dumps(body).encode())
        assert call(payload('owner-import',True,True)).status==403
        assert app.store.get('owner-import')
        assert call(payload('import-guessed-future-file',True,True)).status==400
        assert not app.store.is_deleted('import-guessed-future-file')
        assert call(payload(final=True)).status==200
        assert call(payload(final=True,discard=True)).status==409
        assert app.store.get(UPLOAD) and not app.store.is_deleted(UPLOAD)
        assert call(dict(payload(),session={'id':UPLOAD,'started_at':9},final=True,discard=True)).status==409
        unfinished='22222222-2222-4222-8222-222222222222'
        assert call(payload(unfinished)).status==200
        assert json.loads(call(payload(unfinished,True,True)).body)['deleted']
        await asyncio.sleep(0)
    asyncio.run(run())


def test_collector_websocket_cannot_use_legacy_delete(tmp_path):
    async def run():
        config=dict(cfg(),collector_token='synthetic-collector');app=App(config,tmp_path,engine_factory=FakeEngine)
        create(app,'owner-import')
        listener=await asyncio.start_server(app.connection,'127.0.0.1',0)
        port=listener.sockets[0].getsockname()[1];config['port']=port
        app.transport = __import__('dataclasses').replace(app.transport, local_port=port)
        reader,writer=await asyncio.open_connection('127.0.0.1',port)
        writer.write((f'GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nAuthorization: Bearer synthetic-collector\r\nSec-WebSocket-Key: synthetic-key\r\n\r\n').encode());await writer.drain()
        assert (await reader.readuntil(b'\r\n\r\n')).startswith(b'HTTP/1.1 101')
        body=json.dumps({'type':'session_end','session':'owner-import','discard':True}).encode();mask=b'test'
        writer.write(bytes([0x81,0x80|len(body)])+mask+bytes(v^mask[i%4] for i,v in enumerate(body)));await writer.drain()
        assert await asyncio.wait_for(reader.read(),1)==b''
        assert app.store.get('owner-import')
        writer.close();await writer.wait_closed();listener.close();await listener.wait_closed()
    asyncio.run(run())


def test_owner_replay_socket_cannot_replace_the_hardware_control_channel(tmp_path):
    async def run():
        config=dict(cfg(),collector_token='synthetic-collector');app=App(config,tmp_path,engine_factory=FakeEngine)
        listener=await asyncio.start_server(app.connection,'127.0.0.1',0)
        port=listener.sockets[0].getsockname()[1];config['port']=port
        app.transport = __import__('dataclasses').replace(app.transport, local_port=port)
        async def connect(token):
            reader,writer=await asyncio.open_connection('127.0.0.1',port)
            writer.write((f'GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nAuthorization: Bearer {token}\r\nSec-WebSocket-Key: synthetic-key\r\n\r\n').encode());await writer.drain()
            assert (await reader.readuntil(b'\r\n\r\n')).startswith(b'HTTP/1.1 101')
            return reader,writer
        _,phone=await connect(config['collector_token'])
        body=json.dumps(status()).encode();mask=b'test'
        phone.write(b'\x81\xfe'+struct.pack('>H',len(body))+mask+bytes(v^mask[i%4] for i,v in enumerate(body)));await phone.drain()
        for _ in range(50):
            if app.health.snapshot()['bee']['known']:break
            await asyncio.sleep(.01)
        active=app.health.active_client;assert app.health.snapshot()['bee']['capture']=='muted'
        _,owner=await connect(config['token'])
        assert app.health.active_client is active and app.health.snapshot()['bee']['capture']=='muted'
        owner.close();await owner.wait_closed();await asyncio.sleep(.01)
        assert app.health.active_client is active and app.health.snapshot()['bee']['capture']=='muted'
        phone.close();await phone.wait_closed();listener.close();await listener.wait_closed()
    asyncio.run(run())


def test_acknowledged_empty_final_marker_cannot_be_truncated(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        body=payload('one');body['frames']=[{'seq':1,'captured_at_ms':1,'data':base64.b64encode(b'audio').decode()}]
        app.ingest(body);app.ingest(dict(body,offset=5,frames=[],final=True))
        assert app.store.get('one')['durable_finalized']
        path=app.vault.journal('one').path;blob=path.read_bytes()
        first=4+struct.unpack_from('>I',blob)[0];path.write_bytes(blob[:first])
        with pytest.raises(CorruptVault):Store('unused',Vault(tmp_path/'vault',cfg()['_vault_key'])).load()
        await asyncio.sleep(0)
    asyncio.run(run())


def test_queued_old_final_and_caption_cannot_adopt_a_new_generation(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine);create(app)
        jobs=[];emitted=[]
        engine=Engine.__new__(Engine);engine.store=app.store;engine.index=app.index
        engine.live={};engine.asr=SimpleNamespace(submit=lambda *args:jobs.append(args));engine.emit=emitted.append
        engine.ready=True;engine.closed=False;engine.config=cfg()
        engine.speech=SimpleNamespace(pcm=lambda *a:pytest.fail('Stale caption must not run'),bytes=lambda *a:pytest.fail('Stale final must not run'))
        engine.finish('recording-1','vault:recording-1')
        engine._caption('recording-1',SimpleNamespace(pending=0),None,0)
        before=app.store.get('recording-1')
        body={'revision':before['revision'],'segments':[{'start':0,'end':5,'text':'Owner correction survives'}]}
        assert app.route('POST','/freebee/api/entries/recording-1/correct',headers(),json.dumps(body).encode()).status==200
        app.emit({'type':'caption','id':'recording-1','generation':0,'segments':[{'text':'Old queued words'}]})
        for work,*args in jobs:work(*args)
        await asyncio.sleep(0)
        entry=app.store.get('recording-1')
        assert entry['status']=='done' and not entry.get('error') and entry['transcript']['segments']==body['segments']
        assert not emitted and not any(e['type']=='caption' for e in app.events)
    asyncio.run(run())


def test_share_creation_and_source_deletion_are_serialized(tmp_path,monkeypatch):
    vault=Vault(tmp_path,bytes(range(32)));store=saved(vault);shares=Shares(vault,store)
    store.on_change=lambda light:shares.source_changed(light['id'])
    data=selection(shares);ready=Event();release=Event();deleted=Event();created=[]
    preview=shares.preview
    def paused(*args,**kwargs):
        result=preview(*args,**kwargs);ready.set();assert release.wait(2);return result
    monkeypatch.setattr(shares,'preview',paused)
    creator=Thread(target=lambda:created.append(shares.create(data)))
    remover=Thread(target=lambda:(store.delete('one'),deleted.set()))
    creator.start();assert ready.wait(1);remover.start()
    try:assert not deleted.wait(.05)
    finally:release.set();creator.join(2);remover.join(2)
    assert created and deleted.is_set()
    grant=shares.grants[created[0]['share']['id']]
    assert grant['revoked'] and not grant['snapshot'] and shares.records(grant)==[]
