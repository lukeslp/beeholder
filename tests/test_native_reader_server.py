"""Synthetic App/listener integration; no owner library, real receiver or model."""
import asyncio
import base64
import json
import threading
from functools import partial

import pytest

from freebee import server as server_module
from freebee.native_readers import OWNER_PREFIX, READ_PREFIX
from freebee.server import App
from freebee.transport import ListenerPolicy
from freebee.vault import CorruptVault, Vault
from test_aac_decode_resilience import _encode_adts
from test_composition import FakeEngine, cfg, create, headers

PRIVATE = 'https://bee.example.test'
COLLECTOR = 'synthetic-collector-reader-integration'


def call(app, method, path, data=None, *, token=None, owner=False, listener='local', origin=None):
    h = {'host': 'bee.example.test' if listener == 'ingress' else f'127.0.0.1:{app.transport.local_port}'}
    if owner: h['authorization'] = 'Bearer ' + app.config['token']
    if token: h['authorization'] = 'Bearer ' + token
    if origin: h['origin'] = origin
    return app.route(method, path, h, json.dumps(data).encode() if data is not None else b'', listener=listener)


def enroll(app, ids=('selected',), *, audio=False, listener='local'):
    selected = {'recording_ids': list(ids), 'fields': ['title', 'summary', 'transcript'],
                'audio': audio, 'expires_in_seconds': 3600, 'label': 'Synthetic phone reader'}
    preview = json.loads(call(app, 'POST', OWNER_PREFIX + '/preview', selected, owner=True, listener=listener).body)
    created = json.loads(call(app, 'POST', OWNER_PREFIX, {'preview_id': preview['preview_id'],
        'preview_digest': preview['preview_digest'], 'reviewed': True}, owner=True, listener=listener).body)
    return created, preview


async def fetch(port, method, path, *, host=None, token=None, data=None, extra=None):
    reader, writer = await asyncio.open_connection('127.0.0.1', port)
    body = json.dumps(data).encode() if data is not None else b''
    h = {'Host': host or f'127.0.0.1:{port}', 'Connection': 'close'}
    if token: h['Authorization'] = 'Bearer ' + token
    if body: h['Content-Length'] = str(len(body))
    h.update(extra or {})
    writer.write((f'{method} {path} HTTP/1.1\r\n' + ''.join(f'{key}: {value}\r\n' for key, value in h.items()) + '\r\n').encode() + body)
    await writer.drain()
    raw = await reader.read()
    writer.close(); await writer.wait_closed()
    head, payload = raw.split(b'\r\n\r\n', 1)
    return int(head.split(b' ', 2)[1]), head, payload


def test_port_zero_defers_enrollment_then_refreshes_every_source_origin(tmp_path):
    async def run():
        app = App(dict(cfg(), port=0), tmp_path, engine_factory=FakeEngine)
        assert app.native_readers is None
        for method, path in [('GET', OWNER_PREFIX), ('POST', OWNER_PREFIX + '/preview'), ('GET', READ_PREFIX + '/catalog')]:
            response = call(app, method, path, owner=True)
            assert response.status == 503 and json.loads(response.body)['code'] == 'native_not_ready'
            assert response.headers['Cache-Control'] == 'no-store'
        app.bind_local_port(18740)
        expected = 'http://127.0.0.1:18740'
        assert app.config['port'] == app.transport.local_port == 18740
        assert app.public_origin == app.integrations.base_url == app.recall.base_url == app.native_readers.base_url == expected
        create(app, 'selected'); created, _ = enroll(app)
        assert created['credential']['base_url'] == expected
        assert call(app, 'GET', READ_PREFIX + '/catalog', token=created['credential']['token']).status == 200
        app.bind_local_port(18743)
        assert app.native_readers.base_url == 'http://127.0.0.1:18743'
        assert call(app, 'GET', READ_PREFIX + '/catalog', token=created['credential']['token']).status == 403
        await asyncio.sleep(0)
    asyncio.run(run())


def test_port_zero_private_origin_is_preserved_after_actual_listener_binding(tmp_path):
    async def run():
        app = App(dict(cfg(), port=0, private_origin=PRIVATE, ingress_port=8741), tmp_path, engine_factory=FakeEngine)
        assert app.native_readers is None
        assert call(app, 'GET', OWNER_PREFIX, owner=True, listener='ingress').status == 503
        app.bind_local_port(18741)
        assert app.public_origin == app.integrations.base_url == app.recall.base_url == app.native_readers.base_url == PRIVATE
        create(app, 'selected'); created, _ = enroll(app, listener='ingress')
        assert created['credential']['base_url'] == PRIVATE
        app.bind_local_port(18744)
        assert call(app, 'GET', READ_PREFIX + '/catalog', token=created['credential']['token'], listener='ingress').status == 200
        await asyncio.sleep(0)
    asyncio.run(run())


def test_deferred_corrupt_registry_remains_closed_instead_of_resetting_to_empty(tmp_path):
    async def run():
        Vault(tmp_path / 'vault', cfg()['_vault_key']).write_json('native-readers', {'version': 999, 'readers': {}})
        app = App(dict(cfg(), port=0), tmp_path, engine_factory=FakeEngine)
        with pytest.raises(CorruptVault): app.bind_local_port(18742)
        assert app.native_readers is None
        assert call(app, 'GET', OWNER_PREFIX, owner=True).status == 503
        assert app.vault.read_json('native-readers')['version'] == 999
        await asyncio.sleep(0)
    asyncio.run(run())


def test_corrupt_configured_registry_fails_before_starting_any_engine(tmp_path):
    async def run():
        Vault(tmp_path / 'vault', cfg()['_vault_key']).write_json('native-readers', {'version': 999, 'readers': {}})
        def unexpected_engine(*args):
            pytest.fail('Corrupt read authority started a worker engine')
        with pytest.raises(CorruptVault): App(cfg(), tmp_path, engine_factory=unexpected_engine)
    asyncio.run(run())


def test_serve_binds_port_zero_before_initializing_reader_origin(tmp_path, monkeypatch):
    async def run():
        apps = []; constructed = asyncio.Event()
        def fake_app(config, data):
            app = App(config, data, engine_factory=FakeEngine)
            apps.append(app); constructed.set(); return app
        monkeypatch.setattr(server_module, 'App', fake_app)
        config = dict(cfg(), port=0)
        task = asyncio.create_task(server_module.serve(config, tmp_path))
        try:
            await asyncio.wait_for(constructed.wait(), 2)
            app = apps[0]
            async def bound():
                while app.native_readers is None:
                    await asyncio.sleep(0)
            await asyncio.wait_for(bound(), 2)
            assert config['port'] > 0 and app.native_readers.base_url == f"http://127.0.0.1:{config['port']}"
            status, _, body = await fetch(config['port'], 'GET', OWNER_PREFIX, token=config['token'])
            assert status == 200 and json.loads(body) == {'readers': [], 'next_cursor': None}
        finally:
            if apps: apps[0].stop_event.set()
            await asyncio.wait_for(task, 5)
    asyncio.run(run())


def test_real_app_ingress_keeps_owner_reader_share_and_collector_authorities_separate(tmp_path):
    async def run():
        app = App(dict(cfg(), collector_token=COLLECTOR, private_origin=PRIVATE, ingress_port=8741), tmp_path, engine_factory=FakeEngine)
        create(app, 'selected'); create(app, 'other')
        created, preview = enroll(app, listener='ingress'); token = created['credential']['token']
        assert call(app, 'GET', OWNER_PREFIX + '?limit=1', owner=True, listener='ingress').status == 200
        catalog = call(app, 'GET', READ_PREFIX + '/catalog', token=token, listener='ingress')
        assert catalog.status == 200 and [row['id'] for row in json.loads(catalog.body)['recordings']] == ['selected']
        for denied in (COLLECTOR, app.config['token'], 'synthetic-invalid-reader'):
            assert call(app, 'GET', READ_PREFIX + '/catalog', token=denied, listener='ingress').status == 403
        for method, path in [('GET', '/api/entries'), ('POST', '/freebee/api/phone'),
            ('POST', '/freebee/api/shares'), ('GET', '/freebee/api/entries/selected/history'),
            ('GET', '/freebee/api/integrations/context?recording_id=selected')]:
            assert call(app, method, path, {}, token=token, listener='ingress').status == 401
        for method, path in [('GET', OWNER_PREFIX), ('POST', OWNER_PREFIX + '/preview'), ('POST', OWNER_PREFIX),
            ('DELETE', OWNER_PREFIX + '/' + created['reader']['id'])]:
            assert call(app, method, path, {}, token=token, listener='ingress').status == 401
        for path in (READ_PREFIX + '/admin', READ_PREFIX + '/recordings/selected/history', READ_PREFIX + '/recordings/' + 'x' * 65):
            assert call(app, 'GET', path, token=token, listener='ingress').status == 403
        assert call(app, 'POST', READ_PREFIX + '/catalog', {}, token=token, listener='ingress').status == 403
        assert call(app, 'GET', READ_PREFIX + '/catalog', token=token, listener='ingress', origin='https://wrong.example.test').status == 403
        revoked = call(app, 'DELETE', OWNER_PREFIX + '/' + created['reader']['id'], owner=True, listener='ingress')
        assert revoked.status == 200
        assert call(app, 'GET', READ_PREFIX + '/catalog', token=token, listener='ingress').status == 403
        capture = {'session': {'id': '11111111-1111-4111-8111-111111111111', 'started_at': 1000},
            'offset': 0, 'frames': [], 'final': False}
        assert call(app, 'POST', '/freebee/api/ingest', capture, token=COLLECTOR, listener='ingress').status == 200
        await asyncio.sleep(0)
    asyncio.run(run())


def test_source_reconciliation_invalidates_only_changed_selected_recording(tmp_path):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=FakeEngine)
        create(app, 'selected'); create(app, 'other')
        created, preview = enroll(app, ids=('selected', 'other')); token = created['credential']['token']
        revisions = {row['id']: row['revision'] for row in preview['recordings']}
        app.store.update('selected', summary='Current synthetic source', notify=True)
        denied = call(app, 'GET', READ_PREFIX + '/recordings/selected?revision=' + revisions['selected'], token=token)
        assert denied.status == 403 and json.loads(denied.body)['code'] == 'native_source_unavailable'
        remaining = call(app, 'GET', READ_PREFIX + '/catalog', token=token)
        assert [row['id'] for row in json.loads(remaining.body)['recordings']] == ['other']
        # Startup reconciliation also denies a source deleted before notification.
        app.store.on_change = None; app.store.delete('other')
        restarted = App(cfg(), tmp_path, engine_factory=FakeEngine)
        assert call(restarted, 'GET', READ_PREFIX + '/catalog', token=token).status == 403
        await asyncio.sleep(0)
    asyncio.run(run())


def test_manifest_json_worker_does_not_block_event_loop_or_durable_collector_ingest(tmp_path, monkeypatch):
    async def run():
        app = App(dict(cfg(), port=0, collector_token=COLLECTOR), tmp_path, engine_factory=FakeEngine)
        raw = _encode_adts()
        app.vault.journal('selected').append(0, [{'seq': 1, 'captured_at_ms': 1000, 'data': base64.b64encode(raw).decode()}], True)
        app.store.create({'id': 'selected', 'status': 'done', 'kind': 'summary', 'started_at': 1000, 'title': 'Synthetic audio'})
        listener = await asyncio.start_server(app.connection, '127.0.0.1', 0)
        port = listener.sockets[0].getsockname()[1]; app.bind_local_port(port)
        created, preview = enroll(app, audio=True); token = created['credential']['token']; rev = preview['recordings'][0]['revision']
        entered = threading.Event(); release = threading.Event(); original = app.playback.ensure
        def slow_prepare(*args, **kwargs):
            entered.set()
            if not release.wait(3): raise OSError('Synthetic preparation timeout')
            return original(*args, **kwargs)
        monkeypatch.setattr(app.playback, 'ensure', slow_prepare)
        manifest = asyncio.create_task(fetch(port, 'GET', READ_PREFIX + '/recordings/selected/audio-manifest?revision=' + rev, token=token))
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            status, _, _ = await asyncio.wait_for(fetch(port, 'GET', '/freebee/ready'), 1)
            assert status == 200
            capture_id = '22222222-2222-4222-8222-222222222222'; captured = b'synthetic collector bytes'
            request = {'session': {'id': capture_id, 'started_at': 1000}, 'offset': 0,
                'frames': [{'seq': 1, 'captured_at_ms': 1000, 'data': base64.b64encode(captured).decode()}], 'final': False}
            status, _, body = await asyncio.wait_for(fetch(port, 'POST', '/freebee/api/ingest', token=COLLECTOR, data=request), 1)
            assert status == 200 and json.loads(body)['next_offset'] == len(captured)
            assert app.vault.journal(capture_id).next_offset == len(captured)
            assert not manifest.done()
        finally:
            release.set()
        try:
            status, head, body = await asyncio.wait_for(manifest, 3)
            descriptor = json.loads(body)
            assert status == 200 and b'Content-Type: application/json' in head
            assert descriptor['scope']['id'] == created['reader']['id'] and descriptor['recording_id'] == 'selected'
            status, head, wave = await fetch(port, 'GET', descriptor['download_path'], token=token,
                extra={'Range': 'bytes=0-43', 'If-Match': descriptor['etag']})
            assert status == 206 and wave[:4] == b'RIFF' and len(wave) == 44
            assert f"Content-Range: bytes 0-43/{descriptor['byte_length']}".encode() in head
            assert b'X-Freebee-Scope:' in head and b'X-Freebee-Audio-Source:' in head
        finally:
            listener.close(); await listener.wait_closed()
            await asyncio.sleep(0)
    asyncio.run(run())


def test_actual_ingress_socket_uses_listener_identity_instead_of_forwarded_host(tmp_path):
    async def run():
        app = App(dict(cfg(), private_origin=PRIVATE, ingress_port=8741), tmp_path, engine_factory=FakeEngine)
        create(app, 'selected'); created, _ = enroll(app, listener='ingress'); token = created['credential']['token']
        listener = await asyncio.start_server(partial(app.connection, listener='ingress'), '127.0.0.1', 0)
        port = listener.sockets[0].getsockname()[1]
        try:
            status, _, body = await fetch(port, 'GET', READ_PREFIX + '/catalog', host='bee.example.test', token=token)
            assert status == 200 and json.loads(body)['scope']['id'] == created['reader']['id']
            status, _, _ = await fetch(port, 'GET', READ_PREFIX + '/catalog', host=f'127.0.0.1:{app.transport.local_port}', token=token,
                extra={'X-Forwarded-Host': 'bee.example.test'})
            assert status == 403
            status, _, _ = await fetch(port, 'POST', '/freebee/api/shutdown', host='bee.example.test', token=app.config['token'], data={})
            assert status == 403 and not app.stop_event.is_set()
        finally:
            listener.close(); await listener.wait_closed()
    asyncio.run(run())


def test_private_native_route_allowlist_is_anchored_and_method_specific():
    transport = ListenerPolicy(8740, PRIVATE, 8741)
    assert transport.remote_route('GET', OWNER_PREFIX)
    assert transport.remote_route('POST', OWNER_PREFIX + '/preview')
    assert transport.remote_route('GET', READ_PREFIX + '/catalog')
    assert transport.remote_route('HEAD', READ_PREFIX + '/recordings/old-id/playback.wav')
    for method, path in [('PUT', OWNER_PREFIX), ('POST', READ_PREFIX + '/catalog'),
        ('HEAD', READ_PREFIX + '/recordings/old-id'), ('GET', READ_PREFIX + '/recordings/old-id/history'),
        ('GET', READ_PREFIX + '/recordings/' + 'x' * 65), ('GET', OWNER_PREFIX + '/not-a-canonical-uuid'),
        ('GET', READ_PREFIX + '/catalog/extra'), ('GET', READ_PREFIX + '/catalogue')]:
        assert not transport.remote_route(method, path)
