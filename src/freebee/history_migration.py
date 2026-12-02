"""Explicit, resumable history enrollment of a stopped encrypted library.

No application runtime, journal, model, device or service is opened. A pending
catalog is a startup barrier until every derived authority has been invalidated.
"""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
import uuid

from .history import empty_history, append_version, purge_versions
from .lifecycle import ReceiverLease
from .storage import Store, source_revision, revision
from .vault import Vault, keychain_key


def pending(vault):
    """Read-only startup predicate, called before any store constructors/load."""
    catalog = vault.read_json('catalog', {})
    if not isinstance(catalog, dict): raise ValueError('Invalid catalog')
    schema = catalog.get('history_schema')
    if schema not in (None, 1): raise ValueError('Unsupported history schema')
    if catalog.get('history_migration_pending'): return True
    return schema != 1 and bool(catalog.get('entries') or catalog.get('deleted') or
                                catalog.get('history', {}).get('snapshots'))


def _purge_absent(history, live, deleted_context_ids=()):
    for identity in list(history['references']):
        if identity not in live: purge_versions(history, identity)
    for identity in deleted_context_ids: purge_versions(history, dependency=identity)


def _catalog(vault, catalog):
    """Baseline and epoch transition share one atomic encrypted owner commit."""
    updated = copy.deepcopy(catalog)
    updated.setdefault('entries', {})
    updated.setdefault('deleted', {})
    updated.setdefault('generations', {})
    updated.setdefault('history', empty_history())
    # Reuse only the pure archive helper; never load or inspect an audio journal.
    archive = Store.__new__(Store)
    archive.history = updated['history']
    for identity, entry in list(updated['entries'].items()):
        if identity in updated['deleted']:
            del updated['entries'][identity]
            continue
        old_source = source_revision(entry)
        if entry.get('title') is not None or entry.get('summary') is not None:
            if not entry.get('summary_source_revision'):
                entry['summary_source_revision'] = old_source
        entry['source_epoch'] = str(uuid.uuid4())
        entry['authority_epoch'] = str(uuid.uuid4())
        entry['revision'] = revision(entry)
        # An unchanged transcript does not transfer a former send authorization.
        entry['inference_permissions'] = {}
        archive._archive(entry, reason='migration-baseline')
    _purge_absent(updated['history'], set(updated['entries']))
    updated.update(history_schema=1, history_migration_pending=True,
                   history_migration_id=str(uuid.uuid4()))
    vault.write_json('catalog', updated)
    return updated


def _shares(vault):
    if not vault.exists('shares'): return
    grants = vault.read_json('shares')
    for grant in grants.values():
        grant.update(revoked=True, recording_ids=[], revisions={}, snapshot=[])
    vault.write_json('shares', grants)


def _integrations(vault, live):
    if not vault.exists('integrations'): return ()
    data = vault.read_json('integrations')
    history = data.setdefault('history', empty_history())
    deleted = data.setdefault('deleted_context_ids', [])
    for context in data.get('contexts', {}).values():
        if context['recording_id'] in live and context['id'] not in deleted:
            append_version(history, context['recording_id'], 'context', context,
                           subject_id=context['id'], source_revision=context['revision'],
                           actor='owner', reason='migration-baseline', dependencies=(context['id'],))
    _purge_absent(history, live, deleted)
    data.update(contexts={}, previews={}, operations={})
    vault.write_json('integrations', data)
    return deleted


def _episodes(vault, live):
    if not vault.exists('episodes'): return
    data = vault.read_json('episodes')
    history = data.setdefault('history', empty_history())
    for identity, document in list(data['records'].items()):
        if identity not in live:
            del data['records'][identity]
            continue
        append_version(history, identity, 'episodes', document,
                       source_revision=document['source_revision'], actor='owner', reason='migration-baseline')
        # Retain the old source identity: EpisodeStore.get marks this stale and
        # requires reviewed_source before attaching its labels to the new source.
    _purge_absent(history, live)
    vault.write_json('episodes', data)


def _tasks(vault, catalog):
    if not vault.exists('search'): return
    # Index opens only the already encrypted SQLite image and adds missing schema;
    # it does not read audio, configuration or start any worker.
    from .library import Index
    index = Index(vault.root.parent / 'index', vault)
    try:
        with index._transaction():
            for row in index.db.execute('SELECT * FROM tasks').fetchall():
                task = dict(row)
                if task['entry_id'] not in catalog['entries']: continue
                epoch = str(uuid.uuid5(uuid.UUID(catalog['history_migration_id']), task['id']))
                index.db.execute('UPDATE tasks SET approved=0,task_epoch=? WHERE id=?', (epoch, task['id']))
                task.update(approved=0, task_epoch=epoch)
                index._archive_task(task, reason='history-enrollment-review-required')
            index.persist()
        index.reconcile(list(catalog['entries'].values()))
    finally: index.db.close()


def _recall(vault, live, deleted):
    if not vault.exists('recall'): return
    data = vault.read_json('recall')
    history = data.setdefault('history', empty_history())
    archive = data.pop('recovery_archive', {})
    for answer in list(data.get('answers', {}).values()) + list(archive.get('answers', {}).values()):
        if answer['recording_id'] in live and not set(answer.get('context_ids', ())) & set(deleted):
            append_version(history, answer['recording_id'], 'recall', answer,
                           subject_id=answer['job_id'], source_revision=answer['source_revision'],
                           actor='processor', reason='migration-baseline', dependencies=answer.get('context_ids', ()))
    _purge_absent(history, live, deleted)
    for identity, job in list(data.get('jobs', {}).items()):
        if job['recording_id'] not in live:
            del data['jobs'][identity]
            continue
        job.update(state='invalidated', error='History enrollment requires fresh owner review')
        job.pop('preview', None)
        job.pop('selection', None)
    data.update(answers={}, quality_gates={})
    vault.write_json('recall', data)


def enroll(data_path, config_path=None, *, key=None):
    """Explicit existing data path; optional config path is never loaded.

    ``key`` exists only for synthetic tests. Production looks up the existing
    path-bound Keychain key and cannot create a library or a credential.
    """
    from .snapshot import safe_path
    data = safe_path(Path(data_path).expanduser())
    root = safe_path(data / 'vault')
    identity = root / (hashlib.sha256(b'identity').hexdigest() + '.box')
    if not data.is_dir() or not root.is_dir() or not identity.is_file():
        raise ValueError('An existing encrypted library is required')
    if config_path is not None:
        config = safe_path(Path(config_path).expanduser())
        if not config.is_file(): raise ValueError('Selected configuration is unavailable')
    with ReceiverLease(data):
        selected_key = key if key is not None else keychain_key(str(root.resolve()), create=False)
        vault = Vault(root, selected_key)
        catalog = vault.read_json('catalog', {})
        required = pending(vault)  # Validate schema before any mutation.
        if catalog.get('history_schema') == 1 and not required:
            return {'enrolled': True, 'already_enrolled': True, 'recordings': len(catalog.get('entries', {})),
                    'services_started': False}
        if not catalog.get('history_migration_pending'):
            catalog = _catalog(vault, catalog)
        elif catalog.get('history_schema') != 1:
            raise ValueError('Unsupported pending history enrollment')
        live = set(catalog['entries'])
        _shares(vault)
        deleted = _integrations(vault, live)
        _episodes(vault, live)
        _tasks(vault, catalog)
        _recall(vault, live, deleted)
        catalog['history_migration_pending'] = False
        vault.write_json('catalog', catalog)
        return {'enrolled': True, 'already_enrolled': False, 'recordings': len(live),
                'review_required': True, 'services_started': False}
