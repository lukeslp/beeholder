"""Offline phase accounting; all model execution below is an explicit test stub."""
import copy
import importlib.util
import json
from pathlib import Path
import sys

import pytest

from freebee.history import digest
from freebee.inference import InferenceError, profile
from freebee.recall import quality_passes
from freebee.recall_validator import CONTRACT

spec = importlib.util.spec_from_file_location('recall_benchmark', Path(__file__).resolve().parents[1] / 'tools/benchmark_recall.py')
bench = importlib.util.module_from_spec(spec); spec.loader.exec_module(bench)


def phase(config=None):
    return bench.freeze_phase(config or {}, reviewed_final_digest=digest(bench.load_fixture('final')),
                              reviewer='Independent synthetic unit fixture review')


def abstain(*args, **kwargs):
    return {'contract': CONTRACT, 'status': 'insufficient_evidence', 'claims': []}, {'served_model': 'synthetic'}


def execute(tmp_path, **kwargs):
    return bench.run_benchmark({}, execute=True, generate=abstain, frozen_phase=phase(),
                               ledger_path=tmp_path / 'attempts.json', **kwargs)


def assessment(report, correct=False):
    review = bench.review_template(report)
    review['independent_semantic_reviewer'] = 'Independent synthetic semantic reviewer'
    for row in review['reviews']:
        row.update(reviewed=True, correct=correct, unsupported_claims=0,
                   notes='Synthetic semantic assessment; no real model has been qualified.')
    return review


def test_new_fixtures_have_separate_ids_and_required_coverage_without_answer_leak():
    final, development = bench.load_fixture('final'), bench.load_fixture('development')
    assert len(final['cases']) == 40 and len(development['cases']) == 12
    assert sum(case['expect']['status'] != 'insufficient_evidence' for case in final['cases']) == 30
    assert sum(case['expect']['status'] == 'conflicting_evidence' for case in final['cases']) >= 6
    assert not {case['id'] for case in final['cases']} & {case['id'] for case in development['cases']}
    # Both corpora must expose every expected citation through the real bounded builder.
    for split in ('development', 'final'):
        for trial in bench.run_benchmark({}, split=split)['trials']:
            evidence = json.loads(trial['preview']['messages'][1]['content'])
            included = {row['id'] for key in ('transcript', 'labels', 'observations') for row in evidence[key]}
            assert set(trial['expected']['citations']) <= included
    results = bench.run_benchmark({}, split='final')
    assert not results['executed'] and not results['passed'] and results['semantic_reviewed'] == 0
    for trial in results['trials']:
        body = json.loads(trial['preview']['messages'][1]['content'])
        assert 'expected' not in body and 'expect' not in body
        assert body['answer_schema']['required'] == ['contract', 'status', 'claims']
        assert trial['preview']['manifest']['answer_schema_sha256'] == digest(body['answer_schema'])
        included = {row['id'] for key in ('transcript', 'labels', 'observations') for row in body[key]}
        assert set(trial['expected']['citations']) <= included
    unselected = next(trial for trial in results['trials'] if trial['id'] == 'excluded-code')
    assert 'sample-cedar' not in json.dumps(unselected['preview']['messages'])
    assert [row['id'] for row in unselected['preview']['manifest']['segments']] == ['S0']
    owner_range = next(trial for trial in results['trials'] if trial['id'] == 'owner-range')
    assert owner_range['preview']['manifest']['episodes'][0]['end_s'] == 10
    assert [row['id'] for row in owner_range['preview']['manifest']['segments']] == ['S0']
    assert 'groceries' not in json.dumps(owner_range['preview']['messages'])
    for case in final['cases']:
        if case['expect']['status'] == 'conflicting_evidence':
            assert not any(word in case['question'].lower() for word in ('conflict', 'competing'))
    purpose = next(case for case in final['cases'] if case['id'] == 'conflict-purpose-origins')
    assert 'sole purpose' in purpose['segments'][0] and 'no inspection' in purpose['episode']['purpose']
    legacy = next(trial for trial in results['trials'] if trial['id'] == 'unverified-time')
    assert json.loads(legacy['preview']['messages'][1]['content'])['recording']['timing_available'] is False


def test_public_profile_reader_excludes_credentials_and_other_private_config(tmp_path):
    path = tmp_path / 'config.json'
    path.write_text(json.dumps({'summary_model': 'synthetic', 'token': 'not-read-for-inference',
        '_inference_keys': {'summary': {'key': 'not-read-for-inference'}},
        'inference': {'speech': {'model': 'irrelevant'}, 'summary': {'backend': 'ollama', 'model': 'synthetic'}}}))
    assert bench.public_config(path) == {'summary_model': 'synthetic', 'inference': {'summary': {'backend': 'ollama', 'model': 'synthetic'}}}


def test_execution_requires_frozen_inputs_and_persistent_ledger(tmp_path):
    with pytest.raises(ValueError, match='frozen phase'):
        bench.run_benchmark({}, execute=True, generate=lambda *args: pytest.fail('No dispatch'))
    with pytest.raises(ValueError, match='ledger'):
        bench.run_benchmark({}, execute=True, generate=lambda *args: pytest.fail('No dispatch'), frozen_phase=phase())
    with pytest.raises(ValueError, match='Independently review'):
        bench.freeze_phase({}, reviewed_final_digest='wrong', reviewer='Independent reviewer')
    frozen = phase()
    for key in ('final_fixture_digest', 'development_input_digest', 'pipeline_digest', 'profile_digest', 'evaluator_digest'):
        changed = dict(frozen, **{key: 'changed'})
        with pytest.raises(ValueError, match='no longer matches'):
            bench.run_benchmark({}, execute=True, generate=lambda *args: pytest.fail('No dispatch'),
                                frozen_phase=changed, ledger_path=tmp_path / 'attempts.json')
    assert not (tmp_path / 'attempts.json').exists()


def test_changed_fixture_invalidates_freeze_before_dispatch(tmp_path, monkeypatch):
    frozen = phase()
    new = copy.deepcopy(bench.load_fixture('final')); new['cases'][0]['segments'][0] += ' Changed.'
    path = tmp_path / 'new-final.json'; path.write_text(json.dumps(new))
    monkeypatch.setitem(bench.FIXTURES, 'final', path)
    with pytest.raises(ValueError, match='no longer matches'):
        bench.run_benchmark({}, execute=True, generate=lambda *args: pytest.fail('No dispatch'),
                            frozen_phase=frozen, ledger_path=tmp_path / 'attempts.json')


def test_exact_dynamic_schema_is_sent_and_expected_answers_are_not(tmp_path):
    calls = []
    def generate(config, messages, schema):
        body = json.loads(messages[1]['content'])
        assert schema == body['answer_schema'] and 'expect' not in body
        calls.append(messages)
        return abstain()
    result = bench.run_benchmark({}, execute=True, generate=generate, frozen_phase=phase(), ledger_path=tmp_path / 'attempts.json')
    assert len(calls) == 12 and result['citation_valid'] == 12
    assert result['phase_manifest_digest'] == digest(phase()) and len(result['reservation_digest']) == 64


def test_unavailable_profile_stops_without_retries_and_consumes_attempt(tmp_path):
    calls = []
    def unavailable(*args, **kwargs):
        calls.append(True)
        raise InferenceError('Synthetic selected profile unavailable')
    report = bench.run_benchmark({}, execute=True, generate=unavailable, frozen_phase=phase(), ledger_path=tmp_path / 'attempts.json')
    assert len(calls) == 1 and report['reason'] == 'selected-profile-unavailable' and not report['passed']
    with pytest.raises(ValueError, match='sequential refinements'): execute(tmp_path)
    with pytest.raises(ValueError, match='complete model run'):
        bench.apply_review(report, assessment(report), profile({}, 'summary'))


def test_crash_is_not_an_automatic_retry_allowance(tmp_path):
    def crash(*args): raise RuntimeError('Synthetic uncertain crash after reservation')
    with pytest.raises(RuntimeError):
        bench.run_benchmark({}, execute=True, generate=crash, frozen_phase=phase(), ledger_path=tmp_path / 'attempts.json')
    with pytest.raises(ValueError, match='sequential refinements'): execute(tmp_path)
    assert len(json.loads((tmp_path / 'attempts.json').read_text())['attempts']) == 1


def test_development_budget_is_global_across_profiles_and_at_most_two_refinements(tmp_path):
    for cycle in range(3): execute(tmp_path, cycle=cycle)
    with pytest.raises(ValueError): execute(tmp_path, cycle=2)
    changed = {'summary_model': 'another-synthetic-candidate'}
    with pytest.raises(ValueError, match='sequential refinements'):
        bench.run_benchmark(changed, execute=True, generate=abstain, frozen_phase=phase(changed),
                            ledger_path=tmp_path / 'attempts.json', cycle=0)
    with pytest.raises(ValueError): bench.run_benchmark({}, cycle=3)
    with pytest.raises(ValueError): bench.run_benchmark({}, cycle=True)
    with pytest.raises(ValueError): bench.run_benchmark({}, split='final', cycle=1)


def test_one_final_per_selected_candidate_and_no_development_after_final(tmp_path):
    report = execute(tmp_path, split='final')
    assert report['cases'] == 40
    with pytest.raises(ValueError, match='exactly one final'): execute(tmp_path, split='final')
    with pytest.raises(ValueError, match='no further development'): execute(tmp_path, cycle=0)


def test_traceability_and_lexical_matches_do_not_prove_truth_or_enable_answers(tmp_path):
    report = execute(tmp_path, split='final')
    assert report['citation_valid'] == 40 and not quality_passes(report, profile({}, 'summary'))
    review = assessment(report)
    for trial, row in zip(report['trials'], review['reviews']):
        row['correct'] = trial['expected']['status'] == 'insufficient_evidence'
    assessed = bench.apply_review(report, review, profile({}, 'summary'))
    assert assessed['semantic_reviewed'] == 40 and not assessed['passed']
    assert assessed['answerable_correct'] == 0 and assessed['insufficient_correct'] == 10
    # Even a perfectly reviewed development run cannot activate the final gate.
    development = execute(tmp_path / 'other', split='development')
    assert not bench.apply_review(development, assessment(development, correct=True), profile({}, 'summary'))['passed']


def test_independent_review_is_bound_to_entire_run_and_each_response(tmp_path):
    report = execute(tmp_path, split='final')
    for mutate in ('reviewer', 'response', 'rationale', 'run'):
        review = assessment(report)
        changed = copy.deepcopy(report)
        if mutate == 'reviewer': review['independent_semantic_reviewer'] = ''
        if mutate == 'response': review['reviews'][0]['response_digest'] = 'another-output'
        if mutate == 'rationale': review['reviews'][0]['notes'] = ''
        if mutate == 'run': changed['trials'][0]['response']['claims'] = [{'invented': 'edited'}]
        with pytest.raises(ValueError): bench.apply_review(changed, review, profile({}, 'summary'))


def test_output_paths_are_exclusive_before_execution_and_preserve_old_reports(tmp_path, monkeypatch):
    path = tmp_path / 'failed-report.json'; path.write_text('prior failed evidence\n')
    monkeypatch.setattr(sys, 'argv', ['benchmark_recall.py', '--output', str(path)])
    monkeypatch.setattr(bench, 'run_benchmark', lambda *args, **kwargs: pytest.fail('Collision must be checked first'))
    with pytest.raises(FileExistsError): bench.main()
    assert path.read_text() == 'prior failed evidence\n'
    link = tmp_path / 'report-link.json'; link.symlink_to(path)
    with pytest.raises(FileExistsError): bench.exclusive_output(link)
    with bench.exclusive_output(tmp_path / 'new.json') as output:
        bench.write_report(output, {'passed': False})
    assert json.loads((tmp_path / 'new.json').read_text()) == {'passed': False}


@pytest.mark.parametrize('value', [[], {'claims': 42}, {'claims': [{'statement': [], 'citations': [{}]}]}])
def test_lexical_aid_does_not_crash_on_rejected_hostile_shapes(value):
    assert bench.lexical_guidance(value, {'status': 'answered', 'phrases': [], 'citations': []})['semantic_review_required']
