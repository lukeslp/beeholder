"""Synthetic wake control, source-clock and owner-boundary regressions."""
import asyncio
import base64
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from freebee.status import HealthStore
from test_status import status


def wake_status(state='disarmed', sequence=1, generation=1):
    value = status(sequence=sequence, generation=generation)
    value.update(wake_control='local_gate_v1', command_confirmation='settled_write_ack',
                 command_ack_tracking='independent_state_write')
    active = state in ('listening', 'capturing')
    value['wake'] = dict(version=1, mode='wake_only' if active else 'manual', state=state,
                         ready=active, model_id='synthetic-profile', last_audio_age_ms=0 if active else None,
                         buffered_ms=3000 if active else 0, triggers=1 if state == 'capturing' else 0,
                         active_session='synthetic-request' if state == 'capturing' else None, reason=None)
    if active: value['ble'].update(state='streaming', capture='recording')
    return value


def health(value=None, now=None):
    h = HealthStore(clock=lambda: now[0] if now is not None else 0)
    h.add_client('phone'); assert h.consume('phone', value or wake_status())
    return h


@pytest.mark.parametrize('state', ['listening', 'capturing'])
def test_wake_readiness_expires_on_audio_not_socket_or_delivery(state):
    now = [0]; h = health(wake_status(state), now)
    assert h.snapshot()['wake']['state'] == state
    now[0] = 3.001
    snap = h.snapshot()
    assert snap['phone']['fresh'] and snap['bee']['capture'] == 'recording'
    assert snap['delivery']['state'] == 'connected'
    assert snap['wake']['state'] == 'unavailable' and not snap['wake']['ready']
    assert snap['wake']['reason'] == 'audio_stale'
    value = wake_status(state, sequence=2); value['wake']['last_audio_age_ms'] = 4000
    assert h.consume('phone', value)
    assert not h.snapshot()['wake']['ready']
    now[0] = 20
    assert h.snapshot()['wake']['reason'] == 'status_stale'
    assert h.snapshot()['phone']['wake_control'] is None


@pytest.mark.parametrize('change', ['hardware', 'model', 'mode', 'ready'])
def test_reported_listening_requires_independent_readiness_evidence(change):
    value = wake_status('listening')
    if change == 'hardware': value['ble']['capture'] = 'unknown'
    elif change == 'model': value['wake']['model_id'] = None
    elif change == 'mode': value['wake']['mode'] = 'manual'
    else: value['wake']['ready'] = False
    snap = health(value).snapshot()
    assert snap['wake']['reported_state'] == 'listening'
    assert snap['wake']['state'] == 'unavailable' and not snap['wake']['ready']


def test_old_collectors_and_replaced_capabilities_cannot_arm():
    h = health(status())
    assert h.snapshot()['wake']['reason'] == 'collector_update_required'
    for action in ('arm_wake', 'disarm_wake'):
        with pytest.raises(ValueError): h.request_command('one', action)
    assert h.consume('phone', wake_status(sequence=2))
    assert h.consume('phone', status(sequence=3))
    with pytest.raises(ValueError): h.request_command('one', 'arm_wake')
    value = status(sequence=4); value['wake_control'] = 'local_gate_v1'
    assert h.consume('phone', value)
    with pytest.raises(ValueError): h.request_command('one', 'arm_wake')


@pytest.mark.parametrize('change', ['recording', 'storage', 'session', 'stale'])
def test_arm_requires_current_muted_storage_ready_snapshot(change):
    now = [0]; value = wake_status()
    if change == 'recording': value['ble'].update(state='streaming', capture='recording')
    if change == 'storage': value['storage']['state'] = 'full'
    if change == 'session': value['recording_session'] = 'manual-session'
    h = health(value, now)
    if change == 'stale': now[0] = 16
    with pytest.raises(ValueError): h.request_command('arm', 'arm_wake')


@pytest.mark.parametrize('action', ['mute', 'disarm_wake'])
def test_disarm_preempts_arm_without_late_receipt_resurrection(action):
    h = health(); h.request_command('arm', 'arm_wake')
    h.request_command('cancel', action)
    old = dict(type='command_receipt', version=2, id='arm', action='arm_wake',
               state='acknowledged', generation=1, reason='wake_ready')
    assert not h.consume('phone', old)
    assert h.snapshot()['command']['id'] == 'cancel'
    assert h.snapshot()['superseded_command']['reason'] == 'superseded'
    assert h.consume('phone', dict(old, id='cancel', action=action,
                                  reason='wake_disarmed' if action == 'disarm_wake' else 'hardware_ack'))
    assert not h.consume('phone', old)
    assert h.snapshot()['wake']['state'] == 'disarmed'


@pytest.mark.parametrize('missing', ['command_confirmation','command_ack_tracking','stale'])
def test_unproven_or_stale_collector_cannot_preempt_arm(missing):
    now = [0]; value = wake_status()
    if missing != 'stale': value.pop(missing)
    h = health(value, now); h.request_command('arm', 'arm_wake')
    if missing == 'stale': now[0] = 16
    for action in ('mute','disarm_wake'):
        with pytest.raises(ValueError): h.request_command('cancel', action)
    assert h.snapshot()['command']['id'] == 'arm'


def test_wake_ack_is_specific_generation_bound_and_never_implies_readiness():
    h = health(); h.request_command('arm', 'arm_wake')
    receipt = dict(type='command_receipt', version=2, id='arm', action='arm_wake',
                   state='acknowledged', generation=1, reason='wake_ready')
    for change in ({'reason':'hardware_ack'}, {'id':'other'}, {'action':'record'}, {'generation':0}):
        assert not h.consume('phone', dict(receipt, **change))
    assert h.consume('phone', wake_status(sequence=2, generation=2))
    assert not h.consume('phone', receipt)
    assert h.consume('phone', dict(receipt, generation=2))
    assert h.snapshot()['wake']['state'] == 'disarmed'
    assert not h.snapshot()['wake']['ready']
    assert not h.consume('phone', dict(receipt, generation=2, state='failed'))
    h.add_client('new-phone')
    assert not h.consume('phone', wake_status('listening', sequence=3, generation=3))
    assert h.snapshot()['wake']['state'] == 'unavailable'


def test_wake_metadata_is_bounded_content_free_and_unknown_reason_fails_closed():
    value = wake_status(); value['wake']['transcript'] = 'private sentinel'
    h = health(value); assert 'private sentinel' not in str(h.snapshot())
    for key, invalid in [('version', True), ('buffered_ms', 3001), ('triggers', -1), ('ready', 1),
                         ('model_id', 'private/path'), ('last_audio_age_ms', True), ('reason', 'private sentinel'),
                         ('reason', []), ('mode', []), ('state', {})]:
        value = wake_status(sequence=2); value['wake'][key] = invalid
        assert not h.consume('phone', value)
    value = wake_status('unavailable', sequence=2); value['wake']['reason'] = 'quality_gate'
    assert h.consume('phone', value) and not h.snapshot()['wake']['ready']


def test_wake_api_owner_origin_and_private_listener_boundaries(tmp_path):
    from freebee.server import App
    from test_composition import cfg, headers, FakeEngine
    from test_private_transport import ORIGIN, remote
    class Writer:
        def __init__(self): self.frames = []
        def is_closing(self): return False
        def write(self, frame): self.frames.append(frame)
    async def run():
        app = App(dict(cfg(), collector_token='synthetic-collector', private_origin=ORIGIN, ingress_port=8741),
                  tmp_path, engine_factory=FakeEngine)
        writer = Writer(); app.health.add_client(writer); app.health.consume(writer, wake_status())
        body = b'{"action":"arm_wake"}'
        for identity in ('synthetic-collector', 'invalid-scoped'):
            assert app.route('POST', '/freebee/api/phone', remote(authorization='Bearer '+identity), body, listener='ingress').status == 401
        browser = {'host':'bee.example.test', 'cookie':'freebee_session='+cfg()['browser_cookie']}
        for origin in (None, 'https://wrong.test'):
            h = dict(browser, **({'origin':origin} if origin else {}))
            assert app.route('POST', '/freebee/api/phone', h, body, listener='ingress').status == 403
        assert app.route('POST', '/freebee/api/phone', headers(**{'x-forwarded-host':'bee.example.test'}), body, listener='ingress').status == 403
        assert not writer.frames
        response = app.route('POST', '/freebee/api/phone', dict(browser, origin=ORIGIN), body, listener='ingress')
        assert response.status == 202 and b'arm_wake' in writer.frames[0]
        assert app.route('POST', '/freebee/api/phone', headers(), b'{"action":"disarm_wake"}').status == 202
        assert len(writer.frames) == 2 and b'disarm_wake' in writer.frames[1]
        assert app.route('POST', '/freebee/api/shutdown', remote(), b'{}', listener='ingress').status == 403
        await asyncio.sleep(0)
    asyncio.run(run())


def test_wake_snippet_keeps_origin_counters_encrypted_and_trigger_immutable(tmp_path):
    from freebee.server import App
    from test_composition import cfg, headers, FakeEngine
    from test_aac_decode_resilience import _encode_adts, _split_adts
    async def run():
        app = App(dict(cfg(), collector_token='synthetic-collector'), tmp_path, engine_factory=FakeEngine)
        identity = '11111111-1111-4111-8111-111111111111'
        frames = _split_adts(_encode_adts())[:4]
        session = dict(id=identity, started_at=1, kind='command', trigger='wake_word')
        batch = dict(session=session, offset=0, final=False, frames=[dict(seq=n//2, captured_at_ms=1+n*64,
                     data=base64.b64encode(frame).decode()) for n, frame in enumerate(frames)])
        h = headers(authorization='Bearer synthetic-collector')
        assert app.route('POST','/freebee/api/ingest',h,json.dumps(batch).encode()).status == 200
        saved = app.store.get(identity); assert saved['kind'] == 'command' and saved['trigger'] == 'wake_word'
        assert app.store.audio_bytes(identity) == b''.join(frames)
        assert b''.join(frames) not in app.vault.journal(identity).path.read_bytes()
        tail = dict(batch, frames=[], offset=sum(map(len,frames)), final=True)
        assert app.route('POST','/freebee/api/ingest',h,json.dumps(dict(tail, session=dict(session, trigger='button'))).encode()).status == 409
        assert app.route('POST','/freebee/api/ingest',h,json.dumps(tail).encode()).status == 200
        assert len(app.engine.finished) == 1
        assert app.route('POST','/freebee/api/ingest',h,json.dumps(tail).encode()).status == 200
        assert len(app.engine.finished) == 1
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.parametrize('trigger', [None, 'button'])
def test_existing_frozen_trigger_and_missing_null_remain_compatible(tmp_path, trigger):
    from test_composition import make_app, headers
    async def run():
        app = make_app(tmp_path)
        session = dict(id='legacy', started_at=1, kind='summary', trigger=trigger)
        batch = dict(session=session, offset=0, final=False,
                     frames=[dict(seq=1,captured_at_ms=1,data=base64.b64encode(b'synthetic-audio').decode())])
        wire = json.dumps(batch).encode()
        assert app.route('POST','/freebee/api/ingest',headers(),wire).status == 200
        if trigger is None:
            # Older catalogs can omit null fields; a frozen v7 request still
            # contains explicit JSON null and must replay without parking.
            app.store.entries['legacy'].pop('trigger')
        assert app.route('POST','/freebee/api/ingest',headers(),wire).status == 200
        assert app.store.audio_bytes('legacy') == b'synthetic-audio'
        tail = dict(batch, frames=[], offset=len(b'synthetic-audio'), final=True)
        if trigger is None: tail['session'] = {k:v for k,v in session.items() if k != 'trigger'}
        assert app.route('POST','/freebee/api/ingest',headers(),json.dumps(tail).encode()).status == 200
        assert len(app.engine.finished) == 1
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.parametrize('wake', [False, True])
def test_origin_frame_counters_do_not_create_invented_gaps_or_shift_transcript(tmp_path, wake):
    from freebee.engine import Engine
    from freebee.library import Index
    from test_source_audio import source, damaged
    from test_aac_decode_resilience import _encode_adts, _split_adts
    frames = _split_adts(_encode_adts()); frames[2] = damaged(frames[2])
    store, cache = source(tmp_path, b''.join(frames)); identity = 'synthetic-source'
    store.update(identity, kind='command' if wake else 'summary', trigger='wake_word' if wake else 'button')
    engine = Engine.__new__(Engine)
    engine.store, engine.playback, engine.config = store, cache, {}
    engine.index = Index(tmp_path/'index', store.vault)
    engine.ready, engine.closed, engine.live = True, False, {}
    engine.emit = lambda _: None
    engine.speech_profile = SimpleNamespace(live=False)
    engine.asr = SimpleNamespace(submit=lambda fn,*args:fn(*args))
    notes = []; engine.notes = SimpleNamespace(submit=lambda *args: notes.append(args))
    engine.speech = SimpleNamespace(pcm=lambda pcm,offset:[dict(start=offset+.25,end=offset+.4,text='Remind me to review the synthetic draft')])
    for n, frame in enumerate(frames): engine.audio(identity, frame, n//2)
    engine.finish(identity, 'vault:'+identity)
    entry = store.get(identity); capture = entry['capture']
    assert capture['duration_seconds'] == pytest.approx(len(frames)*1024/16000)
    assert capture['gaps'] == [dict(start=.128,end=.192,reason='undecodable_packet')]
    assert entry['transcript']['segments'][0]['start'] == .25
    if wake:
        assert capture['counter_semantics'] == 'aac_frame_origin' and capture['aac_frames'] == len(frames)
        assert 'missing_notifications' not in capture and 'counter_deltas' not in capture
        assert not capture['unknown_loss']
    else:
        assert capture['gap_events'] > 0 and capture['unknown_loss']
    assert len(notes) == 1  # Ordinary draft pipeline only, no wake text execution.
    fn, *args = notes[0]; fn(*args)
    assert store.get(identity)['status'] == 'done'
    tasks = engine.index.tasks(identity)
    assert tasks and all(not task['approved'] for task in tasks)
    if wake:
        engine._final(identity, 'vault:'+identity, {}, store.gen[identity])
        assert store.get(identity)['capture']['counter_semantics'] == 'aac_frame_origin'


@pytest.mark.parametrize('action,reason', [('arm_wake','wake_ready'), ('disarm_wake','wake_disarmed')])
def test_phone_and_cli_wake_actions_wait_for_receipt_without_adb(monkeypatch, action, reason):
    from freebee import phone, runtime, cli
    calls = []
    def request(path, method='GET', body=None, cfg=None):
        calls.append((method,body))
        return {'id':'owned'} if method == 'POST' else {'health':{'command':{'id':'owned','state':'acknowledged','reason':reason}}}
    monkeypatch.setattr(runtime, 'request', request)
    monkeypatch.setattr(phone, 'adb', lambda *a,**k:pytest.fail('Wake controls must not call ADB'))
    assert phone.action({}, action)['reason'] == reason
    assert calls[0] == ('POST', {'action':action})
    # Exercise argparse, then stop at the already tested authenticated control.
    monkeypatch.setattr(cli, 'config', lambda:{})
    seen = []
    monkeypatch.setattr(phone, 'action', lambda cfg,name:seen.append(name) or {'state':'acknowledged'})
    monkeypatch.setattr('sys.argv', ['freebee','phone',action])
    cli.main()
    assert seen == [action]


@pytest.mark.skipif(not shutil.which('node'), reason='Node required for shipped UI behavior check')
def test_wake_console_never_calls_delivery_listening_and_cancellation_stays_pending():
    script = r'''
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8');
const start=source.indexOf('function wakeView('),end=source.indexOf('\nfunction renderStatus(',start);
const view=vm.runInNewContext(source.slice(start,end)+';wakeView');
const h={phone:{connected:true,fresh:true,wake_control:'local_gate_v1',command_confirmation:'settled_write_ack',command_ack_tracking:'independent_state_write'},
  bee:{capture:'muted'},storage:{state:'ready'},delivery:{state:'connected'},
  wake:{supported:true,fresh:true,state:'disarmed',ready:false,audio_fresh:false}};
assert.equal(view(h).armEnabled,true);assert.equal(view(h).listening,false);
h.command={action:'arm_wake',state:'requested'};
assert.equal(view(h).armEnabled,false);assert.equal(view(h).disarmEnabled,true);
h.phone.command_ack_tracking=null;assert.equal(view(h).disarmEnabled,false);
h.phone.command_ack_tracking='independent_state_write';h.command=null;
h.wake={...h.wake,state:'listening',ready:true,audio_fresh:true};h.bee.capture='recording';
assert.equal(view(h).label,'Listening—audio discarded until wake phrase');
assert.equal(view(h).armEnabled,false);
h.delivery.state='error';assert.equal(view(h).listening,true);
h.wake.state='capturing';assert.equal(view(h).label,'Saving request');
h.command={action:'disarm_wake',state:'requested'};h.wake.state='listening';
assert.equal(view(h).listening,false);assert.match(view(h).label,/acknowledgement pending/);
h.command=null;h.wake.audio_fresh=false;assert.equal(view(h).listening,false);
h.phone.wake_control=null;assert.equal(view(h).armEnabled,false);assert.equal(view(h).disarmEnabled,false);
h.phone.connected=false;assert.match(view(h).label,/offline/);
'''
    result = subprocess.run(['node','-e',script,str(Path(__file__).parents[1]/'src/freebee/web.js')], capture_output=True,text=True,timeout=5)
    assert result.returncode == 0, result.stderr
