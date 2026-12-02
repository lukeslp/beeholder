import copy
import json
import uuid
from types import SimpleNamespace

import pytest

from freebee.episodes import EpisodeStore
from freebee.history import digest
from freebee.inference import profile, recording_permissions
from freebee.integrations import Integrations
from freebee.recall import RecallService, RecallConflict, PIPELINE_DIGEST, QUALITY_PHASE_ID
from freebee.recall_validator import CONTRACT, InvalidAnswer, validate_answer, generation_schema
from freebee.storage import Store
from freebee.upstream import entries
from freebee.vault import Vault


def gate(selected):
    return {'version': 2, 'phase_id': QUALITY_PHASE_ID, 'split': 'final', 'executed': True,
        'synthetic_only': True, 'cycle': 0, 'phase_manifest_digest': '2' * 64, 'reservation_digest': '3' * 64,
        'independent_semantic_reviewer': 'Synthetic unit reviewer', 'semantic_review_digest': '4' * 64,
        'profile_digest': selected.fingerprint, 'pipeline_digest': PIPELINE_DIGEST, 'served_model': selected.model,
        'fixture_digest': '1' * 64, 'cases': 40, 'citation_valid': 40, 'access_valid': 40,
        'semantic_reviewed': 40, 'unsupported_claims': 0, 'answerable': 30, 'answerable_correct': 30,
        'insufficient': 10, 'insufficient_correct': 10, 'passed': True}


@pytest.fixture
def app(tmp_path):
    vault = Vault(tmp_path / 'vault', bytes(range(32)))
    store = Store(tmp_path / 'records', vault); store.load()
    entry = entries.new_entry('sample', None, started_at=100000)
    entry.update(status='done', title='Synthetic test', duration_s=20,
        transcript={'audio_timeline': 'retained-framed-audio', 'segments': [
            {'start': 0, 'end': 10, 'text': 'The amber box is on the north shelf.'},
            {'start': 10, 'end': 20, 'text': 'Another speaker says the amber box is on the south shelf.'}]})
    store.create(entry)
    episodes = EpisodeStore(vault, store)
    integrations = Integrations(vault, store, clock=lambda: 100)
    config = {'inference': {'summary': {'backend': 'ollama', 'model': 'synthetic-unit', 'base_url': 'http://127.0.0.1:11434'}}}
    calls = []
    def generate(config, messages, schema, authorize):
        authorize(); calls.append(copy.deepcopy(messages))
        return {'contract': CONTRACT, 'status': 'answered', 'claims': [{'statement': 'the amber box is on the north shelf.', 'origin': 'transcript', 'citations': ['S0']}]}, {'requested_model': 'synthetic-unit', 'served_model': 'synthetic-unit'}
    service = RecallService(vault, store, episodes, integrations, config, clock=lambda: 100,
                            generate=generate, base_url='https://bee.example')
    def changed(light):
        episodes.source_changed(light['id']); integrations.source_changed(light['id']); service.source_changed(light['id'])
    store.on_change = changed
    integrations.on_context_deleted = service.purge_context
    return SimpleNamespace(vault=vault, store=store, episodes=episodes, integrations=integrations,
                           config=config, service=service, calls=calls)


def selection(app, **changes):
    document = app.episodes.get('sample')
    result = {'source_revision': document['source_revision'], 'revision': document['revision'],
              'question': 'Where does the transcript say the amber box is?', 'context_ids': []}
    result.update(changes)
    return result


def request(preview, **changes):
    result = {'request_id': str(uuid.uuid4()), 'preview_id': preview['preview_id'],
              'preview_digest': preview['preview_digest'], 'reviewed': True, 'authorize_remote_context': False}
    result.update(changes)
    return result


def enable(app):
    app.service.install_quality_gate(gate(profile(app.config, 'summary')))


def submit(app, **changes):
    enable(app)
    return app.service.submit('sample', request(app.service.preview('sample', selection(app, **changes))))


def context(app):
    preview = app.integrations.context_preview({'recording_id': 'sample', 'revision': app.store.get('sample')['revision'],
        'source_record': {'id': 'synthetic-observation', 'createdAt': 101000, 'observations': [
            {'key': 'environment.place_hint', 'source': 'Synthetic sensor', 'value': 'Near a fictional depot',
             'collectedAt': 101000, 'measuredAt': 101000, 'status': 'uncertain'}]}, 'selected_observations': [0]})
    return app.integrations.context_import({'preview_digest': preview['preview_digest'], 'reviewed': True})


def test_default_gate_is_closed_but_exact_preview_and_quotes_work(app):
    preview = app.service.preview('sample', selection(app))
    assert not preview['generated_answers_enabled'] and preview['inference_sent'] is False
    assert preview['manifest']['messages_sha256'] == digest(preview['messages'])
    assert preview['answer_schema'] == json.loads(preview['messages'][1]['content'])['answer_schema']
    with pytest.raises(RecallConflict): app.service.submit('sample', request(preview))
    assert not app.calls and not app.service.data['jobs']
    bad = gate(profile(app.config, 'summary')); bad['unsupported_claims'] = 1
    with pytest.raises(ValueError): app.service.install_quality_gate(bad)


def test_job_is_durable_single_dispatch_and_answer_is_cited_with_support(app):
    enable(app)
    preview = app.service.preview('sample', selection(app))
    assert app.service.list('sample') == []  # reading cannot consume a review
    data = request(preview)
    job = app.service.submit('sample', data)
    assert job['state'] == 'queued' and not app.calls
    assert app.vault.read_json('recall')['jobs'][job['id']]['state'] == 'queued'
    app.service.run(job['id']); app.service.run(job['id'])
    result = app.service.get('sample', job['id'])
    assert result['state'] == 'completed' and len(app.calls) == 1
    assert app.calls[0] == preview['messages']
    support = result['answer']['claims'][0]['support'][0]
    assert support['excerpt']['text'] == 'The amber box is on the north shelf.'
    assert support['source_url'] == 'https://bee.example/freebee/#recording=sample&at=0'
    assert support['timing_available'] and result['answer']['provenance']['served_model'] == 'synthetic-unit'
    assert app.service.submit('sample', data) == result
    with pytest.raises(RecallConflict): app.service.submit('sample', dict(data, authorize_remote_context=True))
    assert len(app.service.history_list('sample', 'recall')) == 1
    encrypted = b''.join(path.read_bytes() for path in app.vault.root.iterdir())
    assert b'amber box' not in encrypted


@pytest.mark.parametrize('bad', [
    {'contract': CONTRACT, 'status': 'answered', 'claims': []},
    {'contract': CONTRACT, 'status': 'insufficient_evidence', 'claims': [{'statement': 'a guess.', 'origin': 'transcript', 'citations': ['S0']}]},
    {'contract': CONTRACT, 'status': 'answered', 'claims': [{'statement': 'invented.', 'origin': 'transcript', 'citations': ['S999']}]},
    {'contract': CONTRACT, 'status': 'answered', 'claims': [{'statement': 'yes.', 'origin': 'transcript', 'citations': ['S0', 'S0']}]},
    {'contract': CONTRACT, 'status': 'answered', 'claims': [{'statement': 'yes.', 'origin': [], 'citations': ['S0']}]},
    {'contract': CONTRACT, 'status': 'answered', 'claims': [{'statement': 'The transcript says yes.', 'origin': 'transcript', 'citations': ['S0']}]},
    {'contract': CONTRACT, 'status': 'conflicting_evidence', 'claims': [{'statement': 'yes.', 'origin': 'transcript', 'citations': ['S0']}]},
    {'contract': CONTRACT, 'status': 'answered', 'claims': [{'statement': 'yes.', 'origin': 'transcript', 'citations': ['S0'], 'extra': 1}]},
    {'status': 'answered', 'claims': [{'text': 'The transcript says legacy shape.', 'citations': ['S0']}]},
])
def test_invalid_claims_never_publish(app, bad):
    job = submit(app)
    app.service.generate = lambda *args, **kwargs: (bad, {})
    app.service.run(job['id'])
    assert app.service.get('sample', job['id'])['state'] == 'failed'
    assert not app.service.data['answers'] and not app.service.history_list('sample')


def test_conflicts_require_two_attributed_sides_and_insufficiency_has_no_claims(app):
    preview = app.service.preview('sample', selection(app))
    response = {'contract': CONTRACT, 'status': 'conflicting_evidence', 'claims': [
        {'statement': 'first north shelf.', 'origin': 'transcript', 'citations': ['S0']},
        {'statement': 'later south shelf.', 'origin': 'transcript', 'citations': ['S1']}]}
    assert validate_answer(response, preview)['status'] == 'conflicting_evidence'
    assert validate_answer({'contract': CONTRACT, 'status': 'insufficient_evidence', 'claims': []}, preview)['claims'] == []


def test_legacy_offsets_are_not_sent_as_source_times_or_linked(app):
    entry = app.store.get('sample'); entry['transcript'].pop('audio_timeline')
    app.store.update('sample', transcript=entry['transcript'], notify=True)
    job = submit(app)
    app.service.run(job['id'])
    evidence = json.loads(app.calls[0][1]['content'])
    assert evidence['recording']['timing_available'] is False
    assert 'start_s' not in evidence['transcript'][0]
    support = app.service.get('sample', job['id'])['answer']['claims'][0]['support'][0]
    assert support['start_s'] is None and '&at=' not in support['source_url']


@pytest.mark.parametrize('mutation', ['source', 'labels', 'profile', 'permission', 'context', 'delete'])
def test_midflight_changes_cannot_publish_or_archive_a_result(app, mutation):
    attached = context(app)
    if mutation == 'permission':
        app.config['inference']['summary'].update(base_url='https://synthetic.example', allow_remote=True, remote_since=1)
        app.store.update('sample', inference_permissions=recording_permissions(app.config, 100000))
    enable(app)
    receipt = app.service.preview('sample', selection(app, context_ids=[attached['id']]))
    job = app.service.submit('sample', request(receipt, authorize_remote_context=True))
    original = app.service.generate
    def generate(*args, **kwargs):
        result = original(*args, **kwargs)
        if mutation == 'source': app.store.update('sample', title='Changed note', notify=False)
        if mutation == 'labels':
            current = app.episodes.get('sample')
            app.episodes.save('sample', {'source_revision': current['source_revision'],
                'expected_revision': current['revision'], 'trip_label': 'Changed label', 'episodes': []})
        if mutation == 'profile': app.config['inference']['summary']['model'] = 'changed-model'
        if mutation == 'permission': app.store.update('sample', inference_permissions={})
        if mutation == 'context': app.integrations.delete_context(attached['id'])
        if mutation == 'delete': app.store.delete('sample')
        return result
    app.service.generate = generate
    app.service.run(job['id'])
    assert not app.service.data['answers']
    assert not app.service.data['history']['references'].get('sample')


def test_remote_recording_and_context_permissions_are_separate(app):
    attached = context(app)
    app.config['inference']['summary'].update(base_url='https://synthetic.example', allow_remote=True, remote_since=1)
    enable(app)
    receipt = app.service.preview('sample', selection(app, context_ids=[attached['id']]))
    with pytest.raises(Exception): app.service.submit('sample', request(receipt, authorize_remote_context=True))
    app.store.update('sample', inference_permissions=recording_permissions(app.config, 100000))
    with pytest.raises(RecallConflict): app.service.submit('sample', request(receipt))
    job = app.service.submit('sample', request(receipt, authorize_remote_context=True))
    assert job['state'] == 'queued'


def test_remote_owner_labels_need_separate_context_permission(app):
    current = app.episodes.get('sample')
    app.episodes.save('sample', {'source_revision': current['source_revision'], 'expected_revision': current['revision'],
        'trip_label': 'Synthetic owner label', 'episodes': []})
    app.config['inference']['summary'].update(base_url='https://synthetic.example', allow_remote=True, remote_since=1)
    app.store.update('sample', inference_permissions=recording_permissions(app.config, 100000))
    enable(app)
    receipt = app.service.preview('sample', selection(app, include_labels=True))
    with pytest.raises(RecallConflict): app.service.submit('sample', request(receipt))
    assert app.service.submit('sample', request(receipt, authorize_remote_context=True))['state'] == 'queued'


def test_citation_origin_cannot_be_relabelled_or_mixed(app):
    attached = context(app)
    preview = app.service.preview('sample', selection(app, context_ids=[attached['id']]))
    for origin, citations in [
        ('owner', ['S0']),
        ('transcript', ['C:' + attached['id'] + ':0']),
        ('transcript', ['S0', 'C:' + attached['id'] + ':0'])]:
        with pytest.raises(InvalidAnswer):
            validate_answer({'contract': CONTRACT, 'status': 'answered', 'claims': [
                {'statement': 'a generated statement.', 'origin': origin, 'citations': citations}]}, preview)


def test_restart_interrupts_without_dispatch_or_duplicate_retry(app):
    job = submit(app)
    restored = RecallService(app.vault, app.store, app.episodes, app.integrations, app.config,
                            generate=lambda *args, **kwargs: pytest.fail('Unexpected restart inference'))
    restored.run(job['id'])
    assert restored.get('sample', job['id'])['state'] == 'interrupted'
    assert 'preview' not in restored.data['jobs'][job['id']]


def test_context_deletion_and_source_deletion_purge_historical_answers(app):
    attached = context(app)
    job = submit(app, context_ids=[attached['id']]); app.service.run(job['id'])
    assert app.service.history_list('sample')
    app.store.update('sample', title='Superseded source', notify=True)
    assert app.service.get('sample', job['id'])['state'] == 'invalidated'
    assert app.service.history_list('sample')
    app.integrations.on_context_deleted = None  # missed callback still fails closed on read
    app.integrations.delete_context(attached['id'])
    assert app.service.history_list('sample') == []
    app.store.delete('sample')
    assert not app.service.data['jobs'] and not app.service.data['history']['references']


def test_failed_result_commit_cannot_expose_uncommitted_answer(app, monkeypatch):
    job = submit(app)
    write = app.vault.write_json
    def fail(name, value):
        if name == 'recall' and value['answers']: raise OSError('Synthetic answer commit failure')
        return write(name, value)
    monkeypatch.setattr(app.vault, 'write_json', fail)
    app.service.run(job['id'])
    assert app.service.get('sample', job['id'])['state'] == 'failed'
    assert not app.service.data['answers'] and not app.service.history_list('sample')
    assert not app.vault.read_json('recall')['answers']


def test_returned_model_identity_must_match_the_evaluated_model(app):
    job = submit(app)
    original = app.service.generate
    def replaced(*args, **kwargs):
        value, provenance = original(*args, **kwargs)
        provenance['served_model'] = 'unevaluated-replacement'
        return value, provenance
    app.service.generate = replaced
    app.service.run(job['id'])
    assert app.service.get('sample', job['id'])['state'] == 'failed'
    assert not app.service.data['answers']


def test_quote_fallback_is_bounded_by_the_already_selected_scope(app):
    current = app.episodes.get('sample')
    app.episodes.save('sample', {'source_revision': current['source_revision'], 'expected_revision': current['revision'],
        'episodes': [{'id': 'only-first', 'start_s': 0, 'end_s': 10, 'label': ''}], 'trip_label': ''})
    preview = app.service.preview('sample', selection(app, episode_ids=['only-first'], question='Which storage location?'))
    body = json.loads(preview['messages'][1]['content'])
    assert [row['id'] for row in body['transcript']] == ['S0']
    assert 'south shelf' not in json.dumps(body)
    small = app.service.preview('sample', selection(app, episode_ids=['only-first'], question='Which storage location?', transcript_budget_chars=1))
    assert json.loads(small['messages'][1]['content'])['transcript'] == []


def test_recovery_archive_becomes_owner_history_without_execution(app):
    job = submit(app); app.service.run(job['id'])
    data = app.vault.read_json('recall')
    data['recovery_archive'] = {'jobs': data['jobs'], 'answers': data['answers']}
    data.update(jobs={}, answers={}, quality_gates={})
    app.vault.write_json('recall', data)
    restored = RecallService(app.vault, app.store, app.episodes, app.integrations, app.config)
    assert not restored.list('sample') and not restored.quality()['enabled']
    assert restored.history_list('sample') and 'recovery_archive' not in restored.data


def typed(statement='the amber box is on the north shelf.', origin='transcript', citations=None, status='answered'):
    return {'contract': CONTRACT, 'status': status, 'claims': [
        {'statement': statement, 'origin': origin, 'citations': citations or ['S0']}]}


def test_dynamic_schema_enums_are_selected_source_specific_and_manifest_bound(app):
    attached = context(app)
    preview = app.service.preview('sample', selection(app, context_ids=[attached['id']]))
    body = json.loads(preview['messages'][1]['content'])
    assert preview['answer_schema'] == generation_schema(body)
    branches = preview['answer_schema']['properties']['claims']['items']['oneOf']
    by_origin = {row['properties']['origin']['enum'][0]: row for row in branches}
    assert set(by_origin) == {'transcript', 'observation'}
    assert by_origin['transcript']['properties']['citations']['items']['enum'] == ['S0', 'S1']
    assert by_origin['observation']['properties']['citations']['items']['enum'] == ['C:' + attached['id'] + ':0']
    assert preview['manifest']['answer_schema_sha256'] == digest(preview['answer_schema'])
    altered = copy.deepcopy(preview)
    altered['answer_schema']['properties']['claims']['items']['oneOf'][0]['properties']['citations']['items']['enum'].append('S999')
    with pytest.raises(InvalidAnswer, match='schema differs'): validate_answer(typed(), altered)
    altered = copy.deepcopy(preview)
    body['answer_schema'] = altered['answer_schema'] = {'type': 'object'}
    altered['messages'][1]['content'] = json.dumps(body)
    altered['manifest']['messages_sha256'] = digest(altered['messages'])
    altered['manifest']['answer_schema_sha256'] = digest(altered['answer_schema'])
    # A mutually edited schema/hash is still rejected against the selected evidence.
    with pytest.raises(InvalidAnswer, match='schema differs'): validate_answer(typed(), altered)


def test_no_evidence_grammar_allows_no_claims_and_still_requires_insufficiency(app):
    preview = app.service.preview('sample', selection(app, transcript_budget_chars=1))
    assert preview['answer_schema']['properties']['claims']['maxItems'] == 0
    assert not validate_answer({'contract': CONTRACT, 'status': 'insufficient_evidence', 'claims': []}, preview)['claims']
    with pytest.raises(InvalidAnswer): validate_answer(typed(), preview)


def test_mixed_source_conflict_has_separate_deterministic_attributions(app):
    current = app.episodes.get('sample')
    app.episodes.save('sample', {'source_revision': current['source_revision'], 'expected_revision': current['revision'],
        'trip_label': 'Owner says east shelf', 'episodes': []})
    preview = app.service.preview('sample', selection(app, include_labels=True))
    response = typed(status='conflicting_evidence')
    response['claims'].append({'statement': 'east shelf.', 'origin': 'owner', 'citations': ['L:trip']})
    answer = validate_answer(response, preview)
    assert answer['claims'][0]['text'].startswith('The transcript says ')
    assert answer['claims'][1]['text'] == 'The owner asserts east shelf.'
    assert answer['claims'][1]['support'][0]['evidence_id'] == 'L:trip'
    assert answer['validation']['semantic_entailment'] == 'not-proven-by-structural-validator'
    # Deterministic attribution does not silently certify a wrong paraphrase.
    wrong = validate_answer(typed('the box is on the moon.'), preview)
    assert wrong['validation']['semantic_entailment'] == 'not-proven-by-structural-validator'


@pytest.mark.parametrize('statement', ['see https://example.invalid', 'yes [S0]', '\x00hidden', ' The owner asserts spoofed.'])
def test_generated_statement_cannot_embed_links_citations_or_duplicate_attribution(app, statement):
    with pytest.raises(InvalidAnswer): validate_answer(typed(statement), app.service.preview('sample', selection(app)))


def test_source_round_trip_keeps_schema_bound_but_never_revives_review_or_job(app):
    enable(app)
    original = app.store.get('sample')
    receipt = app.service.preview('sample', selection(app))
    job = app.service.submit('sample', request(receipt))
    app.store.on_change = None  # Lazy checks must work after missed callbacks.
    changed = copy.deepcopy(original['transcript']); changed['segments'][0]['text'] = 'Changed source.'
    app.store.update('sample', transcript=changed)
    app.store.update('sample', transcript=original['transcript'])
    after = app.service.preview('sample', selection(app))
    assert after['answer_schema'] == receipt['answer_schema']
    assert after['manifest']['answer_schema_sha256'] == digest(after['answer_schema'])
    assert after['manifest']['source_revision'] != receipt['manifest']['source_revision']
    assert after['preview_digest'] != receipt['preview_digest']
    app.service.run(job['id'])
    assert app.service.get('sample', job['id'])['state'] == 'invalidated' and not app.calls


def test_old_gate_and_legacy_public_history_remain_readable_but_cannot_enable(app):
    job = submit(app); app.service.run(job['id'])
    previous = app.vault.read_json('recall')
    old_gate = {'version': 1, 'passed': True, 'profile_digest': profile(app.config, 'summary').fingerprint,
                'pipeline_digest': 'legacy', 'cases': 32}
    previous['quality_gates'] = {profile(app.config, 'summary').fingerprint: old_gate}
    previous.pop('quality_reports', None)
    previous['jobs'][job['id']]['pipeline_digest'] = 'legacy'
    legacy = previous['answers'][job['id']]
    legacy['validation'] = {'contract': 'claims-v1', 'citations': 'verified'}
    app.service._archive(previous, legacy, reason='legacy-public-format')
    app.vault.write_json('recall', previous)
    restored = RecallService(app.vault, app.store, app.episodes, app.integrations, app.config)
    assert not restored.quality()['enabled']
    assert restored.data['quality_gates'][profile(app.config, 'summary').fingerprint] == old_gate
    versions = restored.history_list('sample')
    payloads = [restored.history_get('sample', row['version_id'])['payload'] for row in versions]
    assert any(row['validation']['contract'] == 'claims-v1' and row['claims'][0]['text'].startswith('The transcript says ')
               for row in payloads)
    assert not restored.data['answers']


def test_failed_quality_reports_are_append_only_and_recording_does_not_enable(app):
    report = gate(profile(app.config, 'summary')); report.update(passed=False, unsupported_claims=1)
    first = app.service.record_quality_report(report)
    second_report = dict(report, unsupported_claims=2)
    second = app.service.record_quality_report(second_report)
    assert first != second and not app.service.quality()['enabled']
    assert app.service.data['quality_reports'][first]['unsupported_claims'] == 1
    assert app.service.data['quality_reports'][second]['unsupported_claims'] == 2
    enable(app)
    assert app.service.quality()['enabled']
    assert first in app.service.data['quality_reports'] and second in app.service.data['quality_reports']
    changed = gate(profile(app.config, 'summary')); changed['fixture_digest'] = '9' * 64
    with pytest.raises(ValueError, match='immutable'): app.service.install_quality_gate(changed)
