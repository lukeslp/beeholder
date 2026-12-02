import asyncio
import json

import pytest

from freebee.status import HealthStore
from test_status import status
from test_composition import make_app, headers


def parked(sequence=1):
    value=status(sequence=sequence)
    value['delivery_conflicts']='durable_session_parking'
    value['delivery'].update(parked_sessions=1,conflicts_truncated=False,error=None,conflicts=[{
        'session_id':'one','conflict_id':'conflict-1','reason':'offset_conflict','offset':10,'end_offset':20,'batch_sha256':'a'*64}])
    return value


def test_retry_requires_fresh_capability_current_conflict_and_full_receipt():
    now=[0];health=HealthStore(clock=lambda:now[0]);health.add_client('a');health.consume('a',parked())
    with pytest.raises(ValueError):health.request_retry('r','one','old-conflict')
    receipt=health.request_retry('r','one','conflict-1')
    with pytest.raises(ValueError):health.request_retry('other','one','conflict-1')
    ack=dict(receipt,type='delivery_retry_receipt',state='acknowledged',reason='retry_scheduled')
    for key,value in [('id','old'),('session_id','two'),('conflict_id','old'),('reason','hardware_ack')]:
        assert not health.consume('a',dict(ack,**{key:value}))
    assert health.consume('a',ack)
    assert not health.consume('a',dict(ack,state='failed',reason='stale_conflict'))
    now[0]=16
    with pytest.raises(ValueError):health.request_retry('next','one','conflict-1')
    health.consume('a',parked(sequence=2));health.request_retry('next','one','conflict-1')
    health.add_client('b');health.consume('b',parked())
    assert not health.consume('b',dict(ack,id='next'))
    assert health.snapshot()['delivery_retry']['reason']=='transport_lost'


def test_conflict_metadata_is_bounded_and_whitelisted():
    health=HealthStore();health.add_client('a');value=parked()
    value['delivery']['conflicts'][0]['response']='private sentinel'
    assert health.consume('a',value)
    assert 'private sentinel' not in str(health.snapshot())
    for field,bad in [('reason','private sentinel'),('offset',True),('end_offset',9),('session_id','bad/address'),('batch_sha256','private sentinel')]:
        value=parked(sequence=2);value['delivery']['conflicts'][0][field]=bad
        assert not health.consume('a',value)
    value=parked(sequence=2);value['delivery']['conflicts']*=17
    assert not health.consume('a',value)


def test_owner_retry_sends_separate_control_and_collector_cannot_request_it(tmp_path):
    class Writer:
        def __init__(self):self.frames=[]
        def is_closing(self):return False
        def write(self,frame):self.frames.append(frame)
    async def run():
        app=make_app(tmp_path);writer=Writer();app.health.add_client(writer);app.health.consume(writer,parked())
        body=json.dumps({'session_id':'one','conflict_id':'conflict-1'}).encode()
        assert app.route('POST','/freebee/api/delivery/retry',headers(authorization='Bearer scoped'),body).status==401
        response=app.route('POST','/freebee/api/delivery/retry',headers(),body)
        assert response.status==202 and len(writer.frames)==1
        assert b'delivery_retry' in writer.frames[0] and b'device_command' not in writer.frames[0]
        assert app.health.command is None
        assert app.route('POST','/freebee/api/delivery/retry',headers(),body).status==409
    asyncio.run(run())
