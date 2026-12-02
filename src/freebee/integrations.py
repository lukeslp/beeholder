"""Owner-selected context and deliberate host/watch handoffs.

No discovery, client registration, model invocation or external action happens
here. Owner routes require the existing owner authority. Scoped quote retrieval
requires a current share credential and cannot fall back to owner authority.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import urllib.parse
import uuid

from .memory import find_quotes, recording_url
from .upstream import receiver as r
from .history import empty_history, append_version, purge_versions, metadata, version

ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
_CONTEXT_PREFIXES = ('radio.', 'presence.', 'weather.', 'device.', 'environment.', 'home.', 'signal.')
_HEALTH_SEGMENTS = {'health', 'vitals', 'medical', 'sleep', 'fitness', 'wellness',
                    'heart', 'blood', 'glucose', 'medication', 'spo2', 'pulse'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _string(value, name, maximum=128):
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise ValueError('Invalid ' + name)
    return value


def _number(value, name, *, nullable=False):
    if nullable and value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError('Invalid ' + name)
    return value


def selected_signal_context(source, selected_indices):
    """Select observations from a SignalRecord export; never import question/history."""
    if not isinstance(source, dict) or len(json.dumps(source, ensure_ascii=False, allow_nan=False).encode()) > 256 * 1024:
        raise ValueError('Choose one bounded Signal Station record')
    observations = source.get('observations')
    if not isinstance(observations, list) or len(observations) > 2048:
        raise ValueError('Invalid observation list')
    if not isinstance(selected_indices, list) or not selected_indices or len(selected_indices) > 50:
        raise ValueError('Select up to 50 distinct observations')
    if any(isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(observations) for i in selected_indices):
        raise ValueError('Invalid observation selection')
    if len(set(selected_indices)) != len(selected_indices):
        raise ValueError('Select distinct observations')
    selected = []
    for index in sorted(selected_indices):
        item = observations[index]
        if not isinstance(item, dict): raise ValueError('Invalid observation')
        key = _string(item.get('key'), 'source key')
        # Health is not included in this project's grants; generic context review
        # cannot silently authorize a health-data import. Deny the first health-like
        # segment before the positive-prefix allowlist, so device.health.* and
        # home.sleep_score cannot slip through.
        if any(term in part.casefold()
               for part in key.split('.') for term in _HEALTH_SEGMENTS):
            raise PermissionError('Health-related context is not enabled for import')
        if not key.startswith(_CONTEXT_PREFIXES):
            raise PermissionError('This context source is not enabled for import')
        observation = {'key': key, 'source': _string(item.get('source'), 'source name', 256),
            'value': str(item.get('value', ''))[:4096], 'unit': str(item.get('unit', ''))[:64],
            'collected_at': _number(item.get('collectedAt'), 'collection time'),
            'measured_at': _number(item.get('measuredAt'), 'measurement time', nullable=True),
            'status': _string(item.get('status', 'unknown'), 'observation state', 64),
            'original_index': index}
        for name in ('date', 'period', 'windowStart', 'windowEnd', 'identity', 'id', 'number', 'boolean', 'metric', 'sampleCount', 'accuracy', 'fields'):
            if name in item:
                observation[name] = copy.deepcopy(item[name])
        if len(json.dumps(observation, ensure_ascii=False, allow_nan=False).encode()) > 8192:
            raise ValueError('Selected observation is too large')
        selected.append(observation)
    keys = sorted({item['key'] for item in selected})
    coverage = []
    for key in keys:
        original = next((c for c in source.get('coverage', []) if isinstance(c, dict) and c.get('key') == key), None)
        coverage.append({'key': key, 'selected': sum(s['key'] == key for s in selected),
                         'original': copy.deepcopy(original) if original else {'status': 'unknown'}})
    result = {'source': 'signal-station', 'source_record_id': _string(source.get('id'), 'source record'),
        'created_at': _number(source.get('createdAt'), 'record time'),
        'observations': selected, 'source_keys': keys, 'coverage': coverage,
        'selection': {'indices': sorted(selected_indices), 'available': len(observations)},
        'sharing': 'private-until-separately-reviewed'}
    if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode()) > 64 * 1024:
        raise ValueError('Selected context exceeds the import budget')
    return result


def host_profile_bundle(grant_file, *, python, workspace, connection_id='bee_library', profile_id='bee_notes'):
    """Return opt-in Agent Command config without registering anything or copying secrets."""
    from .transport import valid_grant_origin
    file = Path(grant_file).expanduser().resolve()
    if not file.is_file() or file.stat().st_mode & 0o077:
        raise PermissionError('Choose a private client grant file')
    grant = json.loads(file.read_text())
    if not all(isinstance(grant.get(k), str) and grant[k] for k in ('id', 'token', 'base_url')):
        raise ValueError('Invalid grant file')
    recording_url(grant['base_url'], 'check')
    valid_grant_origin(grant['base_url'])
    for value in (connection_id, profile_id):
        if not ID.fullmatch(value): raise ValueError('Invalid host identity')
    executable = Path(os.path.abspath(Path(python).expanduser()))
    directory = Path(workspace).expanduser().resolve()
    if not executable.is_file() or not directory.is_dir():
        raise ValueError('Choose an installed Python and dedicated workspace')
    connection = {'id': connection_id, 'name': 'Selected Bee notes', 'transport': 'stdio',
        'command': str(executable), 'args': ['-m', 'freebee.integration_mcp', '--grant-file', str(file)]}
    profile = {'id': profile_id, 'name': 'Selected Bee notes', 'mode': 'codex', 'workspace': str(directory),
        'write': False, 'network': False, 'tools': [{'connectionId': connection_id, 'tool': tool} for tool in ('search_notes', 'get_recording', 'find_quotes')],
        'skills': [], 'activeSeconds': 300, 'inputBytes': 32768}
    return {'version': 1, 'connection': connection, 'profile': profile,
        'setup': ['Configure the connection on the host terminal.', 'Discover tools without running a model.',
                  'Review and configure the profile after discovery to bind tool revisions.'],
        'scope': {'grant_id': grant['id'], 'read_only': True, 'automatic_registration': False}}


class Integrations:
    def __init__(self, vault, store, *, clock=time.time, base_url='http://127.0.0.1:8740'):
        self.vault, self.store, self.clock, self.base_url = vault, store, clock, base_url
        # Source callbacks can run while the catalog lock is held. Share that
        # reentrant lock so retrieval and invalidation never acquire them backwards.
        self.lock = store.lock
        self.data = vault.read_json('integrations', {'operations': {}, 'contexts': {}, 'previews': {}})
        self._pending_save = False
        self.on_context_deleted = None
        before = copy.deepcopy(self.data)
        self.data.setdefault('history', empty_history())
        self.data.setdefault('deleted_context_ids', [])
        for context in self.data['contexts'].values():
            self._archive_context(self.data, context, reason='migration-baseline')
        # A catalog tombstone can commit before callbacks. Include historical-only
        # sources when reconciling, so a restart cannot leave orphaned versions.
        for identity in list(self.data['history']['references']):
            if not store.get(identity): purge_versions(self.data['history'], identity)
        if self._prune_previews() or before != self.data: self._save()
        identities = {value['recording_id'] for value in self.data['contexts'].values()}
        identities.update(value.get('recording_id') for value in self.data['previews'].values())
        identities.update(value['receipt'].get('recording_id') for value in self.data['operations'].values())
        for identity in identities:
            if identity: self.source_changed(identity)

    def _save(self):
        self._pending_save = True
        self.vault.write_json('integrations', self.data)
        self._pending_save = False

    def _archive_context(self, data, context, reason='imported'):
        append_version(data['history'], context['recording_id'], 'context', context,
                       subject_id=context['id'], source_revision=context['revision'],
                       actor='owner', reason=reason, dependencies=(context['id'],))

    @property
    def deleted_context_ids(self):
        """Durable, content-free tombstones for derived-store startup reconciliation."""
        return tuple(self.data['deleted_context_ids'])

    def history_list(self, recording_id, kind=None):
        with self.lock:
            return metadata(self.data['history'], recording_id, kind) if self.store.get(recording_id) else []

    def history_get(self, recording_id, version_id):
        with self.lock:
            if not self.store.get(recording_id): raise KeyError(recording_id)
            return version(self.data['history'], recording_id, version_id)

    def _prune_previews(self):
        """Drop expired context previews so a cancelled review does not retain values."""
        now = self.clock()
        expired = [key for key, value in self.data['previews'].items()
                   if value.get('expires_at', 0) <= now]
        for key in expired:
            del self.data['previews'][key]
        return bool(expired) or self._pending_save

    def _entry(self, id, revision):
        if not isinstance(id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', id):
            raise ValueError('Invalid recording identity')
        if not isinstance(revision, str) or not revision or len(revision) > 128:
            raise ValueError('Invalid source revision')
        entry = self.store.get(id)
        if not entry or entry.get('revision') != revision:
            self.source_changed(id)
            raise PermissionError('The recording changed or is unavailable; review it again')
        return entry

    def purge_source(self, id):
        """Call on source revision/deletion; remove context, labels and handoff URLs."""
        with self.lock:
            changed = False
            for key, value in list(self.data['contexts'].items()):
                if value['recording_id'] == id:
                    del self.data['contexts'][key]; changed = True
            for value in self.data['operations'].values():
                receipt = value['receipt']
                if receipt.get('recording_id') == id and receipt.get('state') != 'invalidated':
                    value['receipt'] = {'id': receipt['id'], 'recording_id': id, 'state': 'invalidated'}
                    if receipt.get('kind') in {'bookmark', 'handoff'}:
                        value['receipt']['kind'] = receipt['kind']
                    changed = True
            for key, value in list(self.data['previews'].items()):
                if value['recording_id'] == id:
                    del self.data['previews'][key]; changed = True
            if not self.store.get(id) and id in self.data['history']['references']:
                purge_versions(self.data['history'], id); changed = True
            if changed: self._save()

    def source_changed(self, id):
        with self.lock:
            if self._prune_previews(): self._save()
            entry = self.store.get(id)
            revisions = {v['receipt'].get('revision') for v in self.data['operations'].values() if v['receipt'].get('recording_id') == id and v['receipt'].get('state') != 'invalidated'}
            revisions.update(v.get('revision') for v in self.data['contexts'].values() if v.get('recording_id') == id)
            revisions.update(v.get('revision') for v in self.data['previews'].values() if v.get('recording_id') == id)
            if not entry or any(revision != entry.get('revision') for revision in revisions): self.purge_source(id)

    def _operation(self, actor, data, kind, make):
        request = _string(data.get('request_id'), 'request identity')
        if not ID.fullmatch(request): raise ValueError('Invalid request identity')
        key = digest([actor, request]); fingerprint = digest([kind, data])
        with self.lock:
            previous = self.data['operations'].get(key)
            if previous:
                if previous['fingerprint'] != fingerprint: raise ValueError('Request identity was reused with different arguments')
                receipt = previous['receipt']
                if receipt.get('state') == 'deleted': raise PermissionError('Bookmark was deleted')
                if receipt.get('state') == 'invalidated': raise PermissionError('Source was invalidated')
                self._entry(receipt['recording_id'], receipt['revision'])
                # A failed first commit can leave an operation in memory. A retry
                # must commit it before reporting a durable saved outcome.
                self._save()
                return copy.deepcopy(receipt)
            receipt = make(str(uuid.uuid4()))
            self.data['operations'][key] = {'fingerprint': fingerprint, 'receipt': receipt}
            self._save()
            return copy.deepcopy(receipt)

    def bookmark(self, data, actor='owner'):
        def make(id):
            entry = self._entry(data.get('recording_id'), data.get('revision'))
            start = _number(data.get('start'), 'source time')
            if start > (entry.get('duration_s') or 0): raise ValueError('Bookmark is outside the recording')
            return {'id': id, 'kind': 'bookmark', 'state': 'saved', 'recording_id': entry['id'], 'revision': entry['revision'],
                    'start': start, 'label': str(data.get('label') or 'Bookmark')[:120], 'created_at': self.clock(),
                    'origin': str(data.get('origin') or 'owner')[:64]}
        return self._operation(actor, data, 'bookmark', make)

    def bookmarks(self, recording_id):
        with self.lock:
            self.source_changed(recording_id)
            return [copy.deepcopy(v['receipt']) for v in self.data['operations'].values()
                    if v['receipt'].get('kind') == 'bookmark' and v['receipt'].get('recording_id') == recording_id
                    and v['receipt'].get('state') == 'saved']

    def delete_bookmark(self, id):
        """Keep only the operation tombstone, so a delayed retry cannot recreate it."""
        if not isinstance(id, str) or not ID.fullmatch(id):
            raise ValueError('Invalid bookmark identity')
        with self.lock:
            for operation in self.data['operations'].values():
                receipt = operation['receipt']
                if receipt['id'] != id:
                    continue
                if receipt.get('kind') != 'bookmark':
                    raise KeyError(id)
                operation['receipt'] = {'id': id, 'kind': 'bookmark', 'state': 'deleted'}
                # Retry the commit too: an earlier failed save can leave the
                # conservative tombstone in memory without durable persistence.
                self._save()
                return {'id': id, 'deleted': True}
        raise KeyError(id)

    def handoff(self, data, actor='owner'):
        def make(id):
            entry = self._entry(data.get('recording_id'), data.get('revision'))
            start = _number(data.get('start', 0), 'source time')
            if start > (entry.get('duration_s') or 0): raise ValueError('Handoff is outside the recording')
            watch_id = data.get('watch_request_id')
            if watch_id is not None and (isinstance(watch_id, bool) or not isinstance(watch_id, int) or not 1 <= watch_id < 2**31):
                raise ValueError('Invalid watch request identity')
            receipt = {'id': id, 'kind': 'handoff', 'state': 'prepared', 'recording_id': entry['id'],
                       'revision': entry['revision'], 'start': start, 'created_at': self.clock(),
                       'source_url': recording_url(self.base_url, entry['id'], start, id)}
            if watch_id is not None:
                # Existing Gadget protocol calls this a handoff receipt. Preparation
                # is not a claim that the phone has visibly opened the recording.
                receipt['watch_reply'] = {'id': watch_id, 'command': 'handoff', 'status': 'Full recording is prepared on your phone.'}
            return receipt
        return self._operation(actor, data, 'handoff', make)

    def receipt(self, id):
        with self.lock:
            for operation in self.data['operations'].values():
                value = operation['receipt']
                if value['id'] == id:
                    if value.get('state') == 'deleted': raise PermissionError('Bookmark was deleted')
                    if value.get('state') == 'invalidated': raise PermissionError('Source was invalidated')
                    self._entry(value['recording_id'], value['revision'])
                    return copy.deepcopy(value)
        raise KeyError(id)

    def opened(self, id, revision):
        with self.lock:
            receipt = self.receipt(id)
            if receipt.get('kind') != 'handoff': raise ValueError('Not a handoff')
            self._entry(receipt['recording_id'], revision)
            for operation in self.data['operations'].values():
                if operation['receipt']['id'] == id:
                    if operation['receipt'].get('state') == 'prepared':
                        operation['receipt'].update(state='opened', opened_at=self.clock(), evidence='reported-by-owner-client')
                    self._save()
                    return copy.deepcopy(operation['receipt'])
        raise KeyError(id)

    def context_preview(self, data):
        with self.lock:
            entry = self._entry(data.get('recording_id'), data.get('revision'))
            selected = selected_signal_context(data.get('source_record'), data.get('selected_observations'))
            preview = {'recording_id': entry['id'], 'revision': entry['revision'], 'context': selected, 'review_id':str(uuid.uuid4())}
            key = digest(preview)
            self._prune_previews()
            if len(self.data['previews']) >= 100: raise ValueError('Too many pending context reviews')
            self.data['previews'][key] = dict(preview, expires_at=self.clock()+60)
            self._save()
            return dict(preview, preview_digest=key, expires_in_seconds=60)

    def context_import(self, data):
        if data.get('reviewed') is not True: raise ValueError('Review the selected context first')
        with self.lock:
            if self._prune_previews(): self._save()
            preview = self.data['previews'].get(data.get('preview_digest'))
            if not preview or preview['expires_at'] <= self.clock(): raise PermissionError('Context preview expired')
            self._entry(preview['recording_id'], preview['revision'])
            id = digest({k: v for k, v in preview.items() if k != 'expires_at'})
            if id in self.data['deleted_context_ids']: raise PermissionError('Context was deleted')
            if id in self.data['contexts']:
                self._save()
                return copy.deepcopy(self.data['contexts'][id])
            context = dict(preview, id=id, imported_at=self.clock())
            context.pop('expires_at')
            candidate = copy.deepcopy(self.data)
            candidate['contexts'][id] = context
            self._archive_context(candidate, context)
            # Readers share this lock. Roll back a newly imported context and its
            # version if the encrypted owner commit fails, while retaining the
            # existing save/retry hook used by other integration mutations.
            previous, pending = self.data, self._pending_save
            self.data = candidate
            try:
                self._save()
            except Exception:
                self.data, self._pending_save = previous, pending
                raise
            return copy.deepcopy(context)

    def contexts(self, recording_id):
        with self.lock:
            self.source_changed(recording_id)
            return [copy.deepcopy(v) for v in self.data['contexts'].values() if v['recording_id'] == recording_id]

    def delete_context(self, id):
        if not isinstance(id,str) or not re.fullmatch(r'[0-9a-f]{64}',id):raise ValueError('Invalid context identity')
        with self.lock:
            self.data['contexts'].pop(id,None)
            self.data['previews'].pop(id, None)
            purge_versions(self.data['history'], dependency=id)
            if id not in self.data['deleted_context_ids']: self.data['deleted_context_ids'].append(id)
            # Commit an already-absent object too: a previous failed write may
            # have removed it only in RAM. Absence is an idempotent DELETE result.
            self._save()
            # The tombstone is durable first. A failed dependency purge must not
            # return success; idempotent DELETE retries this callback too.
            if self.on_context_deleted: self.on_context_deleted(id)


def route_integrations(app, method, target, headers, body=b'', *, listener='local'):
    """Optional router: call before the owner's default auth gate; None means unhandled."""
    split = urllib.parse.urlsplit(target); path = split.path
    if not (path.startswith('/freebee/api/integrations') or path == '/freebee/share/quotes'):
        return None
    valid_host = app.host_ok(headers) if listener == 'local' else app.host_ok(headers, listener)
    if not valid_host: return r.json_response(403, {'error': 'Configured origin required'})
    query = urllib.parse.parse_qs(split.query)
    if path == '/freebee/share/quotes':
        if method != 'GET': return r.json_response(405, {'error': 'Read only'})
        try:
            auth = headers.get('authorization', '')
            if not auth.startswith('Bearer '): raise PermissionError()
            grant = app.shares.authenticate(auth[7:])
            base = getattr(app, 'public_origin', 'http://127.0.0.1:' + str(getattr(app, 'config', {}).get('port', 8740)))
            return r.json_response(200, dict(find_quotes(app.shares.records(grant), query.get('q', [''])[0], base_url=base),scope=grant['id']))
        except PermissionError:
            return r.json_response(403, {'error': 'Share unavailable or expired'})
    if not app.authorized(headers): return r.json_response(401, {'error': 'Owner access required'})
    if not hasattr(app, 'integrations'):
        app.integrations = Integrations(app.vault, app.store, base_url=getattr(app, 'public_origin', 'http://127.0.0.1:' + str(app.config['port'])))
    service = app.integrations
    data = json.loads(body) if body else {}
    if not isinstance(data, dict): raise ValueError('Expected an object')
    suffix = path[len('/freebee/api/integrations'):]
    if suffix.startswith('/watch/'):
        from .watch_review import WatchReview
        if not hasattr(app,'watch_review'):app.watch_review=WatchReview(app)
        try:
            if suffix == '/watch/preview' and method == 'POST':return r.json_response(200,app.watch_review.preview(data))
            if suffix == '/watch/confirm' and method == 'POST':return r.json_response(200,app.watch_review.confirm(data))
        except PermissionError:
            return r.json_response(403,{'error':'Source or grant unavailable; reopen in Gadget.','code':'watch_source_unavailable'})
        except ValueError:
            return r.json_response(400,{'error':'Invalid watch review; reopen in Gadget.','code':'invalid_watch_review'})
        return r.json_response(405,{'error':'Unsupported watch review operation'})
    if suffix == '/quotes' and method == 'GET':
        records = [app.store.get(id) for id in list(app.store.entries)]
        return r.json_response(200, find_quotes([entry for entry in records if entry], query.get('q', [''])[0], base_url=service.base_url))
    if suffix == '/bookmarks' and method == 'GET': return r.json_response(200, {'bookmarks': service.bookmarks(query.get('recording_id', [''])[0])})
    if suffix == '/bookmarks' and method == 'POST': return r.json_response(201, service.bookmark(data))
    if suffix.startswith('/bookmarks/') and method == 'DELETE':
        parts = suffix.strip('/').split('/')
        if len(parts) == 2:
            return r.json_response(200, service.delete_bookmark(parts[1]))
    if suffix == '/handoffs' and method == 'POST': return r.json_response(201, service.handoff(data))
    if suffix.startswith('/handoffs/'):
        parts = suffix.strip('/').split('/')
        if len(parts) == 2 and method == 'GET': return r.json_response(200, service.receipt(parts[1]))
        if len(parts) == 3 and parts[2] == 'opened' and method == 'POST': return r.json_response(200, service.opened(parts[1], data.get('revision')))
    if suffix == '/context/preview' and method == 'POST': return r.json_response(200, service.context_preview(data))
    if suffix == '/context' and method == 'POST': return r.json_response(201, service.context_import(data))
    if suffix == '/context' and method == 'GET': return r.json_response(200, {'contexts': service.contexts(query.get('recording_id', [''])[0])})
    if suffix.startswith('/context/') and method == 'DELETE':
        service.delete_context(suffix.rsplit('/', 1)[-1]); return r.json_response(200, {'deleted': True})
    return r.json_response(404, {'error': 'Unknown integration route'})
