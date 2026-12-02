"""Stopped synthetic library enrollment; no real credentials, journals or model."""
import json

import pytest

from freebee import history_migration as migration
from freebee.episodes import EpisodeStore
from freebee.history import empty_history, append_version
from freebee.integrations import Integrations
from freebee.library import Index
from freebee.lifecycle import ReceiverLease
from freebee.sharing import Shares
from freebee.storage import Store, revision, source_revision
from freebee.upstream import entries
from freebee.vault import Vault

KEY = bytes(range(32))
new_entry = entries.new_entry


@pytest.fixture
def legacy(tmp_path):
    data = tmp_path / 'library'
    vault = Vault(data / 'vault', KEY)
    entry = new_entry('synthetic-one', None, started_at=1000)
    entry.update(status='done', title='Synthetic note', summary='A fictional parcel.', duration_s=10,
                 transcript={'segments': [{'start': 0, 'end': 10, 'text': 'Move the fictional parcel.'}]},
                 inference_permissions={'synthetic-destination': True})
    entry['revision'] = revision(entry)
    catalog = {'version': 1, 'entries': {entry['id']: entry}, 'deleted': {}, 'generations': {},
               'words': [], 'retention': {'days': None, 'audio_days': None}}
    vault.write_json('catalog', catalog)
    # Deliberately invalid journal bytes: enrollment must never parse or repair it.
    vault.path('audio/' + entry['id']).write_bytes(b'synthetic-journal-unchanged')
    store = Store(data / 'recordings', vault)
    store.entries = {entry['id']: entry}
    index = Index(data / 'index', vault)
    index.reconcile([entry])
    index.propose(entry['id'], ['Move fictional parcel'], entry['transcript']['segments'])
    task = index.tasks(entry['id'])[0]
    index.db.execute('UPDATE tasks SET approved=1,user_edited=1,dismissed=1 WHERE id=?', (task['id'],))
    index.persist(); index.db.close()
    shares = Shares(vault, store, clock=lambda: 100)
    preview = shares.preview([entry['id']], ['transcript'])
    grant = shares.create({'recording_ids': [entry['id']], 'fields': ['transcript'], 'reviewed': True,
                          'preview_digest': preview['preview_digest']})
    episodes = EpisodeStore(vault, store)
    current = episodes.get(entry['id'])
    episodes.save(entry['id'], {'source_revision': current['source_revision'],
        'expected_revision': current['revision'], 'reviewed_source': True, 'trip_label': 'Fictional outing',
        'episodes': [{'id': 'first', 'start_s': 0, 'end_s': 10, 'label': 'Fictional task'}]})
    integrations = Integrations(vault, store, clock=lambda: 100)
    selected = integrations.context_preview({'recording_id': entry['id'], 'revision': entry['revision'],
        'selected_observations': [0], 'source_record': {'id': 'fictional-observation', 'createdAt': 100,
        'observations': [{'key': 'environment.place_hint', 'source': 'Synthetic sensor', 'value': 'Fictional depot',
                          'collectedAt': 100, 'measuredAt': None, 'status': 'unknown'}]}})
    context = integrations.context_import({'preview_digest': selected['preview_digest'], 'reviewed': True})
    context_id = context['id']
    answer = {'recording_id': entry['id'], 'job_id': 'synthetic-job', 'source_revision': source_revision(entry),
              'context_ids': [context_id], 'status': 'answered', 'claims': []}
    vault.write_json('recall', {'version': 1, 'history': empty_history(), 'answers': {'synthetic-job': answer},
        'quality_gates': {'old': {'enabled': True}}, 'jobs': {'synthetic-job': {
        'id': 'synthetic-job', 'recording_id': entry['id'], 'state': 'completed',
        'context_ids': [context_id], 'preview': {'messages': []}, 'selection': {'question': 'Synthetic?'}}}})
    return data, vault, entry, task['id'], grant, context_id


def test_explicit_enrollment_preserves_payloads_but_revokes_old_authority(legacy, monkeypatch):
    data, vault, old, task_id, grant, context_id = legacy
    audio_before = vault.path('audio/' + old['id']).read_bytes()
    monkeypatch.setattr(Vault, 'journal', lambda *a, **k: pytest.fail('Enrollment opened audio'))
    assert migration.pending(vault)
    result = migration.enroll(data, key=KEY)
    assert result['enrolled'] and result['review_required'] and not result['services_started']
    assert not migration.pending(vault)
    catalog = vault.read_json('catalog'); entry = catalog['entries'][old['id']]
    assert entry['transcript'] == old['transcript'] and entry['summary'] == old['summary']
    assert entry['revision'] != old['revision'] and source_revision(entry) != source_revision(old)
    assert entry['summary_source_revision'] == source_revision(old)
    assert entry['inference_permissions'] == {} and entry['source_epoch'] and entry['authority_epoch']
    assert {item['kind'] for item in catalog['history']['snapshots'].values()} == {'transcript', 'analysis'}
    assert vault.path('audio/' + old['id']).read_bytes() == audio_before
    revoked = vault.read_json('shares')[grant['share']['id']]
    assert revoked['revoked'] and not revoked['snapshot'] and not revoked['recording_ids']
    contexts = vault.read_json('integrations')
    assert not contexts['contexts'] and not contexts['previews'] and not contexts['operations']
    assert any(item['subject_id'] == context_id for item in contexts['history']['snapshots'].values())
    store = Store(data / 'recordings', vault); store.entries = catalog['entries']
    assert EpisodeStore(vault, store).get(old['id'])['stale']
    index = Index(data / 'index', vault)
    task = index.task_record(task_id)
    assert task['approved'] == 0 and task['user_edited'] == 1 and task['dismissed'] == 1
    assert task['task_epoch'] and task['source_revision'] != index.indexed_revision(old['id'])
    index.db.close()
    recall = vault.read_json('recall')
    assert not recall['answers'] and not recall['quality_gates']
    assert recall['jobs']['synthetic-job']['state'] == 'invalidated'
    assert 'preview' not in recall['jobs']['synthetic-job'] and 'selection' not in recall['jobs']['synthetic-job']
    assert len(recall['history']['snapshots']) == 1
    before = {path: path.read_bytes() for path in vault.root.glob('*.box')}
    assert migration.enroll(data, key=KEY)['already_enrolled']
    assert all(path.read_bytes() == content for path, content in before.items())


@pytest.mark.parametrize('failed_name,occurrence', [('catalog', 1), ('shares', 1), ('integrations', 1),
    ('episodes', 1), ('search', 1), ('search', 2), ('recall', 1), ('catalog', 2)])
def test_failure_keeps_startup_barrier_and_resume_never_rotates_enrolled_epochs(legacy, monkeypatch, failed_name, occurrence):
    data, vault, old, *_ = legacy
    original = Vault.write; seen = 0
    def fail(self, name, value):
        nonlocal seen
        if name == failed_name:
            seen += 1
            if seen == occurrence: raise OSError('Synthetic durable write failure')
        return original(self, name, value)
    monkeypatch.setattr(Vault, 'write', fail)
    with pytest.raises(OSError): migration.enroll(data, key=KEY)
    assert migration.pending(vault)
    partial = vault.read_json('catalog')['entries'][old['id']]
    epochs = tuple(partial.get(field) for field in ('source_epoch', 'authority_epoch'))
    monkeypatch.setattr(Vault, 'write', original)
    migration.enroll(data, key=KEY)
    final = vault.read_json('catalog')['entries'][old['id']]
    if all(epochs): assert tuple(final[field] for field in ('source_epoch', 'authority_epoch')) == epochs
    assert not migration.pending(vault)


def test_busy_lease_refuses_before_key_access_or_mutation(legacy, monkeypatch):
    data, vault, *_ = legacy
    before = vault.read('catalog')
    monkeypatch.setattr(migration, 'keychain_key', lambda *a, **k: pytest.fail('Key accessed while busy'))
    with ReceiverLease(data), pytest.raises(RuntimeError, match='receiver'):
        migration.enroll(data)
    assert vault.read('catalog') == before


def test_existing_key_lookup_never_creates_credentials(legacy, monkeypatch):
    data, *_ = legacy; seen = []
    monkeypatch.setattr(migration, 'keychain_key', lambda path, **kw: seen.append((path, kw)) or KEY)
    migration.enroll(data)
    assert seen == [(str((data / 'vault').resolve()), {'create': False})]


def test_missing_and_symlink_paths_are_refused_without_creating_library(tmp_path):
    missing = tmp_path / 'missing'
    with pytest.raises(ValueError): migration.enroll(missing, key=KEY)
    assert not missing.exists()
    real = tmp_path / 'real'; real.mkdir(); alias = tmp_path / 'alias'; alias.symlink_to(real)
    with pytest.raises(RuntimeError): migration.enroll(alias, key=KEY)


def test_empty_new_catalog_stays_compatible_and_store_preserves_markers(tmp_path):
    vault = Vault(tmp_path / 'vault', KEY)
    assert not migration.pending(vault)
    store = Store(tmp_path / 'recordings', vault); store.load()
    assert vault.read_json('catalog')['history_schema'] == 1
    entry = new_entry('fresh-synthetic', None, started_at=1); entry.update(status='done')
    store.create(entry)
    current = store.get(entry['id'])
    assert current['source_epoch'] and current['authority_epoch']
    catalog = vault.read_json('catalog'); catalog.update(history_migration_id='synthetic', history_migration_pending=False)
    vault.write_json('catalog', catalog)
    store.load(); store.save()
    assert vault.read_json('catalog')['history_migration_id'] == 'synthetic'
    assert vault.read_json('catalog')['history_migration_pending'] is False


def test_deleted_contexts_and_recordings_do_not_regain_history(legacy):
    data, vault, old, _, _, context_id = legacy
    integrations = vault.read_json('integrations'); integrations['deleted_context_ids'] = [context_id]
    vault.write_json('integrations', integrations)
    catalog = vault.read_json('catalog'); catalog['deleted']['gone'] = 1
    catalog['history'] = empty_history()
    append_version(catalog['history'], 'gone', 'transcript', {'transcript': 'Deleted synthetic text'})
    vault.write_json('catalog', catalog)
    migration.enroll(data, key=KEY)
    assert 'gone' not in vault.read_json('catalog')['history']['references']
    assert not vault.read_json('integrations')['history']['snapshots']
    assert not vault.read_json('recall')['history']['snapshots']


def test_unknown_schema_is_not_overwritten(legacy):
    data, vault, *_ = legacy
    catalog = vault.read_json('catalog'); catalog['history_schema'] = 2; vault.write_json('catalog', catalog)
    before = vault.read('catalog')
    with pytest.raises(ValueError): migration.enroll(data, key=KEY)
    assert vault.read('catalog') == before


def test_plaintext_encryption_migration_does_not_claim_authority_enrollment(tmp_path):
    from freebee.storage import migrate_legacy
    data = tmp_path / 'library'; recordings = data / 'recordings'; recordings.mkdir(parents=True)
    entry = new_entry('legacy-synthetic', None, started_at=1); entry.update(status='done')
    (recordings / 'legacy.json').write_text(json.dumps(entry))
    vault = Vault(data / 'vault', KEY)
    assert migrate_legacy(data, vault)['migrated'] == 1
    assert 'history_schema' not in vault.read_json('catalog')
    assert migration.pending(vault)
    migration.enroll(data, key=KEY)
    assert not migration.pending(vault)
