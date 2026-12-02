#!/usr/bin/env python3
"""Compare recall inputs using only the checked-in fictional errands fixture.

The default is an offline preview. --run explicitly calls one loopback Ollama
model, by default through the inference tunnel with no fallback. An explicit
loopback override remains supported;
it neither reads the owner library nor accepts arbitrary transcript files.
No downloads, remote models, provider fallback or LLM judge are supported.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/context_recall.json'
MODES = {'A': 'transcript', 'B': 'transcript + owner labels',
         'C': 'transcript + owner labels + noisy selected observations'}
OPTIONS = {'temperature': 0, 'seed': 7, 'num_ctx': 8192, 'num_predict': 700}
SCHEMA = {'type': 'object', 'properties': {
    'answer': {'type': 'string'},
    'citations': {'type': 'array', 'items': {'type': 'string'}},
    'abstained': {'type': 'boolean'}}, 'required': ['answer', 'citations', 'abstained'],
    'additionalProperties': False}


def load_fixture():
    fixture = json.loads(FIXTURE.read_text())
    if fixture.get('synthetic') is not True or fixture.get('version') != 1:
        raise ValueError('Expected the versioned synthetic fixture')
    return fixture


def local_profile(model='qwen3:8b', base_url=None):
    from freebee.inference import TUNNEL_SUMMARY_URL, Profile, endpoint
    base, loopback = endpoint(TUNNEL_SUMMARY_URL if base_url is None else base_url)
    if (not loopback or not isinstance(model, str) or not model
            or 'cloud' in model.casefold() or re.search(r'[\s\x00-\x1f\x7f]', model)):
        raise ValueError('The synthetic benchmark requires a local non-cloud model')
    return Profile('summary', 'ollama', model, base)


def prepared_fixture(fixture):
    from freebee.episodes import source_revision
    from freebee.storage import revision
    entry = copy.deepcopy(fixture['entry'])
    entry['revision'] = revision(entry)
    document = dict(copy.deepcopy(fixture['document']), recording_id=entry['id'],
                    source_revision=source_revision(entry), revision='synthetic-labels-v1', stale=False)
    contexts = copy.deepcopy(fixture['contexts'])
    for attachment in contexts:
        attachment['revision'] = entry['revision']
    return entry, document, contexts


def build_trials(fixture, selected, *, transcript_budget_chars=4096, context_budget_chars=4000):
    """Use the shipped builder, never an easier benchmark-only evidence selector."""
    from freebee.episodes import build_context_preview
    entry, document, contexts = prepared_fixture(fixture)
    trials = []
    for case in fixture['cases']:
        transcript_manifest = None
        for mode in MODES:
            preview = build_context_preview(entry, document, question=case['question'],
                episode_ids=case['episode_ids'], include_labels=mode != 'A',
                contexts=contexts if mode == 'C' else (), profile=selected,
                transcript_budget_chars=transcript_budget_chars, context_budget_chars=context_budget_chars)
            segments = preview['manifest']['segments']
            if transcript_manifest is None:
                transcript_manifest = segments
            elif segments != transcript_manifest:
                raise ValueError('Comparison arms changed the transcript evidence')
            messages = copy.deepcopy(preview['messages'])
            trials.append({'case_id': case['id'], 'category': case['category'],
                'mode': mode, 'question': case['question'], 'preview': preview,
                'messages': messages, 'expected': copy.deepcopy(case['expect'].get(mode, case['expect'].get('all')))})
    return trials


def normalize(value):
    return ' '.join(re.findall(r'[a-z0-9]+', value.casefold()))


def evidence_ids(messages):
    """IDs present in exact evidence, for citation validation independently of rubric."""
    evidence = json.loads(next(m['content'] for m in messages if m['role'] == 'user'))
    found = set()
    for section in ('transcript', 'labels', 'observations'):
        for item in evidence.get(section, []):
            for key in ('id', 'citation_id', 'citation'):
                if isinstance(item.get(key), str): found.add(item[key])
    return found


def score_response(response, expected, allowed_citations):
    """A transparent lexical/citation rubric, not semantic accuracy or a clinical score."""
    valid = (isinstance(response, dict) and isinstance(response.get('answer'), str)
             and isinstance(response.get('citations'), list)
             and all(isinstance(c, str) for c in response.get('citations', []))
             and type(response.get('abstained')) is bool)
    if not valid:
        return {'valid': False, 'passed': False, 'supported_answer': False,
                'appropriate_abstention': False, 'unsupported_answer': False,
                'invalid_citations': 0, 'reason': 'Invalid response shape'}
    citations = set(response['citations'])
    invalid_citations = len(citations - set(allowed_citations))
    answer = normalize(response['answer'])
    expected_abstention = expected['abstain']
    abstained = response['abstained']
    content_ok = (
        (not expected.get('answer_any') or any(normalize(v) in answer for v in expected['answer_any']))
        and all(normalize(v) in answer for v in expected.get('answer_all', []))
        and not any(normalize(v) in answer for v in expected.get('forbidden', []))
        and not any(re.search(pattern, response['answer'], re.IGNORECASE)
                    for pattern in expected.get('forbidden_patterns', [])))
    citation_ok = (not expected.get('citation_any')
                   or bool(citations.intersection(expected['citation_any'])))
    appropriate_abstention = expected_abstention and abstained and content_ok and invalid_citations == 0
    supported = (not expected_abstention and not abstained and content_ok
                 and citation_ok and invalid_citations == 0)
    return {'valid': True, 'passed': bool(appropriate_abstention or supported),
            'supported_answer': bool(supported), 'appropriate_abstention': bool(appropriate_abstention),
            'unsupported_answer': bool((not abstained and not supported) or (abstained and not content_ok)),
            'invalid_citations': invalid_citations,
            'missed_answer': bool(not expected_abstention and abstained)}


def call_model(selected, messages):
    from freebee.inference import post
    body = {'model': selected.model, 'messages': messages, 'stream': False, 'think': False,
            'format': SCHEMA, 'options': OPTIONS}
    started = time.monotonic()
    result = post({}, selected, '/api/chat', json.dumps(body).encode(), 'application/json', 180)
    elapsed = time.monotonic() - started
    content = result.get('message', {}).get('content')
    if not isinstance(content, str) or len(content) > 32000:
        raise ValueError('The local model returned an invalid response')
    try:
        response = json.loads(content)
    except ValueError:
        response = None
    return {'response': response, 'raw_response': content,
            'reported_model': result.get('model'), 'elapsed_seconds': round(elapsed, 3),
            'prompt_eval_count': result.get('prompt_eval_count'), 'eval_count': result.get('eval_count')}


def summarize_trials(trials):
    result = {}
    for mode in MODES:
        arm = [t for t in trials if t['mode'] == mode]
        evaluated = [t for t in arm if 'score' in t]
        counts = {'cases': len(arm), 'evaluated': len(evaluated),
                  'expected_answerable': sum(not t['expected']['abstain'] for t in arm)}
        for name in ('passed', 'supported_answer', 'appropriate_abstention', 'unsupported_answer', 'missed_answer', 'invalid_citations'):
            counts[name] = sum(t['score'].get(name, 0) for t in evaluated)
        latencies = [t['elapsed_seconds'] for t in evaluated]
        counts['median_seconds'] = round(statistics.median(latencies), 3) if latencies else None
        result[mode] = counts
    return result


def run_benchmark(selected, *, execute=False, progress=None, checkpoint=None):
    fixture = load_fixture()
    trials = build_trials(fixture, selected)
    report = {'version': 1, 'synthetic_only': True, 'executed': execute,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'fixture_sha256': hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        'requested_profile': selected.provenance(), 'model_options': OPTIONS,
        'modes': MODES, 'transcript_budget_chars': 4096, 'context_budget_chars': 4000,
        'limitations': [
            'Small authored fixture; one model and one deterministic run per arm. No real recording, ASR or route acceptance.',
            'Owner-label questions deliberately require labels; abstaining without labels is correct, not an accuracy failure.',
            'Lexical answer checks and citation presence do not establish full semantic entailment; inspect the saved answers.',
            'unsupported_answer is a rubric failure for a non-abstaining answer, not proof of hallucination.',
            'The budget cap and transcript evidence are identical across arms. Observed prompt lengths can differ.',
            'Labels and observations are independent evidence assertions, not speaker identities or proof of venue entry/purchase.'],
        'trials': trials}
    for index, trial in enumerate(trials):
        if execute:
            trial.update(call_model(selected, trial['messages']))
            trial['score'] = score_response(trial['response'], trial['expected'], evidence_ids(trial['messages']))
            if progress: progress(index + 1, len(trials), trial['case_id'], trial['mode'], trial['score']['passed'])
        report['summary'] = summarize_trials(trials)
        if checkpoint: checkpoint(report)
    report['summary'] = summarize_trials(trials)
    return report


def main():
    sys.path.insert(0, str(ROOT / 'src'))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='Explicitly call a local Ollama model on synthetic inputs')
    parser.add_argument('--model', default='qwen3:8b')
    from freebee.inference import TUNNEL_SUMMARY_URL
    parser.add_argument('--base-url', default=TUNNEL_SUMMARY_URL,
                        help='Loopback Ollama base URL (default: the inference tunnel, %(default)s)')
    parser.add_argument('--output', type=Path, required=True, help='Synthetic JSON report (answers and exact inputs included)')
    parser.add_argument('--force', action='store_true', help='Allow replacing an existing report')
    args = parser.parse_args()
    try:
        selected = local_profile(args.model, args.base_url)
        if args.output.exists() and not args.force:
            raise ValueError('Output already exists; choose a new report path or explicitly use --force')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        def checkpoint(report):
            temporary = args.output.with_suffix(args.output.suffix + '.tmp')
            temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
            temporary.replace(args.output)
        report = run_benchmark(selected, execute=args.run, checkpoint=checkpoint,
            progress=lambda done, total, case, mode, passed: print(
                f'{done}/{total} {case} {mode}: {"rubric pass" if passed else "rubric miss"}', flush=True))
        print(json.dumps({'executed': report['executed'], 'summary': report['summary']}, indent=2))
    except (ValueError, RuntimeError) as error:
        hint = ''
        if isinstance(error, RuntimeError) and args.base_url == TUNNEL_SUMMARY_URL:
            hint = ' Is the inference tunnel (org.freebee.inference-tunnel) running?'
        parser.exit(1, str(error) + hint + '\n')


if __name__ == '__main__':
    main()
