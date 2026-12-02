"""Selected native reviewer authority around the existing owner business objects.

Ordinary reader/collector/share credentials are never delegated as owner authority.
Cross-vault writes use a durable intent and fail closed rather than replaying an
uncertain business mutation. All business checks/writes share the source lock.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime
import json
import re
import time
import uuid
from urllib.parse import parse_qs, urlsplit

from .native_readers import (NativeReaders, NativeReadAuthority, NativeReadDenied, NativeReadChanged,
    _digest, _integer, _json, _query, _uuid, HASH, ID)
from .sharing import source_locked
from .storage import source_revision
from .episodes import build_context_preview
from .watch_review import WatchReview
from .upstream import entries as e
from .vault import CorruptVault

CAPABILITIES = frozenset({'corrections', 'tasks', 'history', 'context', 'watch'})
TEXT_FIELDS = frozenset({'title', 'summary', 'transcript'})
OWNER_PREFIX = '/freebee/api/native-reviewers'
REVIEW_PREFIX = '/freebee/native/review/v1'
MAX_OPERATIONS = 4096


class NativeReviewConflict(ValueError): pass
class NativeReviewUncertain(RuntimeError):
    def __init__(self, operation=None):
        self.operation = operation
        super().__init__('Mutation outcome needs reconciliation; do not automatically retry')


@dataclass(frozen=True)
class NativeReviewRequest:
    build: object


def _request_id(value):
    if not _uuid(value) or uuid.UUID(value).version != 4:
        raise ValueError('Choose a canonical UUIDv4 request identity')
    return value


def _caps(value):
    if (not isinstance(value, list) or not value or any(not isinstance(v, str) for v in value)
            or len(set(value)) != len(value) or not set(value) <= CAPABILITIES):
        raise ValueError('Choose explicit native review capabilities')
    return sorted(value)


def _identities(data):
    # Optional internal expected identities support metadata-only replay. Wire
    # requests must never turn explicit null into that internal omission.
    if any(not isinstance(data.get(key), str) or not HASH.fullmatch(data[key])
           for key in ('revision', 'source_revision')):
        raise ValueError('Review exact current source identities')


class _ReviewVault:
    """Reuse NativeReaders registry machinery in a different encrypted namespace."""
    def __init__(self, vault):
        self.actual = vault
        self.operations = {}
        self.creating_caps = None

    def __getattr__(self, name): return getattr(self.actual, name)

    def read_json(self, name, default=None):
        if name != 'native-readers': return self.actual.read_json(name, default)
        saved = self.actual.read_json('native-reviewers', {'version': 1, 'reviewers': {}, 'operations': {}})
        if (not isinstance(saved, dict) or saved.get('version') != 1
                or not isinstance(saved.get('reviewers'), dict) or not isinstance(saved.get('operations'), dict)):
            raise CorruptVault('Invalid native reviewer registry')
        self.operations = saved['operations']
        return {'version': 1, 'readers': saved['reviewers']}

    def write_json(self, name, value):
        if name != 'native-readers': return self.actual.write_json(name, value)
        for grant in value['readers'].values():
            if 'capabilities' not in grant:
                if self.creating_caps is None: raise CorruptVault('Reviewer permissions are missing')
                grant['capabilities'] = list(self.creating_caps)
        self.actual.write_json('native-reviewers', {'version': 1, 'reviewers': value['readers'], 'operations': self.operations})


class _ReviewerReader(NativeReaders):
    blocked = staticmethod(lambda grant_id, recording_id: False)

    def _audio_binding(self, id): return None

    def _public(self, grant):
        return dict(super()._public(grant), capabilities=list(grant['capabilities']))

    def _entry(self, authority, id, expected_revision=None, *, audio=False):
        if audio or self.blocked(authority.id, id): raise NativeReadDenied('Source is fenced for review reconciliation')
        return super()._entry(authority, id, expected_revision, audio=False)

    @source_locked
    def source_changed(self, id):
        self._flush()
        entry = self.store.entries.get(id)
        current = self._binding(entry) if entry else None
        changed = False
        for grant in self.readers.values():
            binding = grant['recordings'].get(id)
            # Keep metadata status reachable after an uncertain own write, while
            # _entry denies all content and mutations for that affected source.
            if binding and not self.blocked(grant['id'], id) and (not current or binding != current):
                grant['recordings'].pop(id)
                if not grant['recordings']: grant['revoked'] = True
                changed = True
        if changed: self._save()


class NativeReviewers:
    def __init__(self, app, *, base_url=None, clock=time.time):
        self.app, self.store, self.clock = app, app.store, clock
        self.vault = _ReviewVault(app.vault)
        self.registry = _ReviewerReader(self.vault, self.store, None,
            base_url=base_url or app.public_origin, clock=clock)
        self.registry.blocked = self._blocked
        self.previews = {}
        self._validate()
        changed = False
        for operation in self.vault.operations.values():
            if operation['state'] == 'pending': operation['state'] = 'uncertain'; changed = True
        if changed: self.registry._save()

    @property
    def reviewers(self): return self.registry.readers

    def _validate(self):
        try:
            for grant in self.reviewers.values():
                if set(grant['fields']) != TEXT_FIELDS or grant['audio'] is not False:
                    raise ValueError('Invalid reviewer text/audio fields')
                _caps(grant['capabilities'])
            if len(self.vault.operations) > MAX_OPERATIONS: raise ValueError('Too many reviewer operations')
            expected = {'request_id', 'grant_id', 'recording_id', 'kind', 'state', 'request_digest', 'revision', 'source_revision'}
            for key, operation in self.vault.operations.items():
                extras = set(operation) - expected
                if (not expected <= set(operation) or extras not in (set(), {'receipt_id', 'watch_binding'})
                        or extras and operation['kind'] != 'watch-confirm'
                        or key != operation['grant_id'] + ':' + operation['request_id']
                        or operation['grant_id'] not in self.reviewers or not ID.fullmatch(operation['recording_id'])
                        or operation['kind'] not in {'corrections', 'tasks', 'episodes', 'context-import', 'context-delete', 'watch-confirm', 'watch-opened'}
                        or operation['state'] not in {'pending', 'uncertain', 'complete'}
                        or not all(HASH.fullmatch(operation[v]) for v in ('request_digest', 'revision', 'source_revision'))):
                    raise ValueError('Invalid review operation')
                _request_id(operation['request_id'])
                if extras:
                    watch = operation['watch_binding']
                    if (not _uuid(operation['receipt_id']) or not isinstance(watch, dict)
                            or set(watch) != {'grant_id', 'recording_id', 'revision', 'start', 'request_id', 'watch_request_id'}
                            or watch['recording_id'] != operation['recording_id'] or watch['revision'] != operation['revision']
                            or not _uuid(watch['grant_id']) or not _uuid(watch['request_id'])
                            or isinstance(watch['start'], bool) or not isinstance(watch['start'], (int, float))
                            or not 0 <= watch['start'] < float('inf')
                            or type(watch['watch_request_id']) is not int or not 1 <= watch['watch_request_id'] < 2**31):
                        raise ValueError('Invalid native watch receipt provenance')
        except (ValueError, KeyError, TypeError): raise CorruptVault('Invalid native reviewer authority') from None

    def _blocked(self, grant_id, id):
        return any(op['grant_id'] == grant_id and op['recording_id'] == id and op['state'] != 'complete'
                   for op in self.vault.operations.values())

    @source_locked
    def preview(self, data):
        if not isinstance(data, dict) or set(data) != {'recording_ids', 'fields', 'audio', 'expires_in_seconds', 'label', 'capabilities'}:
            raise ValueError('Select exact native reviewer permissions')
        capabilities = _caps(data['capabilities'])
        if set(data['fields']) != TEXT_FIELDS or len(data['fields']) != 3 or data['audio'] is not False:
            raise ValueError('Reviewers select all three text fields and no audio')
        result = self.registry.preview({key: value for key, value in data.items() if key != 'capabilities'})
        pending = self.registry.previews[result['preview_id']]
        pending['receipt']['capabilities'] = capabilities
        pending['receipt']['preview_digest'] = _digest({'receipt': pending['receipt'], 'bindings': pending['bindings']})
        result.update(capabilities=capabilities, preview_digest=pending['receipt']['preview_digest'])
        return result

    @source_locked
    def create(self, data):
        pending = self.registry.previews.get(data.get('preview_id')) if isinstance(data, dict) else None
        self.vault.creating_caps = pending['receipt']['capabilities'] if pending else None
        try: result = self.registry.create(data)
        finally: self.vault.creating_caps = None
        if result['credential'] is not None:
            result['credential']['kind'] = 'beeholder-native-reviewer'
            result['credential']['capabilities'] = list(result['reader']['capabilities'])
        return result

    def list_page(self, cursor=None, limit=25): return self.registry.list_page(cursor, limit)
    def inspect(self, id): return self.registry.inspect(id)
    def revoke(self, id): return self.registry.revoke(id)
    def authenticate(self, token): return self.registry.authenticate(token)

    @source_locked
    def source_changed(self, id):
        self.registry.source_changed(id)
        self.previews = {key: value for key, value in self.previews.items() if value['recording_id'] != id}

    def _grant(self, authority, capability=None):
        grant = self.registry._grant(authority)
        if capability and capability not in grant['capabilities']: raise NativeReadDenied('Review capability not selected')
        return grant

    def _entry(self, authority, id, revision=None, source=None, capability=None):
        self._grant(authority, capability)
        if self._blocked(authority.id, id):
            operation = next(op for op in self.vault.operations.values() if op['grant_id'] == authority.id and op['recording_id'] == id and op['state'] != 'complete')
            raise NativeReviewUncertain(self._operation_public(operation))
        grant, entry, binding = self.registry._entry(authority, id, revision)
        if source is not None and source != binding['source_revision']: raise NativeReviewConflict('Source changed')
        return grant, entry, binding

    def _envelope(self, authority, id, binding, **value):
        return {'scope': self.registry._scope(authority), 'recording_id': id,
                'revision': binding['revision'], 'source_revision': binding['source_revision'], **value}

    def catalog(self, authority, cursor=None, limit=25): return self.registry.catalog(authority, cursor, limit)

    @source_locked
    def detail(self, authority, id, revision):
        grant, _, _ = self._entry(authority, id, revision)
        result = self.registry.detail(authority, id, revision)
        result['capabilities'] = list(grant['capabilities'])
        return result

    @source_locked
    def transcript(self, authority, id, revision, cursor=0, limit=100):
        self._entry(authority, id, revision)
        return self.registry.transcript(authority, id, revision, cursor, limit)

    def _page(self, values, cursor, limit):
        cursor = _integer(cursor, 0, len(values), 'review cursor')
        limit = _integer(limit, 1, 25, 'review page limit')
        selected, size, at = [], 0, cursor
        for value in values[cursor:cursor + limit]:
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            if len(encoded) > 256 * 1024: raise ValueError('Review row exceeds its bound')
            if size + len(encoded) > 256 * 1024: break
            selected.append(value); size += len(encoded); at += 1
        return selected, at if at < len(values) else None

    def _task(self, task, entry):
        fields = ('id', 'entry_id', 'text', 'due', 'source_revision', 'source_start', 'source_time_revision')
        result = {key: task.get(key) for key in fields}
        result.update(approved=bool(task.get('approved')), dismissed=bool(task.get('dismissed')),
            current_source_revision=entry['revision'], source_changed=task.get('source_revision') != entry['revision'],
            task_revision=_digest(task), source_timing_available=task.get('source_time_revision') == source_revision(entry)
                and (entry.get('transcript') or {}).get('audio_timeline') == 'retained-framed-audio')
        if result['source_changed']: result['approved'] = False
        return result

    @source_locked
    def tasks(self, authority, id, revision, source, cursor=0, limit=25):
        _, entry, binding = self._entry(authority, id, revision, source, 'tasks')
        with self.app.index.lock:
            tasks = [dict(row) for row in self.app.index.db.execute('SELECT * FROM tasks WHERE entry_id=? ORDER BY rowid', (id,)).fetchall()]
        rows, next_cursor = self._page([self._task(task, entry) for task in tasks], cursor, limit)
        return self._envelope(authority, id, binding, tasks=rows, next_cursor=next_cursor)

    def _history_kinds(self, grant):
        kinds = {'transcript', 'analysis'}
        if 'tasks' in grant['capabilities']: kinds.add('task')
        if 'context' in grant['capabilities']: kinds.update({'episodes', 'context'})
        return kinds

    @source_locked
    def history(self, authority, id, revision, source, kind=None, cursor=0, limit=25):
        grant, _, binding = self._entry(authority, id, revision, source, 'history')
        allowed = self._history_kinds(grant)
        if kind is not None and kind not in allowed: raise NativeReadDenied('Historical kind is not selected')
        versions = [self._history_metadata(v) for v in self.app.history.list(id, kind) if v['kind'] in allowed]
        rows, next_cursor = self._page(versions, cursor, limit)
        return self._envelope(authority, id, binding, versions=rows, next_cursor=next_cursor)

    def _history_metadata(self, value):
        return {key: copy.deepcopy(value.get(key)) for key in ('version_id', 'recording_id', 'kind', 'subject_id',
            'created_at', 'actor', 'reason', 'source_revision', 'parent_version_id', 'payload_digest')}

    def _text_payload(self, value):
        return {key: copy.deepcopy(value[key]) for key in ('language', 'audio_timeline', 'decoder_version', 'segments') if key in value}

    def _history_payload(self, value, grant):
        payload, kind = value['payload'], value['kind']
        if kind == 'transcript':
            result = {key: copy.deepcopy(payload.get(key)) for key in ('started_at', 'duration_s')}
            result['transcript'] = self._text_payload(payload.get('transcript') or {})
            return result
        if kind == 'analysis':
            keys = ['title', 'summary', 'summary_method', 'summary_source_revision', 'summary_stale']
            if 'tasks' in grant['capabilities']: keys.append('action_items')
            return {key: copy.deepcopy(payload.get(key)) for key in keys}
        if kind == 'task':
            return {key: copy.deepcopy(payload.get(key)) for key in ('id', 'entry_id', 'text', 'approved', 'dismissed', 'due',
                'source_revision', 'source_start', 'source_time_revision')}
        if kind == 'episodes': return self._episode_payload(payload)
        if kind == 'context': return self._context_payload(payload)
        raise NativeReadDenied('Historical kind unavailable')

    @source_locked
    def history_version(self, authority, id, revision, source, version_id):
        grant, _, binding = self._entry(authority, id, revision, source, 'history')
        value = self.app.history.get(id, version_id)
        if value['kind'] not in self._history_kinds(grant): raise NativeReadDenied('Historical kind not selected')
        result = self._history_metadata(value); result['payload'] = self._history_payload(value, grant)
        return self._envelope(authority, id, binding, version=result)

    def _episode_payload(self, document):
        return {key: copy.deepcopy(document[key]) for key in ('recording_id', 'revision', 'source_revision', 'stored_source_revision',
            'trip_label', 'episodes', 'stale') if key in document}

    @source_locked
    def episodes(self, authority, id, revision, source):
        _, _, binding = self._entry(authority, id, revision, source, 'context')
        return self._envelope(authority, id, binding, document=self._episode_payload(self.app.episodes.get(id)))

    def _context_payload(self, value):
        return {key: copy.deepcopy(value[key]) for key in ('id', 'recording_id', 'revision', 'context', 'imported_at') if key in value}

    @source_locked
    def contexts(self, authority, id, revision, source, cursor=0, limit=25):
        _, _, binding = self._entry(authority, id, revision, source, 'context')
        rows, next_cursor = self._page([self._context_payload(v) for v in self.app.integrations.contexts(id)], cursor, limit)
        return self._envelope(authority, id, binding, contexts=rows, next_cursor=next_cursor)

    def _remember_preview(self, authority, id, binding, kind, preview):
        self.previews = {key: value for key, value in self.previews.items() if value['expires_at'] > self.clock()}
        if len(self.previews) >= 100: raise ValueError('Too many pending native reviews')
        digest = preview['preview_digest']
        self.previews[digest] = {'grant_id': authority.id, 'recording_id': id, 'revision': binding['revision'],
            'source_revision': binding['source_revision'], 'kind': kind, 'expires_at': self.clock() + min(60, preview.get('expires_in_seconds', 60))}

    def _owned_preview(self, authority, id, binding, digest, kind):
        saved = self.previews.get(digest)
        if (not saved or saved['grant_id'] != authority.id or saved['recording_id'] != id or saved['kind'] != kind
                or saved['expires_at'] <= self.clock() or saved['revision'] != binding['revision']
                or saved['source_revision'] != binding['source_revision']):
            raise NativeReviewConflict('Native review preview expired or changed')
        return saved

    @source_locked
    def context_preview(self, authority, id, data):
        if set(data) != {'revision', 'source_revision', 'source_record', 'selected_observations'}: raise ValueError('Invalid context preview fields')
        _identities(data)
        _, _, binding = self._entry(authority, id, data['revision'], data['source_revision'], 'context')
        result = self.app.integrations.context_preview({'recording_id': id, 'revision': data['revision'],
            'source_record': data['source_record'], 'selected_observations': data['selected_observations']})
        self._remember_preview(authority, id, binding, 'context', result)
        return self._envelope(authority, id, binding, preview=result)

    @source_locked
    def evidence_preview(self, authority, id, data):
        required = {'revision', 'source_revision', 'question', 'episode_ids', 'context_ids', 'include_labels'}
        if not required <= set(data) or set(data) - required - {'transcript_budget_chars', 'context_budget_chars'}: raise ValueError('Invalid evidence preview fields')
        _identities(data)
        _, entry, binding = self._entry(authority, id, data['revision'], data['source_revision'], 'context')
        ids = data['context_ids']
        if not isinstance(ids, list) or len(set(ids)) != len(ids) or len(ids) > 100: raise ValueError('Select distinct context identities')
        available = {value['id']: value for value in self.app.integrations.contexts(id)}
        if not set(ids) <= set(available): raise NativeReadDenied('Context is outside this selected recording')
        result = build_context_preview(entry, self.app.episodes.get(id), question=data['question'],
            episode_ids=data['episode_ids'], include_labels=data['include_labels'], contexts=[available[key] for key in ids],
            profile={'backend': 'none', 'model': '', 'profile_digest': 'native-review-no-inference-v1', 'remote': False},
            transcript_budget_chars=data.get('transcript_budget_chars', 16000), context_budget_chars=data.get('context_budget_chars', 4000))
        return self._envelope(authority, id, binding, preview=result, inference_sent=False)

    def _watch(self):
        if not hasattr(self.app, 'watch_review'): self.app.watch_review = WatchReview(self.app)
        return self.app.watch_review

    @source_locked
    def watch_preview(self, authority, id, data):
        if set(data) != {'revision', 'source_revision', 'binding'}: raise ValueError('Invalid watch preview fields')
        _identities(data)
        _, _, binding = self._entry(authority, id, data['revision'], data['source_revision'], 'watch')
        intent = data['binding']
        if not isinstance(intent, dict) or intent.get('recording_id') != id or intent.get('revision') != data['revision']:
            raise NativeReadDenied('Watch intent is outside the selected source')
        result = self._watch().preview(intent)
        self._remember_preview(authority, id, binding, 'watch', result)
        self.previews[result['preview_digest']]['watch_binding'] = copy.deepcopy(intent)
        return self._envelope(authority, id, binding, preview=result)

    def _operation_public(self, value):
        return {key: value[key] for key in ('request_id', 'recording_id', 'kind', 'state', 'revision', 'source_revision')}

    @source_locked
    def operation(self, authority, request_id):
        self._grant(authority); _request_id(request_id)
        value = self.vault.operations.get(authority.id + ':' + request_id)
        if not value: raise KeyError(request_id)
        return {'scope': self.registry._scope(authority), 'operation': self._operation_public(value)}

    def _mutation_response(self, authority, operation, entry, result, replayed):
        return {'scope': self.registry._scope(authority), 'operation': self._operation_public(operation),
            'recording': {'id': entry['id'], 'revision': entry['revision'], 'source_revision': source_revision(entry)},
            'result': result, 'replayed': replayed}

    @source_locked
    def mutate(self, authority, id, kind, data):
        capabilities = {'corrections': 'corrections', 'tasks': 'tasks', 'episodes': 'context',
                        'context-import': 'context', 'context-delete': 'context', 'watch-confirm': 'watch', 'watch-opened': 'watch'}
        self._grant(authority, capabilities[kind])
        common = {'request_id', 'revision', 'source_revision', 'reviewed'}
        payload = {'corrections': {'changes'}, 'tasks': {'task_id', 'task_revision', 'changes'}, 'episodes': {'document'},
            'context-import': {'preview_digest'}, 'context-delete': {'context_id'}, 'watch-confirm': {'preview_digest', 'action'},
            'watch-opened': {'receipt_id'}}[kind]
        if set(data) != common | payload or data.get('reviewed') is not True: raise ValueError('Review the exact mutation first')
        _identities(data)
        request_id = _request_id(data['request_id']); digest = _digest({'kind': kind, 'recording_id': id, 'data': data})
        key = authority.id + ':' + request_id
        previous = self.vault.operations.get(key)
        if previous:
            if previous['request_digest'] != digest: raise NativeReviewConflict('Request identity was reused with changed arguments')
            if previous['state'] != 'complete': raise NativeReviewUncertain(self._operation_public(previous))
            _, entry, _ = self._entry(authority, id)
            return self._mutation_response(authority, previous, entry, None, True)
        grant, entry, binding = self._entry(authority, id, data['revision'], data['source_revision'], capabilities[kind])
        perform = self._prepare_mutation(authority, id, entry, binding, kind, data)
        if len(self.vault.operations) >= MAX_OPERATIONS: raise ValueError('Native review operation log is full')
        operation = {'request_id': request_id, 'grant_id': authority.id, 'recording_id': id, 'kind': kind,
            'state': 'pending', 'request_digest': digest, 'revision': binding['revision'], 'source_revision': binding['source_revision']}
        self.vault.operations[key] = operation
        try:
            self.registry._save()  # Commit intent before any business write.
            callback = self.store.on_change
            try:
                self.store.on_change = None
                result = perform()
            finally: self.store.on_change = callback
            current = self.store.get(id)
            if not current: raise NativeReadDenied('Mutation source disappeared')
            new_binding = self.registry._binding(current)
            if new_binding != binding:
                grant['recordings'][id] = new_binding
                self.registry._save()  # Acting grant advances before source callbacks.
                if callback: callback(e.light(current))
            operation.update(state='complete', revision=new_binding['revision'], source_revision=new_binding['source_revision'])
            if kind == 'watch-confirm' and data['action'] == 'open':
                operation.update(receipt_id=result['receipt']['id'],
                    watch_binding=copy.deepcopy(self.previews[data['preview_digest']]['watch_binding']))
            self.registry._save()
            return self._mutation_response(authority, operation, current, result, False)
        except Exception as error:
            operation['state'] = 'uncertain'
            try: self.registry._save()
            except Exception: pass  # RAM denial remains; restart treats pending as uncertain.
            raise NativeReviewUncertain(self._operation_public(operation)) from error

    def _prepare_mutation(self, authority, id, entry, binding, kind, data):
        if kind == 'corrections':
            from .server import correction_segments
            changes = data['changes']
            if not isinstance(changes, dict) or not changes or not set(changes) <= {'segments', 'title', 'summary'}:
                raise ValueError('Invalid correction fields')
            fields = {}
            if 'segments' in changes:
                segments = correction_segments(changes['segments'], entry.get('duration_s') or 0)
                timeline = {key: entry.get('transcript', {}).get(key) for key in ('audio_timeline', 'decoder_version') if entry.get('transcript', {}).get(key)}
                fields.update(transcript={'language': 'edited', 'segments': segments, **timeline}, summary_stale=True)
            for key, maximum in (('title', 1000), ('summary', 128 * 1024)):
                if key in changes:
                    if not isinstance(changes[key], str) or len(changes[key].encode()) > maximum: raise ValueError('Correction text exceeds its bound')
                    fields[key] = changes[key]
            summary = fields.pop('summary', None) if 'summary' in changes else None
            def correct():
                self.store.gen[id] = self.store.gen.get(id, 0) + 1
                # A transcript commit assigns a new source epoch. A manual
                # summary supplied alongside it must cite that resulting source.
                if fields and not self.store.update(id, status='done', **fields): raise NativeReviewConflict('Correction source changed')
                if 'summary' in changes:
                    if not self.store.update(id, status='done', summary=summary, summary_method='owner-edited',
                            summary_inference=None, summary_source_revision=source_revision(self.store.get(id)), summary_stale=False):
                        raise NativeReviewConflict('Correction source changed')
                return {'changed_fields': sorted(changes), 'summary_stale': bool(self.store.get(id).get('summary_stale'))}
            return correct
        if kind == 'tasks':
            task = self.app.index.task_record(data['task_id'])
            if not task or task['entry_id'] != id: raise NativeReadDenied('Task is outside this selected source')
            if data['task_revision'] != _digest(task): raise NativeReviewConflict('Task changed; reload it')
            changes = data['changes']
            if not isinstance(changes, dict) or set(changes) not in ({'dismissed'}, {'text', 'approved', 'due'}): raise ValueError('Invalid task review fields')
            if 'dismissed' in changes:
                if type(changes['dismissed']) is not bool: raise ValueError('Choose explicit dismissal')
            else:
                if (not isinstance(changes['text'], str) or not changes['text'].strip() or len(changes['text'].strip()) > 2000
                        or type(changes['approved']) is not bool or changes['due'] is not None and not isinstance(changes['due'], str)):
                    raise ValueError('Invalid task draft')
                if changes['due']:
                    if datetime.fromisoformat(changes['due'].replace('Z', '+00:00')).tzinfo is None:
                        raise ValueError('Due time must include a timezone')
            def review_task():
                self.app.index.sync(entry)
                if 'dismissed' in changes: self.app.index.dismiss(task['id'], changes['dismissed'])
                else: self.app.index.review(task['id'], changes['text'], changes['approved'], changes['due'], entry['revision'])
                return self._task(self.app.index.task_record(task['id']), entry)
            return review_task
        if kind == 'episodes':
            from .episodes import _ready, _number, _text, _ranges
            document = data['document']
            if not isinstance(document, dict) or document.get('source_revision') != binding['source_revision']:
                raise NativeReviewConflict('Episode source changed')
            current = self.app.episodes.get(id)
            if document.get('expected_revision') != current['revision']: raise NativeReviewConflict('Episode document changed')
            if (set(document) - {'source_revision', 'expected_revision', 'trip_label', 'episodes', 'reviewed_source'}
                    or 'reviewed_source' in document and type(document['reviewed_source']) is not bool):
                raise ValueError('Invalid episode document')
            _ready(entry)
            if current['stale'] and document.get('reviewed_source') is not True: raise NativeReviewConflict('Review changed episode source')
            _text(document.get('trip_label', ''), 160, 'trip label')
            _ranges(document.get('episodes', []), _number(entry.get('duration_s')))
            return lambda: self._episode_payload(self.app.episodes.save(id, document))
        if kind in ('context-import', 'watch-confirm'):
            preview_kind = 'context' if kind == 'context-import' else 'watch'
            self._owned_preview(authority, id, binding, data['preview_digest'], preview_kind)
            if kind == 'context-import': return lambda: self._context_payload(self.app.integrations.context_import({'preview_digest': data['preview_digest'], 'reviewed': True}))
            if data['action'] not in ('open', 'bookmark'): raise ValueError('Choose a watch action')
            return lambda: self._watch().confirm({'preview_digest': data['preview_digest'], 'action': data['action'], 'reviewed': True})
        if kind == 'context-delete':
            identities = {value['id'] for value in self.app.integrations.contexts(id)}
            if data['context_id'] not in identities: raise NativeReadDenied('Context is outside this selected source')
            def delete():
                self.app.integrations.delete_context(data['context_id'])
                return {'deleted': data['context_id']}
            return delete
        if kind == 'watch-opened':
            if not _uuid(data['receipt_id']): raise ValueError('Invalid handoff receipt')
            prepared = next((op for op in self.vault.operations.values()
                if op['grant_id'] == authority.id and op['recording_id'] == id and op['kind'] == 'watch-confirm'
                and op['state'] == 'complete' and op.get('receipt_id') == data['receipt_id']
                and op['revision'] == binding['revision'] and op['source_revision'] == binding['source_revision']), None)
            if not prepared: raise NativeReadDenied('Handoff was not prepared by this reviewer')
            # Reuse the original selected-share/timestamp checks, even after a
            # restart. A still-current reviewer cannot revive a revoked share.
            self._watch()._source(prepared['watch_binding'])
            receipt = self.app.integrations.receipt(data['receipt_id'])
            if receipt.get('kind') != 'handoff' or receipt.get('recording_id') != id or receipt.get('revision') != binding['revision']:
                raise NativeReadDenied('Handoff is outside this selected source')
            return lambda: self.app.integrations.opened(data['receipt_id'], binding['revision'])
        raise ValueError('Unsupported review mutation')


def _token(headers):
    value = headers.get('authorization', '')
    return value[7:] if value.startswith('Bearer ') else ''


def route_native_review(app, method, target, headers, body, *, listener='local', review_request=NativeReviewRequest):
    """Related routes terminate here; native calls run on the supplied worker."""
    path = urlsplit(target).path
    owner = path == OWNER_PREFIX or path.startswith(OWNER_PREFIX + '/')
    native = path == REVIEW_PREFIX or path.startswith(REVIEW_PREFIX + '/')
    if not owner and not native: return None
    if (not app.host_ok(headers, listener) or listener == 'ingress' and not app.transport.remote_route(method, path)
            or not app.transport.browser_mutation_ok(headers, method, path, listener)):
        return _json(403, {'error': 'Configured origin required', 'code': 'native_review_origin_denied'})
    reviewers = app.native_reviewers
    def run():
        authority = None
        try:
            if len(body) > 512 * 1024: raise ValueError('Native review request exceeds its bound')
            data = json.loads(body) if body else {}
            if not isinstance(data, dict): raise ValueError('Expected a review object')
            query = parse_qs(urlsplit(target).query, keep_blank_values=True, max_num_fields=8)
            if owner:
                if not app.authorized(headers): return _json(401, {'error': 'Owner enrollment required', 'code': 'native_review_owner_required'})
                if path == OWNER_PREFIX and method == 'GET':
                    q = _query(query, {'cursor', 'limit'})
                    return _json(200, reviewers.list_page(q.get('cursor'), int(q.get('limit', '25'))))
                if query: raise ValueError('Only owner list accepts a query')
                if path == OWNER_PREFIX + '/preview' and method == 'POST': return _json(200, reviewers.preview(data))
                if path == OWNER_PREFIX and method == 'POST': return _json(200, reviewers.create(data))
                id = path[len(OWNER_PREFIX) + 1:]
                if _uuid(id):
                    if method == 'GET': return _json(200, {'reader': reviewers.inspect(id)})
                    if method == 'DELETE': return _json(200, reviewers.revoke(id))
                return _json(405, {'error': 'Unsupported reviewer management operation', 'code': 'native_review_method_denied'})
            authority = reviewers.authenticate(_token(headers))
            if path == REVIEW_PREFIX + '/catalog' and method == 'GET':
                if body: raise ValueError('GET does not accept a body')
                q = _query(query, {'cursor', 'limit'})
                return _json(200, reviewers.catalog(authority, q.get('cursor'), int(q.get('limit', '25'))))
            operation = re.fullmatch(re.escape(REVIEW_PREFIX) + r'/operations/([0-9a-f-]{36})', path)
            if operation and method == 'GET':
                if query or body: raise ValueError('Operation status takes no body or query')
                return _json(200, reviewers.operation(authority, operation[1]))
            match = re.fullmatch(re.escape(REVIEW_PREFIX) + r'/recordings/([A-Za-z0-9_-]{1,64})(?:/(.*))?', path)
            if not match: return _json(404, {'error': 'Review route unavailable', 'code': 'native_review_route_denied'})
            id, action = match.groups()
            if method == 'GET':
                if body: raise ValueError('GET does not accept a body')
                q = _query(query, {'revision', 'source_revision', 'cursor', 'limit', 'kind'})
                revision = q.get('revision', ''); source = q.get('source_revision', '')
                if not HASH.fullmatch(revision): raise ValueError('Choose the current recording revision')
                if action is None: return _json(200, reviewers.detail(authority, id, revision))
                if action == 'transcript': return _json(200, reviewers.transcript(authority, id, revision, int(q.get('cursor', '0')), int(q.get('limit', '100'))))
                if not HASH.fullmatch(source): raise ValueError('Choose the current source revision')
                cursor, limit = int(q.get('cursor', '0')), int(q.get('limit', '25'))
                if action == 'tasks': return _json(200, reviewers.tasks(authority, id, revision, source, cursor, limit))
                if action == 'history': return _json(200, reviewers.history(authority, id, revision, source, q.get('kind'), cursor, limit))
                if action and re.fullmatch(r'history/[0-9a-f-]{36}', action): return _json(200, reviewers.history_version(authority, id, revision, source, action.split('/')[1]))
                if action == 'episodes': return _json(200, reviewers.episodes(authority, id, revision, source))
                if action == 'contexts': return _json(200, reviewers.contexts(authority, id, revision, source, cursor, limit))
            if query: raise ValueError('Review writes take source identities in their body')
            if method == 'POST':
                if action == 'context/preview': return _json(200, reviewers.context_preview(authority, id, data))
                if action == 'evidence-preview': return _json(200, reviewers.evidence_preview(authority, id, data))
                if action == 'watch/preview': return _json(200, reviewers.watch_preview(authority, id, data))
                kinds = {'corrections': 'corrections', 'episodes': 'episodes', 'contexts': 'context-import',
                    'watch/confirm': 'watch-confirm', 'watch/opened': 'watch-opened'}
                if action in kinds: return _json(200, reviewers.mutate(authority, id, kinds[action], data))
                if action and re.fullmatch(r'tasks/[A-Za-z0-9_-]{1,128}', action):
                    if 'task_id' in data: raise ValueError('Task identity belongs in the path')
                    return _json(200, reviewers.mutate(authority, id, 'tasks', dict(data, task_id=action.split('/')[1])))
            if method == 'DELETE' and action and re.fullmatch(r'contexts/[0-9a-f]{64}', action):
                if 'context_id' in data: raise ValueError('Context identity belongs in the path')
                return _json(200, reviewers.mutate(authority, id, 'context-delete', dict(data, context_id=action.split('/')[1])))
            return _json(405, {'error': 'Unsupported review operation', 'code': 'native_review_method_denied'})
        except NativeReviewUncertain as error:
            return _json(409, {'error': 'Mutation outcome needs reconciliation; do not automatically retry',
                'code': 'native_review_uncertain', **({'operation': error.operation} if error.operation else {})})
        except NativeReadDenied:
            code = 'native_review_unavailable'
            if authority is not None:
                with reviewers.store.lock:
                    try: reviewers._grant(authority)
                    except NativeReadDenied: pass
                    else: code = 'native_review_source_unavailable'
            return _json(403, {'error': 'Selected review authority or source unavailable', 'code': code})
        except (NativeReadChanged, NativeReviewConflict, PermissionError):
            return _json(409, {'error': 'Review the current source again', 'code': 'native_review_conflict'})
        except KeyError: return _json(404, {'error': 'Selected review object unavailable', 'code': 'native_review_missing'})
        except (ValueError, TypeError, OverflowError): return _json(400, {'error': 'Invalid native review request', 'code': 'native_review_invalid_request'})
    return review_request(run)
