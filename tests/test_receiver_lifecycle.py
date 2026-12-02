import asyncio
from threading import Event

import pytest

from freebee import server as module
from freebee.lifecycle import ReceiverLease,receiver_busy
from test_composition import cfg,FakeEngine
from test_composition import headers
import json


def test_library_lease_excludes_a_second_receiver(tmp_path):
    assert not receiver_busy(tmp_path)
    with ReceiverLease(tmp_path):
        assert receiver_busy(tmp_path)
        with pytest.raises(RuntimeError):
            with ReceiverLease(tmp_path):pass
    assert not receiver_busy(tmp_path)


def test_event_cursor_cannot_hide_a_new_receivers_events(tmp_path):
    async def run():
        first=module.App(cfg(),tmp_path,engine_factory=FakeEngine)
        current=module.App(cfg(),tmp_path,engine_factory=FakeEngine)
        current.emit({'type':'model_ready'});await asyncio.sleep(0)
        path=f'/freebee/api/events?after=900&instance={first.instance_id}'
        response=json.loads(current.route('GET',path,headers(),b'').body)
        assert response['reset'] and len(response['events'])==1
        assert response['instance_id']!=first.instance_id and response['cursor']==1
        path=f'/freebee/api/events?after=1&instance={current.instance_id}'
        assert not json.loads(current.route('GET',path,headers(),b'').body)['events']
    asyncio.run(run())


def test_shutdown_closes_phone_before_waiting_and_holds_lease_for_worker(tmp_path,monkeypatch):
    async def run():
        apps=[];listeners=[];closing=Event();release=Event()
        class WaitingEngine(FakeEngine):
            def close(self):closing.set();release.wait(3)
        original_app=module.App;original_start=asyncio.start_server
        def app_factory(*args):
            app=original_app(*args,engine_factory=WaitingEngine);apps.append(app);return app
        async def start(*args):
            listener=await original_start(*args);listeners.append(listener);return listener
        monkeypatch.setattr(module,'App',app_factory);monkeypatch.setattr(asyncio,'start_server',start)
        config=cfg();config['port']=0
        task=asyncio.create_task(module.serve(config,tmp_path))
        try:
            while not listeners:await asyncio.sleep(0)
            port=listeners[0].sockets[0].getsockname()[1];config['port']=port
            reader,writer=await asyncio.open_connection('127.0.0.1',port)
            writer.write((f'GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nAuthorization: Bearer {config["token"]}\r\nSec-WebSocket-Key: synthetic-key\r\n\r\n').encode());await writer.drain()
            assert (await reader.readuntil(b'\r\n\r\n')).startswith(b'HTTP/1.1 101')
            apps[0].stop_event.set()
            assert await asyncio.wait_for(reader.read(),1)==b''
            while not closing.is_set():await asyncio.sleep(0)
            assert receiver_busy(tmp_path) and not task.done()
            release.set();await asyncio.wait_for(task,2)
            assert not receiver_busy(tmp_path)
            writer.close();await writer.wait_closed()
        finally:
            release.set()
            if not task.done():task.cancel()
    asyncio.run(run())
