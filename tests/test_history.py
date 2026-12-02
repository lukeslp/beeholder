"""Synthetic owner history, commit failures and authority revocation boundaries."""
import json
import sys
from types import SimpleNamespace

import pytest

from freebee.episodes import EpisodeStore
from freebee.history import HistoryReader
from freebee.integrations import Integrations, host_profile_bundle
from freebee.library import Index
from freebee.sharing import Shares, write_grant_file
from freebee.storage import Store, source_revision
from freebee.upstream import entries
from freebee.vault import Vault


KEY = bytes(range(32))
OLD = 'Synthetic forgotten marigold words'


@pytest.fixture
def library(tmp_path):
    vault = Vault(tmp_path / 'vault', KEY)
    store = Store(tmp_path / 'recordings', vault)
    store.load()
    for identity in ('one', 'two'):
        entry = entries.new_entry(identity, None, started_at=1)
        entry.update(status='done', title='Initial note', summary='Initial summary', duration_s=10,
                     transcript={'segments': [{'start': 0, 'end': 10, 'text': OLD}]})
        store.create(entry)
    index = Index(tmp_path / 'index', vault)
    index.reconcile(list(store.entries.values()))
    episodes = EpisodeStore(vault, store)
    integrations = Integrations(vault, store, clock=lambda: 100)
    def changed(light):
        index.sync(store.get(light['id']) or light)
        episodes.source_changed(light['id'])
        integrations.source_changed(light['id'])
    store.on_change = changed
    return SimpleNamespace(vault=vault, store=store, index=index, episodes=episodes,
                           integrations=integrations, history=HistoryReader(store, index, episodes, integrations))


def correct(library, text):
    library.store.update('one', transcript={'language': 'edited', 'segments': [
        {'start': 0, 'end': 10, 'text': text}]}, summary_stale=True, notify=True)


def label(library, text):
    old = library.episodes.get('one')
    return library.episodes.save('one', {'source_revision': old['source_revision'],
        'expected_revision': old['revision'], 'reviewed_source': True, 'trip_label': text,
        'episodes': [{'id': 'first', 'start_s': 0, 'end_s': 10, 'label': text}]})


def context(library):
    preview = library.integrations.context_preview({'recording_id': 'one',
        'revision': library.store.get('one')['revision'], 'selected_observations': [0],
        'source_record': {'id': 'synthetic-context', 'createdAt': 100,
            'observations': [{'key': 'environment.place_hint', 'source': 'Synthetic source',
                              'value': 'Synthetic historical context', 'collectedAt': 100,
                              'measuredAt': None, 'status': 'unknown'}]}})
    return library.integrations.context_import({'preview_digest': preview['preview_digest'], 'reviewed': True})


def test_content_round_trip_never_revives_source_or_authority(library):
    original = library.store.get('one')
    shares = Shares(library.vault, library.store, clock=lambda: 100)
    preview = shares.preview(['one'], ['transcript'])
    request = {'recording_ids': ['one'], 'fields': ['transcript'], 'reviewed': True,
               'preview_digest': preview['preview_digest']}
    created = shares.create(request)
    grant = shares.authenticate(created['credential']['token'])
    # Suppress callbacks to prove epochs protect lazy readers across A -> B -> A.
    library.store.on_change = None
    correct(library, 'Replacement words')
    library.store.update('one', transcript=original['transcript'])
    restored = library.store.get('one')
    assert restored['revision'] != original['revision']
    assert source_revision(restored) != source_revision(original)
    assert shares.records(grant) == []
    with pytest.raises(ValueError): shares.create(request)
    source = source_revision(restored)
    authority = restored['revision']
    library.store.update('one', title='Another note')
    library.store.update('one', title=restored['title'])
    assert source_revision(library.store.get('one')) == source
    assert library.store.get('one')['revision'] != authority


def test_status_packets_do_not_grow_history_and_corrections_are_immutable(library):
    before = library.history.list('one')
    for state in ('queued', 'transcribing', 'summarizing', 'done'):
        library.store.update('one', status=state, durable_offset=0)
    assert library.history.list('one') == before
    correct(library, 'Current corrected violet words')
    versions = library.history.list('one', 'transcript')
    assert len(versions) == 2 and all('payload' not in item for item in versions)
    assert versions[0]['parent_version_id'] == versions[1]['version_id']
    assert versions[0]['actor'] == 'owner'
    old = library.history.get('one', versions[1]['version_id'])
    old['payload']['transcript']['segments'][0]['text'] = 'Attempted mutation'
    assert library.history.get('one', versions[1]['version_id'])['payload']['transcript']['segments'][0]['text'] == OLD
    assert all(row['id'] != 'one' for row in library.index.search('marigold'))
    assert library.index.search('violet')[0]['id'] == 'one'
    with pytest.raises(KeyError): library.history.get('two', versions[1]['version_id'])
    assert OLD.encode() not in b''.join(path.read_bytes() for path in library.vault.root.iterdir())


def test_capture_evidence_changes_invalidate_source_but_notes_do_not(library):
    source = source_revision(library.store.get('one'))
    library.store.update('one', capture={'unknown_loss': True, 'gaps': []})
    assert source_revision(library.store.get('one')) != source
    source = source_revision(library.store.get('one'))
    library.store.update('one', summary='Refined analysis', summary_inference={'backend': 'synthetic'})
    assert source_revision(library.store.get('one')) == source
    newest = library.history.list('one', 'analysis')[0]
    assert library.history.get('one', newest['version_id'])['payload']['summary_inference'] == {'backend': 'synthetic'}


def test_source_edit_does_not_relabel_previous_analysis_as_new_evidence(library):
    old_source = source_revision(library.store.get('one'))
    before = library.history.list('one', 'analysis')
    library.store.update('one', transcript={'segments': [{'start': 0, 'end': 10, 'text': 'New source'}]})
    assert library.history.list('one', 'analysis') == before
    library.store.update('one', summary_stale=True)
    assert library.history.list('one', 'analysis')[0]['source_revision'] == old_source
    current_source = source_revision(library.store.get('one'))
    library.store.update('one', summary='Current analysis', summary_stale=False, summary_source_revision=current_source)
    assert library.history.list('one', 'analysis')[0]['source_revision'] == current_source


def test_failed_catalog_commit_publishes_neither_correction_nor_version(library, monkeypatch):
    before = library.store.get('one')
    history = library.history.list('one')
    write = library.vault.write_json
    def fail(name, data):
        if name == 'catalog': raise OSError('Synthetic write failure')
        return write(name, data)
    monkeypatch.setattr(library.vault, 'write_json', fail)
    with pytest.raises(OSError): library.store.update('one', status='queued', transcript={'segments': []})
    assert library.store.get('one') == before and 'one' not in library.store.queue
    assert library.history.list('one') == history
    assert library.vault.read_json('catalog')['entries']['one'] == before


def test_task_review_dismissal_is_atomic_and_reloadable(library, tmp_path, monkeypatch):
    index = library.index
    index.propose('one', ['Synthetic draft task'], [])
    task = index.tasks('one')[0]
    index.review(task['id'], 'Reviewed first text', True)
    first = index.tasks('one')[0]
    index.review(task['id'], 'Reviewed second text', True)
    index.review(task['id'], 'Reviewed first text', True)
    assert index.tasks('one')[0]['task_epoch'] != first['task_epoch']
    index.dismiss(task['id'], True)
    assert index.tasks('one') == []
    history = index.history_list('one', 'task')
    assert len(history) == 5
    assert index.history_get('one', history[0]['version_id'])['payload']['dismissed'] == 1
    assert Index(tmp_path / 'reopened', library.vault).history_list('one', 'task') == history
    before = library.vault.read('search')
    def fail(*args): raise OSError('Synthetic encrypted-index failure')
    monkeypatch.setattr(library.vault, 'write', fail)
    with pytest.raises(OSError): index.dismiss(task['id'], False)
    assert index.tasks('one') == [] and index.history_list('one', 'task') == history
    assert library.vault.read('search') == before


def test_episode_round_trip_changes_revision_and_failed_commit_keeps_history(library, monkeypatch):
    first = label(library, 'Initial label')
    label(library, 'Different label')
    last = label(library, 'Initial label')
    assert first['revision'] != last['revision']
    assert first['source_revision'] == last['source_revision']
    history = library.episodes.history_list('one')
    assert len(history) == 3
    label(library, 'Initial label')
    assert library.episodes.history_list('one') == history
    write = library.vault.write_json
    def fail(name, data):
        if name == 'episodes': raise OSError('Synthetic episode failure')
        return write(name, data)
    monkeypatch.setattr(library.vault, 'write_json', fail)
    with pytest.raises(OSError): label(library, 'Uncommitted label')
    assert library.episodes.get('one') == last and library.episodes.history_list('one') == history


def test_superseded_context_history_is_owner_only_and_explicit_delete_purges_dependencies(library):
    saved = context(library)
    versions = library.integrations.history_list('one')
    library.store.update('one', title='Refined note', notify=True)
    assert library.integrations.contexts('one') == []
    assert library.integrations.history_list('one') == versions
    called = []
    def purge(identity):
        called.append(identity)
        if len(called) == 1: raise OSError('Synthetic dependent-store failure')
    library.integrations.on_context_deleted = purge
    with pytest.raises(OSError): library.integrations.delete_context(saved['id'])
    assert saved['id'] in library.vault.read_json('integrations')['deleted_context_ids']
    assert library.integrations.history_list('one') == []
    library.integrations.delete_context(saved['id'])
    assert called == [saved['id'], saved['id']]
    assert 'Synthetic historical context' not in json.dumps(library.vault.read_json('integrations'))
    with pytest.raises(KeyError): library.history.get('one', versions[0]['version_id'])


def test_failed_context_import_has_no_published_historical_version(library, monkeypatch):
    write = library.vault.write_json
    def fail(name, data):
        if name == 'integrations' and data['contexts']: raise OSError('Synthetic context failure')
        return write(name, data)
    monkeypatch.setattr(library.vault, 'write_json', fail)
    with pytest.raises(OSError): context(library)
    assert library.integrations.history_list('one') == []
    assert library.integrations.contexts('one') == []


@pytest.mark.parametrize('through_retention', [False, True])
def test_recording_deletion_purges_every_owner_and_restart(library, tmp_path, through_retention):
    library.index.propose('one', ['Historical task'], [])
    label(library, 'Historical label')
    context(library)
    correct(library, 'Final source')
    assert {item['kind'] for item in library.history.list('one')} == {'transcript', 'analysis', 'task', 'episodes', 'context'}
    if through_retention:
        library.store.set_retention(days=1)
        library.store.apply_expiration(library.store.expiration_plan(now=172800001))
    else:
        library.store.delete('one')
    with pytest.raises(KeyError): library.history.list('one')
    assert 'one' not in library.vault.read_json('catalog')['history']['references']
    assert library.index.history_list('one') == []
    assert 'one' not in library.vault.read_json('episodes')['history']['references']
    assert 'one' not in library.vault.read_json('integrations')['history']['references']
    assert Index(tmp_path / 'reopened', library.vault).history_list('one') == []


def test_restart_purges_orphan_history_after_catalog_only_deletion(library, tmp_path):
    library.index.propose('one', ['Historical task'], [])
    label(library, 'Historical label')
    context(library)
    library.store.update('one', title='Superseded context', notify=True)
    library.store.on_change = None
    library.store.delete('one')
    reopened = Store(tmp_path / 'reopened', library.vault)
    reopened.load()
    index = Index(tmp_path / 'reopened-index', library.vault)
    index.reconcile(list(reopened.entries.values()))
    assert index.history_list('one') == []
    assert 'one' not in EpisodeStore(library.vault, reopened).data['history']['references']
    assert 'one' not in Integrations(library.vault, reopened).data['history']['references']


def test_failed_delete_retry_repeats_derived_history_cleanup(library, monkeypatch):
    library.index.propose('one', ['Historical task'], [])
    label(library, 'Historical label')
    write = library.vault.write_json
    failures = []
    def fail_once(name, value):
        if name == 'catalog' and 'one' in value['deleted'] and not failures:
            failures.append(True)
            raise OSError('Synthetic tombstone failure')
        return write(name, value)
    monkeypatch.setattr(library.vault, 'write_json', fail_once)
    with pytest.raises(OSError): library.store.delete('one')
    with pytest.raises(KeyError): library.history.list('one')
    library.store.delete('one')
    assert library.index.history_list('one') == []
    assert 'one' not in library.vault.read_json('episodes')['history']['references']


def test_audio_only_expiry_retains_text_versions(library):
    correct(library, 'Retained final text')
    before = library.history.list('one')
    library.store.set_retention(audio_days=1)
    library.store.apply_expiration(library.store.expiration_plan(now=172800001))
    assert library.store.get('one')['audio_expired']
    assert library.history.list('one') == before


def test_legacy_baselines_migrate_once_without_new_authority(library, tmp_path):
    original = library.store.get('one')['revision']
    library.index.propose('one', ['Legacy task'], [])
    label(library, 'Legacy label')
    context(library)
    for name in ('catalog', 'episodes', 'integrations'):
        data = library.vault.read_json(name)
        data.pop('history')
        library.vault.write_json(name, data)
    library.index.db.execute('DELETE FROM owner_history')
    library.index.persist()
    store = Store(tmp_path / 'migration', library.vault)
    store.load()
    index = Index(tmp_path / 'migration-index', library.vault)
    episodes = EpisodeStore(library.vault, store)
    integrations = Integrations(library.vault, store, clock=lambda: 100)
    history = HistoryReader(store, index, episodes, integrations)
    versions = history.list('one')
    assert {item['kind'] for item in versions} == {'transcript', 'analysis', 'task', 'episodes', 'context'}
    assert all(item['reason'] == 'migration-baseline' for item in versions)
    assert store.get('one')['revision'] == original
    store.load()
    assert HistoryReader(store, Index(tmp_path / 'again', library.vault), EpisodeStore(library.vault, store),
                         Integrations(library.vault, store, clock=lambda: 100)).list('one') == versions


def test_explicit_https_grant_profile_uses_selected_origin(tmp_path):
    grant = write_grant_file(tmp_path / 'grant.json', {'id': 'synthetic-id', 'token': 'synthetic-token'}, 'https://bee.example')
    result = host_profile_bundle(grant, python=sys.executable, workspace=tmp_path)
    assert result['connection']['args'][-1] == str(grant)
    assert 'synthetic-token' not in json.dumps(result)
    bad = json.loads(grant.read_text())
    bad['base_url'] = 'https://bee.example/unselected-path'
    grant.write_text(json.dumps(bad))
    with pytest.raises(ValueError): host_profile_bundle(grant, python=sys.executable, workspace=tmp_path)
