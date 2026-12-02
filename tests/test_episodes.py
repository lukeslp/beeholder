import copy
import json
from types import SimpleNamespace

import pytest

from freebee.episodes import EpisodeStore, build_context_preview, source_revision
from freebee.integrations import selected_signal_context
from freebee.storage import Store
from freebee.upstream import entries
from freebee.vault import Vault, VaultError


PROFILE = {'backend': 'ollama', 'model': 'synthetic-test', 'base_url': 'http://127.0.0.1:11434',
           'profile_digest': 'synthetic-profile', 'remote': False}


@pytest.fixture
def library(tmp_path):
    vault = Vault(tmp_path / 'vault', bytes(range(32)))
    store = Store(tmp_path / 'library', vault)
    store.load()
    source = entries.new_entry('outing', None, started_at=100000)
    source.update(status='done', title='Generated title', summary='Generated summary', duration_s=40,
                  transcript={'segments': [
                      {'start': 0, 'end': 10, 'text': 'We need blue notebooks at the first stop.'},
                      {'start': 10, 'end': 20, 'text': 'We need green seeds at the second stop.'},
                      {'start': 20, 'end': 30, 'text': 'We need a quiet table at the third stop.'},
                      {'start': 30, 'end': 40, 'text': 'The final stop needs no purchase.'}]})
    store.create(source)
    service = EpisodeStore(vault, store)
    store.on_change = lambda light: service.source_changed(light['id'])
    return SimpleNamespace(vault=vault, store=store, service=service)


def save(library, **changes):
    current = library.service.get('outing')
    data = {'source_revision': current['source_revision'], 'expected_revision': current['revision'],
            'trip_label': 'Synthetic errands with a companion',
            'episodes': [
                {'id': 'first', 'start_s': 0, 'end_s': 10, 'label': 'Paper shop', 'purpose': 'Notebooks', 'companions': 'A companion'},
                {'id': 'second', 'start_s': 10, 'end_s': 20, 'label': 'Garden shop', 'purpose': '', 'companions': ''}]}
    data.update(changes)
    return library.service.save('outing', data)


def preview(library, document=None, **changes):
    data = dict(question='What do we need at the stop?', episode_ids=['first'], include_labels=True, profile=PROFILE)
    data.update(changes)
    return build_context_preview(library.store.get('outing'), document or library.service.get('outing'), **data)


def evidence(result):
    return json.loads(result['messages'][1]['content'])


def attachment(library, *, key='environment.place_hint', measured_at=105000, value='A nearby fictional paper shop', status='stale'):
    selected = selected_signal_context({'id': 'synthetic-context', 'createdAt': 110000,
        'observations': [{'key': key, 'source': 'Synthetic sensor', 'value': value, 'unit': '',
                          'collectedAt': 110000, 'measuredAt': measured_at, 'status': status, 'accuracy': 150}],
        'coverage': [{'key': key, 'status': 'partial', 'omitted': 4}]}, [0])
    return {'id': 'context1', 'recording_id': 'outing', 'revision': library.store.get('outing')['revision'], 'context': selected}


def test_metadata_is_encrypted_reloadable_and_independent_of_note_outputs(library):
    original = library.store.get('outing')
    document = save(library)
    assert library.store.get('outing') == original
    assert EpisodeStore(library.vault, library.store).get('outing') == document
    encrypted = b''.join(path.read_bytes() for path in library.vault.root.iterdir() if path.is_file())
    assert b'Synthetic errands' not in encrypted and b'Paper shop' not in encrypted
    library.store.update('outing', title='New generated title', summary='A new generated note', notify=True)
    updated = library.service.get('outing')
    assert updated['revision'] == document['revision'] and not updated['stale']
    assert updated['source_revision'] == source_revision(original)


def test_cas_prevents_lost_updates_and_failed_write_keeps_last_durable_state(library, monkeypatch):
    document = save(library)
    with pytest.raises(PermissionError):
        save(library, expected_revision='stale-revision')
    old_write = library.vault.write_json
    def fail(name, data):
        if name == 'episodes':
            raise VaultError('Synthetic disk failure')
        return old_write(name, data)
    monkeypatch.setattr(library.vault, 'write_json', fail)
    with pytest.raises(VaultError):
        save(library, trip_label='Unsaved draft')
    assert library.service.get('outing') == document
    assert EpisodeStore(library.vault, library.store).get('outing') == document


def test_transcript_change_retains_stale_ranges_until_explicit_review(library):
    old = save(library)
    source = library.store.get('outing')
    source['transcript']['segments'][0]['text'] = 'Corrected blue notebooks.'
    library.store.update('outing', transcript=source['transcript'], notify=True)
    current = library.service.get('outing')
    assert current['stale'] and current['revision'] == old['revision']
    assert current['episodes'] == old['episodes']
    assert current['stored_source_revision'] == old['source_revision']
    with pytest.raises(PermissionError):
        preview(library)
    with pytest.raises(PermissionError):
        save(library)
    reviewed = save(library, reviewed_source=True)
    assert not reviewed['stale'] and reviewed['revision'] != old['revision']
    assert evidence(preview(library, question='notebooks'))['transcript'][0]['text'] == 'Corrected blue notebooks.'


def test_deletion_and_startup_reconciliation_do_not_resurrect_labels(library):
    save(library)
    library.store.delete('outing')
    assert not library.vault.read_json('episodes')['records']
    with pytest.raises(PermissionError):
        library.service.get('outing')


def test_missed_deletion_callback_is_reconciled_on_startup(library):
    save(library)
    library.store.on_change = None
    library.store.delete('outing')
    assert library.vault.read_json('episodes')['records']
    reloaded = EpisodeStore(library.vault, library.store)
    assert reloaded.data['records'] == {} and library.vault.read_json('episodes')['records'] == {}


def test_failed_delete_cleanup_suppresses_reads_and_retries_durably(library, monkeypatch):
    save(library)
    write = library.vault.write_json
    def fail(name, data):
        if name == 'episodes':
            raise VaultError('Synthetic cleanup failure')
        return write(name, data)
    monkeypatch.setattr(library.vault, 'write_json', fail)
    # The upstream notification wrapper catches callback errors. The durable
    # source tombstone still suppresses every metadata read until cleanup retries.
    assert library.store.delete('outing')
    assert library.store.get('outing') is None
    with pytest.raises(VaultError):
        library.service.get('outing')
    monkeypatch.setattr(library.vault, 'write_json', write)
    with pytest.raises(PermissionError):
        library.service.get('outing')
    assert not library.vault.read_json('episodes')['records']


@pytest.mark.parametrize('status', ['recording', 'queued', 'transcribing', 'summarizing', 'error'])
def test_unfinished_sources_cannot_be_saved_or_previewed(library, status):
    document = save(library)
    library.store.update('outing', status=status)
    with pytest.raises(PermissionError):
        save(library)
    with pytest.raises(PermissionError):
        preview(library, document)


@pytest.mark.parametrize('row', [
    {'id': 'bad', 'start_s': True, 'end_s': 10},
    {'id': 'bad', 'start_s': '0', 'end_s': 10},
    {'id': 'bad', 'start_s': float('nan'), 'end_s': 10},
    {'id': 'bad', 'start_s': 0, 'end_s': float('inf')},
    {'id': 'bad', 'start_s': 10, 'end_s': 10},
    {'id': 'bad', 'start_s': 0, 'end_s': 41},
    {'id': '../bad', 'start_s': 0, 'end_s': 10},
    {'id': 'bad', 'start_s': 0, 'end_s': 10, 'affect': 'unsupported'},
    {'id': 'bad', 'start_s': 0, 'end_s': 10, 'label': 'x' * 161},
])
def test_ranges_reject_malformed_or_excess_fields(library, row):
    with pytest.raises(ValueError):
        save(library, episodes=[row])


def test_duplicate_ranges_unknown_document_fields_and_bad_review_rejected(library):
    row = {'id': 'duplicate', 'start_s': 0, 'end_s': 10}
    for changes in ({'episodes': [row, row]}, {'token': 'not-a-supported-field'}, {'reviewed_source': 1},
                    {'trip_label': 'x' * 161}, {'episodes': [dict(row, id=str(index)) for index in range(65)]}):
        with pytest.raises(ValueError):
            save(library, **changes)


def test_overlap_allowed_but_evidence_deduplicated_and_adjacent_speech_excluded(library):
    save(library, episodes=[{'id': 'a', 'start_s': 0, 'end_s': 10}, {'id': 'b', 'start_s': 0, 'end_s': 15}])
    result = preview(library, episode_ids=['a', 'b'])
    data = evidence(result)
    assert [row['id'] for row in data['transcript']] == ['S0']
    assert 'green seeds' not in result['messages'][1]['content']
    assert result['omissions']['crossing_boundary_segments'] == 1
    with pytest.raises(PermissionError):
        preview(library, episode_ids=['removed'])
    with pytest.raises(ValueError):
        preview(library, episode_ids=['a', 'a'])


def test_whole_session_scope_is_explicit_and_does_not_send_all_episode_labels(library):
    save(library)
    result = preview(library, episode_ids=[])
    data = evidence(result)
    assert result['coverage']['scope'] == 'whole-session'
    assert len(data['transcript']) == 4
    assert [row['id'] for row in data['labels']] == ['L:trip']
    assert 'Paper shop' not in result['messages'][1]['content']


def test_labels_and_context_never_change_transcript_retrieval(library):
    save(library)
    baseline = preview(library, include_labels=False)
    labeled = preview(library)
    contextual = preview(library, contexts=[attachment(library)])
    assert evidence(baseline)['transcript'] == evidence(labeled)['transcript'] == evidence(contextual)['transcript']
    assert evidence(baseline)['labels'] == []
    assert evidence(contextual)['observations'][0]['id'] == 'C:context1:0'
    assert evidence(contextual)['observations'][0]['status'] == 'stale'
    assert evidence(contextual)['observations'][0]['accuracy'] == 150
    assert evidence(contextual)['observations'][0]['measurement_offset_s'] == 5
    assert evidence(contextual)['observations'][0]['alignment'] == 'within-recording'
    assert evidence(contextual)['observations'][0]['alignment_error_bound_s'] is None
    assert evidence(contextual)['recording']['started_at_ms'] == 100000
    assert evidence(contextual)['observations'][0]['coverage']['original']['omitted'] == 4
    assert evidence(contextual)['observations'][0]['selection'] == {'indices': [0], 'available': 1}
    assert contextual['messages'][0] == baseline['messages'][0]
    assert 'user assertions' in contextual['messages'][0]['content']
    assert contextual['inference_sent'] is False


def test_context_scope_unknown_times_namespace_and_source_binding(library):
    save(library)
    for measured in (None, 115000):
        result = preview(library, contexts=[attachment(library, measured_at=measured)])
        assert not evidence(result)['observations'] and result['omissions']['observations'] == 1
    unknown = preview(library, episode_ids=[], contexts=[attachment(library, measured_at=None)])
    assert evidence(unknown)['observations'][0]['measured_at'] is None
    context = attachment(library)
    for change in ({'recording_id': 'other'}, {'revision': 'stale'}, {'context': {'source': 'generic', 'observations': []}}):
        with pytest.raises(PermissionError):
            preview(library, contexts=[dict(context, **change)])
    for key in ('location.fix', 'device.health.heart_rate', 'home.sleep_score'):
        disallowed = copy.deepcopy(context)
        disallowed['context']['observations'][0]['key'] = key
        with pytest.raises(PermissionError):
            preview(library, contexts=[disallowed])


def test_context_cannot_smuggle_an_unreviewed_selection_or_generic_fields(library):
    save(library)
    original = attachment(library)
    for selection in ({'indices': [0, 0], 'available': 2}, {'indices': [1], 'available': 2},
                      {'indices': [0], 'available': True}, {'indices': [0], 'available': 1, 'extra': 'unreviewed'}):
        changed = copy.deepcopy(original)
        changed['context']['selection'] = selection
        with pytest.raises(ValueError):
            preview(library, contexts=[changed])
    generic = dict(original, context={'source': 'signal-station', 'observations': [{'health': 'not authorized'}]})
    with pytest.raises(ValueError):
        preview(library, contexts=[generic])


def test_observation_at_adjacent_boundary_cannot_enter_selected_range(library):
    save(library)
    outside = attachment(library, measured_at=110000)
    narrow = preview(library, contexts=[outside])
    assert not evidence(narrow)['observations']
    whole = preview(library, episode_ids=[], contexts=[attachment(library, measured_at=150000)])
    row = evidence(whole)['observations'][0]
    assert row['alignment'] == 'outside-recording' and row['measurement_offset_s'] == 50


def test_budgets_omit_whole_rows_and_manifest_changes_with_every_input(library):
    save(library)
    original = preview(library)
    small = preview(library, transcript_budget_chars=3, context_budget_chars=3)
    assert evidence(small)['transcript'] == [] and evidence(small)['labels'] == []
    assert small['omissions']['matching_transcript_segments'] == 1 and small['omissions']['labels'] == 2
    assert original == preview(library)
    assert original['preview_digest'] != small['preview_digest']
    for changes in ({'question': 'Blue notebooks?'}, {'include_labels': False}, {'episode_ids': ['second']},
                    {'profile': dict(PROFILE, model='other', profile_digest='other-profile')},
                    {'contexts': [attachment(library)]}):
        assert preview(library, **changes)['preview_digest'] != original['preview_digest']
    assert original['manifest']['segments'][0]['id'] == 'S0'
    assert original['manifest']['labels'][0]['id'] == 'L:trip'
    assert original['manifest']['messages_sha256']


def test_overlong_single_segment_and_punctuation_query_are_safe(library):
    save(library)
    source = library.store.get('outing')
    source['transcript']['segments'][0]['text'] = 'notebooks ' * 100
    library.store.update('outing', transcript=source['transcript'])
    save(library, reviewed_source=True)
    result = preview(library, question='notebooks', transcript_budget_chars=100)
    assert evidence(result)['transcript'] == [] and result['omissions']['matching_transcript_segments'] == 1
    empty = preview(library, question='???')
    assert evidence(empty)['transcript'] == []


@pytest.mark.parametrize('profile', [dict(PROFILE, api_key='secret'), dict(PROFILE, base_url='https://user:password@example.com'),
                                    dict(PROFILE, base_url='https://example.com/?token=secret')])
def test_preview_rejects_secret_bearing_profiles(library, profile):
    save(library)
    with pytest.raises(ValueError):
        preview(library, profile=profile)


def test_offline_preview_with_disabled_summary_profile(library):
    from freebee.inference import profile
    save(library)
    disabled = profile({'inference': {'summary': {'backend': 'none'}}}, 'summary')
    result = preview(library, profile=disabled)
    assert result['profile']['backend'] == 'none' and result['profile']['model'] == ''
    assert result['profile']['base_url'] == '' and result['profile']['remote'] is False
    assert evidence(result)['transcript'] and result['inference_sent'] is False
