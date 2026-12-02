"""Synthetic native reader enrollment and bounded audio; no owner data, network or model."""
import base64
import copy
from dataclasses import replace
import hashlib
import json
from types import SimpleNamespace
from urllib.parse import urlencode
import uuid

import pytest

from freebee.native_readers import (NativeReaders, NativeReadDenied, NativeReadChanged,
    NativeAudioRequest, route_native_readers, OWNER_PREFIX, READ_PREFIX)
from freebee.playback import PlaybackCache, PlaybackUnavailable
from freebee.storage import Store, source_revision
from freebee.transport import ListenerPolicy
from freebee.vault import Vault, CorruptVault
from test_aac_decode_resilience import _encode_adts

KEY = bytes(range(32))
OWNER = 'synthetic-owner-credential-only'


@pytest.fixture
def lane(tmp_path):
    vault = Vault(tmp_path / 'vault', KEY)
    store = Store(str(tmp_path / 'recordings'), vault); store.load()
    playback = PlaybackCache(store)
    clock = [1000.0]
    registry = NativeReaders(vault, store, playback, base_url='http://127.0.0.1:8740', clock=lambda: clock[0])
    transport = ListenerPolicy(8740)
    app = SimpleNamespace(native_readers=registry, transport=transport,
        host_ok=lambda headers, listener='local': transport.accepts(headers, listener),
        authorized=lambda headers: headers.get('authorization') == 'Bearer ' + OWNER)
    return SimpleNamespace(vault=vault, store=store, playback=playback, readers=registry,
                           clock=clock, app=app, root=tmp_path)


def saved(lane, id='one', text='Permitted synthetic speech', *, raw=None, segments=None):
    if raw is not None:
        lane.vault.journal(id).append(0, [{'seq': 1, 'captured_at_ms': 1000,
            'data': base64.b64encode(raw).decode()}], True)
    lane.store.create({'id': id, 'status': 'done', 'kind': 'summary', 'started_at': 1000,
        'duration_s': 1.0, 'title': 'Synthetic title ' + id, 'summary': 'Permitted synthetic summary',
        'summary_method': 'extractive', 'summary_stale': False,
        'transcript': {'language': 'en', 'audio_timeline': 'retained-framed-audio',
            'inference': {'secret': 'excluded-inference-detail'},
            'segments': segments if segments is not None else [{'start': 0, 'end': 1, 'text': text}]},
        'action_items': ['excluded-action-item'], 'context': 'excluded-context',
        'history': 'excluded-history', 'error': 'excluded-error-details'})


def selection(ids=('one',), fields=('title', 'summary', 'transcript'), audio=False, **extra):
    return dict(recording_ids=list(ids), fields=list(fields), audio=audio,
                expires_in_seconds=3600, label='Synthetic Beeholder', **extra)


def enroll(lane, data=None):
    preview = lane.readers.preview(data or selection())
    body = {'preview_id': preview['preview_id'], 'preview_digest': preview['preview_digest'], 'reviewed': True}
    created = lane.readers.create(body)
    authority = lane.readers.authenticate(created['credential']['token'])
    return created, authority, preview, body


def request(lane, method, path, *, token=None, owner=False, data=None, headers=None):
    h = {'host': '127.0.0.1:8740'}
    if owner: h['authorization'] = 'Bearer ' + OWNER
    if token: h['authorization'] = 'Bearer ' + token
    h.update(headers or {})
    return route_native_readers(lane.app, method, path, h,
                                json.dumps(data).encode() if data is not None else b'')


def payload(response):
    if isinstance(response, NativeAudioRequest):
        response = response.build()
        if not isinstance(response.body, bytes):
            return json.loads(b''.join(response.body))
    return json.loads(response.body)


@pytest.mark.parametrize('bad', [
    {}, {'recording_ids': ['one']}, selection(ids=()), selection(ids=('one', 'one')),
    selection(ids=('*',)), selection(fields=('history',)), selection(fields=(), audio=False),
    dict(selection(), audio=1), dict(selection(), expires_in_seconds=True),
    dict(selection(), expires_in_seconds=59), dict(selection(), label=''),
    dict(selection(), label='line\nbreak'), dict(selection(), future=True),
])
def test_enrollment_requires_explicit_bounded_existing_source_scope(lane, bad):
    saved(lane)
    with pytest.raises(ValueError): lane.readers.preview(bad)
    assert lane.readers.list() == []


def test_preview_binds_fields_audio_expiry_label_and_exact_sources(lane):
    saved(lane)
    preview = lane.readers.preview(selection(audio=True))
    assert preview['label'] == 'Synthetic Beeholder' and preview['fields'] == ['summary', 'title', 'transcript']
    assert preview['audio'] is True and preview['expires_at'] == 4600
    assert preview['recordings'][0]['revision'] == lane.store.get('one')['revision']
    assert preview['recordings'][0]['source_revision'] == source_revision(lane.store.get('one'))
    assert preview['recordings'][0]['audio_available'] is False
    assert not any(value in json.dumps(preview) for value in ('excluded-history', 'excluded-context', 'excluded-error-details'))
    body = {'preview_id': preview['preview_id'], 'preview_digest': preview['preview_digest'], 'reviewed': True}
    with pytest.raises(ValueError): lane.readers.create(dict(body, audio=False))
    with pytest.raises(ValueError): lane.readers.create(dict(body, reviewed=False))
    with pytest.raises(NativeReadChanged): lane.readers.create(dict(body, preview_digest='0' * 64))


def test_creation_issues_one_secret_and_replay_after_expiry_restart_never_reissues(lane):
    saved(lane)
    created, _, preview, body = enroll(lane)
    credential = created['credential']
    assert set(credential) == {'version', 'kind', 'id', 'epoch', 'token', 'base_url', 'expires_at', 'fields', 'audio'}
    assert credential['kind'] == 'beeholder-native-reader'
    assert credential['token'] not in json.dumps(lane.vault.read_json('native-readers'))
    assert credential['token'] not in json.dumps(lane.readers.list())
    assert credential['token'] not in repr(lane.readers.previews)
    lane.clock[0] += 120
    restarted = NativeReaders(lane.vault, lane.store, lane.playback, base_url=lane.readers.base_url, clock=lambda: lane.clock[0])
    replay = restarted.create(body)
    assert replay['reader']['id'] == credential['id'] and replay['credential'] is None and replay['credential_already_issued']
    assert len(restarted.list()) == 1
    assert restarted.inspect(credential['id'])['request_id'] == preview['preview_id']


def test_failed_new_credential_commit_is_not_active_in_memory(lane, monkeypatch):
    saved(lane)
    preview = lane.readers.preview(selection())
    body = {'preview_id': preview['preview_id'], 'preview_digest': preview['preview_digest'], 'reviewed': True}
    write = lane.vault.write_json
    monkeypatch.setattr(lane.vault, 'write_json', lambda *args: (_ for _ in ()).throw(OSError('synthetic storage failure')))
    with pytest.raises(OSError): lane.readers.create(body)
    assert lane.readers.readers == {}
    monkeypatch.setattr(lane.vault, 'write_json', write)
    assert lane.readers.create(body)['credential']['token']


def test_source_round_trip_invalidates_preview_and_existing_reader_without_callback(lane):
    saved(lane); created, authority, _, _ = enroll(lane)
    preview = lane.readers.preview(selection())
    original = lane.store.get('one')['summary']
    lane.store.update('one', summary='Changed content')
    lane.store.update('one', summary=original)
    with pytest.raises(NativeReadChanged): lane.readers.create({'preview_id': preview['preview_id'], 'preview_digest': preview['preview_digest'], 'reviewed': True})
    assert lane.readers.catalog(authority)['recordings'] == []
    with pytest.raises(NativeReadDenied): lane.readers.detail(authority, 'one', preview['recordings'][0]['revision'])
    lane.readers.source_changed('one')
    with pytest.raises(NativeReadDenied): lane.readers.authenticate(created['credential']['token'])


def test_owner_share_collector_credentials_cannot_be_native_readers_and_reverse(lane):
    from freebee.sharing import Shares
    saved(lane); created, _, _, _ = enroll(lane)
    shares = Shares(lane.vault, lane.store)
    preview = shares.preview(['one'], ['title'])
    share = shares.create({'recording_ids': ['one'], 'fields': ['title'], 'reviewed': True, 'preview_digest': preview['preview_digest']})
    for token in (OWNER, 'synthetic-collector-credential-only', share['credential']['token'], ''):
        assert request(lane, 'GET', READ_PREFIX + '/catalog', token=token).status == 403
    token = created['credential']['token']
    for method, path in [('GET', OWNER_PREFIX), ('POST', OWNER_PREFIX + '/preview'), ('POST', OWNER_PREFIX), ('DELETE', OWNER_PREFIX + '/' + created['reader']['id'])]:
        assert request(lane, method, path, token=token, data={}).status == 401
    assert shares.get(shares.authenticate(share['credential']['token']), 'one')
    with pytest.raises(PermissionError): shares.authenticate(token)


@pytest.mark.parametrize('method,suffix', [
    ('POST', '/catalog'), ('PATCH', '/recordings/one'), ('DELETE', '/recordings/one'),
    ('POST', '/shares'), ('GET', '/history'), ('GET', '/context'), ('GET', '/admin'),
    ('GET', '/events'), ('GET', '/recordings/one/history'),
])
def test_reader_router_denies_all_other_methods_and_route_families(lane, method, suffix):
    saved(lane); created, _, _, _ = enroll(lane)
    response = request(lane, method, READ_PREFIX + suffix, token=created['credential']['token'])
    assert response.status in (404, 405)
    # Unrelated owner routes remain for the surrounding owner gate, never delegated here.
    assert request(lane, 'GET', '/api/entries', token=created['credential']['token']) is None


def test_catalog_is_paginated_selected_only_and_cursor_cannot_expand_authority(lane):
    saved(lane, 'one'); saved(lane, 'two'); created, authority, _, _ = enroll(lane, selection(ids=('one', 'two')))
    saved(lane, 'future')
    first = lane.readers.catalog(authority, limit=1)
    assert first['scope'] == {'id': created['reader']['id'], 'epoch': created['reader']['epoch']}
    assert [row['id'] for row in first['recordings']] == ['one']
    second = lane.readers.catalog(authority, first['next_cursor'], limit=1)
    assert [row['id'] for row in second['recordings']] == ['two'] and second['next_cursor'] is None
    with pytest.raises(NativeReadDenied): lane.readers.detail(authority, 'future', lane.store.get('future')['revision'])
    lane.store.delete('one')
    with pytest.raises(NativeReadChanged): lane.readers.catalog(authority, first['next_cursor'])
    with pytest.raises(ValueError): lane.readers.catalog(authority, limit=101)


def test_allowlisted_detail_and_segment_pages_never_leak_owner_fields(lane):
    saved(lane, segments=[{'start': i, 'end': i + 1, 'text': f'Line {i}', 'speaker': 'speaker', 'private': 'excluded-segment-detail'} for i in range(3)])
    _, authority, preview, _ = enroll(lane)
    rev = preview['recordings'][0]['revision']
    detail = lane.readers.detail(authority, 'one', rev)
    assert detail['recording']['transcript']['segment_count'] == 3
    assert 'segments' not in detail['recording']['transcript']
    first = lane.readers.transcript(authority, 'one', rev, limit=2)
    assert first['next_cursor'] == 2 and len(first['segments']) == 2
    assert lane.readers.transcript(authority, 'one', rev, cursor=2)['next_cursor'] is None
    serialized = json.dumps([detail, first])
    assert not any(marker in serialized for marker in ('excluded-inference-detail', 'excluded-segment-detail', 'excluded-action-item', 'excluded-history', 'excluded-context', 'excluded-error-details'))
    with pytest.raises(NativeReadChanged): lane.readers.detail(authority, 'one', '0' * 64)
    with pytest.raises(ValueError): lane.readers.transcript(authority, 'one', rev, cursor=4)


def test_absent_text_and_audio_permissions_are_enforced_before_decoding(lane, monkeypatch):
    saved(lane); created, authority, preview, _ = enroll(lane, selection(fields=('title',)))
    rev = preview['recordings'][0]['revision']
    row = lane.readers.detail(authority, 'one', rev)['recording']
    assert 'summary' not in row and 'transcript' not in row and not row['audio_available']
    with pytest.raises(NativeReadDenied): lane.readers.transcript(authority, 'one', rev)
    monkeypatch.setattr(lane.playback, 'ensure', lambda *args, **kwargs: pytest.fail('Unauthorized decode attempted'))
    assert request(lane, 'GET', READ_PREFIX + '/recordings/one/audio-manifest?revision=' + rev, token=created['credential']['token']).status == 403


def test_expiry_revoke_and_failed_revoke_commit_fail_closed_across_restart(lane, monkeypatch):
    saved(lane); created, authority, _, _ = enroll(lane)
    token = created['credential']['token']; id = created['reader']['id']
    write = lane.vault.write_json
    monkeypatch.setattr(lane.vault, 'write_json', lambda *args: (_ for _ in ()).throw(OSError('synthetic storage failure')))
    with pytest.raises(OSError): lane.readers.revoke(id)
    with pytest.raises(OSError): lane.readers.catalog(authority)
    monkeypatch.setattr(lane.vault, 'write_json', write)
    with pytest.raises(NativeReadDenied): lane.readers.authenticate(token)
    restarted = NativeReaders(lane.vault, lane.store, lane.playback, base_url=lane.readers.base_url)
    with pytest.raises(NativeReadDenied): restarted.authenticate(token)
    created, authority, _, _ = enroll(lane)
    lane.clock[0] = created['credential']['expires_at']
    with pytest.raises(NativeReadDenied): lane.readers.catalog(authority)


def test_manifest_and_exact_ranges_bind_source_without_calling_a_model(lane):
    raw = _encode_adts(); saved(lane, raw=raw)
    created, authority, preview, _ = enroll(lane, selection(audio=True))
    rev = preview['recordings'][0]['revision']; descriptor = lane.readers.audio_manifest(authority, 'one', rev)
    assert descriptor['raw_sha256'] == hashlib.sha256(raw).hexdigest() and descriptor['wav_sha256'] is None
    assert descriptor['format'] == 'wav-pcm-s16le-16000-mono'
    assert descriptor['byte_length'] == 44 + descriptor['total_samples'] * 2
    full = lane.readers.wav_response(authority, 'one', rev, descriptor['audio_source'])
    wav = b''.join(full.body)
    assert len(wav) == descriptor['byte_length'] and wav[:4] == b'RIFF'
    assert full.headers['ETag'] == descriptor['etag']
    for name, expected in {'Scope': created['reader']['id'], 'Scope-Epoch': created['reader']['epoch'],
        'Recording': 'one', 'Revision': rev, 'Audio-Source': descriptor['audio_source']}.items():
        assert full.headers['X-Freebee-' + name] == expected
    for header, a, b in [('bytes=0-43', 0, 43), ('bytes=44-83', 44, 83), ('bytes=-31', len(wav) - 31, len(wav) - 1)]:
        part = lane.readers.wav_response(authority, 'one', rev, descriptor['audio_source'], header, descriptor['etag'])
        assert part.status == 206 and b''.join(part.body) == wav[a:b + 1]
        assert part.headers['Content-Range'] == f'bytes {a}-{b}/{len(wav)}'
    unavailable = lane.readers.wav_response(authority, 'one', rev, descriptor['audio_source'], 'bytes=999999999-', descriptor['etag'])
    assert unavailable.status == 416 and b''.join(unavailable.body) == b''


def test_router_manifest_uses_background_factory_and_range_preconditions(lane):
    saved(lane, raw=_encode_adts()); created, _, preview, _ = enroll(lane, selection(audio=True))
    token = created['credential']['token']; rev = preview['recordings'][0]['revision']
    response = request(lane, 'GET', READ_PREFIX + '/recordings/one/audio-manifest?revision=' + rev, token=token)
    assert isinstance(response, NativeAudioRequest)
    manifest = payload(response); path = manifest['download_path']
    assert request(lane, 'GET', path, token=token, headers={'range': 'bytes=0-43'}).status == 428
    assert request(lane, 'GET', path, token=token, headers={'range': 'bytes=0-43', 'if-match': '"' + '0' * 64 + '"'}).status == 412
    part = request(lane, 'HEAD', path, token=token, headers={'range': 'bytes=0-43', 'if-match': manifest['etag']})
    assert isinstance(part, NativeAudioRequest) and part.build().status == 206
    part = request(lane, 'GET', path, token=token, headers={'range': 'bytes=0-43', 'if-match': manifest['etag']}).build()
    assert b''.join(part.body).startswith(b'RIFF') and part.length == 44


def test_revocation_between_stream_build_and_first_or_later_write_stops_bytes(lane):
    saved(lane, raw=_encode_adts(seconds=2)); created, authority, preview, _ = enroll(lane, selection(audio=True))
    rev = preview['recordings'][0]['revision']; descriptor = lane.readers.audio_manifest(authority, 'one', rev)
    response = lane.readers.wav_response(authority, 'one', rev, descriptor['audio_source'])
    blocks = iter(response.body); assert next(blocks).startswith(b'RIFF')
    lane.readers.revoke(created['reader']['id'])
    with pytest.raises(NativeReadDenied): next(blocks)
    with pytest.raises(NativeReadDenied): lane.readers.wav_response(authority, 'one', rev, descriptor['audio_source'])


def test_source_change_and_audio_expiry_fence_download_while_text_can_survive_audio_retention(lane):
    saved(lane, raw=_encode_adts()); _, authority, preview, _ = enroll(lane, selection(audio=True))
    rev = preview['recordings'][0]['revision']; descriptor = lane.readers.audio_manifest(authority, 'one', rev)
    response = lane.readers.wav_response(authority, 'one', rev, descriptor['audio_source']); blocks = iter(response.body)
    assert next(blocks).startswith(b'RIFF')
    lane.store.update('one', audio_expired=True, audio=None)
    with pytest.raises((NativeReadDenied, PlaybackUnavailable)): next(blocks)
    assert lane.readers.detail(authority, 'one', rev)['recording']['summary']
    assert not lane.readers.catalog(authority)['recordings'][0]['audio_available']
    with pytest.raises(NativeReadDenied): lane.readers.audio_manifest(authority, 'one', rev)


def test_queued_manifest_work_does_not_read_source_after_reader_revocation(lane):
    saved(lane, raw=_encode_adts()); created, _, preview, _ = enroll(lane, selection(audio=True))
    response = request(lane, 'GET', READ_PREFIX + '/recordings/one/audio-manifest?revision=' + preview['recordings'][0]['revision'], token=created['credential']['token'])
    lane.readers.revoke(created['reader']['id'])
    with pytest.raises(NativeReadDenied): response.build()


def test_malformed_registry_is_not_treated_as_empty_and_origin_cannot_silently_rebind(lane):
    saved(lane); created, _, _, _ = enroll(lane)
    moved = NativeReaders(lane.vault, lane.store, lane.playback, base_url='https://other.example.test', clock=lambda: lane.clock[0])
    with pytest.raises(NativeReadDenied): moved.authenticate(created['credential']['token'])
    lane.vault.write_json('native-readers', {'version': 999, 'readers': {}})
    with pytest.raises(CorruptVault): NativeReaders(lane.vault, lane.store, lane.playback, base_url=lane.readers.base_url)


def test_router_rejects_bad_origins_duplicate_query_fields_and_body_on_reader_get(lane):
    saved(lane); created, _, _, _ = enroll(lane); token = created['credential']['token']
    assert request(lane, 'GET', READ_PREFIX + '/catalog', token=token, headers={'host': 'evil.example.test'}).status == 403
    assert request(lane, 'GET', READ_PREFIX + '/catalog?limit=1&limit=2', token=token).status == 400
    assert request(lane, 'GET', READ_PREFIX + '/catalog?all=true', token=token).status == 400
    assert request(lane, 'GET', READ_PREFIX + '/catalog', token=token, data={}).status == 405
    assert request(lane, 'GET', READ_PREFIX + '/recordings/one', token=token).status == 400


def test_owner_routes_require_explicit_review_and_inspect_never_return_credential(lane):
    saved(lane)
    preview = payload(request(lane, 'POST', OWNER_PREFIX + '/preview', owner=True, data=selection()))
    created = payload(request(lane, 'POST', OWNER_PREFIX, owner=True, data={
        'preview_id': preview['preview_id'], 'preview_digest': preview['preview_digest'], 'reviewed': True}))
    id = created['reader']['id']; token = created['credential']['token']
    for path in (OWNER_PREFIX, OWNER_PREFIX + '/' + id):
        response = request(lane, 'GET', path, owner=True)
        assert response.status == 200 and token not in response.body.decode()
    assert request(lane, 'DELETE', OWNER_PREFIX + '/' + id, owner=True).status == 200
    assert request(lane, 'GET', READ_PREFIX + '/catalog', token=token).status == 403


def test_preview_and_catalog_never_open_cold_audio_or_prepare_pcm(lane, monkeypatch):
    saved(lane, raw=_encode_adts())
    lane.store.update('one', durable_finalized=True)
    lane.vault.journals.clear()
    monkeypatch.setattr(lane.vault, 'journal', lambda *args: pytest.fail('Preview opened encrypted audio'))
    monkeypatch.setattr(lane.playback, 'ensure', lambda *args, **kwargs: pytest.fail('Preview prepared PCM'))
    _, authority, preview, _ = enroll(lane, selection(audio=True))
    assert preview['recordings'][0]['audio_available']
    assert lane.readers.catalog(authority)['recordings'][0]['audio_available']


def test_long_audio_reauthorization_does_not_recopy_or_rehash_transcript_per_write(lane, monkeypatch):
    import freebee.native_readers as native
    saved(lane, raw=_encode_adts(seconds=3))
    _, authority, preview, _ = enroll(lane, selection(audio=True))
    monkeypatch.setattr(lane.store, 'get', lambda *args: pytest.fail('Audio authorization recopied full recording'))
    monkeypatch.setattr(native, 'source_revision', lambda *args: pytest.fail('Audio authorization rehashed unchanged transcript'))
    descriptor = lane.readers.audio_manifest(authority, 'one', preview['recordings'][0]['revision'])
    response = lane.readers.wav_response(authority, 'one', descriptor['revision'], descriptor['audio_source'])
    assert sum(len(block) for block in response.body) == descriptor['byte_length']


def test_source_change_after_manifest_prevents_stale_representation_range(lane):
    saved(lane, raw=_encode_adts()); created, authority, preview, _ = enroll(lane, selection(audio=True))
    rev = preview['recordings'][0]['revision']; descriptor = lane.readers.audio_manifest(authority, 'one', rev)
    lane.store.update('one', summary='A current replacement summary')
    result = request(lane, 'GET', descriptor['download_path'], token=created['credential']['token'],
        headers={'range': 'bytes=0-43', 'if-match': descriptor['etag']})
    assert result.status == 403
    with pytest.raises(NativeReadDenied): lane.readers.wav_response(authority, 'one', rev, descriptor['audio_source'], 'bytes=0-43', descriptor['etag'])


def test_unavailable_selected_audio_does_not_gain_future_audio_permission(lane):
    saved(lane); _, authority, preview, _ = enroll(lane, selection(audio=True))
    assert not preview['recordings'][0]['audio_available']
    lane.vault.journal('one').append(0, [{'seq': 1, 'captured_at_ms': 1000,
        'data': base64.b64encode(_encode_adts()).decode()}], True)
    assert not lane.readers.catalog(authority)['recordings'][0]['audio_available']
    with pytest.raises(NativeReadDenied): lane.readers.audio_manifest(authority, 'one', preview['recordings'][0]['revision'])


def test_revoking_one_reader_does_not_affect_another_or_collector_configuration(lane):
    saved(lane); one, first, _, _ = enroll(lane); two, second, _, _ = enroll(lane)
    lane.readers.revoke(one['reader']['id'])
    with pytest.raises(NativeReadDenied): lane.readers.catalog(first)
    assert lane.readers.catalog(second)['recordings'][0]['id'] == 'one'
    assert lane.readers.authenticate(two['credential']['token']) == second


def test_one_changed_selected_source_does_not_disable_other_sources_or_reader(lane):
    saved(lane, 'one'); saved(lane, 'two')
    created, _, preview, _ = enroll(lane, selection(ids=('one', 'two')))
    token = created['credential']['token']
    revisions = {row['id']: row['revision'] for row in preview['recordings']}
    lane.store.update('one', summary='Changed selected source')
    lane.readers.source_changed('one')
    denied = request(lane, 'GET', READ_PREFIX + '/recordings/one?revision=' + revisions['one'], token=token)
    assert denied.status == 403 and payload(denied)['code'] == 'native_source_unavailable'
    assert set(payload(denied)) == {'error', 'code'}
    assert request(lane, 'GET', READ_PREFIX + '/recordings/two?revision=' + revisions['two'], token=token).status == 200
    remaining = payload(request(lane, 'GET', READ_PREFIX + '/catalog', token=token))
    assert [row['id'] for row in remaining['recordings']] == ['two']
    outside = request(lane, 'GET', READ_PREFIX + '/recordings/unselected?revision=' + revisions['two'], token=token)
    assert outside.status == 403 and payload(outside)['code'] == 'native_source_unavailable'


@pytest.mark.parametrize('transition', ['revoke', 'expire'])
def test_whole_enrollment_denial_keeps_generic_code(lane, transition):
    saved(lane); created, _, preview, _ = enroll(lane)
    token = created['credential']['token']
    if transition == 'revoke':
        lane.readers.revoke(created['reader']['id'])
    else:
        lane.clock[0] = created['credential']['expires_at']
    denied = request(lane, 'GET', READ_PREFIX + '/recordings/one?revision=' + preview['recordings'][0]['revision'], token=token)
    assert denied.status == 403 and payload(denied)['code'] == 'native_read_unavailable'
    invalid = request(lane, 'GET', READ_PREFIX + '/catalog', token='synthetic-invalid-credential-only')
    assert invalid.status == 403 and payload(invalid)['code'] == 'native_read_unavailable'


def test_audio_manifest_preserves_decoder_warning_that_gap_details_are_incomplete(lane, monkeypatch):
    saved(lane, raw=_encode_adts()); _, authority, preview, _ = enroll(lane, selection(audio=True))
    decoded = lane.playback.ensure('one')
    bounded = dict(decoded, info=dict(decoded['info'], gap_details_truncated=True))
    monkeypatch.setattr(lane.playback, 'ensure', lambda *args, **kwargs: bounded)
    result = lane.readers.audio_manifest(authority, 'one', preview['recordings'][0]['revision'])
    assert result['info']['gap_details_truncated'] is True
    assert result['info']['gaps'] == bounded['info']['gaps']


def test_full_owner_registry_is_enumerable_in_bounded_pages_and_every_enrollment_revocable(lane, monkeypatch):
    ids = [f'synthetic-recording-{i:03d}-'.ljust(64, 'x') for i in range(100)]
    for id in ids:
        saved(lane, id)
    created, _, _, _ = enroll(lane, selection(ids=ids, audio=True))
    template = lane.readers.readers[created['reader']['id']]
    full = {}
    for index in range(256):
        id = str(uuid.uuid4())
        grant = copy.deepcopy(template)
        grant.update(id=id, epoch=str(uuid.uuid4()), label=f'Synthetic reader {index:03d}'.ljust(100, 'x'),
            request_id=hashlib.sha256(f'request-{index}'.encode()).hexdigest(),
            token_hash=hashlib.sha256(f'synthetic-token-{index}'.encode()).hexdigest())
        full[id] = grant
    # Populate the actual maximum encrypted registry, then load/validate it exactly
    # as a receiver restart does. Its valid full public response exceeds the cap.
    lane.vault.write_json('native-readers', {'version': 1, 'readers': full})
    lane.readers = NativeReaders(lane.vault, lane.store, lane.playback, base_url=lane.readers.base_url, clock=lambda: lane.clock[0])
    lane.app.native_readers = lane.readers
    assert len(json.dumps({'readers': lane.readers.list()}).encode()) > 512 * 1024
    public = lane.readers._public
    projected = []
    monkeypatch.setattr(lane.readers, '_public', lambda grant: (projected.append(grant['id']), public(grant))[1])
    monkeypatch.setattr(lane.readers, 'list', lambda: pytest.fail('HTTP serialized the unbounded internal list'))
    seen, cursor, pages = [], None, 0
    while True:
        before = len(projected)
        path = OWNER_PREFIX + '?' + urlencode(dict(limit=25, **({'cursor': cursor} if cursor else {})))
        response = request(lane, 'GET', path, owner=True)
        assert response.status == 200 and len(response.body) <= 512 * 1024
        page = payload(response)
        assert set(page) == {'readers', 'next_cursor'} and 1 <= len(page['readers']) <= 25
        assert len(projected) - before == len(page['readers'])
        seen.extend(row['id'] for row in page['readers'])
        pages += 1; cursor = page['next_cursor']
        if cursor is None:
            break
        assert len(cursor) <= 1024 and pages <= 10
    assert pages == 11 and seen == sorted(full) and len(set(seen)) == 256
    # Every enrollment, including the final page, is still addressable/revocable
    # through the production route with actual encrypted durable commits.
    for id in seen:
        assert request(lane, 'DELETE', OWNER_PREFIX + '/' + id, owner=True).status == 200
    restarted = NativeReaders(lane.vault, lane.store, lane.playback, base_url=lane.readers.base_url, clock=lambda: lane.clock[0])
    assert all(restarted.inspect(id)['revoked'] for id in seen)


def test_owner_list_cursor_changes_only_when_enrollment_id_set_changes(lane):
    saved(lane)
    first, _, _, _ = enroll(lane); second, _, _, _ = enroll(lane)
    page = lane.readers.list_page(limit=1)
    cursor = page['next_cursor']; assert cursor
    lane.readers.revoke(first['reader']['id'])
    assert lane.readers.list_page(cursor, limit=1)['next_cursor'] is None
    enroll(lane)
    with pytest.raises(NativeReadChanged): lane.readers.list_page(cursor, limit=1)
    response = request(lane, 'GET', OWNER_PREFIX + '?' + urlencode({'cursor': cursor, 'limit': 1}), owner=True)
    assert response.status == 409 and payload(response)['code'] == 'native_source_changed'


@pytest.mark.parametrize('query', ['limit=0', 'limit=26', 'limit=1&limit=2', 'all=true', 'cursor='])
def test_owner_list_rejects_unbounded_or_ambiguous_query(lane, query):
    assert request(lane, 'GET', OWNER_PREFIX + '?' + query, owner=True).status == 400


def test_only_owner_list_get_accepts_pagination_query(lane):
    saved(lane); created, _, _, _ = enroll(lane)
    for method, path, data in [('POST', OWNER_PREFIX + '/preview', selection()), ('POST', OWNER_PREFIX, {}),
        ('GET', OWNER_PREFIX + '/' + created['reader']['id'], None), ('DELETE', OWNER_PREFIX + '/' + created['reader']['id'], None)]:
        assert request(lane, method, path + '?limit=1', owner=True, data=data).status == 400
    assert request(lane, 'GET', OWNER_PREFIX + '?limit=1', token=created['credential']['token']).status == 401
