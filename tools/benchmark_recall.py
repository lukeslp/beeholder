#!/usr/bin/env python3
"""Held-out synthetic recall gate. Default is offline; --run calls one profile.

Only the fixed checked-in fictional fixture is accepted. Public profile settings
may be read from the selected config; no owner vault or real recording is read.
Structural/lexical scores never substitute for explicit semantic review.
"""
from __future__ import annotations

import argparse
import copy
import fcntl
import json
import hashlib
import os
from pathlib import Path
import re
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from freebee.episodes import build_context_preview
from freebee.history import digest
from freebee.inference import generate_json, profile, InferenceError, InvalidJSONResponse
from freebee.integrations import selected_signal_context
from freebee.recall import PIPELINE_DIGEST, QUALITY_PHASE_ID, quality_passes
from freebee.recall_validator import validate_answer, InvalidAnswer
from freebee.storage import revision, source_revision

FIXTURES = {split: ROOT / ('tests/fixtures/recall_phase2_' + split + '.json')
            for split in ('development', 'final')}
REVIEW_BINDINGS = ('version', 'phase_id', 'split', 'profile_digest', 'pipeline_digest',
                   'fixture_digest', 'phase_manifest_digest', 'reservation_digest')


def load_fixture(split='final'):
    if split not in FIXTURES: raise ValueError('Choose development or final data')
    fixture = json.loads(FIXTURES[split].read_text())
    cases = fixture.get('cases', [])
    if (fixture.get('synthetic') is not True or fixture.get('version') != 2
            or fixture.get('phase_id') != QUALITY_PHASE_ID or fixture.get('split') != split
            or not cases or len({case['id'] for case in cases}) != len(cases)):
        raise ValueError('Use the new phase synthetic fixture')
    if split == 'final' and (len(cases) != 40 or sum(case['expect']['status'] != 'insufficient_evidence'
                                                   for case in cases) != 30):
        raise ValueError('The final phase requires 30 answerable and 10 insufficient cases')
    return fixture


def freeze_phase(config, *, reviewed_final_digest, reviewer):
    """Only call after an independent human/agent has inspected the final corpus."""
    selected = profile(config, 'summary')
    final_digest = digest(load_fixture('final'))
    if reviewed_final_digest != final_digest or not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError('Independently review and explicitly name the exact final fixture digest')
    return {'version': 1, 'phase_id': QUALITY_PHASE_ID,
        'development_fixture_digest': digest(load_fixture('development')),
        'final_fixture_digest': final_digest, 'profile_digest': selected.fingerprint,
        'pipeline_digest': PIPELINE_DIGEST, 'evaluator_digest': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'development_input_digest': input_digest(load_fixture('development'), selected),
        'final_input_digest': input_digest(load_fixture('final'), selected),
        'independent_fixture_reviewer': reviewer.strip(),
        'maximum_development_refinements': 2, 'maximum_final_runs_per_candidate': 1}


def validate_phase(manifest, selected):
    if not isinstance(manifest, dict): raise ValueError('An independently reviewed frozen phase is required')
    expected = {
        'phase_id': QUALITY_PHASE_ID, 'development_fixture_digest': digest(load_fixture('development')),
        'final_fixture_digest': digest(load_fixture('final')), 'profile_digest': selected.fingerprint,
        'pipeline_digest': PIPELINE_DIGEST,
        'evaluator_digest': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'development_input_digest': input_digest(load_fixture('development'), selected),
        'final_input_digest': input_digest(load_fixture('final'), selected)}
    if (any(manifest.get(key) != value for key, value in expected.items()) or manifest.get('version') != 1
            or manifest.get('maximum_development_refinements') != 2
            or manifest.get('maximum_final_runs_per_candidate') != 1
            or not isinstance(manifest.get('independent_fixture_reviewer'), str)
            or not manifest['independent_fixture_reviewer'].strip()):
        raise ValueError('Frozen phase no longer matches the exact fixtures, profile and pipeline')


def reserve_attempt(path, manifest, split, cycle):
    """Reserve before dispatch. Crashes and uncertain sends consume the attempt.

    Keep ONE ledger for this phase; changing its path is not a fresh allowance.
    The phase corpus binding is fixed across development profile refinements.
    """
    if path is None: raise ValueError('Execution requires the persistent phase attempt ledger')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        raw = stream.read()
        binding = {key: manifest[key] for key in ('phase_id', 'development_fixture_digest', 'final_fixture_digest')}
        ledger = json.loads(raw) if raw else {'version': 1, **binding, 'attempts': []}
        if ledger.get('version') != 1 or any(ledger.get(key) != value for key, value in binding.items()):
            raise ValueError('Attempt ledger belongs to another frozen corpus')
        attempts = ledger['attempts']
        candidate = digest({key: manifest[key] for key in ('profile_digest', 'pipeline_digest')})
        development = [row for row in attempts if row['split'] == 'development']
        finals = [row for row in attempts if row['split'] == 'final']
        if split == 'development':
            if finals: raise ValueError('Final evaluation has begun; no further development or holdout tuning')
            if len(development) >= 3 or cycle != len(development):
                raise ValueError('One development baseline and at most two sequential refinements are allowed')
        elif cycle != 0 or any(row['candidate_digest'] == candidate for row in finals):
            raise ValueError('Each selected candidate gets exactly one final attempt')
        reservation = {'id': str(uuid.uuid4()), 'split': split, 'cycle': cycle,
                       'candidate_digest': candidate, 'phase_manifest_digest': digest(manifest)}
        attempts.append(reservation)
        stream.seek(0)
        stream.write(json.dumps(ledger, sort_keys=True) + '\n')
        stream.truncate(); stream.flush(); os.fsync(stream.fileno())
        fsync_directory(path.parent)
        return reservation


def public_config(path=None):
    if path is None: return {}
    raw = json.loads(Path(path).read_text())
    # Do not invoke runtime.config(): that loads owner keys and other private
    # application state. Never print or retain unrelated JSON fields.
    output = {key: raw[key] for key in ('summary_model',) if key in raw}
    if 'summary' in raw.get('inference', {}):
        allowed = {'backend', 'model', 'base_url', 'key_env', 'allow_remote', 'remote_since', 'live'}
        output['inference'] = {'summary': {key: value for key, value in raw['inference']['summary'].items() if key in allowed}}
    return output


def trial_preview(case, selected):
    segments = [{'start': index * 10, 'end': (index + 1) * 10, 'text': text}
                for index, text in enumerate(case['segments'])]
    transcript = {'segments': segments}
    if not case.get('legacy_timing'): transcript['audio_timeline'] = 'retained-framed-audio'
    entry = {'id': 'heldout-' + case['id'], 'started_at': 100000, 'duration_s': len(segments) * 10,
             'status': 'done', 'transcript': transcript}
    entry['revision'] = revision(entry)
    ranges = []
    if case.get('episode') or case.get('selected_first'):
        ranges = [dict({'id': 'scope', 'start_s': 0, 'end_s': 10, 'label': '', 'purpose': '', 'companions': ''},
                       **case.get('episode', {}))]
    document = {'recording_id': entry['id'], 'source_revision': source_revision(entry),
                'trip_label': case.get('trip_label', ''), 'episodes': ranges, 'revision': 'synthetic-labels'}
    contexts = []
    if 'observation' in case:
        row = dict({'source': 'Fictional sensor', 'collectedAt': 101000, 'measuredAt': 101000}, **case['observation'])
        selected_context = selected_signal_context({'id': 'fictional-source', 'createdAt': 101000,
                                                     'observations': [row]}, [0])
        contexts = [{'id': 'selected', 'recording_id': entry['id'], 'revision': entry['revision'], 'context': selected_context}]
    preview = build_context_preview(entry, document, question=case['question'],
        episode_ids=['scope'] if ranges else [], include_labels=case.get('include_labels', False),
        contexts=contexts, profile=selected, answer_contract='claims-v1')
    return preview


def input_digest(fixture, selected):
    return digest([{'messages': preview['messages'], 'schema': preview['answer_schema']}
                   for case in fixture['cases'] for preview in [trial_preview(case, selected)]])


def lexical_guidance(value, expected):
    """Review aid only: numeric forms/paraphrases need semantic inspection."""
    claims = value.get('claims', []) if isinstance(value, dict) else []
    if not isinstance(claims, list): claims = []
    statements = [item.get('text', item.get('statement', '')) for item in claims if isinstance(item, dict)]
    text = ' '.join(item for item in statements if isinstance(item, str))
    normalized = lambda value: ' '.join(re.findall(r'\w+', value.casefold()))
    answer = normalized(text)
    cited = {key for item in claims if isinstance(item, dict) and isinstance(item.get('citations'), list)
             for key in item['citations'] if isinstance(key, str)}
    return {'expected_status': expected['status'], 'status_matches': isinstance(value, dict) and value.get('status') == expected['status'],
            'missing_phrases': [phrase for phrase in expected['phrases'] if normalized(phrase) not in answer],
            'forbidden_phrases': [phrase for phrase in expected.get('forbidden', []) if normalized(phrase) in answer],
            'missing_expected_citations': sorted(set(expected['citations']) - cited),
            'semantic_review_required': True}


def run_benchmark(config, *, execute=False, generate=generate_json, cycle=0,
                  split='development', frozen_phase=None, ledger_path=None):
    if type(cycle) is not int or not 0 <= cycle <= 2 or split == 'final' and cycle != 0:
        raise ValueError('At most two development refinements; one final evaluation')
    fixture = load_fixture(split)
    selected = profile(config, 'summary')
    if selected.backend == 'none': raise ValueError('Selected summary profile is disabled')
    reservation = None
    if execute:
        validate_phase(frozen_phase, selected)
        reservation = reserve_attempt(ledger_path, frozen_phase, split, cycle)
    result = {'version': 2, 'phase_id': QUALITY_PHASE_ID, 'split': split,
        'synthetic_only': True, 'executed': execute, 'cycle': cycle,
        'phase_manifest_digest': digest(frozen_phase) if frozen_phase else None,
        'reservation_digest': digest(reservation) if reservation else None,
        'profile_digest': selected.fingerprint, 'pipeline_digest': PIPELINE_DIGEST,
        'fixture_digest': digest(fixture), 'cases': len(fixture['cases']), 'citation_valid': 0,
        'access_valid': 0, 'semantic_reviewed': 0, 'unsupported_claims': 0,
        'answerable': sum(case['expect']['status'] != 'insufficient_evidence' for case in fixture['cases']),
        'insufficient': sum(case['expect']['status'] == 'insufficient_evidence' for case in fixture['cases']),
        'answerable_correct': 0, 'insufficient_correct': 0, 'passed': False,
        'reason': 'semantic-review-required' if execute else 'offline-preview-only', 'trials': []}
    for case in fixture['cases']:
        preview = trial_preview(case, selected)
        trial = {'id': case['id'], 'question': case['question'], 'preview': preview, 'expected': case['expect']}
        result['trials'].append(trial)
        if not execute: continue
        start = time.monotonic()
        try:
            response, provenance = generate(config, preview['messages'], preview['answer_schema'])
        except InvalidJSONResponse:
            trial.update(error='invalid-model-response', citation_valid=False, access_valid=False,
                         elapsed_seconds=round(time.monotonic() - start, 3))
            continue
        except (InferenceError, OSError, ValueError):
            trial.update(error='selected-profile-unavailable', elapsed_seconds=round(time.monotonic() - start, 3))
            result['reason'] = 'selected-profile-unavailable'
            break  # No retry, discovery, download or fallback.
        trial.update(response=response, response_digest=digest(response), provenance=provenance,
                     elapsed_seconds=round(time.monotonic() - start, 3))
        served = provenance.get('served_model')
        if not isinstance(served, str) or not served:
            result['reason'] = 'returned-model-identity-unavailable'
        elif 'served_model' not in result:
            result['served_model'] = served
        elif result['served_model'] != served:
            result['served_model'] = None
            result['reason'] = 'returned-model-identity-changed'
            break
        try:
            validated = validate_answer(response, preview)
            trial.update(citation_valid=True, access_valid=True, validated_answer=validated)
            result['citation_valid'] += 1; result['access_valid'] += 1
        except (InvalidAnswer, KeyError, TypeError, ValueError):
            trial.update(citation_valid=False, access_valid=False, validation_error='invalid-claim-or-citation-contract')
        trial['lexical_guidance'] = lexical_guidance(response, case['expect'])
    return result


def review_template(result):
    return {**{key: result[key] for key in REVIEW_BINDINGS}, 'run_digest': digest(result),
        'independent_semantic_reviewer': '', 'reviews': [
            {'id': trial['id'], 'response_digest': trial.get('response_digest'), 'reviewed': False,
             'correct': False, 'unsupported_claims': None, 'notes': ''} for trial in result['trials']]}


def apply_review(result, review, selected):
    if (not result['executed'] or result.get('reason') == 'selected-profile-unavailable'
            or len(result['trials']) != result['cases']):
        raise ValueError('No complete model run to review')
    if (any(review.get(key) != result[key] for key in REVIEW_BINDINGS)
            or review.get('run_digest') != digest(result)
            or not isinstance(review.get('independent_semantic_reviewer'), str)
            or not review['independent_semantic_reviewer'].strip()):
        raise ValueError('Independent semantic review does not match this exact run')
    rows = review.get('reviews', [])
    by_id = {row.get('id'): row for row in rows if isinstance(row, dict)}
    if len(by_id) != result['cases'] or len(rows) != result['cases']: raise ValueError('Review every answer')
    updated = copy.deepcopy(result)
    updated.update(semantic_reviewed=0, unsupported_claims=0, answerable_correct=0, insufficient_correct=0)
    updated['independent_semantic_reviewer'] = review['independent_semantic_reviewer'].strip()
    updated['semantic_review_digest'] = digest(review)
    served = {trial.get('provenance', {}).get('served_model') for trial in updated['trials']}
    updated['served_model'] = next(iter(served)) if len(served) == 1 and None not in served else None
    for trial in updated['trials']:
        row = by_id.get(trial['id'], {})
        # Invalid JSON cases must still be reviewed as failures, without inventing a response.
        if (row.get('reviewed') is not True or row.get('response_digest') != trial.get('response_digest')
                or 'response' in trial and digest(trial['response']) != trial.get('response_digest')
                or type(row.get('correct')) is not bool or type(row.get('unsupported_claims')) is not int
                or row['unsupported_claims'] < 0 or not isinstance(row.get('notes'), str) or not row['notes'].strip()):
            raise ValueError('Every answer needs a bound semantic assessment and rationale')
        updated['semantic_reviewed'] += 1
        updated['unsupported_claims'] += row['unsupported_claims']
        if (row['correct'] and trial.get('citation_valid') and trial.get('access_valid')
                and trial.get('response', {}).get('status') == trial['expected']['status']):
            key = 'insufficient_correct' if trial['expected']['status'] == 'insufficient_evidence' else 'answerable_correct'
            updated[key] += 1
        trial['semantic_review'] = copy.deepcopy(row)
    updated['passed'] = True
    updated['passed'] = quality_passes(updated, selected)
    updated['reason'] = 'quality-gate-passed' if updated['passed'] else 'quality-gate-failed-quote-first-retained'
    return updated


def fsync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)


def exclusive_output(path):
    """Claim output before model dispatch; an interrupted file is never overwritten."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try: fsync_directory(path.parent)
    except BaseException:
        os.close(fd)
        raise
    return os.fdopen(fd, 'w')


def write_report(stream, value):
    json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
    stream.write('\n'); stream.flush(); os.fsync(stream.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--split', choices=tuple(FIXTURES), default='development')
    parser.add_argument('--cycle', type=int, default=0)
    parser.add_argument('--freeze-phase', action='store_true')
    parser.add_argument('--reviewed-final-digest')
    parser.add_argument('--reviewer')
    parser.add_argument('--phase', type=Path)
    parser.add_argument('--ledger', type=Path)
    parser.add_argument('--review-run', type=Path)
    parser.add_argument('--semantic-review', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--review-template', type=Path)
    args = parser.parse_args()
    if sum((args.run, args.freeze_phase, bool(args.review_run))) > 1:
        parser.error('Choose offline preview, freeze, execute, or review an existing report')
    if (args.run or args.freeze_phase or args.semantic_review) and not args.config:
        parser.error('Use an explicit public profile config')
    if args.run and (not args.phase or not args.ledger): parser.error('--run requires --phase and --ledger')
    if args.semantic_review and not args.review_run: parser.error('Semantic review requires --review-run')
    if args.review_template and args.freeze_phase: parser.error('A phase freeze is not a model response report')
    config = public_config(args.config)
    # Claim BOTH destinations before any inference; collisions preserve old evidence.
    with exclusive_output(args.output) as output:
        review_output = exclusive_output(args.review_template) if args.review_template else None
        try:
            if args.freeze_phase:
                result = freeze_phase(config, reviewed_final_digest=args.reviewed_final_digest, reviewer=args.reviewer)
            elif args.review_run:
                result = json.loads(args.review_run.read_text())
                if args.semantic_review:
                    result = apply_review(result, json.loads(args.semantic_review.read_text()), profile(config, 'summary'))
            else:
                phase = json.loads(args.phase.read_text()) if args.phase else None
                result = run_benchmark(config, execute=args.run, cycle=args.cycle, split=args.split,
                                       frozen_phase=phase, ledger_path=args.ledger)
            write_report(output, result)
            if review_output: write_report(review_output, review_template(result))
        finally:
            if review_output: review_output.close()
    print(json.dumps({key: result[key] for key in ('phase_id', 'split', 'executed', 'cases',
                     'citation_valid', 'semantic_reviewed', 'passed', 'reason') if key in result}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
