import asyncio
import json

import pytest

from freebee.server import App
from test_composition import cfg,headers,FakeEngine


def test_caption_timing_is_owner_only_and_survives_restart(tmp_path):
    async def run():
        config=cfg();config['collector_token']='synthetic-collector'
        app=App(config,tmp_path,engine_factory=FakeEngine)
        path='/freebee/api/preferences'
        body=json.dumps({'caption_chunk_seconds':6}).encode()
        assert app.route('PUT',path,headers(authorization='Bearer synthetic-collector'),body).status==401
        assert app.route('PUT',path,headers(),body).status==200
        restarted=App(cfg(),tmp_path,engine_factory=FakeEngine)
        assert json.loads(restarted.route('GET',path,headers(),b'').body)=={'caption_chunk_seconds':6}
        assert restarted.engine is not None and restarted.config['caption_chunk_seconds']==6
        for invalid in (True,6.0,'6',0,5,60,None):
            with pytest.raises(ValueError):
                restarted.route('PUT',path,headers(),json.dumps({'caption_chunk_seconds':invalid}).encode())
        assert restarted.config['caption_chunk_seconds']==6
        await asyncio.sleep(0)
    asyncio.run(run())


def test_worker_failure_remains_visible_in_status_after_events_roll_over(tmp_path):
    from freebee.engine import Engine
    class FailingSpeech:
        def warm(self): raise RuntimeError('synthetic unavailable model')
    async def run():
        app=App(cfg(),tmp_path,engine_factory=lambda *args:Engine(*args,speech=FailingSpeech()))
        await asyncio.to_thread(app.engine.close)
        app.events.clear()
        status=json.loads(app.route('GET','/freebee/api/status',headers(),b'').body)
        assert status['worker_state']=='error' and not status['model_ready']
    asyncio.run(run())
