"""Owner-only immutable versions committed with their owning encrypted state.

The current stores remain authoritative. Historical payloads are never supplied
to search, sharing or inference. Snapshot contents and references share one
atomic owner commit, so a failed write cannot publish a half-written version.
"""
from __future__ import annotations

import copy
import hashlib
import json
import time
import uuid


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def empty_history():
    return {'version': 1, 'snapshots': {}, 'references': {}}


def append_version(history, recording_id, kind, payload, *, source_revision='',
                   actor='system', subject_id=None, reason='changed', dependencies=()):
    """Mutate a candidate owner state; caller must commit before publishing it."""
    subject_id = subject_id or recording_id
    refs = history['references'].setdefault(recording_id, [])
    previous = next((history['snapshots'][key] for key in reversed(refs)
                     if history['snapshots'][key]['kind'] == kind and
                     history['snapshots'][key]['subject_id'] == subject_id), None)
    payload_hash = digest(payload)
    if previous and previous['payload_digest'] == payload_hash and previous['source_revision'] == source_revision:
        return previous['version_id']
    identity = str(uuid.uuid4())
    history['snapshots'][identity] = {
        'version_id': identity, 'recording_id': recording_id, 'kind': kind,
        'subject_id': subject_id, 'created_at': int(time.time() * 1000),
        'actor': actor, 'reason': reason, 'source_revision': source_revision,
        'parent_version_id': previous['version_id'] if previous else None,
        'payload_digest': payload_hash, 'dependencies': list(dependencies),
        'payload': copy.deepcopy(payload),
    }
    refs.append(identity)
    return identity


def purge_versions(history, recording_id=None, *, dependency=None):
    remove = {key for key, value in history['snapshots'].items()
              if (recording_id is not None and value['recording_id'] == recording_id)
              or (dependency is not None and (dependency in value.get('dependencies', [])
                                               or value['subject_id'] == dependency))}
    for key in remove:
        del history['snapshots'][key]
    for identity, refs in list(history['references'].items()):
        history['references'][identity] = [key for key in refs if key not in remove]
        if not history['references'][identity]:
            del history['references'][identity]


def metadata(history, recording_id, kind=None):
    return [{key: copy.deepcopy(value) for key, value in history['snapshots'][identity].items()
             if key != 'payload'} for identity in reversed(history['references'].get(recording_id, []))
            if kind is None or history['snapshots'][identity]['kind'] == kind]


def version(history, recording_id, version_id):
    if version_id not in history['references'].get(recording_id, []):
        raise KeyError(version_id)
    result = copy.deepcopy(history['snapshots'][version_id])
    if digest(result['payload']) != result['payload_digest']:
        raise ValueError('Historical payload digest mismatch')
    return result


class HistoryReader:
    """Read-only aggregation; server must authenticate the owner before calling."""
    def __init__(self, store, *owners):
        self.store, self.owners = store, (store,) + owners

    def list(self, recording_id, kind=None):
        with self.store.lock:
            if not self.store.get(recording_id):
                raise KeyError(recording_id)
            values = [item for owner in self.owners for item in owner.history_list(recording_id, kind)]
            # Stable sorting preserves each owner's append order for changes in
            # the same millisecond; UUID lexical order carries no chronology.
            return sorted(values, key=lambda item: item['created_at'], reverse=True)

    def get(self, recording_id, version_id):
        with self.store.lock:
            if not self.store.get(recording_id):
                raise KeyError(recording_id)
            for owner in self.owners:
                try:
                    return owner.history_get(recording_id, version_id)
                except KeyError:
                    pass
            raise KeyError(version_id)
