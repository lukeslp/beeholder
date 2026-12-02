import pytest
from freebee import phone, runtime


def test_everyday_record_waits_for_matching_hardware_ack_and_never_calls_adb(monkeypatch):
    calls=[];states=iter([{'id':'other','state':'acknowledged'},{'id':'owned','state':'requested'},{'id':'owned','state':'acknowledged','reason':'hardware_ack'}])
    def req(path, method='GET',body=None,cfg=None):
        calls.append((path,method,body))
        return {'id':'owned','state':'requested'} if method=='POST' else {'health':{'command':next(states)}}
    monkeypatch.setattr(runtime,'request',req)
    monkeypatch.setattr(phone,'adb',lambda *a,**kw:pytest.fail('Everyday controls must not call ADB'))
    monkeypatch.setattr(phone.time,'sleep',lambda _:None)
    result=phone.action({},'record')
    assert result['reason']=='hardware_ack'
    assert calls[0]==('/freebee/api/phone','POST',{'action':'record'})


def test_failed_or_expired_receipt_does_not_report_success(monkeypatch):
    def req(path,method='GET',body=None,cfg=None):
        return {'id':'owned'} if method=='POST' else {'health':{'command':{'id':'owned','state':'failed'}}}
    monkeypatch.setattr(runtime,'request',req)
    with pytest.raises(RuntimeError):phone.action({},'mute')
    with pytest.raises(RuntimeError):phone.action({},'mute',timeout=0)
    with pytest.raises(ValueError):phone.action({},'configure')


def test_superseded_record_fails_promptly_and_cleanup_joins_pending_mute(monkeypatch):
    calls=[]
    pending={'id':'stop','action':'mute','state':'requested'}
    statuses=iter([
        {'health':{'command':pending,'superseded_command':{'id':'start','state':'failed','reason':'superseded'}}},
        {'health':{'command':pending}},
        {'health':{'command':{**pending,'state':'acknowledged','reason':'hardware_ack'}}},
    ])
    def req(path,method='GET',body=None,cfg=None):
        calls.append((path,method,body))
        return {'id':'start','state':'requested'} if method=='POST' else next(statuses)
    monkeypatch.setattr(runtime,'request',req)
    monkeypatch.setattr(phone.time,'sleep',lambda _:pytest.fail('Cancellation must not wait for a timeout'))
    with pytest.raises(RuntimeError,match='superseded'):phone.action({},'record')
    assert phone.action({},'mute')['state']=='acknowledged'
    assert sum(method=='POST' for _,method,_ in calls)==1
