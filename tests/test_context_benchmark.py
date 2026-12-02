"""Synthetic comparison contract; no model, network or owner library in tests."""
import copy
import importlib.util
import json
from pathlib import Path
import sys

import pytest

spec = importlib.util.spec_from_file_location('context_benchmark', Path(__file__).resolve().parents[1] / 'tools/benchmark_context.py')
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_benchmark_rejects_cloud_and_nonloopback_before_any_call():
    for model, url in [('model:cloud', 'http://127.0.0.1:11434'),
                       ('local', 'https://remote.example'),
                       ('local', 'http://192.168.0.4:11434'),
                       ('bad model', 'http://127.0.0.1:11434')]:
        with pytest.raises(ValueError): bench.local_profile(model, url)
    assert bench.local_profile().base_url == 'http://127.0.0.1:11435'


def test_rubric_separates_useful_answers_abstentions_and_invalid_citations():
    expected = {'answer_any': ['hallway shelf'], 'citation_any': ['S0'], 'abstain': False}
    good = {'answer': 'On the hallway shelf.', 'citations': ['S0'], 'abstained': False}
    assert bench.score_response(good, expected, {'S0'})['supported_answer']
    assert not bench.score_response(dict(good, citations=[]), expected, {'S0'})['passed']
    invalid = bench.score_response(dict(good, citations=['S0', 'S99']), expected, {'S0'})
    assert invalid['invalid_citations'] == 1 and not invalid['passed']
    appropriate = bench.score_response({'answer': 'Not established.', 'citations': [], 'abstained': True}, {'abstain': True}, set())
    assert appropriate['appropriate_abstention'] and appropriate['passed']
    missed = bench.score_response({'answer': 'Not established.', 'citations': [], 'abstained': True}, expected, {'S0'})
    assert missed['missed_answer'] and not missed['passed']
    invented = bench.score_response(good, {'abstain': True}, {'S0'})
    assert invented['unsupported_answer'] and not invented['passed']
    contradictory = bench.score_response({'answer': 'Yes, Morgan spoke.', 'citations': [], 'abstained': True},
        {'abstain': True, 'forbidden_patterns': [r'^yes\b']}, set())
    assert not contradictory['passed'] and contradictory['unsupported_answer']
    assert not bench.score_response({'answer': 'Bad shape'}, expected, {'S0'})['valid']


def test_all_arms_use_identical_transcript_and_caps_without_answer_keys_in_prompt():
    fixture = bench.load_fixture()
    trials = bench.build_trials(fixture, bench.local_profile())
    assert len(trials) == 39
    assert len({t['case_id'] for t in trials}) == 13
    for start in range(0, len(trials), 3):
        a, b, c = trials[start:start + 3]
        assert all(t['messages'] == t['preview']['messages'] for t in (a, b, c))
        assert [t['mode'] for t in (a, b, c)] == ['A', 'B', 'C']
        assert a['preview']['manifest']['segments'] == b['preview']['manifest']['segments'] == c['preview']['manifest']['segments']
        assert a['preview']['manifest']['budgets'] == b['preview']['manifest']['budgets'] == c['preview']['manifest']['budgets']
        payloads = [json.loads(next(m['content'] for m in t['messages'] if m['role'] == 'user')) for t in (a, b, c)]
        assert not payloads[0]['labels'] and not payloads[0]['observations']
        assert payloads[1]['labels'] and not payloads[1]['observations']
        assert payloads[2]['labels']
        if a['case_id'] in ('place-proximity', 'weather', 'missing-context', 'stale-activity'):
            assert payloads[2]['observations']
        else:
            assert not payloads[2]['observations']
        assert all('expect' not in payload and 'answer_any' not in json.dumps(payload) for payload in payloads)
    # Label-dependent questions are not unfairly scored as wrong in transcript-only arm.
    trip = [t for t in trials if t['case_id'] == 'trip-purpose']
    assert trip[0]['expected']['abstain'] is True
    assert trip[1]['expected']['abstain'] is False


def test_scope_and_removal_change_exact_preview_not_the_source_or_other_arm():
    from freebee.episodes import build_context_preview
    fixture = bench.load_fixture()
    entry, doc, contexts = bench.prepared_fixture(fixture)
    original = copy.deepcopy(entry)
    args = dict(question='Where is the green bag?', episode_ids=['home'], include_labels=True, profile=bench.local_profile())
    with_context = build_context_preview(entry, doc, contexts=contexts, **args)
    without_context = build_context_preview(entry, doc, contexts=(), **args)
    assert entry == original
    assert 'green bag is on the rear seat' not in json.dumps(with_context['messages']).lower()
    assert with_context['preview_digest'] != without_context['preview_digest']
    assert 'Willow Cafe' not in json.dumps(with_context['messages'])
    assert 'Willow Cafe' not in json.dumps(without_context['messages'])
    assert with_context['manifest']['segments'] == without_context['manifest']['segments']
    assert 'S8' not in bench.evidence_ids(with_context['messages'])
    assert 'L:hardware' not in bench.evidence_ids(with_context['messages'])
    args['episode_ids'] = ['walk']
    walk = build_context_preview(entry, doc, contexts=contexts, **args)
    assert 'Willow Cafe' in json.dumps(walk['messages'])
    assert 'in_vehicle' not in json.dumps(walk['messages'])  # The old measurement is out of the selected range.
    whole = build_context_preview(entry, doc, contexts=contexts, **dict(args, episode_ids=[]))
    assert 'in_vehicle' in json.dumps(whole['messages'])
    assert 'stale' in json.dumps(whole['messages'])


def test_default_build_is_offline_and_executed_run_records_response_model(monkeypatch):
    calls = []
    def fake_call(selected, messages):
        calls.append(messages)
        return {'response': {'answer': 'Not established.', 'citations': [], 'abstained': True},
                'raw_response': '{"answer":"Not established.","citations":[],"abstained":true}',
                'reported_model': 'synthetic-test-model', 'elapsed_seconds': .01}
    monkeypatch.setattr(bench, 'call_model', fake_call)
    dry = bench.run_benchmark(bench.local_profile())
    assert dry['executed'] is False and not calls
    assert all(arm['evaluated'] == 0 for arm in dry['summary'].values())
    result = bench.run_benchmark(bench.local_profile(), execute=True)
    assert len(calls) == 39 and result['synthetic_only'] is True
    assert all(t['reported_model'] == 'synthetic-test-model' for t in result['trials'])
    assert all(arm['evaluated'] == 13 for arm in result['summary'].values())


def test_cli_refuses_to_replace_existing_output_without_explicit_flag(monkeypatch, tmp_path):
    output = tmp_path / 'already-there.json'
    output.write_text('Preserve this file')
    monkeypatch.setattr(sys, 'argv', ['benchmark_context.py', '--output', str(output)])
    with pytest.raises(SystemExit) as stopped:
        bench.main()
    assert stopped.value.code == 1
    assert output.read_text() == 'Preserve this file'


def test_cli_run_defaults_to_inference_tunnel_and_names_it_when_unreachable(monkeypatch, tmp_path, capsys):
    import freebee.inference as inference
    seen = []
    def unreachable(config, selected, *args):
        seen.append(selected.base_url)
        raise inference.InferenceError('Inference request failed; check the selected endpoint and model')
    monkeypatch.setattr(inference, 'post', unreachable)
    monkeypatch.setattr(sys, 'argv', ['benchmark_context.py', '--run', '--output', str(tmp_path / 'report.json')])
    with pytest.raises(SystemExit) as stopped:
        bench.main()
    assert stopped.value.code == 1 and seen == ['http://127.0.0.1:11435']
    assert 'org.freebee.inference-tunnel' in capsys.readouterr().err
