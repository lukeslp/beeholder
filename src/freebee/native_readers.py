"""Explicit selected-recording native readers, separate from owners, collectors and shares.

No enrollment occurs on a read. No owner route is delegated on a reader's behalf.
The surrounding HTTP adapter supplies listener checks and its background stream
request factory; this router repeats listener checks when used independently.
"""
from __future__ import annotations

import base64
import copy
from dataclasses import dataclass, replace
import hashlib
import hmac
import json
import math
import re
import secrets
import time
import uuid
from urllib.parse import parse_qs, quote, urlsplit

from .audio import SAMPLE_RATE
from .sharing import source_locked
from .storage import revision, source_revision
from .transport import valid_grant_origin
from .upstream import receiver as r
from .vault import CorruptVault

FIELDS = frozenset({'title', 'summary', 'transcript'})
ID = re.compile(r'[A-Za-z0-9_-]{1,64}')
HASH = re.compile(r'[0-9a-f]{64}')
OWNER_PREFIX = '/freebee/api/native-readers'
READ_PREFIX = '/freebee/native/v1'
MAX_PREVIEWS = 100
MAX_READERS = 256
MAX_RECORDINGS = 100
MAX_JSON_BYTES = 512 * 1024


class NativeReadDenied(PermissionError):
    """Credential, selected source, expiry or revocation is unavailable."""


class NativeReadChanged(ValueError):
    """A reviewed source or representation changed; refresh explicitly."""


@dataclass(frozen=True)
class NativeReadAuthority:
    id: str
    epoch: str
    token_hash: str


@dataclass(frozen=True)
class NativeAudioRequest:
    """Default wrapper; server integration passes AudioStreamRequest instead."""
    build: object


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def _integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('Invalid ' + name)
    return value


def _number(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


class NativeReaders:
    def __init__(self, vault, store, playback, *, base_url, clock=time.time):
        self.vault, self.store, self.playback, self.clock = vault, store, playback, clock
        self.base_url = valid_grant_origin(base_url)
        saved = vault.read_json('native-readers', {'version': 1, 'readers': {}})
        if not isinstance(saved, dict) or saved.get('version') != 1 or not isinstance(saved.get('readers'), dict):
            raise CorruptVault('Invalid native reader registry')
        self.readers = saved['readers']
        self.previews = {}
        self._source_revisions = {}
        self._pending_save = False
        self._validate_saved()

    def _validate_saved(self):
        if len(self.readers) > MAX_READERS:
            raise CorruptVault('Native reader registry exceeds its bound')
        try:
            def check(condition):
                if not condition:
                    raise ValueError('Invalid registry field')
            for key, grant in self.readers.items():
                check(_uuid(key) and grant['id'] == key and _uuid(grant['epoch']))
                check(HASH.fullmatch(grant['token_hash']) and type(grant['revoked']) is bool)
                check(valid_grant_origin(grant['base_url']) == grant['base_url'])
                check(type(grant['audio']) is bool and isinstance(grant['fields'], list))
                check(set(grant['fields']) <= FIELDS and len(set(grant['fields'])) == len(grant['fields']))
                check(isinstance(grant['label'], str) and 1 <= len(grant['label']) <= 100)
                check(HASH.fullmatch(grant['request_id']) and HASH.fullmatch(grant['preview_digest']))
                check(_number(grant['created_at']) is not None and _number(grant['expires_at']) is not None)
                check(isinstance(grant['recordings'], dict) and len(grant['recordings']) <= MAX_RECORDINGS)
                for id, binding in grant['recordings'].items():
                    check(ID.fullmatch(id) and HASH.fullmatch(binding['revision']) and HASH.fullmatch(binding['source_revision']))
                    check(binding['audio_binding'] is None or HASH.fullmatch(binding['audio_binding']))
        except (KeyError, TypeError, ValueError):
            raise CorruptVault('Invalid native reader registry') from None

    def _save(self):
        self._pending_save = True
        self.vault.write_json('native-readers', {'version': 1, 'readers': self.readers})
        self._pending_save = False

    def _flush(self):
        if self._pending_save:
            self._save()

    def _audio_binding(self, id):
        try:
            # Preview/catalog never opens or scans a journal and never prepares
            # PCM. Existing indexed finality (or its committed catalog flag) and
            # one stat establish a private binding; authenticated decode follows
            # only an explicit manifest/download request.
            entry = self.store.entries.get(id)
            if not entry or self.store.is_deleted(id) or self.store.is_audio_expired(id):
                return None
            indexed = self.vault.journals.get(id)
            if not (indexed.finalized if indexed is not None else entry.get('durable_finalized') is True):
                return None
            path = self.vault.path('audio/' + id)
            stat = path.stat()
            if not path.is_file():
                return None
            return _digest({'generation': self.store.gen.get(id), 'size': stat.st_size,
                            'inode': stat.st_ino, 'device': stat.st_dev,
                            'mtime_ns': stat.st_mtime_ns, 'ctime_ns': stat.st_ctime_ns})
        except OSError:
            return None

    def _binding(self, entry):
        return {'revision': self._revision(entry), 'source_revision': self._source_revision(entry),
                'audio_binding': self._audio_binding(entry['id'])}

    def _revision(self, entry):
        value = entry.get('revision')
        return value if isinstance(value, str) and HASH.fullmatch(value) else revision(entry)

    def _source_revision(self, entry):
        # Store owns revision/epoch updates. Avoid copying/hashing a multi-hour
        # transcript again on every 64KiB audio authorization check.
        current = self._revision(entry)
        cached = self._source_revisions.get(entry['id'])
        if cached is None or cached[0] != current:
            if len(self._source_revisions) >= MAX_READERS * MAX_RECORDINGS:
                self._source_revisions.clear()
            cached = (current, source_revision(entry))
            self._source_revisions[entry['id']] = cached
        return cached[1]

    def _selection(self, data):
        if not isinstance(data, dict) or set(data) != {'recording_ids', 'fields', 'audio', 'expires_in_seconds', 'label'}:
            raise ValueError('Select recordings, fields, audio, expiry and label explicitly')
        ids, fields = data['recording_ids'], data['fields']
        if (not isinstance(ids, list) or not 1 <= len(ids) <= MAX_RECORDINGS
                or any(not isinstance(id, str) or not ID.fullmatch(id) for id in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('Select existing recordings explicitly')
        if (not isinstance(fields, list) or any(not isinstance(field, str) for field in fields)
                or len(set(fields)) != len(fields) or not set(fields) <= FIELDS):
            raise ValueError('Invalid native read fields')
        if type(data['audio']) is not bool or not fields and not data['audio']:
            raise ValueError('Choose text fields or audio explicitly')
        seconds = _integer(data['expires_in_seconds'], 60, 2592000, 'native read expiry')
        label = data['label']
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 100 or any(ord(c) < 32 for c in label):
            raise ValueError('Choose a short native reader label')
        return {'recording_ids': sorted(ids), 'fields': sorted(fields), 'audio': data['audio'],
                'expires_in_seconds': seconds, 'label': label.strip()}

    @source_locked
    def preview(self, data):
        self._flush()
        selection = self._selection(data)
        self.previews = {key: value for key, value in self.previews.items() if value['preview_expires_at'] > self.clock()}
        if len(self.previews) >= MAX_PREVIEWS:
            raise ValueError('Too many pending native reader reviews')
        recordings, bindings = [], {}
        for id in selection['recording_ids']:
            entry = self.store.entries.get(id)
            if not entry or entry.get('status') == 'recording':
                raise ValueError('Choose existing saved recordings')
            binding = self._binding(entry)
            bindings[id] = binding
            row = {'id': id, 'revision': binding['revision'], 'source_revision': binding['source_revision'],
                   'started_at': _number(entry.get('started_at')), 'duration_s': _number(entry.get('duration_s')),
                   'audio_available': binding['audio_binding'] is not None}
            if 'title' in selection['fields']:
                row['title'] = str(entry.get('title') or '')[:1000]
            recordings.append(row)
        now = self.clock()
        scope = dict(selection, base_url=self.base_url, expires_at=now + selection['expires_in_seconds'], recordings=recordings)
        receipt = dict(scope, preview_digest=_digest({'scope': scope, 'bindings': bindings}))
        handle = secrets.token_hex(32)
        self.previews[handle] = {'receipt': receipt, 'bindings': bindings, 'preview_expires_at': now + 60,
                                 'reader_id': None}
        return dict(copy.deepcopy(receipt), preview_id=handle, preview_expires_in_seconds=60)

    @source_locked
    def create(self, data):
        self._flush()
        if (not isinstance(data, dict) or set(data) != {'preview_id', 'preview_digest', 'reviewed'}
                or data['reviewed'] is not True):
            raise ValueError('Review the exact native read enrollment first')
        handle = data['preview_id']
        if not isinstance(handle, str) or not HASH.fullmatch(handle) or not isinstance(data['preview_digest'], str) or not HASH.fullmatch(data['preview_digest']):
            raise ValueError('Invalid native read review')
        for grant in self.readers.values():
            if grant['request_id'] == handle:
                if not hmac.compare_digest(grant['preview_digest'], data['preview_digest']):
                    raise NativeReadChanged('Native read creation receipt changed')
                return {'reader': self._public(grant), 'credential': None, 'credential_already_issued': True}
        pending = self.previews.get(handle)
        if (not pending or pending['preview_expires_at'] <= self.clock()
                or data['preview_digest'] != pending['receipt']['preview_digest']):
            raise NativeReadChanged('Native read preview expired or changed')
        if pending['reader_id']:
            return {'reader': self.inspect(pending['reader_id']), 'credential': None, 'credential_already_issued': True}
        scope = pending['receipt']
        for id, binding in pending['bindings'].items():
            entry = self.store.entries.get(id)
            if not entry or entry.get('status') == 'recording' or self._binding(entry) != binding:
                raise NativeReadChanged('Selected recording changed; preview again')
        if len(self.readers) >= MAX_READERS:
            raise ValueError('Native reader registry reached its bound')
        id, epoch, token = str(uuid.uuid4()), str(uuid.uuid4()), secrets.token_urlsafe(32)
        grant = {'id': id, 'epoch': epoch, 'base_url': self.base_url, 'label': scope['label'],
                 'fields': scope['fields'], 'audio': scope['audio'], 'created_at': self.clock(),
                 'expires_at': scope['expires_at'], 'revoked': False, 'recordings': copy.deepcopy(pending['bindings']),
                 'request_id': handle, 'preview_digest': data['preview_digest'],
                 'token_hash': hashlib.sha256(token.encode()).hexdigest()}
        if not self.vault.injected:
            from .vault import enroll_secret
            enroll_secret(token)
        candidate = dict(self.readers, **{id: grant})
        # Never leave an uncommitted new credential active in this process.
        self.vault.write_json('native-readers', {'version': 1, 'readers': candidate})
        self.readers = candidate
        pending['reader_id'] = id
        credential = {'version': 1, 'kind': 'beeholder-native-reader', 'id': id, 'epoch': epoch, 'token': token,
                      'base_url': self.base_url, 'expires_at': grant['expires_at'],
                      'fields': list(grant['fields']), 'audio': grant['audio']}
        return {'reader': self._public(grant), 'credential': credential}

    def _public(self, grant):
        return {key: copy.deepcopy(grant[key]) for key in ('id', 'epoch', 'base_url', 'label', 'fields', 'audio',
                                                          'created_at', 'expires_at', 'revoked', 'request_id')} | {
            'recording_ids': sorted(grant['recordings']),
            'active': not grant['revoked'] and grant['expires_at'] > self.clock() and bool(grant['recordings'])}

    @source_locked
    def list(self):
        self._flush()
        return [self._public(grant) for grant in self.readers.values()]

    @source_locked
    def list_page(self, cursor=None, limit=25):
        """Owner metadata only, bounded before projecting/serializing any rows."""
        self._flush()
        limit = _integer(limit, 1, 25, 'owner reader page limit')
        ids = sorted(self.readers)
        identity = _digest(ids)
        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str) or not 1 <= len(cursor) <= 1024:
                raise ValueError('Invalid owner reader cursor')
            try:
                decoded = json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
                if (not isinstance(decoded, dict) or set(decoded) != {'version', 'ids', 'offset'}
                        or type(decoded['version']) is not int or decoded['version'] != 1 or decoded['ids'] != identity):
                    raise ValueError()
                offset = _integer(decoded['offset'], 0, len(ids), 'owner reader cursor')
            except (ValueError, TypeError, KeyError, UnicodeError):
                raise NativeReadChanged('Enrollment list changed; refresh owner metadata') from None
        end = min(len(ids), offset + limit)
        next_cursor = None
        if end < len(ids):
            next_cursor = base64.urlsafe_b64encode(json.dumps({'version': 1, 'ids': identity, 'offset': end},
                separators=(',', ':')).encode()).decode().rstrip('=')
        return {'readers': [self._public(self.readers[id]) for id in ids[offset:end]], 'next_cursor': next_cursor}

    @source_locked
    def inspect(self, id):
        self._flush()
        if id not in self.readers:
            raise KeyError(id)
        return self._public(self.readers[id])

    @source_locked
    def revoke(self, id):
        if id not in self.readers:
            raise KeyError(id)
        grant = self.readers[id]
        grant['revoked'] = True
        grant['recordings'] = {}
        self._save()  # On failure RAM remains denied and later calls retry the commit.
        return {'id': id, 'revoked': True}

    @source_locked
    def source_changed(self, id):
        self._flush()
        entry = self.store.entries.get(id)
        current = self._binding(entry) if entry else None
        changed = False
        for grant in self.readers.values():
            binding = grant['recordings'].get(id)
            if binding and (not current or binding['revision'] != current['revision']
                            or binding['source_revision'] != current['source_revision']):
                grant['recordings'].pop(id)
                if not grant['recordings']:
                    grant['revoked'] = True
                changed = True
        if changed:
            self._save()

    @source_locked
    def authenticate(self, token):
        self._flush()
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,256}', token):
            raise NativeReadDenied('Native read enrollment unavailable')
        digest = hashlib.sha256(token.encode()).hexdigest()
        for grant in self.readers.values():
            if hmac.compare_digest(digest, grant['token_hash']):
                authority = NativeReadAuthority(grant['id'], grant['epoch'], digest)
                self._grant(authority)
                return authority
        raise NativeReadDenied('Native read enrollment unavailable')

    def _grant(self, authority):
        self._flush()
        grant = self.readers.get(authority.id)
        if (not grant or grant['epoch'] != authority.epoch or grant['base_url'] != self.base_url
                or not hmac.compare_digest(grant['token_hash'], authority.token_hash)
                or grant['revoked'] or grant['expires_at'] <= self.clock()):
            raise NativeReadDenied('Native read enrollment expired or revoked')
        return grant

    def _entry(self, authority, id, expected_revision=None, *, audio=False):
        grant = self._grant(authority)
        binding = grant['recordings'].get(id)
        entry = self.store.entries.get(id) if binding else None
        if (not entry or self.store.is_deleted(id) or entry.get('status') == 'recording'
                or self._revision(entry) != binding['revision'] or self._source_revision(entry) != binding['source_revision']):
            raise NativeReadDenied('Selected recording is unavailable or changed')
        if expected_revision is not None and expected_revision != binding['revision']:
            raise NativeReadChanged('Recording revision changed; refresh the selected source')
        if audio and (not grant['audio'] or binding['audio_binding'] is None
                      or self._audio_binding(id) != binding['audio_binding']):
            raise NativeReadDenied('Selected recording audio is unavailable')
        return grant, entry, binding

    def _scope(self, authority):
        return {'id': authority.id, 'epoch': authority.epoch}

    def _row(self, grant, entry, binding):
        transcript = entry.get('transcript')
        segments = transcript.get('segments', []) if isinstance(transcript, dict) else []
        status = entry.get('status') if entry.get('status') in {'recording', 'queued', 'transcribing', 'diarizing', 'summarizing', 'done', 'error'} else 'unknown'
        result = {'id': entry['id'], 'revision': binding['revision'], 'source_revision': binding['source_revision'],
                  'started_at': _number(entry.get('started_at')), 'duration_s': _number(entry.get('duration_s')),
                  'status': status, 'audio_available': bool(grant['audio'] and binding['audio_binding'] is not None
                                                          and self._audio_binding(entry['id']) == binding['audio_binding'])}
        if 'title' in grant['fields']:
            result['title'] = str(entry.get('title') or '')[:1000]
        if 'transcript' in grant['fields']:
            result['transcript_state'] = ('ready' if segments else 'no_speech' if isinstance(transcript, dict)
                                          else 'failed' if status == 'error' else 'running' if status in {'transcribing', 'diarizing'}
                                          else 'waiting' if status == 'queued' else 'unavailable')
        if 'summary' in grant['fields']:
            result['summary_state'] = ('stale' if entry.get('summary_stale') else 'ready' if entry.get('summary')
                                       else 'running' if status == 'summarizing' else 'unavailable')
            result['summary_stale'] = bool(entry.get('summary_stale'))
        return result

    @source_locked
    def catalog(self, authority, cursor=None, limit=50):
        grant = self._grant(authority)
        limit = _integer(limit, 1, 100, 'catalog limit')
        # Fixed selected set: no future records, owner-wide search or mutable global cursor.
        rows = []
        for id in sorted(grant['recordings']):
            try:
                _, entry, binding = self._entry(authority, id)
            except NativeReadDenied:
                continue
            rows.append(self._row(grant, entry, binding))
        ids = [row['id'] for row in rows]
        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str) or len(cursor) > 1024:
                raise ValueError('Invalid native catalog cursor')
            try:
                decoded = json.loads(base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)))
                if set(decoded) != {'scope', 'epoch', 'ids', 'offset'} or decoded['scope'] != authority.id or decoded['epoch'] != authority.epoch or decoded['ids'] != _digest(ids):
                    raise ValueError()
                offset = _integer(decoded['offset'], 0, len(rows), 'catalog cursor')
            except (ValueError, TypeError, KeyError, UnicodeError):
                raise NativeReadChanged('Catalog changed; refresh selected recordings') from None
        end = min(len(rows), offset + limit)
        next_cursor = None
        if end < len(rows):
            next_cursor = base64.urlsafe_b64encode(json.dumps({'scope': authority.id, 'epoch': authority.epoch,
                'ids': _digest(ids), 'offset': end}, separators=(',', ':')).encode()).decode().rstrip('=')
        return {'scope': self._scope(authority), 'recordings': rows[offset:end], 'next_cursor': next_cursor}

    @source_locked
    def detail(self, authority, id, expected_revision):
        grant, entry, binding = self._entry(authority, id, expected_revision)
        row = self._row(grant, entry, binding)
        if 'summary' in grant['fields']:
            summary = str(entry.get('summary') or '')
            if len(summary.encode()) > 128 * 1024:
                raise ValueError('Summary exceeds the native detail limit')
            row.update(summary=summary, summary_method=entry.get('summary_method') if entry.get('summary_method') in {'extractive', 'inference-model'} else 'unknown',
                       summary_source_revision=entry.get('summary_source_revision'))
        if 'transcript' in grant['fields']:
            transcript = entry.get('transcript') or {}
            row['transcript'] = {'segment_count': len(transcript.get('segments', [])),
                                 **{key: transcript[key] for key in ('language', 'audio_timeline', 'decoder_version')
                                    if isinstance(transcript.get(key), str) and len(transcript[key]) <= 256}}
        return {'scope': self._scope(authority), 'recording': row}

    @source_locked
    def transcript(self, authority, id, expected_revision, cursor=0, limit=100):
        grant, entry, binding = self._entry(authority, id, expected_revision)
        if 'transcript' not in grant['fields']:
            raise NativeReadDenied('Transcript is outside this enrollment')
        source = (entry.get('transcript') or {}).get('segments', [])
        cursor = _integer(cursor, 0, len(source), 'transcript cursor')
        limit = _integer(limit, 1, 100, 'transcript limit')
        rows, size, next_index = [], 0, cursor
        for segment in source[cursor:cursor + limit]:
            row = {key: segment[key] for key in ('start', 'end', 'text', 'speaker') if key in segment}
            encoded = json.dumps(row, ensure_ascii=False, allow_nan=False).encode()
            if len(encoded) > 128 * 1024:
                raise ValueError('Transcript segment exceeds the native read limit')
            if size + len(encoded) > 256 * 1024:
                break
            rows.append(row); size += len(encoded); next_index += 1
        return {'scope': self._scope(authority), 'recording_id': id, 'revision': binding['revision'],
                'source_revision': binding['source_revision'], 'segments': rows,
                'next_cursor': next_index if next_index < len(source) else None}

    def _audio_authorize(self, authority, id, expected_revision):
        def check():
            with self.store.lock:
                self._entry(authority, id, expected_revision, audio=True)
        check()
        return check

    def audio_manifest(self, authority, id, expected_revision):
        authorize = self._audio_authorize(authority, id, expected_revision)
        manifest = self.playback.ensure(id, authorize, verify=False)
        authorize()
        audio_source = _digest({key: manifest[key] for key in ('raw_sha256', 'decoder_version', 'format', 'total_samples', 'info')})
        info = {key: manifest['info'][key] for key in ('complete_frames', 'decoded_frames', 'skipped_packets',
            'resync_discarded_bytes', 'partial_tail_bytes', 'duration_seconds', 'decoded_duration_seconds',
            'undecodable_duration_seconds', 'gaps', 'gap_details_truncated', 'unknown_loss', 'timeline') if key in manifest['info']}
        with self.store.lock:
            _, _, binding = self._entry(authority, id, expected_revision, audio=True)
            result = {'scope': self._scope(authority), 'recording_id': id, 'revision': binding['revision'],
                'source_revision': binding['source_revision'], 'audio_source': audio_source, 'etag': '"' + audio_source + '"',
                'format': 'wav-pcm-s16le-16000-mono', 'content_type': 'audio/wav',
                'byte_length': 44 + manifest['total_samples'] * 2, 'raw_sha256': manifest['raw_sha256'],
                'wav_sha256': None,
                'decoder_version': manifest['decoder_version'], 'sample_rate': SAMPLE_RATE, 'channels': 1,
                'total_samples': manifest['total_samples'], 'duration_ms': manifest['total_samples'] * 1000 // SAMPLE_RATE,
                'info': info}
        result['download_path'] = READ_PREFIX + '/recordings/' + quote(id, safe='') + '/playback.wav?revision=' + expected_revision + '&audio_source=' + audio_source
        return result

    def wav_response(self, authority, id, expected_revision, audio_source, range_header=None, if_match=None):
        if range_header is not None and if_match is None:
            raise ValueError('Audio range requires the exact If-Match representation')
        descriptor = self.audio_manifest(authority, id, expected_revision)
        if descriptor['audio_source'] != audio_source or if_match is not None and if_match != descriptor['etag']:
            raise NativeReadChanged('Audio representation changed; request its manifest again')
        authorize = self._audio_authorize(authority, id, expected_revision)
        response = self.playback.wav_response(id, range_header, authorize=authorize)
        headers = dict(response.headers, ETag=descriptor['etag'], **{
            'X-Freebee-Scope': authority.id, 'X-Freebee-Scope-Epoch': authority.epoch,
            'X-Freebee-Recording': id, 'X-Freebee-Revision': expected_revision, 'X-Freebee-Audio-Source': audio_source})
        return replace(response, headers=headers)


def _json(status, value):
    response = r.json_response(status, value)
    if len(response.body) > MAX_JSON_BYTES:
        raise ValueError('Native reader response exceeds its bound')
    response.headers.update({'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
    return response


def _query(query, allowed):
    if not set(query) <= allowed or any(len(values) != 1 for values in query.values()):
        raise ValueError('Invalid native reader query')
    return {key: values[0] for key, values in query.items()}


def route_native_readers(app, method, target, headers, body, *, listener='local', audio_request=NativeAudioRequest):
    """Return None only for unrelated paths; every related unsupported route is denied."""
    path = urlsplit(target).path
    owner = path == OWNER_PREFIX or path.startswith(OWNER_PREFIX + '/')
    native = path == READ_PREFIX or path.startswith(READ_PREFIX + '/')
    if not owner and not native:
        return None
    if (not app.host_ok(headers, listener) or listener == 'ingress' and not app.transport.remote_route(method, path)
            or not app.transport.browser_mutation_ok(headers, method, path, listener)):
        return _json(403, {'error': 'Configured origin required', 'code': 'native_origin_denied'})
    readers = app.native_readers
    authority = None
    try:
        query = parse_qs(urlsplit(target).query, keep_blank_values=True, max_num_fields=8)
        if owner:
            if not app.authorized(headers):
                return _json(401, {'error': 'Owner enrollment required', 'code': 'native_owner_required'})
            if len(body) > 16384:
                raise ValueError('Native enrollment request exceeds its bound')
            data = json.loads(body) if body else {}
            if not isinstance(data, dict):
                raise ValueError('Invalid native reader owner request')
            if path == OWNER_PREFIX and method == 'GET':
                values = _query(query, {'cursor', 'limit'})
                return _json(200, readers.list_page(values.get('cursor'), int(values.get('limit', '25'))))
            if query:
                raise ValueError('Only owner reader-list GET accepts a query')
            if path == OWNER_PREFIX + '/preview' and method == 'POST':
                return _json(200, readers.preview(data))
            if path == OWNER_PREFIX:
                if method == 'POST':
                    return _json(200, readers.create(data))
            else:
                id = path[len(OWNER_PREFIX) + 1:]
                if _uuid(id):
                    if method == 'GET':
                        return _json(200, {'reader': readers.inspect(id)})
                    if method == 'DELETE':
                        return _json(200, readers.revoke(id))
            return _json(405, {'error': 'Unsupported enrollment operation', 'code': 'native_method_denied'})
        if method not in ('GET', 'HEAD') or body:
            return _json(405, {'error': 'Native enrollment is read-only', 'code': 'native_method_denied'})
        bearer = headers.get('authorization', '')
        authority = readers.authenticate(bearer[7:] if bearer.startswith('Bearer ') else '')
        if path == READ_PREFIX + '/catalog' and method == 'GET':
            values = _query(query, {'cursor', 'limit'})
            return _json(200, readers.catalog(authority, values.get('cursor'), int(values.get('limit', '50'))))
        match = re.fullmatch(re.escape(READ_PREFIX) + r'/recordings/([A-Za-z0-9_-]{1,64})(?:/(transcript|audio-manifest|playback\.wav))?', path)
        if not match:
            return _json(404, {'error': 'Native read route unavailable', 'code': 'native_route_denied'})
        id, operation = match.groups()
        values = _query(query, {'revision', 'audio_source'} if operation == 'playback.wav' else {'revision', 'cursor', 'limit'} if operation == 'transcript' else {'revision'})
        expected = values.get('revision', '')
        if not HASH.fullmatch(expected):
            raise ValueError('Choose the exact current recording revision')
        if operation is None and method == 'GET':
            return _json(200, readers.detail(authority, id, expected))
        if operation == 'transcript' and method == 'GET':
            return _json(200, readers.transcript(authority, id, expected, int(values.get('cursor', '0')), int(values.get('limit', '100'))))
        if operation == 'audio-manifest' and method == 'GET':
            readers._audio_authorize(authority, id, expected)
            def build_manifest():
                result = readers.audio_manifest(authority, id, expected)
                response = _json(200, result)
                readers._audio_authorize(authority, id, expected)()
                return response
            return audio_request(build_manifest)
        if operation == 'playback.wav':
            source = values.get('audio_source', '')
            if not HASH.fullmatch(source):
                raise ValueError('Choose the exact audio representation')
            etag = '"' + source + '"'
            if 'range' in headers and 'if-match' not in headers:
                return _json(428, {'error': 'Audio range requires If-Match', 'code': 'native_audio_precondition_required'})
            if 'if-match' in headers and headers['if-match'] != etag:
                return _json(412, {'error': 'Audio representation changed', 'code': 'native_audio_precondition_failed'})
            readers._audio_authorize(authority, id, expected)
            return audio_request(lambda: readers.wav_response(authority, id, expected, source, headers.get('range'), headers.get('if-match')))
        return _json(405, {'error': 'Unsupported native read method', 'code': 'native_method_denied'})
    except NativeReadDenied:
        if authority is not None:
            with readers.store.lock:
                try:
                    readers._grant(authority)
                except NativeReadDenied:
                    pass
                else:
                    return _json(403, {'error': 'Selected source unavailable', 'code': 'native_source_unavailable'})
        return _json(403, {'error': 'Enrollment expired, revoked or source unavailable', 'code': 'native_read_unavailable'})
    except NativeReadChanged:
        return _json(409, {'error': 'Review the current recording source again', 'code': 'native_source_changed'})
    except KeyError:
        return _json(404, {'error': 'Native reader unavailable', 'code': 'native_reader_missing'})
    except (ValueError, TypeError, OverflowError):
        return _json(400, {'error': 'Invalid native reader request', 'code': 'native_invalid_request'})
