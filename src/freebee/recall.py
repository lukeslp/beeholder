"""Owner-reviewed, durable recall jobs with no automatic inference or replay."""
from __future__ import annotations

import copy
import secrets
import time
import uuid

from .episodes import build_context_preview, SYSTEM_PROMPT
from .history import digest, empty_history, append_version, purge_versions, metadata, version
from .inference import generate_json, profile, require_recording_permission, InferenceError, JSON_GENERATION_SETTINGS
from .recall_validator import SCHEMA, claim_system_prompt, VALIDATOR_VERSION, validate_answer, InvalidAnswer

QUALITY_PHASE_ID = 'recall-typed-v2-2026-11-05'

PIPELINE_DIGEST = digest({'version': 'recall-jobs-v2-typed-schema', 'validator': VALIDATOR_VERSION,
                          'schema': SCHEMA, 'dynamic_schema': 'selected-origin-citation-enums-v1', 'generation': JSON_GENERATION_SETTINGS,
                          'retrieval': 'bounded-selected-scope-fallback-v2-verified-audio-clock',
                          'prompt': claim_system_prompt(SYSTEM_PROMPT)})
PENDING = {'queued', 'running'}


class RecallConflict(PermissionError):
    """Safe error text; caller maps this to a new-review response, normally 409."""


def quality_passes(report, selected):
    return bool(isinstance(report, dict) and report.get('version') == 2
        and report.get('phase_id') == QUALITY_PHASE_ID and report.get('split') == 'final'
        and report.get('executed') is True and report.get('synthetic_only') is True
        and report.get('cycle') == 0
        and isinstance(report.get('phase_manifest_digest'), str) and len(report['phase_manifest_digest']) == 64
        and isinstance(report.get('reservation_digest'), str) and len(report['reservation_digest']) == 64
        and report.get('profile_digest') == selected.fingerprint
        and report.get('pipeline_digest') == PIPELINE_DIGEST
        and isinstance(report.get('served_model'), str) and 1 <= len(report['served_model']) <= 256
        and isinstance(report.get('fixture_digest'), str) and len(report['fixture_digest']) == 64
        and type(report.get('cases')) is int and report['cases'] >= 40
        and report.get('citation_valid') == report['cases']
        and report.get('access_valid') == report['cases']
        and report.get('semantic_reviewed') == report['cases']
        and report.get('unsupported_claims') == 0
        and isinstance(report.get('independent_semantic_reviewer'), str) and bool(report['independent_semantic_reviewer'].strip())
        and isinstance(report.get('semantic_review_digest'), str) and len(report['semantic_review_digest']) == 64
        and type(report.get('insufficient')) is int and report['insufficient'] >= 10
        and report.get('insufficient_correct') == report['insufficient']
        and type(report.get('answerable')) is int and report['answerable'] >= 30
        and report['insufficient'] + report['answerable'] == report['cases']
        and type(report.get('answerable_correct')) is int
        and .9 <= report['answerable_correct'] / report['answerable'] <= 1
        and report.get('passed') is True)


class RecallService:
    def __init__(self, vault, store, episodes, integrations, config, *,
                 base_url='http://127.0.0.1:8740', clock=time.time, generate=generate_json):
        self.vault, self.store, self.episodes, self.integrations = vault, store, episodes, integrations
        self.config, self.base_url, self.clock, self.generate = config, base_url, clock, generate
        self.lock = store.lock
        self.previews = {}
        self.closed = False
        self.data = vault.read_json('recall', {'version': 1, 'jobs': {}, 'answers': {},
                                             'quality_gates': {}, 'quality_reports': {}, 'history': empty_history()})
        if not isinstance(self.data, dict) or self.data.get('version') != 1:
            raise ValueError('Unsupported recall storage')
        updated = copy.deepcopy(self.data)
        updated.setdefault('history', empty_history())
        archived = updated.pop('recovery_archive', {})
        for answer in archived.get('answers', {}).values():
            self._archive(updated, answer, reason='recovery-history')
        for job in updated['jobs'].values():
            if job['state'] in PENDING:
                job.update(state='interrupted', error='Fresh review is required after restart')
                job.pop('preview', None)
        if updated != self.data: self._commit(updated)
        for identity in {job['recording_id'] for job in self.data['jobs'].values()} | set(self.data['history']['references']):
            self.source_changed(identity)
        for context_id in integrations.deleted_context_ids:
            self.purge_context(context_id)

    def _commit(self, data):
        self.vault.write_json('recall', data)
        self.data = data

    def _archive(self, data, answer, reason='generated'):
        append_version(data['history'], answer['recording_id'], 'recall', answer,
                       subject_id=answer['job_id'], source_revision=answer['source_revision'],
                       actor='processor', reason=reason, dependencies=answer.get('context_ids', ()))

    def _gate_key(self, selected):
        return ':'.join((QUALITY_PHASE_ID, selected.fingerprint, PIPELINE_DIGEST))

    def _quality_report(self, selected):
        reference = self.data['quality_gates'].get(self._gate_key(selected))
        return self.data.get('quality_reports', {}).get(reference) if isinstance(reference, str) else None

    def quality(self):
        try:
            selected = profile(self.config, 'summary')
            report = self._quality_report(selected)
            enabled = not self.closed and selected.backend != 'none' and quality_passes(report, selected)
            return {'enabled': enabled, 'profile_digest': selected.fingerprint,
                    'pipeline_digest': PIPELINE_DIGEST,
                    'reason': 'validated-synthetic-profile' if enabled else
                              'quote-first-quality-gate-not-passed' if report else 'quote-first-quality-gate-disabled'}
        except (ValueError, InferenceError):
            return {'enabled': False, 'pipeline_digest': PIPELINE_DIGEST, 'reason': 'inference-profile-unavailable'}

    def install_quality_gate(self, report):
        """Explicit owner setup only; old reports/gates remain immutable history."""
        with self.lock:
            selected = profile(self.config, 'summary')
            if not quality_passes(report, selected): raise ValueError('Recall quality gate has not passed')
            identity = self.record_quality_report(report)
            key = self._gate_key(selected)
            existing = self.data['quality_gates'].get(key)
            if existing is not None and existing != identity:
                raise ValueError('This candidate already has an installed immutable quality gate')
            updated = copy.deepcopy(self.data)
            updated['quality_gates'][key] = identity
            self._commit(updated)

    def record_quality_report(self, report):
        """Append a content-free summary; recording a report cannot enable it."""
        with self.lock:
            selected = profile(self.config, 'summary')
            if (not isinstance(report, dict) or report.get('version') != 2
                    or report.get('phase_id') != QUALITY_PHASE_ID
                    or report.get('profile_digest') != selected.fingerprint
                    or report.get('pipeline_digest') != PIPELINE_DIGEST
                    or type(report.get('passed')) is not bool
                    or report['passed'] and not quality_passes(report, selected)):
                raise ValueError('Quality report does not qualify this exact profile')
            fields = ('version', 'phase_id', 'split', 'executed', 'synthetic_only',
                      'phase_manifest_digest', 'reservation_digest', 'profile_digest',
                      'pipeline_digest', 'fixture_digest', 'served_model', 'cases',
                      'citation_valid', 'access_valid', 'semantic_reviewed', 'unsupported_claims',
                      'answerable', 'answerable_correct', 'insufficient', 'insufficient_correct',
                      'independent_semantic_reviewer', 'semantic_review_digest', 'passed', 'reason', 'cycle')
            identity = digest(report)
            summary = {key: copy.deepcopy(report[key]) for key in fields if key in report}
            summary['report_digest'] = identity
            updated = copy.deepcopy(self.data)
            reports = updated.setdefault('quality_reports', {})
            if identity in reports and reports[identity] != summary:
                raise ValueError('An immutable quality report already exists')
            reports[identity] = summary
            self._commit(updated)
            return identity

    def _build(self, recording_id, selection):
        allowed = {'source_revision', 'revision', 'question', 'episode_ids', 'include_labels', 'context_ids',
                   'transcript_budget_chars', 'context_budget_chars'}
        if not isinstance(selection, dict) or set(selection) - allowed: raise ValueError('Invalid recall selection')
        entry = self.store.get(recording_id)
        if not entry: raise KeyError(recording_id)
        document = self.episodes.get(recording_id)
        if (document.get('stale') or selection.get('source_revision') != document['source_revision']
                or selection.get('revision') != document['revision']):
            raise RecallConflict('Source or episode metadata changed; review again')
        ids = selection.get('context_ids', [])
        if (not isinstance(ids, list) or len(ids) > 50 or any(not isinstance(value, str) for value in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('Invalid context selection')
        available = {value['id']: value for value in self.integrations.contexts(recording_id)}
        if set(ids) - available.keys() or set(ids) & set(self.integrations.deleted_context_ids):
            raise RecallConflict('Selected context changed or was removed')
        selected = profile(self.config, 'summary')
        preview = build_context_preview(entry, document, question=selection.get('question'),
            episode_ids=selection.get('episode_ids', []), include_labels=selection.get('include_labels', False),
            contexts=[available[key] for key in ids], profile=selected,
            transcript_budget_chars=selection.get('transcript_budget_chars', 16000),
            context_budget_chars=selection.get('context_budget_chars', 4000), answer_contract='claims-v1')
        return entry, selected, preview

    def _prune(self):
        self.previews = {key: value for key, value in self.previews.items() if value['expires_at'] > self.clock()}

    def preview(self, recording_id, selection):
        with self.lock:
            if self.closed: raise RecallConflict('Recall service is closed')
            entry, selected, preview = self._build(recording_id, selection)
            self._prune()
            if len(self.previews) >= 100: raise ValueError('Too many pending recall reviews')
            identity = secrets.token_urlsafe(24)
            self.previews[identity] = {'recording_id': recording_id, 'selection': copy.deepcopy(selection),
                'preview': copy.deepcopy(preview), 'authority_revision': entry['revision'],
                'expires_at': self.clock() + 120}
            return dict(copy.deepcopy(preview), preview_id=identity, expires_in_seconds=120,
                        generated_answers_enabled=self.quality()['enabled'], quality_gate=self.quality())

    def _fresh(self, job, *, sending=False):
        if self.closed: raise RecallConflict('Recall service is closed')
        entry, selected, preview = self._build(job['recording_id'], job['selection'])
        if (entry['revision'] != job['authority_revision'] or preview['preview_digest'] != job['preview_digest']
                or selected.fingerprint != job['profile_digest'] or job['pipeline_digest'] != PIPELINE_DIGEST):
            raise RecallConflict('Source, context or destination changed; review again')
        if selected.remote:
            require_recording_permission(selected, entry)
            if (job['context_ids'] or preview['manifest']['labels']) and not job['authorize_remote_context']:
                raise RecallConflict('Selected context needs separate permission for this remote destination')
        if sending and not self.quality()['enabled']:
            raise RecallConflict('Generated recall is disabled; use source quotes')
        return preview

    def submit(self, recording_id, data):
        required = {'request_id', 'preview_id', 'preview_digest', 'reviewed', 'authorize_remote_context'}
        if not isinstance(data, dict) or set(data) != required or data['reviewed'] is not True:
            raise ValueError('Review the exact recall preview before submitting')
        if type(data['authorize_remote_context']) is not bool: raise ValueError('Choose explicit context permission')
        try:
            if str(uuid.UUID(data['request_id'])) != data['request_id']: raise ValueError()
        except (ValueError, TypeError, AttributeError): raise ValueError('Use a unique request identity') from None
        if not isinstance(data['preview_id'], str) or not isinstance(data['preview_digest'], str):
            raise ValueError('Invalid recall preview identity')
        fingerprint = digest([recording_id, data])
        with self.lock:
            for job in self.data['jobs'].values():
                if job['request_id'] == data['request_id']:
                    if job['request_digest'] != fingerprint: raise RecallConflict('Request identity was reused with different arguments')
                    return self.get(recording_id, job['id'])
            self._prune()
            receipt = self.previews.get(data['preview_id'])
            if (not receipt or receipt['recording_id'] != recording_id
                    or receipt['preview']['preview_digest'] != data['preview_digest']):
                raise RecallConflict('Recall preview expired or changed; review again')
            if sum(job['state'] in PENDING for job in self.data['jobs'].values()) >= 4:
                raise RecallConflict('Recall queue is full; wait for a current job')
            job = {'id': str(uuid.uuid4()), 'recording_id': recording_id, 'state': 'queued',
                'request_id': data['request_id'], 'request_digest': fingerprint,
                'created_at': int(self.clock() * 1000), 'selection': receipt['selection'],
                'preview': receipt['preview'], 'preview_digest': data['preview_digest'],
                'authority_revision': receipt['authority_revision'],
                'source_revision': receipt['preview']['manifest']['source_revision'],
                'profile_digest': receipt['preview']['manifest']['profile_digest'],
                'pipeline_digest': PIPELINE_DIGEST, 'context_ids': receipt['selection'].get('context_ids', []),
                'authorize_remote_context': data['authorize_remote_context']}
            self._fresh(job, sending=True)
            updated = copy.deepcopy(self.data)
            updated['jobs'][job['id']] = job
            self._commit(updated)
            self.previews.pop(data['preview_id'], None)
            return self.get(recording_id, job['id'])

    def _invalidate(self, data, job, state='invalidated', reason='Source or context changed; review again'):
        job.update(state=state, error=reason)
        job.pop('preview', None)
        data['answers'].pop(job['id'], None)

    def source_changed(self, recording_id):
        with self.lock:
            for key, receipt in list(self.previews.items()):
                if receipt['recording_id'] != recording_id: continue
                try:
                    entry, selected, preview = self._build(recording_id, receipt['selection'])
                    if (entry['revision'] != receipt['authority_revision']
                            or preview['preview_digest'] != receipt['preview']['preview_digest']):
                        raise RecallConflict('Preview source changed')
                except (ValueError, PermissionError, KeyError, InferenceError):
                    self.previews.pop(key, None)
            updated = copy.deepcopy(self.data)
            missing = not self.store.get(recording_id)
            for identity, job in list(updated['jobs'].items()):
                if job['recording_id'] != recording_id: continue
                if missing:
                    del updated['jobs'][identity]; updated['answers'].pop(identity, None)
                elif job['state'] in PENDING | {'completed'}:
                    try: self._fresh(job)
                    except (ValueError, PermissionError, KeyError, InferenceError): self._invalidate(updated, job)
            if missing: purge_versions(updated['history'], recording_id)
            if updated != self.data: self._commit(updated)

    def purge_context(self, context_id):
        with self.lock:
            self.previews = {key: value for key, value in self.previews.items()
                             if context_id not in value['selection'].get('context_ids', [])}
            updated = copy.deepcopy(self.data)
            for job in updated['jobs'].values():
                if context_id in job['context_ids']:
                    self._invalidate(updated, job, reason='Selected context was deleted')
                    # Remove stored selections/questions too; only a content-free
                    # request tombstone remains to reject duplicate dispatch.
                    job.pop('selection', None)
            purge_versions(updated['history'], dependency=context_id)
            if updated != self.data: self._commit(updated)

    def _barrier(self, recording_id):
        for context_id in self.integrations.deleted_context_ids:
            self.purge_context(context_id)
        if not self.store.get(recording_id):
            self.source_changed(recording_id)
            raise KeyError(recording_id)
        # Lazy source checks protect reads even after a missed best-effort callback.
        self.source_changed(recording_id)

    def list(self, recording_id):
        with self.lock:
            self._barrier(recording_id)
            return [self._public(job) for job in sorted(self.data['jobs'].values(), key=lambda j: j['created_at'], reverse=True)
                    if job['recording_id'] == recording_id]

    def _public(self, job):
        fields = ('id', 'recording_id', 'state', 'created_at', 'error', 'source_revision', 'profile_digest')
        result = {key: copy.deepcopy(job[key]) for key in fields if key in job}
        result['question'] = job.get('selection', {}).get('question', '')
        return result

    def get(self, recording_id, job_id):
        with self.lock:
            self._barrier(recording_id)
            job = self.data['jobs'].get(job_id)
            if not job or job['recording_id'] != recording_id: raise KeyError(job_id)
            result = self._public(job)
            if job['state'] == 'completed': result['answer'] = copy.deepcopy(self.data['answers'][job_id])
            return result

    def history_list(self, recording_id, kind=None):
        with self.lock:
            self._barrier(recording_id)
            return metadata(self.data['history'], recording_id, kind)

    def history_get(self, recording_id, version_id):
        with self.lock:
            self._barrier(recording_id)
            return version(self.data['history'], recording_id, version_id)

    def run(self, job_id):
        """Parent submits this callable once; only a durable queued job dispatches."""
        with self.lock:
            job = self.data['jobs'].get(job_id)
            if not job or job['state'] != 'queued': return
            try: self._fresh(job, sending=True)
            except (ValueError, PermissionError, KeyError, InferenceError):
                updated = copy.deepcopy(self.data)
                self._invalidate(updated, updated['jobs'][job_id])
                self._commit(updated)
                return
            updated = copy.deepcopy(self.data)
            updated['jobs'][job_id]['state'] = 'running'
            self._commit(updated)
            request = copy.deepcopy(job)
            config = copy.deepcopy(self.config)
        def authorize():
            with self.lock:
                current = self.data['jobs'].get(job_id)
                if not current or current['state'] != 'running': raise RecallConflict('Recall job was invalidated')
                self._fresh(current, sending=True)
        try:
            value, provenance = self.generate(config, request['preview']['messages'], request['preview']['answer_schema'], authorize=authorize)
            answer = validate_answer(value, request['preview'], base_url=self.base_url)
            with self.lock:
                authorize()
                report = self._quality_report(profile(config, 'summary'))
                if report is None: raise RecallConflict('Quality report is unavailable')
                if provenance.get('served_model') != report['served_model']:
                    raise RecallConflict('Returned model changed; repeat the quality gate')
                answer.update(job_id=job_id, recording_id=request['recording_id'],
                    question=request['selection']['question'], source_revision=request['source_revision'],
                    authority_revision=request['authority_revision'], profile_digest=request['profile_digest'],
                    preview_digest=request['preview_digest'], context_ids=request['context_ids'],
                    manifest=request['preview']['manifest'], provenance=provenance,
                    created_at=int(self.clock() * 1000))
                updated = copy.deepcopy(self.data)
                updated['answers'][job_id] = answer
                updated['jobs'][job_id]['state'] = 'completed'
                updated['jobs'][job_id].pop('preview', None)
                self._archive(updated, answer)
                self._commit(updated)
        except Exception as error:
            with self.lock:
                current = self.data['jobs'].get(job_id)
                if current and current['state'] == 'running':
                    updated = copy.deepcopy(self.data)
                    reason = 'Answer failed citation or claim validation' if isinstance(error, InvalidAnswer) else 'Recall did not complete; review again before retrying'
                    self._invalidate(updated, updated['jobs'][job_id], state='failed', reason=reason)
                    self._commit(updated)

    def close(self):
        with self.lock:
            self.closed = True
            self.previews.clear()
            updated = copy.deepcopy(self.data)
            for job in updated['jobs'].values():
                if job['state'] in PENDING:
                    self._invalidate(updated, job, state='interrupted', reason='Recall closed; fresh review required')
            if updated != self.data: self._commit(updated)
