from freebee.status import HealthStore


def status(generation=1,sequence=1,age=0):
    return {'type':'device_status','version':2,'collector_id':'synthetic-process','generation':generation,'sequence':sequence,
            'ble':{'state':'muted','capture':'muted','ack_age_ms':age},'storage':{'state':'ready','encrypted':True,'queued_bytes':0,'queued_sessions':0},
            'delivery':{'state':'connected','acknowledged_bytes':42},'recording_session':None}


def test_socket_never_implies_hardware_mute():
    h=HealthStore(clock=lambda:10);h.add_client('a')
    assert h.snapshot()['phone']['connected']
    assert h.snapshot()['bee']['capture']=='unknown'
    assert h.consume('a',status())
    assert h.snapshot()['bee']['capture']=='muted'
    assert h.snapshot(now=26)['bee']['capture']=='unknown'
    assert h.snapshot(now=26)['bee']['state']=='unknown'


def test_old_socket_generation_and_status_sequence_cannot_restore_state():
    h=HealthStore();h.add_client('a');assert h.consume('a',status(2,8))
    assert not h.consume('a',status(1,9))
    assert not h.consume('a',status(2,7))
    h.add_client('b');assert not h.consume('a',status(3,10))
    assert not h.snapshot()['bee']['known']
    h.remove_client('b');assert not h.consume('a',status(3,10))
    assert not h.snapshot()['phone']['connected']


def test_stale_ack_does_not_become_fresh_from_new_heartbeat():
    h=HealthStore(clock=lambda:10);h.add_client('a');assert h.consume('a',status(age=20_000))
    assert h.snapshot()['phone']['fresh']
    assert h.snapshot()['bee']['capture']=='unknown'


def test_receipts_match_identity_action_generation_and_are_terminal():
    h=HealthStore();h.add_client('a');h.consume('a',status(3,1));h.request_command('test','record')
    receipt={'type':'command_receipt','version':2,'id':'test','action':'record','state':'acknowledged','generation':3,'reason':'hardware_ack'}
    assert not h.consume('a',{**receipt,'action':'mute'})
    assert not h.consume('a',{**receipt,'generation':2})
    h.consume('a',status(4,2))
    assert not h.consume('a',receipt)
    receipt['generation']=4
    assert h.consume('a',receipt)
    assert not h.consume('a',{**receipt,'state':'failed'})
    assert h.snapshot()['command']['state']=='acknowledged'


def test_metadata_whitelist_drops_sensitive_or_unknown_fields():
    h=HealthStore();h.add_client('a');s=status();s['token']='private-sentinel';s['ble']['address']='private-address'
    assert h.consume('a',s)
    assert 'private' not in str(h.snapshot())


def test_pending_commands_expire_and_old_receipts_cannot_revive_them():
    now=[10]
    h=HealthStore(clock=lambda:now[0]);h.add_client('a');h.consume('a',status())
    h.request_command('pending','mute')
    now[0]=33
    assert h.snapshot()['command']['reason']=='timeout'
    assert not h.consume('a',{'type':'command_receipt','version':2,'id':'pending','action':'mute','state':'acknowledged','generation':1})
    h.request_command('new','mute');h.remove_client('a');h.add_client('b');h.consume('b',status())
    assert h.snapshot()['command']['reason']=='transport_lost'
    assert not h.consume('b',{'type':'command_receipt','version':2,'id':'new','action':'mute','state':'acknowledged','generation':1})
    assert h.snapshot()['bee']['capture']=='muted'


def test_new_hardware_state_does_not_silently_acknowledge_a_command():
    import pytest
    h=HealthStore();h.add_client('a');h.consume('a',status())
    h.request_command('mute','mute')
    with pytest.raises(ValueError): h.request_command('other','record')
    h.consume('a',status(2,2))
    assert h.snapshot()['command']['state']=='requested'
    assert h.snapshot()['command']['current_generation'] is False
    assert h.snapshot()['bee']['capture']=='muted'


def test_owner_deletion_count_is_optional_bounded_metadata_and_survives_snapshot():
    h=HealthStore();h.add_client('a');assert h.consume('a',status())
    assert h.snapshot()['delivery']['owner_delete_required']==0
    current=status(sequence=2);current['delivery']['owner_delete_required']=2
    assert h.consume('a',current)
    assert h.snapshot()['delivery']['owner_delete_required']==2
    for invalid in (-1,True,4097,'private content'):
        current=status(sequence=3);current['delivery']['owner_delete_required']=invalid
        assert not h.consume('a',current)


def test_mute_supersedes_only_record_and_late_receipts_cannot_replace_it():
    import pytest
    h=HealthStore();h.add_client('a');h.consume('a',{**status(),'command_confirmation':'settled_write_ack','command_ack_tracking':'independent_state_write'})
    h.request_command('start','record')
    for action in ('record','connect','stop'):
        with pytest.raises(ValueError):h.request_command('overlap',action)
    h.request_command('cancel','mute')
    assert h.snapshot()['superseded_command']=={'id':'start','action':'record','state':'failed','generation':1,'reason':'superseded'}
    old={'type':'command_receipt','version':2,'id':'start','action':'record','state':'acknowledged','generation':1,'reason':'hardware_ack'}
    assert not h.consume('a',old)
    assert h.snapshot()['command']['id']=='cancel' and h.snapshot()['command']['state']=='requested'
    for action in ('mute','record','connect','stop'):
        with pytest.raises(ValueError):h.request_command('overlap',action)
    assert h.consume('a',{**old,'id':'cancel','action':'mute'})
    assert not h.consume('a',old)
    assert h.snapshot()['command']['state']=='acknowledged'


def test_old_collector_cannot_claim_safe_record_cancellation():
    import pytest
    h=HealthStore();h.add_client('a');h.consume('a',status());h.request_command('start','record')
    assert h.snapshot()['phone']['command_confirmation'] is None
    with pytest.raises(ValueError):h.request_command('cancel','mute')
    assert h.snapshot()['command']['id']=='start'


def test_stale_confirmation_capability_cannot_authorize_preemption():
    import pytest
    now=[0]
    h=HealthStore(clock=lambda:now[0]);h.add_client('a')
    h.consume('a',{**status(),'command_confirmation':'settled_write_ack','command_ack_tracking':'independent_state_write'});h.request_command('start','record')
    now[0]=16
    assert not h.snapshot()['phone']['fresh']
    with pytest.raises(ValueError):h.request_command('cancel','mute')
    assert h.snapshot()['command']['id']=='start'


def test_v5_settled_proof_alone_cannot_authorize_record_preemption():
    import pytest
    h=HealthStore();h.add_client('a');h.consume('a',{**status(),'command_confirmation':'settled_write_ack'})
    h.request_command('start','record')
    with pytest.raises(ValueError):h.request_command('cancel','mute')
    assert h.snapshot()['phone']['command_ack_tracking'] is None


def test_disconnect_supersedes_connect_only_with_fresh_lifecycle_capability():
    import pytest
    now=[0]
    h=HealthStore(clock=lambda:now[0]);h.add_client('a')
    s={**status(),'connection_cancellation':'retired_link_epoch'}
    h.consume('a',s);h.request_command('connecting','connect')
    with pytest.raises(ValueError):h.request_command('mute','mute')
    h.request_command('cancel','stop')
    assert h.snapshot()['superseded_command']['id']=='connecting'
    late={'type':'command_receipt','version':2,'id':'connecting','action':'connect','state':'acknowledged','generation':1,'reason':'hardware_ack'}
    assert not h.consume('a',late)
    assert h.snapshot()['command']['id']=='cancel'
    assert h.consume('a',{**late,'id':'cancel','action':'stop','reason':'collector_stopped'})
    h.request_command('again','connect');now[0]=16
    assert h.snapshot()['phone']['connection_cancellation'] is None
    with pytest.raises(ValueError):h.request_command('late-cancel','stop')


def test_missing_wrong_or_replaced_lifecycle_capability_keeps_connect_single_flight():
    import pytest
    for capability in (None,'settled_write_ack',True,'retired_link_epoch'):
        h=HealthStore();h.add_client('a')
        s=status()
        if capability is not None:s['connection_cancellation']=capability
        h.consume('a',s)
        if capability=='retired_link_epoch':h.consume('a',status(sequence=2))
        h.request_command('connecting','connect')
        with pytest.raises(ValueError):h.request_command('cancel','stop')
        assert h.snapshot()['phone']['connection_cancellation'] is None
