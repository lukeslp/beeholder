"""Fresh, content-free collector evidence. A socket is never a microphone state."""
from __future__ import annotations
import copy
import math
import re
import time

_STATES = {'stopped','scanning','connecting','handshake','sealing','streaming','paused','muted','waiting','failed'}
_ACTIONS = {'connect','stop','record','mute','arm_wake','disarm_wake'}
_WAKE_STATES = {'disarmed','preparing','listening','capturing','unavailable'}
_WAKE_REASONS = {None,'disabled','model_unavailable','model_invalid','decoder_unavailable',
                 'detector_failed','audio_stale','audio_gap','buffer_overflow','not_connected',
                 'storage_unavailable','hardware_unconfirmed','preparing','quality_gate'}
_AUDIO_FRESH_MS = 3000


def _int(value, maximum=2**63-1):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= maximum


def _wake_metadata(value):
    """Only bounded operational metadata may cross from the phone into the console."""
    if not isinstance(value, dict) or type(value.get('version')) is not int or value['version'] != 1:
        raise ValueError('Invalid wake metadata')
    if (not isinstance(value.get('mode'),str) or not isinstance(value.get('state'),str)
            or value['mode'] not in {'manual','wake_only'} or value['state'] not in _WAKE_STATES):
        raise ValueError('Invalid wake state')
    reason = value.get('reason')
    if (type(value.get('ready')) is not bool or (reason is not None and not isinstance(reason,str))
            or reason not in _WAKE_REASONS):
        raise ValueError('Invalid wake readiness')
    age, model, session = value.get('last_audio_age_ms'), value.get('model_id'), value.get('active_session')
    if age is not None and not _int(age):raise ValueError('Invalid audio age')
    if model is not None and (not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',model)):
        raise ValueError('Invalid model identity')
    if session is not None and (not isinstance(session,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',session)):
        raise ValueError('Invalid wake session')
    if not _int(value.get('buffered_ms'),3000) or not _int(value.get('triggers')):
        raise ValueError('Invalid wake counters')
    return {k:value.get(k) for k in ('version','mode','state','ready','model_id','last_audio_age_ms',
                                    'buffered_ms','triggers','active_session','reason')}


class HealthStore:
    def __init__(self, fresh_seconds=15, clock=time.monotonic):
        self.clock, self.fresh_seconds = clock, fresh_seconds
        self.clients = []
        self.active_client = None
        self.status = None
        self.received = None
        self.sequence = -1
        self.generation = -1
        self.collector = None
        self.command = None
        self.superseded_command = None
        self.command_requested_at = None
        self.delivery_retry = None
        self.delivery_retry_at = None

    def _expire_retry(self, now=None, reason=None):
        now = self.clock() if now is None else now
        if self.delivery_retry and self.delivery_retry['state'] == 'requested':
            if reason or now - self.delivery_retry_at >= 22:
                self.delivery_retry = {**self.delivery_retry, 'state':'failed', 'reason':reason or 'timeout'}

    def request_retry(self, id, session_id, conflict_id):
        self._expire_retry()
        if any(not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',v) for v in (id,session_id,conflict_id)):
            raise ValueError('Invalid delivery retry')
        if self.delivery_retry and self.delivery_retry['state'] == 'requested':raise ValueError('Delivery retry pending')
        current = self.snapshot()
        if not current['phone']['fresh'] or current['phone'].get('delivery_conflicts') != 'durable_session_parking':
            raise ValueError('Fresh collector conflict capability required')
        if not any(row['session_id']==session_id and row['conflict_id']==conflict_id for row in current['delivery'].get('conflicts',[])):
            raise ValueError('Conflict changed; refresh before retrying')
        self.delivery_retry = {'id':id,'session_id':session_id,'conflict_id':conflict_id,'state':'requested'}
        self.delivery_retry_at = self.clock()
        return copy.deepcopy(self.delivery_retry)

    def _retry_receipt(self, msg):
        self._expire_retry()
        pending = self.delivery_retry
        if not pending or pending['state'] != 'requested' or any(msg.get(k)!=pending[k] for k in ('id','session_id','conflict_id')):
            return False
        allowed = {'acknowledged':{'retry_scheduled'},'failed':{'stale_conflict','storage_unavailable'}}
        if msg.get('reason') not in allowed.get(msg.get('state'),set()):return False
        self.delivery_retry = {**pending,'state':msg['state'],'reason':msg['reason']}
        return True

    def _expire_command(self, now=None, reason=None):
        now = self.clock() if now is None else now
        if self.command and self.command['state'] == 'requested':
            if reason or (self.command_requested_at is not None and now-self.command_requested_at >= 22):
                self.command = {**self.command, 'state': 'failed', 'reason': reason or 'timeout'}

    def add_client(self, client_id):
        self._expire_command(reason='transport_lost')
        self._expire_retry(reason='transport_lost')
        if client_id in self.clients:
            self.clients.remove(client_id)
        self.clients.append(client_id)
        self.active_client = client_id
        # A new authenticated transport must prove its own state.
        self.status = None
        self.received = None
        self.sequence = self.generation = -1
        self.collector = None

    def remove_client(self, client_id):
        if client_id in self.clients:
            active = self.active_client == client_id
            self.clients.remove(client_id)
            if active:
                self._expire_command(reason='transport_lost')
                self._expire_retry(reason='transport_lost')
                self.active_client = None
                self.status = None
                self.received = None
                self.sequence = self.generation = -1
                self.collector = None

    def request_command(self, id, action):
        if action not in _ACTIONS or not isinstance(id, str) or not 1 <= len(id) <= 64:
            raise ValueError('Invalid collector command')
        self._expire_command()
        current = self.snapshot()
        capability = self.status or {}
        fresh = current['phone']['fresh']
        wake_capable = current['phone'].get('wake_control') == 'local_gate_v1'
        if action in {'arm_wake','disarm_wake'} and not wake_capable:
            raise ValueError('A fresh wake-capable collector is required')
        if action == 'arm_wake' and (current['storage']['state'] != 'ready'
                or current['bee']['capture'] != 'muted' or current.get('recording_session') is not None):
            raise ValueError('Fresh mute and available phone storage are required before arming wake listening')
        if self.command and self.command['state'] == 'requested':
            cancel_record = action == 'mute' and self.command['action'] == 'record' and capability.get('command_confirmation') == 'settled_write_ack' and capability.get('command_ack_tracking') == 'independent_state_write'
            cancel_connect = action == 'stop' and self.command['action'] == 'connect' and capability.get('connection_cancellation') == 'retired_link_epoch'
            cancel_wake = action in {'mute','disarm_wake'} and self.command['action'] == 'arm_wake' and wake_capable and capability.get('command_confirmation') == 'settled_write_ack' and capability.get('command_ack_tracking') == 'independent_state_write'
            if id != self.command['id'] and fresh and (cancel_record or cancel_connect or cancel_wake):
                self.superseded_command = {**self.command, 'state':'failed', 'reason':'superseded'}
            else:
                raise ValueError('A collector command is already pending')
        self.command_requested_at = self.clock()
        self.command = {'id': id, 'action': action, 'state': 'requested', 'generation': max(self.generation, 0)}
        return copy.deepcopy(self.command)

    def consume(self, client_id, msg):
        if self.active_client is None or client_id != self.active_client or not isinstance(msg, dict):
            return False
        if msg.get('type') == 'delivery_retry_receipt':
            return self._retry_receipt(msg)
        if msg.get('type') == 'command_receipt':
            return self._receipt(msg)
        if msg.get('type') != 'device_status' or msg.get('version') != 2:
            return False
        collector, generation, sequence = msg.get('collector_id'), msg.get('generation'), msg.get('sequence')
        if not isinstance(collector, str) or not 1 <= len(collector) <= 64 or not _int(generation) or not _int(sequence):
            return False
        if self.collector is not None and collector != self.collector:
            return False  # A process restart requires a fresh authenticated socket.
        if generation < self.generation or sequence <= self.sequence:
            return False
        ble, storage, delivery = msg.get('ble'), msg.get('storage'), msg.get('delivery')
        if not all(isinstance(v, dict) for v in (ble, storage, delivery)):
            return False
        if ble.get('state') not in _STATES or ble.get('capture') not in {'recording','muted','unknown'}:
            return False
        age = ble.get('ack_age_ms')
        if age is not None and not _int(age):
            return False
        if storage.get('state') not in {'ready','full','error'} or storage.get('encrypted') is not True:
            return False
        if not _int(storage.get('queued_bytes')) or not _int(storage.get('queued_sessions')):
            return False
        if delivery.get('state') not in {'connected','waiting','error'} or not _int(delivery.get('acknowledged_bytes')):
            return False
        owner_deletion = delivery.get('owner_delete_required', 0)
        if not _int(owner_deletion, 4096):
            return False
        parked = delivery.get('parked_sessions',0)
        conflicts = delivery.get('conflicts',[])
        truncated = delivery.get('conflicts_truncated',False)
        error = delivery.get('error')
        if (not _int(parked,4096) or not isinstance(conflicts,list) or len(conflicts)>16
                or type(truncated) is not bool or error not in (None,'authentication','network','server','invalid_ack','http')):
            return False
        clean_conflicts = []
        for row in conflicts:
            if not isinstance(row,dict):return False
            if any(not isinstance(row.get(k),str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',row[k]) for k in ('session_id','conflict_id')):return False
            if row.get('reason') not in ('session_conflict','offset_conflict'):return False
            if not _int(row.get('offset')) or not _int(row.get('end_offset')) or row['end_offset'] < row['offset']:return False
            if not isinstance(row.get('batch_sha256'),str) or not re.fullmatch('[a-f0-9]{64}',row['batch_sha256']):return False
            clean_conflicts.append({k:row[k] for k in ('session_id','conflict_id','reason','offset','end_offset','batch_sha256')})
        if len(clean_conflicts)>parked:return False
        session = msg.get('recording_session')
        if session is not None and (not isinstance(session, str) or not 1 <= len(session) <= 64):
            return False
        wake = None
        if 'wake' in msg:
            try:wake = _wake_metadata(msg['wake'])
            except ValueError:return False
        # Construct a whitelist; tokens, addresses, logs and content cannot enter the UI.
        self.status = {'ble': {'state': ble['state'], 'capture': ble['capture'], 'ack_age_ms': age},
                       'storage': {k: storage[k] for k in ('state','encrypted','queued_bytes','queued_sessions')},
                       'delivery': {**{k: delivery[k] for k in ('state','acknowledged_bytes')}, 'owner_delete_required': owner_deletion, 'parked_sessions':parked, 'conflicts':clean_conflicts, 'conflicts_truncated':truncated, 'error':error},
                       'recording_session': session}
        if msg.get('delivery_conflicts') == 'durable_session_parking':
            self.status['delivery_conflicts'] = 'durable_session_parking'
        if msg.get('command_confirmation') == 'settled_write_ack':
            self.status['command_confirmation'] = 'settled_write_ack'
        if msg.get('command_ack_tracking') == 'independent_state_write':
            self.status['command_ack_tracking'] = 'independent_state_write'
        if msg.get('connection_cancellation') == 'retired_link_epoch':
            self.status['connection_cancellation'] = 'retired_link_epoch'
        if msg.get('wake_control') == 'local_gate_v1' and wake is not None:
            self.status['wake_control'] = 'local_gate_v1'
            self.status['wake'] = wake
        self.collector, self.generation, self.sequence = collector, generation, sequence
        self.received = self.clock()
        return True

    def _receipt(self, msg):
        self._expire_command()
        if msg.get('version') != 2 or self.command is None or msg.get('id') != self.command['id'] or msg.get('action') != self.command['action']:
            return False
        state, generation = msg.get('state'), msg.get('generation')
        if state not in {'requested','acknowledged','failed'} or not _int(generation) or generation < max(self.command['generation'],self.generation):
            return False
        if self.command['state'] in {'acknowledged','failed'}:
            return False
        reason = msg.get('reason')
        if state == 'acknowledged' and self.command['action'] in {'arm_wake','disarm_wake'}:
            if reason != {'arm_wake':'wake_ready','disarm_wake':'wake_disarmed'}[self.command['action']]:
                return False
        allowed = {'hardware_ack','collector_stopped','not_connected','timeout','storage_unavailable','busy','invalid_command','hardware_unknown',
                   'wake_ready','wake_disarmed','model_unavailable','model_invalid','decoder_unavailable','detector_failed','audio_stale','audio_gap','buffer_overflow','quality_gate','superseded'}
        self.command = {**self.command, 'state': state, 'generation': generation}
        if reason in allowed:
            self.command['reason'] = reason
        return True

    def snapshot(self, now=None):
        now = self.clock() if now is None else now
        self._expire_command(now)
        self._expire_retry(now)
        elapsed = max(0.0, now-self.received) if self.received is not None else math.inf
        fresh = self.active_client is not None and self.status is not None and elapsed <= self.fresh_seconds
        s = self.status or {}
        ble = s.get('ble', {})
        age = ble.get('ack_age_ms')
        age = age + int(elapsed*1000) if age is not None and math.isfinite(elapsed) else None
        known = fresh and age is not None and age <= self.fresh_seconds*1000 and ble.get('capture') != 'unknown' and ble.get('state') in {'muted','streaming','paused'}
        bee_state = ble.get('state','unknown') if fresh else 'unknown'
        if bee_state in {'muted','streaming','paused'} and not known:
            bee_state = 'unknown'
        command = copy.deepcopy(self.command)
        if command:
            command['age_ms'] = max(0, int((now-self.command_requested_at)*1000)) if self.command_requested_at is not None else 0
            command['current_generation'] = fresh and command['generation'] == self.generation
        storage=copy.deepcopy(s.get('storage', {'state':'unknown','encrypted':False,'queued_bytes':0,'queued_sessions':0}))
        storage['fresh']=fresh
        if not fresh: storage['state']='unknown'
        delivery=copy.deepcopy(s.get('delivery', {'state':'waiting','acknowledged_bytes':0,'owner_delete_required':0}))
        if not fresh: delivery['state']='waiting'
        wake = copy.deepcopy(s.get('wake', {'version':1,'mode':'manual','state':'unavailable','ready':False,
            'model_id':None,'last_audio_age_ms':None,'buffered_ms':0,'triggers':0,'active_session':None,'reason':'collector_update_required'}))
        wake['supported'] = s.get('wake_control') == 'local_gate_v1'
        wake['fresh'] = fresh and wake['supported']
        wake['reported_state'] = wake['state']
        audio_age = wake['last_audio_age_ms']
        wake['last_audio_age_ms'] = audio_age + int(elapsed*1000) if audio_age is not None and math.isfinite(elapsed) else None
        wake['audio_fresh'] = wake['fresh'] and wake['last_audio_age_ms'] is not None and wake['last_audio_age_ms'] <= _AUDIO_FRESH_MS
        if not wake['fresh']:
            wake.update(state='unavailable',ready=False,active_session=None,buffered_ms=0,
                        reason='status_stale' if wake['supported'] else 'collector_update_required')
        elif wake['state'] in {'listening','capturing'} and (not wake['ready'] or not wake['audio_fresh']
                or wake['mode'] != 'wake_only' or not wake['model_id']
                or not known or ble.get('capture') != 'recording'):
            wake.update(state='unavailable',ready=False,reason='audio_stale')
        return {'phone': {'connected': self.active_client is not None, 'fresh': fresh,
                          'command_confirmation': s.get('command_confirmation') if fresh else None,
                          'command_ack_tracking': s.get('command_ack_tracking') if fresh else None,
                          'connection_cancellation': s.get('connection_cancellation') if fresh else None,
                          'wake_control':s.get('wake_control') if fresh else None,
                          'delivery_conflicts':s.get('delivery_conflicts') if fresh else None},
                'bee': {'state': bee_state, 'reported_state': ble.get('state','unknown'),
                        'capture': ble.get('capture') if known else 'unknown', 'known': known,
                        'ack_age_ms': age, 'generation': max(self.generation,0)},
                'storage': storage,
                'wake':wake,
                'delivery': delivery,
                'recording_session': s.get('recording_session') if fresh else None,
                'command': command,
                'delivery_retry':copy.deepcopy(self.delivery_retry),
                'superseded_command': copy.deepcopy(self.superseded_command)}
