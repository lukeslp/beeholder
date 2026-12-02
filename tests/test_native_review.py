"""Synthetic independently scoped review workflows; no device, network or model."""
import asyncio
import copy
from concurrent.futures import ThreadPoolExecutor
import json
import threading
from types import SimpleNamespace
import uuid

import pytest

from freebee.native_review import (NativeReviewers, NativeReviewConflict, NativeReviewUncertain,
    route_native_review, OWNER_PREFIX, REVIEW_PREFIX)
from freebee.native_readers import NativeReadDenied
from freebee.storage import source_revision
from test_composition import App, FakeEngine, cfg


@pytest.fixture
def lane(tmp_path):
    loop = asyncio.new_event_loop()
    async def build(): return App(cfg(), tmp_path, engine_factory=FakeEngine)
    app = loop.run_until_complete(build())
    clock = [1000.0]
    app.shares.clock = app.integrations.clock = lambda: clock[0]
    reviewers = NativeReviewers(app, clock=lambda: clock[0])
    app.native_reviewers = reviewers
    original = app.store.on_change
    def changed(light):
        app.native_reviewers.source_changed(light['id'])
        original(light)
    app.store.on_change = changed
    for id in ('one', 'two'):
        app.store.create({'id': id, 'kind': 'summary', 'status': 'done', 'started_at': 1000,
            'duration_s': 10, 'title': 'Synthetic ' + id, 'summary': 'Original synthetic summary',
            'summary_method': 'extractive', 'transcript': {'language': 'en', 'audio_timeline': 'retained-framed-audio',
                'segments': [{'start': 0, 'end': 5, 'text': 'First synthetic line'}, {'start': 5, 'end': 10, 'text': 'Second synthetic line'}]}})
    app.index.propose('one', ['Buy synthetic seeds'], app.store.get('one')['transcript']['segments'])
    result = SimpleNamespace(app=app, review=reviewers, clock=clock, root=tmp_path)
    yield result
    app.backups.close(); app.close_recall(); app.engine.close()
    loop.run_until_complete(asyncio.sleep(0)); loop.close()


def profile(ids=('one',), caps=('corrections', 'tasks', 'history', 'context', 'watch')):
    return {'recording_ids': list(ids), 'fields': ['title', 'summary', 'transcript'], 'audio': False,
            'expires_in_seconds': 3600, 'label': 'Synthetic reviewer', 'capabilities': list(caps)}


def enroll(lane, ids=('one',), caps=('corrections', 'tasks', 'history', 'context', 'watch')):
    preview = lane.review.preview(profile(ids, caps))
    request = {'preview_id': preview['preview_id'], 'preview_digest': preview['preview_digest'], 'reviewed': True}
    created = lane.review.create(request)
    return created, lane.review.authenticate(created['credential']['token']), request


def mutation(lane, id='one', **payload):
    entry = lane.app.store.get(id)
    return {'request_id': str(uuid.uuid4()), 'revision': entry['revision'], 'source_revision': source_revision(entry),
            'reviewed': True, **payload}


def route(lane, method, suffix, data=None, *, token=None, owner=False, management=False, headers=None):
    h = {'host': '127.0.0.1:8740'}
    if token: h['authorization'] = 'Bearer ' + token
    if owner: h['authorization'] = 'Bearer ' + lane.app.config['token']
    h.update(headers or {})
    response = route_native_review(lane.app, method, (OWNER_PREFIX if management else REVIEW_PREFIX) + suffix,
        h, json.dumps(data).encode() if data is not None else b'')
    return response.build() if hasattr(response, 'build') else response


def read(response): return json.loads(response.body)


def test_separate_reviewer_credential_is_issued_once_and_is_not_reader_or_owner(lane):
    created, authority, request = enroll(lane)
    credential = created['credential']
    assert credential['kind'] == 'beeholder-native-reviewer' and credential['audio'] is False
    assert set(credential['fields']) == {'title', 'summary', 'transcript'}
    assert set(credential['capabilities']) == {'corrections', 'tasks', 'history', 'context', 'watch'}
    assert credential['token'] not in json.dumps(lane.app.vault.read_json('native-reviewers'))
    assert not lane.app.vault.exists('native-readers')
    with pytest.raises(NativeReadDenied): lane.app.native_readers.authenticate(credential['token'])
    assert lane.review.catalog(authority)['recordings'][0]['id'] == 'one'
    assert lane.review.create(request)['credential'] is None
    restarted = NativeReviewers(lane.app, clock=lambda: lane.clock[0])
    assert restarted.create(request)['credential'] is None
    assert route(lane, 'GET', '', token=credential['token'], management=True).status == 401


@pytest.mark.parametrize('change', [
    {'audio': True}, {'fields': ['title']}, {'capabilities': []}, {'capabilities': ['admin']},
    {'capabilities': ['tasks', 'tasks']}, {'recording_ids': ['future']}, {'future': True},
])
def test_enrollment_does_not_widen_reader_or_review_scope(lane, change):
    response = route(lane, 'POST', '/preview', dict(profile(), **change), owner=True, management=True)
    assert response.status == 400
    assert lane.review.reviewers == {}


def test_reader_collector_share_and_owner_tokens_cannot_use_native_review(lane):
    preview = lane.app.native_readers.preview({key: value for key, value in profile().items() if key != 'capabilities'})
    reader = lane.app.native_readers.create({'preview_id': preview['preview_id'], 'preview_digest': preview['preview_digest'], 'reviewed': True})
    selected = lane.app.shares.preview(['one'], ['title'])
    share = lane.app.shares.create({'recording_ids': ['one'], 'fields': ['title'], 'preview_digest': selected['preview_digest'], 'reviewed': True})
    for token in (lane.app.config['token'], 'synthetic-collector-token', reader['credential']['token'], share['credential']['token']):
        assert route(lane, 'GET', '/catalog', token=token).status == 403


def test_correction_advances_only_acting_grant_before_callbacks_and_archives_normal_history(lane):
    first, authority, _ = enroll(lane)
    other, other_authority, _ = enroll(lane)
    before = lane.app.store.get('one'); observed = []
    callback = lane.app.store.on_change
    def inspect(light):
        observed.append(lane.review.reviewers[authority.id]['recordings']['one']['revision'])
        callback(light)
    lane.app.store.on_change = inspect
    request = mutation(lane, changes={'segments': [{'start': 0, 'end': 10, 'text': 'Reviewed replacement'}]})
    result = lane.review.mutate(authority, 'one', 'corrections', request)
    current = lane.app.store.get('one')
    assert result['operation']['state'] == 'complete' and result['recording']['revision'] == current['revision']
    assert current['revision'] != before['revision'] and source_revision(current) != source_revision(before)
    assert observed == [current['revision']]
    assert lane.review.detail(authority, 'one', current['revision'])['recording']['transcript']['segment_count'] == 1
    with pytest.raises(NativeReadDenied): lane.review.authenticate(other['credential']['token'])
    versions = lane.app.history.list('one', 'transcript')
    assert len(versions) >= 2 and lane.app.history.get('one', versions[1]['version_id'])['payload']['transcript']['segments'][0]['text'] == 'First synthetic line'
    replay = lane.review.mutate(authority, 'one', 'corrections', request)
    assert replay['replayed'] is True and replay['result'] is None
    assert len(lane.app.history.list('one', 'transcript')) == len(versions)
    changed = dict(request, changes={'title': 'Different arguments'})
    with pytest.raises(NativeReviewConflict): lane.review.mutate(authority, 'one', 'corrections', changed)


def test_reviewed_mutation_requires_current_source_and_selected_capability(lane):
    created, authority, _ = enroll(lane, caps=('history',))
    request = mutation(lane, changes={'title': 'Unauthorized title'})
    assert route(lane, 'POST', '/recordings/one/corrections', request, token=created['credential']['token']).status == 403
    assert not lane.review.vault.operations
    created, authority, _ = enroll(lane)
    assert route(lane, 'POST', '/recordings/two/corrections', request, token=created['credential']['token']).status == 403
    assert route(lane, 'POST', '/recordings/one/corrections', dict(request, reviewed=False), token=created['credential']['token']).status == 400
    assert route(lane, 'POST', '/recordings/one/corrections', dict(request, source_revision='0' * 64), token=created['credential']['token']).status == 409
    assert not lane.review.vault.operations


def test_external_a_b_a_source_edit_never_revives_reviewer_or_preview(lane):
    created, authority, _ = enroll(lane)
    preview = lane.review.preview(profile())
    original = lane.app.store.get('one')['summary']
    lane.app.store.update('one', summary='Changed externally', notify=True)
    lane.app.store.update('one', summary=original, notify=True)
    assert route(lane, 'GET', '/catalog', token=created['credential']['token']).status == 403
    with pytest.raises(Exception): lane.review.create({'preview_id': preview['preview_id'], 'preview_digest': preview['preview_digest'], 'reviewed': True})


def test_task_review_dismiss_and_undo_reuse_index_and_task_epoch(lane):
    _, authority, _ = enroll(lane)
    entry = lane.app.store.get('one'); source = source_revision(entry)
    first = lane.review.tasks(authority, 'one', entry['revision'], source)['tasks'][0]
    request = mutation(lane, task_id=first['id'], task_revision=first['task_revision'],
        changes={'text': 'Reviewed seeds', 'approved': True, 'due': None})
    result = lane.review.mutate(authority, 'one', 'tasks', request)
    assert result['result']['approved'] is True and result['result']['text'] == 'Reviewed seeds'
    assert lane.app.index.task_record(first['id'])['user_edited'] == 1
    with pytest.raises(NativeReviewConflict): lane.review.mutate(authority, 'one', 'tasks', dict(request, request_id=str(uuid.uuid4())))
    current = result['result']
    dismissed = lane.review.mutate(authority, 'one', 'tasks', mutation(lane, task_id=current['id'], task_revision=current['task_revision'], changes={'dismissed': True}))
    assert dismissed['result']['dismissed'] is True
    assert lane.review.tasks(authority, 'one', entry['revision'], source)['tasks'][0]['dismissed'] is True
    restored = lane.review.mutate(authority, 'one', 'tasks', mutation(lane, task_id=current['id'], task_revision=dismissed['result']['task_revision'], changes={'dismissed': False}))
    assert restored['result']['dismissed'] is False


def test_history_is_read_only_allowlisted_and_copy_is_a_new_current_edit(lane):
    _, authority, _ = enroll(lane)
    old = lane.app.history.list('one', 'transcript')[0]
    lane.review.mutate(authority, 'one', 'corrections', mutation(lane, changes={'segments': [{'start': 0, 'end': 10, 'text': 'New source'}]}))
    entry = lane.app.store.get('one'); source = source_revision(entry)
    version = lane.review.history_version(authority, 'one', entry['revision'], source, old['version_id'])['version']
    assert version['payload']['transcript']['segments'][0]['text'] == 'First synthetic line'
    copy_request = mutation(lane, changes={'segments': version['payload']['transcript']['segments']})
    copied = lane.review.mutate(authority, 'one', 'corrections', copy_request)
    assert copied['recording']['revision'] != entry['revision']
    assert lane.app.store.get('one')['transcript']['segments'][0]['text'] == 'First synthetic line'
    created, readonly, _ = enroll(lane, caps=('history',))
    entry = lane.app.store.get('one')
    listing = lane.review.history(readonly, 'one', entry['revision'], source_revision(entry))
    assert all(value['kind'] in ('transcript', 'analysis') for value in listing['versions'])
    assert route(lane, 'POST', '/recordings/one/history/' + old['version_id'], {}, token=created['credential']['token']).status == 405


def test_context_episodes_and_evidence_use_existing_selected_builders_without_inference(lane):
    _, authority, _ = enroll(lane)
    entry = lane.app.store.get('one'); source = source_revision(entry)
    document = lane.review.episodes(authority, 'one', entry['revision'], source)['document']
    saved = lane.review.mutate(authority, 'one', 'episodes', mutation(lane, document={
        'source_revision': source, 'expected_revision': document['revision'], 'trip_label': 'Owner assertion',
        'episodes': [{'id': 'first', 'start_s': 0, 'end_s': 5, 'label': 'Garden', 'purpose': '', 'companions': ''}]}))
    assert saved['result']['trip_label'] == 'Owner assertion'
    preview = lane.review.context_preview(authority, 'one', {'revision': entry['revision'], 'source_revision': source,
        'source_record': {'id': 'synthetic-weather', 'createdAt': 1000, 'observations': [
            {'key': 'weather.conditions', 'source': 'Synthetic weather', 'value': 'Rain', 'collectedAt': 1000, 'status': 'observed'}]},
        'selected_observations': [0]})['preview']
    imported = lane.review.mutate(authority, 'one', 'context-import', mutation(lane, preview_digest=preview['preview_digest']))['result']
    evidence = lane.review.evidence_preview(authority, 'one', {'revision': entry['revision'], 'source_revision': source,
        'question': 'What was said?', 'episode_ids': ['first'], 'context_ids': [imported['id']], 'include_labels': True})
    assert evidence['inference_sent'] is False and evidence['preview']['inference_sent'] is False
    assert evidence['preview']['profile']['backend'] == 'none'
    assert 'Owner assertion' in json.dumps(evidence['preview'])
    assert len(lane.review.contexts(authority, 'one', entry['revision'], source)['contexts']) == 1
    lane.review.mutate(authority, 'one', 'context-delete', mutation(lane, context_id=imported['id']))
    assert not lane.app.integrations.contexts('one')


def test_native_previews_are_bound_to_reviewer_and_selected_recording(lane):
    _, first, _ = enroll(lane)
    _, other, _ = enroll(lane)
    entry = lane.app.store.get('one')
    preview = lane.review.context_preview(first, 'one', {'revision': entry['revision'], 'source_revision': source_revision(entry),
        'source_record': {'id': 'synthetic-context', 'createdAt': 1000, 'observations': [
            {'key': 'weather.conditions', 'source': 'Synthetic', 'value': 'Rain', 'collectedAt': 1000}]}, 'selected_observations': [0]})['preview']
    with pytest.raises(NativeReviewConflict): lane.review.mutate(other, 'one', 'context-import', mutation(lane, preview_digest=preview['preview_digest']))
    assert not lane.review.vault.operations


def test_watch_uses_existing_share_scope_and_prepare_protocol(lane):
    _, authority, _ = enroll(lane)
    selected = {'recording_ids': ['one'], 'fields': ['title', 'transcript'], 'segment_indexes': {'one': [1]}}
    preview = lane.app.shares.preview(['one'], ['title', 'transcript'], segment_indexes={'one': [1]})
    share = lane.app.shares.create(dict(selected, preview_digest=preview['preview_digest'], reviewed=True))
    entry = lane.app.store.get('one')
    binding = {'grant_id': share['share']['id'], 'recording_id': 'one', 'revision': entry['revision'],
        'start': 5, 'request_id': str(uuid.uuid4()), 'watch_request_id': 42}
    preview = lane.review.watch_preview(authority, 'one', {'revision': entry['revision'], 'source_revision': source_revision(entry), 'binding': binding})['preview']
    assert preview['text'] == 'Second synthetic line' and not lane.app.integrations.data['operations']
    result = lane.review.mutate(authority, 'one', 'watch-confirm', mutation(lane, preview_digest=preview['preview_digest'], action='open'))
    assert result['result']['receipt']['state'] == 'prepared'
    assert result['result']['receipt']['watch_reply']['id'] == 42
    assert 'opened_at' not in result['result']['receipt']


def test_native_routes_are_origin_bound_and_never_delegate_to_owner_audio_or_admin(lane):
    created, authority, _ = enroll(lane)
    token = created['credential']['token']
    assert route(lane, 'GET', '/catalog', token=token, headers={'host': 'wrong.example.test'}).status == 403
    for method, suffix in [('GET', '/audio'), ('POST', '/inference'), ('POST', '/shares'), ('GET', '/admin'),
        ('GET', '/recordings/one/playback.wav'), ('POST', '/recordings/one/reprocess')]:
        assert route(lane, method, suffix, token=token).status in (400, 404, 405)
    lane.review.revoke(created['reader']['id'])
    assert route(lane, 'GET', '/catalog', token=token).status == 403


def test_cross_vault_catalog_write_uncertainty_never_replays_business_mutation(lane, monkeypatch):
    created, authority, _ = enroll(lane)
    request = mutation(lane, changes={'segments': [{'start': 0, 'end': 10, 'text': 'Uncertain catalog commit'}]})
    write = lane.app.vault.write_json
    def uncertain(name, value):
        write(name, value)
        if name == 'catalog': raise OSError('Synthetic directory fsync uncertainty')
    monkeypatch.setattr(lane.app.vault, 'write_json', uncertain)
    with pytest.raises(NativeReviewUncertain): lane.review.mutate(authority, 'one', 'corrections', request)
    monkeypatch.setattr(lane.app.vault, 'write_json', write)
    status = lane.review.operation(authority, request['request_id'])
    assert status['operation']['state'] == 'uncertain'
    with pytest.raises(NativeReviewUncertain): lane.review.mutate(authority, 'one', 'corrections', request)
    restarted = NativeReviewers(lane.app, clock=lambda: lane.clock[0])
    restored = restarted.authenticate(created['credential']['token'])
    assert restarted.operation(restored, request['request_id'])['operation']['state'] == 'uncertain'
    with pytest.raises(NativeReviewUncertain): restarted.detail(restored, 'one', request['revision'])


def test_unconfirmed_and_cross_source_task_updates_cannot_mutate_business_objects(lane):
    created, authority, _ = enroll(lane, ids=('two',))
    task = lane.app.index.tasks('one')[0]
    request = mutation(lane, 'two', task_revision='0' * 64, changes={'dismissed': True})
    assert route(lane, 'POST', '/recordings/two/tasks/' + task['id'], request, token=created['credential']['token']).status == 403
    assert lane.app.index.task_record(task['id'])['dismissed'] == 0
    assert not lane.review.vault.operations


@pytest.mark.parametrize('key,value', [('revision', None), ('source_revision', None), ('revision', ''),
    ('source_revision', 10), ('source_revision', 'old')])
def test_mutation_null_or_malformed_identities_never_bypass_review(lane, key, value):
    created, _, _ = enroll(lane)
    before = lane.app.store.get('one')
    request = dict(mutation(lane, changes={'title': 'Must not commit'}), **{key: value})
    response = route(lane, 'POST', '/recordings/one/corrections', request, token=created['credential']['token'])
    assert response.status == 400 and not lane.review.vault.operations
    assert lane.app.store.get('one') == before


@pytest.mark.parametrize('action,payload', [
    ('context/preview', {'source_record': {}, 'selected_observations': []}),
    ('evidence-preview', {'question': 'Synthetic?', 'episode_ids': [], 'context_ids': [], 'include_labels': False}),
    ('watch/preview', {'binding': {}}),
])
def test_preparation_null_identities_fail_before_business_preview(lane, action, payload):
    created, _, _ = enroll(lane)
    response = route(lane, 'POST', '/recordings/one/' + action,
        dict(payload, revision=None, source_revision=None), token=created['credential']['token'])
    assert response.status == 400 and not lane.review.previews
    assert not lane.app.integrations.data['previews']


def test_combined_transcript_and_manual_summary_cites_resulting_source(lane):
    _, authority, _ = enroll(lane)
    old_source = source_revision(lane.app.store.get('one'))
    result = lane.review.mutate(authority, 'one', 'corrections', mutation(lane, changes={
        'segments': [{'start': 0, 'end': 10, 'text': 'New reviewed source'}], 'summary': 'Manual reviewed summary'}))
    current = lane.app.store.get('one')
    assert current['summary'] == 'Manual reviewed summary' and current['summary_stale'] is False
    assert current['summary_source_revision'] == source_revision(current) != old_source
    assert result['recording']['source_revision'] == current['summary_source_revision']
    version = lane.app.history.list('one', 'analysis')[0]
    assert lane.app.history.get('one', version['version_id'])['payload']['summary_source_revision'] == source_revision(current)


@pytest.mark.parametrize('changes', [{'dismissed': 1}, {'text': '', 'approved': True, 'due': None},
    {'text': 5, 'approved': True, 'due': None}, {'text': 'Synthetic', 'approved': 1, 'due': None},
    {'text': 'Synthetic', 'approved': True, 'due': '2026-11-05T12:00:00'},
    {'text': 'Synthetic', 'approved': True, 'due': []}])
def test_malformed_task_drafts_do_not_create_uncertain_operation(lane, changes):
    created, authority, _ = enroll(lane)
    entry = lane.app.store.get('one')
    task = lane.review.tasks(authority, 'one', entry['revision'], source_revision(entry))['tasks'][0]
    request = mutation(lane, task_revision=task['task_revision'], changes=changes)
    response = route(lane, 'POST', '/recordings/one/tasks/' + task['id'], request, token=created['credential']['token'])
    assert response.status == 400 and not lane.review.vault.operations
    assert lane.app.index.task_record(task['id'])['user_edited'] == 0


def test_invalid_episode_ranges_fail_before_intent(lane):
    created, authority, _ = enroll(lane)
    entry = lane.app.store.get('one')
    current = lane.app.episodes.get('one')
    request = mutation(lane, document={'source_revision': source_revision(entry), 'expected_revision': current['revision'],
        'trip_label': 'Synthetic', 'episodes': [{'id': 'outside', 'start_s': 0, 'end_s': 11}]})
    assert route(lane, 'POST', '/recordings/one/episodes', request, token=created['credential']['token']).status == 400
    assert not lane.review.vault.operations and lane.app.episodes.get('one') == current


def prepare_watch(lane, authority):
    selected = {'recording_ids': ['one'], 'fields': ['title', 'transcript'], 'segment_indexes': {'one': [1]}}
    preview = lane.app.shares.preview(['one'], ['title', 'transcript'], segment_indexes={'one': [1]})
    share = lane.app.shares.create(dict(selected, preview_digest=preview['preview_digest'], reviewed=True))
    entry = lane.app.store.get('one')
    binding = {'grant_id': share['share']['id'], 'recording_id': 'one', 'revision': entry['revision'],
        'start': 5, 'request_id': str(uuid.uuid4()), 'watch_request_id': 53}
    preview = lane.review.watch_preview(authority, 'one', {'revision': entry['revision'],
        'source_revision': source_revision(entry), 'binding': binding})['preview']
    result = lane.review.mutate(authority, 'one', 'watch-confirm', mutation(lane, preview_digest=preview['preview_digest'], action='open'))
    return share, result['result']['receipt']


def test_watch_opened_is_explicit_source_bound_and_restart_safe(lane):
    created, authority, _ = enroll(lane)
    _, receipt = prepare_watch(lane, authority)
    assert receipt['state'] == 'prepared' and 'opened_at' not in receipt
    lane.review = lane.app.native_reviewers = NativeReviewers(lane.app, clock=lambda: lane.clock[0])
    authority = lane.review.authenticate(created['credential']['token'])
    request = mutation(lane, receipt_id=receipt['id'])
    response = route(lane, 'POST', '/recordings/one/watch/opened', request, token=created['credential']['token'])
    assert response.status == 200
    result = read(response)
    assert result['operation']['kind'] == 'watch-opened' and result['result']['state'] == 'opened'
    assert result['result']['evidence'] == 'reported-by-owner-client'
    assert result['result']['watch_reply']['id'] == 53
    lane.clock[0] += 1
    replay = read(route(lane, 'POST', '/recordings/one/watch/opened', request, token=created['credential']['token']))
    assert replay['replayed'] is True and replay['result'] is None
    assert lane.app.integrations.receipt(receipt['id'])['opened_at'] == result['result']['opened_at']


def test_watch_opened_cannot_claim_other_reviewer_or_owner_receipts(lane):
    _, authority, _ = enroll(lane)
    _, other, _ = enroll(lane)
    _, prepared = prepare_watch(lane, authority)
    with pytest.raises(NativeReadDenied):
        lane.review.mutate(other, 'one', 'watch-opened', mutation(lane, receipt_id=prepared['id']))
    entry = lane.app.store.get('one')
    owner_receipt = lane.app.integrations.handoff({'recording_id': 'one', 'revision': entry['revision'],
        'start': 0, 'request_id': str(uuid.uuid4())})
    with pytest.raises(NativeReadDenied):
        lane.review.mutate(authority, 'one', 'watch-opened', mutation(lane, receipt_id=owner_receipt['id']))
    assert lane.app.integrations.receipt(prepared['id'])['state'] == 'prepared'
    assert lane.app.integrations.receipt(owner_receipt['id'])['state'] == 'prepared'


def test_watch_opened_rechecks_original_share_revocation(lane):
    created, authority, _ = enroll(lane)
    share, receipt = prepare_watch(lane, authority)
    lane.app.shares.revoke(share['share']['id'])
    response = route(lane, 'POST', '/recordings/one/watch/opened', mutation(lane, receipt_id=receipt['id']), token=created['credential']['token'])
    assert response.status == 409
    assert lane.app.integrations.receipt(receipt['id'])['state'] == 'prepared'
    assert len(lane.review.vault.operations) == 1  # Preparation receipt only.


def test_old_completed_replay_reports_current_identity_without_writing_again(lane):
    _, authority, _ = enroll(lane)
    first = mutation(lane, changes={'title': 'First reviewed title'})
    first_result = lane.review.mutate(authority, 'one', 'corrections', first)
    lane.review.mutate(authority, 'one', 'corrections', mutation(lane, changes={'title': 'Second reviewed title'}))
    before = lane.app.store.get('one'); versions = lane.app.history.list('one')
    replay = lane.review.mutate(authority, 'one', 'corrections', first)
    assert replay['operation']['revision'] == first_result['operation']['revision'] != before['revision']
    assert replay['recording']['revision'] == before['revision']
    assert lane.app.store.get('one') == before and lane.app.history.list('one') == versions


@pytest.mark.parametrize('failure', ['intent', 'advance', 'complete', 'callback'])
def test_registry_and_callback_failures_fence_mutation_and_never_rerun(lane, monkeypatch, failure):
    created, authority, _ = enroll(lane)
    before = lane.app.store.get('one')
    request = mutation(lane, changes={'title': 'Uncertain reviewed title'})
    write = lane.app.vault.write_json
    writes = []
    def fault(name, value):
        if name == 'native-reviewers':
            writes.append(copy.deepcopy(value))
            at = {'intent': 1, 'advance': 2, 'complete': 3}.get(failure)
            if len(writes) == at: raise OSError('Synthetic reviewer vault commit failure')
        write(name, value)
    monkeypatch.setattr(lane.app.vault, 'write_json', fault)
    if failure == 'callback':
        def callback(_): raise OSError('Synthetic derived index commit failure')
        lane.app.store.on_change = callback
    response = route(lane, 'POST', '/recordings/one/corrections', request, token=created['credential']['token'])
    assert response.status == 409 and read(response)['code'] == 'native_review_uncertain'
    assert lane.app.store.get('one')['title'] == (before['title'] if failure == 'intent' else 'Uncertain reviewed title')
    saved = lane.app.store.get('one'); versions = lane.app.history.list('one')
    monkeypatch.setattr(lane.app.vault, 'write_json', write)
    assert lane.review.operation(authority, request['request_id'])['operation']['state'] == 'uncertain'
    with pytest.raises(NativeReviewUncertain): lane.review.mutate(authority, 'one', 'corrections', request)
    assert lane.app.store.get('one') == saved and lane.app.history.list('one') == versions
    restarted = NativeReviewers(lane.app, clock=lambda: lane.clock[0])
    auth = restarted.authenticate(created['credential']['token'])
    assert restarted.operation(auth, request['request_id'])['operation']['state'] == 'uncertain'
    with pytest.raises(NativeReviewUncertain): restarted.detail(auth, 'one', saved['revision'])


def test_persisted_pending_intent_becomes_uncertain_on_restart(lane):
    created, authority, _ = enroll(lane)
    request = mutation(lane, changes={'title': 'Completed once'})
    lane.review.mutate(authority, 'one', 'corrections', request)
    saved = lane.app.vault.read_json('native-reviewers')
    key = authority.id + ':' + request['request_id']
    saved['operations'][key]['state'] = 'pending'
    lane.app.vault.write_json('native-reviewers', saved)
    restarted = NativeReviewers(lane.app, clock=lambda: lane.clock[0])
    auth = restarted.authenticate(created['credential']['token'])
    assert restarted.operation(auth, request['request_id'])['operation']['state'] == 'uncertain'
    assert lane.app.vault.read_json('native-reviewers')['operations'][key]['state'] == 'uncertain'
    with pytest.raises(NativeReviewUncertain): restarted.mutate(auth, 'one', 'corrections', request)


def test_task_persistence_failure_preserves_uncertain_receipt_and_source_fence(lane, monkeypatch):
    _, authority, _ = enroll(lane)
    entry = lane.app.store.get('one')
    task = lane.review.tasks(authority, 'one', entry['revision'], source_revision(entry))['tasks'][0]
    request = mutation(lane, task_id=task['id'], task_revision=task['task_revision'], changes={'dismissed': True})
    def fault(): raise OSError('Synthetic encrypted index write failure')
    monkeypatch.setattr(lane.app.index, 'persist', fault)
    with pytest.raises(NativeReviewUncertain): lane.review.mutate(authority, 'one', 'tasks', request)
    assert lane.review.operation(authority, request['request_id'])['operation']['state'] == 'uncertain'
    with pytest.raises(NativeReviewUncertain): lane.review.tasks(authority, 'one', entry['revision'], source_revision(entry))


def test_revocation_and_expiry_remove_even_completed_operation_status(lane):
    created, authority, _ = enroll(lane)
    request = mutation(lane, changes={'title': 'Reviewed title'})
    lane.review.mutate(authority, 'one', 'corrections', request)
    lane.review.revoke(created['reader']['id'])
    with pytest.raises(NativeReadDenied): lane.review.operation(authority, request['request_id'])
    created, authority, _ = enroll(lane)
    request = mutation(lane, changes={'title': 'Another reviewed title'})
    lane.review.mutate(authority, 'one', 'corrections', request)
    lane.clock[0] += 3601
    with pytest.raises(NativeReadDenied): lane.review.operation(authority, request['request_id'])


def test_simultaneous_source_edits_serialize_and_only_current_review_commits(lane, monkeypatch):
    created, _, _ = enroll(lane)
    token = created['credential']['token']
    first = mutation(lane, changes={'title': 'First serialized edit'})
    stale = mutation(lane, changes={'title': 'Stale simultaneous edit'})
    entered, release, second_started = threading.Event(), threading.Event(), threading.Event()
    update = lane.app.store.update
    def held(id, **fields):
        entered.set()
        assert release.wait(3)
        return update(id, **fields)
    monkeypatch.setattr(lane.app.store, 'update', held)
    def second():
        second_started.set()
        return route(lane, 'POST', '/recordings/one/corrections', stale, token=token)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(route, lane, 'POST', '/recordings/one/corrections', first, token=token)
        assert entered.wait(3)
        b = pool.submit(second)
        assert second_started.wait(3)
        try: assert not b.done()
        finally: release.set()
        assert a.result(timeout=3).status == 200
        assert b.result(timeout=3).status == 409
    assert lane.app.store.get('one')['title'] == 'First serialized edit'
    assert len(lane.review.vault.operations) == 1


def test_catalog_committed_before_registry_failure_survives_full_app_restart_fenced(lane, monkeypatch):
    created, authority, _ = enroll(lane)
    request = mutation(lane, changes={'title': 'Durable changed catalog'})
    write = lane.app.vault.write_json
    count = [0]
    def fault(name, value):
        if name == 'native-reviewers':
            count[0] += 1
            if count[0] >= 2: raise OSError('Synthetic process loss before authority advance')
        write(name, value)
    monkeypatch.setattr(lane.app.vault, 'write_json', fault)
    with pytest.raises(NativeReviewUncertain): lane.review.mutate(authority, 'one', 'corrections', request)
    monkeypatch.setattr(lane.app.vault, 'write_json', write)
    # Construct all normal business stores again from encrypted disk, rather
    # than relying on the first process's rolled-back or cached RAM objects.
    async def restart():
        app = App(cfg(), lane.root, engine_factory=FakeEngine)
        try:
            app.shares.clock = app.integrations.clock = lambda: lane.clock[0]
            review = NativeReviewers(app, clock=lambda: lane.clock[0])
            auth = review.authenticate(created['credential']['token'])
            assert app.store.get('one')['title'] == 'Durable changed catalog'
            assert review.operation(auth, request['request_id'])['operation']['state'] == 'uncertain'
            with pytest.raises(NativeReviewUncertain): review.detail(auth, 'one', app.store.get('one')['revision'])
            with pytest.raises(NativeReviewUncertain): review.mutate(auth, 'one', 'corrections', request)
        finally:
            app.backups.close(); app.close_recall(); app.engine.close()
    asyncio.run(restart())
