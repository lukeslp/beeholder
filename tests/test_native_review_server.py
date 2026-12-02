"""Synthetic actual-App reviewer ingress and background-worker boundaries."""
import asyncio
import base64
import json
import threading
import uuid
from functools import partial

import pytest

from freebee import server as server_module
from freebee.native_readers import OWNER_PREFIX as READ_OWNER, READ_PREFIX
from freebee.native_review import OWNER_PREFIX, REVIEW_PREFIX
from freebee.server import App, ReviewWorkRequest
from freebee.storage import source_revision
from freebee.transport import ListenerPolicy
from freebee.vault import CorruptVault, Vault
from test_composition import FakeEngine, cfg, create
from test_native_reader_server import call as app_call, enroll as enroll_reader, fetch


PRIVATE = 'https://bee.example.test'
COLLECTOR = 'synthetic-reviewer-collector-token'


def call(*args, **kwargs):
    response = app_call(*args, **kwargs)
    return response.build() if isinstance(response, ReviewWorkRequest) else response


def close(app):
    app.backups.close(); app.close_recall(); app.engine.close()


def profile(ids=('selected',), capabilities=('corrections', 'tasks', 'history', 'context', 'watch')):
    return {'recording_ids': list(ids), 'fields': ['title', 'summary', 'transcript'], 'audio': False,
        'expires_in_seconds': 3600, 'label': 'Synthetic native reviewer', 'capabilities': list(capabilities)}


def enroll(app, ids=('selected',), *, listener='local', capabilities=('corrections', 'tasks', 'history', 'context', 'watch')):
    preview_response = call(app, 'POST', OWNER_PREFIX + '/preview', profile(ids, capabilities), owner=True, listener=listener)
    assert preview_response.status == 200
    preview = json.loads(preview_response.body)
    response = call(app, 'POST', OWNER_PREFIX, {'preview_id': preview['preview_id'],
        'preview_digest': preview['preview_digest'], 'reviewed': True}, owner=True, listener=listener)
    assert response.status == 200
    return json.loads(response.body), preview


def mutation(app, **payload):
    entry = app.store.get('selected')
    return {'request_id': str(uuid.uuid4()), 'revision': entry['revision'],
        'source_revision': source_revision(entry), 'reviewed': True, **payload}


def test_actual_app_management_and_native_authority_matrix_never_delegates_owner_power(tmp_path):
    async def run():
        app = App(dict(cfg(), collector_token=COLLECTOR, private_origin=PRIVATE, ingress_port=8741), tmp_path, engine_factory=FakeEngine)
        try:
            create(app, 'selected'); create(app, 'outside')
            created, preview = enroll(app, listener='ingress'); token = created['credential']['token']
            reader, _ = enroll_reader(app, listener='ingress')
            selected = app.shares.preview(['selected'], ['title', 'transcript'])
            share = app.shares.create({'recording_ids': ['selected'], 'fields': ['title', 'transcript'],
                'preview_digest': selected['preview_digest'], 'reviewed': True})
            denied = (app.config['token'], reader['credential']['token'], COLLECTOR, share['credential']['token'], 'synthetic-invalid')
            for other in denied:
                response = call(app, 'GET', REVIEW_PREFIX + '/catalog', token=other, listener='ingress')
                assert response.status == 403 and json.loads(response.body)['code'] == 'native_review_unavailable'
            for other in (token, reader['credential']['token'], COLLECTOR, share['credential']['token']):
                for method, path, body in [('GET', OWNER_PREFIX, None), ('POST', OWNER_PREFIX + '/preview', profile()),
                    ('POST', OWNER_PREFIX, {}), ('GET', OWNER_PREFIX + '/' + created['reader']['id'], None),
                    ('DELETE', OWNER_PREFIX + '/' + created['reader']['id'], {})]:
                    assert call(app, method, path, body, token=other, listener='ingress').status == 401
            owner_list = call(app, 'GET', OWNER_PREFIX + '?limit=1', owner=True, listener='ingress')
            assert owner_list.status == 200 and json.loads(owner_list.body)['readers'][0]['id'] == created['reader']['id']
            catalog = call(app, 'GET', REVIEW_PREFIX + '/catalog', token=token, listener='ingress')
            assert catalog.status == 200 and [row['id'] for row in json.loads(catalog.body)['recordings']] == ['selected']
            assert call(app, 'GET', READ_PREFIX + '/catalog', token=token, listener='ingress').status == 403
            before = app.store.get('selected')
            for method, path in [('GET', '/api/entries'), ('POST', '/freebee/api/entries/selected/correct'),
                ('POST', '/freebee/api/phone'), ('POST', '/freebee/api/shares'), ('GET', READ_OWNER),
                ('GET', '/freebee/api/entries/selected/history'), ('GET', '/freebee/api/integrations/context?recording_id=selected')]:
                assert call(app, method, path, {}, token=token, listener='ingress').status == 401
            assert app.store.get('selected') == before
            assert call(app, 'GET', REVIEW_PREFIX + '/recordings/outside?revision=' + app.store.get('outside')['revision'], token=token, listener='ingress').status == 403
            assert call(app, 'GET', OWNER_PREFIX + '/' + created['reader']['id'], owner=True, listener='ingress').status == 200
            assert call(app, 'DELETE', OWNER_PREFIX + '/' + created['reader']['id'], owner=True, listener='ingress').status == 200
            assert call(app, 'GET', REVIEW_PREFIX + '/catalog', token=token, listener='ingress').status == 403
        finally: close(app)
        await asyncio.sleep(0)
    asyncio.run(run())


def test_actual_app_reviewer_write_reuses_store_callbacks_and_history_without_owner_credentials(tmp_path):
    async def run():
        app = App(dict(cfg(), private_origin=PRIVATE, ingress_port=8741), tmp_path, engine_factory=FakeEngine)
        try:
            create(app, 'selected'); create(app, 'outside')
            first, preview = enroll(app, listener='ingress')
            second, _ = enroll(app, ids=('selected', 'outside'), listener='ingress')
            reader, _ = enroll_reader(app, listener='ingress')
            old = app.store.get('selected')
            request = mutation(app, changes={'segments': [{'start': 0, 'end': 10, 'text': 'Reviewed synthetic source'}]})
            response = call(app, 'POST', REVIEW_PREFIX + '/recordings/selected/corrections', request,
                token=first['credential']['token'], listener='ingress')
            result = json.loads(response.body)
            current = app.store.get('selected')
            assert response.status == 200 and result['operation']['state'] == 'complete'
            assert current['revision'] == result['recording']['revision'] != old['revision']
            assert app.index.indexed_revision('selected') == current['revision']
            assert len(app.history.list('selected', 'transcript')) >= 2
            assert call(app, 'GET', REVIEW_PREFIX + '/catalog', token=first['credential']['token'], listener='ingress').status == 200
            remaining = call(app, 'GET', REVIEW_PREFIX + '/catalog', token=second['credential']['token'], listener='ingress')
            assert [row['id'] for row in json.loads(remaining.body)['recordings']] == ['outside']
            assert call(app, 'GET', READ_PREFIX + '/catalog', token=reader['credential']['token'], listener='ingress').status == 403
            op = call(app, 'GET', REVIEW_PREFIX + '/operations/' + request['request_id'], token=first['credential']['token'], listener='ingress')
            assert json.loads(op.body)['operation']['state'] == 'complete'
            replay = call(app, 'POST', REVIEW_PREFIX + '/recordings/selected/corrections', request,
                token=first['credential']['token'], listener='ingress')
            assert json.loads(replay.body)['replayed'] is True
            assert app.store.get('selected') == current
        finally: close(app)
        await asyncio.sleep(0)
    asyncio.run(run())


def test_port_zero_reviewer_enrollment_waits_for_actual_bound_origin(tmp_path):
    async def run():
        app = App(dict(cfg(), port=0), tmp_path, engine_factory=FakeEngine)
        listener = None
        try:
            assert app.native_reviewers is None
            for method, path in [('GET', OWNER_PREFIX), ('POST', OWNER_PREFIX + '/preview'), ('GET', REVIEW_PREFIX + '/catalog')]:
                response = call(app, method, path, owner=True)
                assert response.status == 503 and json.loads(response.body)['code'] == 'native_review_not_ready'
                assert response.headers['Cache-Control'] == 'no-store'
            listener = await asyncio.start_server(app.connection, '127.0.0.1', 0)
            port = listener.sockets[0].getsockname()[1]; app.bind_local_port(port)
            create(app, 'selected'); created, _ = enroll(app)
            assert app.native_reviewers.registry.base_url == app.public_origin == f'http://127.0.0.1:{port}'
            assert created['credential']['base_url'] == app.public_origin
            status, _, body = await fetch(port, 'GET', REVIEW_PREFIX + '/catalog', token=created['credential']['token'])
            assert status == 200 and json.loads(body)['scope']['id'] == created['reader']['id']
            app.bind_local_port(18745 if port != 18745 else 18746)
            assert call(app, 'GET', REVIEW_PREFIX + '/catalog', token=created['credential']['token']).status == 403
        finally:
            if listener: listener.close(); await listener.wait_closed()
            close(app)
        await asyncio.sleep(0)
    asyncio.run(run())


def test_port_zero_preserves_private_reviewer_origin_across_local_rebind(tmp_path):
    async def run():
        app = App(dict(cfg(), port=0, private_origin=PRIVATE, ingress_port=8741), tmp_path, engine_factory=FakeEngine)
        try:
            assert app.native_reviewers is None
            app.bind_local_port(18747); create(app, 'selected')
            created, _ = enroll(app, listener='ingress')
            assert created['credential']['base_url'] == app.native_reviewers.registry.base_url == PRIVATE
            app.bind_local_port(18748)
            assert call(app, 'GET', REVIEW_PREFIX + '/catalog', token=created['credential']['token'], listener='ingress').status == 200
        finally: close(app)
        await asyncio.sleep(0)
    asyncio.run(run())


def test_actual_serve_binds_port_zero_before_exposing_reviewer_management(tmp_path, monkeypatch):
    async def run():
        apps = []; constructed = asyncio.Event()
        def build(config, data):
            app = App(config, data, engine_factory=FakeEngine)
            apps.append(app); constructed.set(); return app
        monkeypatch.setattr(server_module, 'App', build)
        config = dict(cfg(), port=0)
        task = asyncio.create_task(server_module.serve(config, tmp_path))
        try:
            await asyncio.wait_for(constructed.wait(), 2)
            app = apps[0]
            async def bound():
                while app.native_reviewers is None: await asyncio.sleep(0)
            await asyncio.wait_for(bound(), 2)
            assert config['port'] > 0
            assert app.native_reviewers.registry.base_url == f"http://127.0.0.1:{config['port']}"
            status, _, body = await fetch(config['port'], 'GET', OWNER_PREFIX, token=config['token'])
            assert status == 200 and json.loads(body) == {'readers': [], 'next_cursor': None}
        finally:
            if apps: apps[0].stop_event.set()
            await asyncio.wait_for(task, 5)
    asyncio.run(run())


@pytest.mark.parametrize('corrupt', [{'version': 999, 'reviewers': {}, 'operations': {}},
    {'version': 1, 'reviewers': {}, 'operations': {'unexpected': {}}}])
def test_configured_corrupt_reviewer_registry_fails_before_engine_start(tmp_path, corrupt):
    async def run():
        Vault(tmp_path / 'vault', cfg()['_vault_key']).write_json('native-reviewers', corrupt)
        def unexpected(*args): pytest.fail('Corrupt reviewer authority started the engine')
        with pytest.raises(CorruptVault): App(cfg(), tmp_path, engine_factory=unexpected)
        assert Vault(tmp_path / 'vault', cfg()['_vault_key']).read_json('native-reviewers') == corrupt
    asyncio.run(run())


def test_deferred_corrupt_reviewer_registry_never_becomes_empty_enrollment(tmp_path):
    async def run():
        corrupt = {'version': 999, 'reviewers': {}, 'operations': {}}
        Vault(tmp_path / 'vault', cfg()['_vault_key']).write_json('native-reviewers', corrupt)
        app = App(dict(cfg(), port=0), tmp_path, engine_factory=FakeEngine)
        try:
            with pytest.raises(CorruptVault): app.bind_local_port(18749)
            assert app.native_reviewers is None
            response = call(app, 'GET', OWNER_PREFIX, owner=True)
            assert response.status == 503 and response.headers['Cache-Control'] == 'no-store'
            assert app.vault.read_json('native-reviewers') == corrupt
        finally: close(app)
    asyncio.run(run())


def test_actual_review_http_worker_serializes_json_off_the_event_loop_and_hides_unexpected_errors(tmp_path, monkeypatch):
    async def run():
        app = App(dict(cfg(), port=0), tmp_path, engine_factory=FakeEngine)
        listener = await asyncio.start_server(app.connection, '127.0.0.1', 0)
        port = listener.sockets[0].getsockname()[1]; app.bind_local_port(port)
        try:
            create(app, 'selected')
            assert isinstance(app_call(app, 'GET', OWNER_PREFIX, owner=True), ReviewWorkRequest)
            thread = []; original = app.native_reviewers.list_page
            def observed(*args): thread.append(threading.get_ident()); return original(*args)
            monkeypatch.setattr(app.native_reviewers, 'list_page', observed)
            status, head, body = await fetch(port, 'GET', OWNER_PREFIX, token=app.config['token'])
            assert status == 200 and json.loads(body) == {'readers': [], 'next_cursor': None}
            assert thread and thread[0] != threading.get_ident()
            assert b'Content-Type: application/json' in head and b'Cache-Control: no-store' in head
            assert f'Content-Length: {len(body)}'.encode() in head
            status, _, body = await fetch(port, 'POST', OWNER_PREFIX + '/preview', token=app.config['token'], data=profile())
            preview = json.loads(body); assert status == 200
            status, _, body = await fetch(port, 'POST', OWNER_PREFIX, token=app.config['token'], data={
                'preview_id': preview['preview_id'], 'preview_digest': preview['preview_digest'], 'reviewed': True})
            created = json.loads(body); assert status == 200 and created['credential']['kind'] == 'beeholder-native-reviewer'
            writes = []; update = app.store.update
            def observed_update(*args, **kwargs):
                writes.append(threading.get_ident()); return update(*args, **kwargs)
            monkeypatch.setattr(app.store, 'update', observed_update)
            request = mutation(app, changes={'title': 'HTTP worker reviewed title'})
            status, _, body = await fetch(port, 'POST', REVIEW_PREFIX + '/recordings/selected/corrections',
                token=created['credential']['token'], data=request)
            result = json.loads(body)
            assert status == 200 and result['operation']['request_id'] == request['request_id']
            assert result['recording']['revision'] == app.store.get('selected')['revision']
            assert writes and all(id != threading.get_ident() for id in writes)
            def broken(*args): raise OSError('PRIVATE-SYNTHETIC-DETAIL-MUST-NOT-LEAK')
            monkeypatch.setattr(app.native_reviewers, 'list_page', broken)
            status, head, body = await fetch(port, 'GET', OWNER_PREFIX, token=app.config['token'])
            assert status == 503 and json.loads(body)['code'] == 'native_review_request_incomplete'
            assert b'Cache-Control: no-store' in head and b'PRIVATE-SYNTHETIC' not in body
            assert b'HTTP/1.1' not in body
        finally:
            listener.close(); await listener.wait_closed(); close(app)
        await asyncio.sleep(0)
    asyncio.run(run())


def test_slow_review_worker_outside_source_lock_allows_ready_and_durable_collector_ingest(tmp_path, monkeypatch):
    async def run():
        app = App(dict(cfg(), port=0, collector_token=COLLECTOR), tmp_path, engine_factory=FakeEngine)
        listener = await asyncio.start_server(app.connection, '127.0.0.1', 0)
        port = listener.sockets[0].getsockname()[1]; app.bind_local_port(port)
        create(app, 'selected'); created, _ = enroll(app)
        entry = app.store.get('selected'); entered, release = threading.Event(), threading.Event()
        original = app.native_reviewers.history
        # Deliberately slow work before the existing source-locked business
        # read proves dispatch itself never holds that lock across worker wait.
        def slow(*args):
            entered.set()
            if not release.wait(3): raise OSError('Synthetic slow worker timeout')
            return original(*args)
        monkeypatch.setattr(app.native_reviewers, 'history', slow)
        path = REVIEW_PREFIX + '/recordings/selected/history?revision=' + entry['revision'] + '&source_revision=' + source_revision(entry)
        pending = asyncio.create_task(fetch(port, 'GET', path, token=created['credential']['token']))
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            assert app.store.lock.acquire(blocking=False)
            app.store.lock.release()
            status, _, _ = await asyncio.wait_for(fetch(port, 'GET', '/freebee/ready'), 1)
            assert status == 200
            id = '33333333-3333-4333-8333-333333333333'; raw = b'synthetic retained collector frame'
            capture = {'session': {'id': id, 'started_at': 1000}, 'offset': 0,
                'frames': [{'seq': 1, 'captured_at_ms': 1000, 'data': base64.b64encode(raw).decode()}], 'final': False}
            status, _, body = await asyncio.wait_for(fetch(port, 'POST', '/freebee/api/ingest', token=COLLECTOR, data=capture), 1)
            assert status == 200 and json.loads(body)['next_offset'] == len(raw)
            assert app.vault.journal(id).next_offset == len(raw) and not pending.done()
            release.set()
            status, head, body = await asyncio.wait_for(pending, 3)
            result = json.loads(body)
            assert status == 200 and result['recording_id'] == 'selected' and result['versions']
            assert result['scope']['id'] == created['reader']['id'] and b'Content-Type: application/json' in head
        finally:
            release.set()
            if not pending.done():
                pending.cancel(); await asyncio.gather(pending, return_exceptions=True)
            listener.close(); await listener.wait_closed(); close(app)
        await asyncio.sleep(0)
    asyncio.run(run())


def test_delayed_http_reviewer_read_rechecks_source_after_external_change(tmp_path, monkeypatch):
    async def run():
        app = App(dict(cfg(), port=0), tmp_path, engine_factory=FakeEngine)
        listener = await asyncio.start_server(app.connection, '127.0.0.1', 0)
        port = listener.sockets[0].getsockname()[1]; app.bind_local_port(port)
        create(app, 'selected'); create(app, 'outside')
        created, _ = enroll(app, ids=('selected', 'outside'))
        entry = app.store.get('selected'); entered, release = threading.Event(), threading.Event()
        original = app.native_reviewers.history
        def slow(*args):
            entered.set()
            if not release.wait(3): raise OSError('Synthetic delayed source read timeout')
            return original(*args)
        monkeypatch.setattr(app.native_reviewers, 'history', slow)
        path = REVIEW_PREFIX + '/recordings/selected/history?revision=' + entry['revision'] + '&source_revision=' + source_revision(entry)
        pending = asyncio.create_task(fetch(port, 'GET', path, token=created['credential']['token']))
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            app.store.update('selected', title='External changed source', notify=True)
            release.set()
            status, _, body = await asyncio.wait_for(pending, 3)
            result = json.loads(body)
            assert status == 403 and result['code'] == 'native_review_source_unavailable'
            assert 'versions' not in result and b'Bring seeds' not in body
            status, _, body = await fetch(port, 'GET', REVIEW_PREFIX + '/catalog', token=created['credential']['token'])
            assert status == 200 and [row['id'] for row in json.loads(body)['recordings']] == ['outside']
        finally:
            release.set()
            if not pending.done():
                pending.cancel(); await asyncio.gather(pending, return_exceptions=True)
            listener.close(); await listener.wait_closed(); close(app)
        await asyncio.sleep(0)
    asyncio.run(run())


def test_actual_ingress_reviewer_requests_bind_listener_host_origin_and_proxy_admin_denial(tmp_path):
    async def run():
        app = App(dict(cfg(), private_origin=PRIVATE, ingress_port=8741), tmp_path, engine_factory=FakeEngine)
        create(app, 'selected'); created, _ = enroll(app, listener='ingress'); token = created['credential']['token']
        listener = await asyncio.start_server(partial(app.connection, listener='ingress'), '127.0.0.1', 0)
        port = listener.sockets[0].getsockname()[1]
        try:
            status, _, body = await fetch(port, 'GET', REVIEW_PREFIX + '/catalog', host='bee.example.test', token=token)
            assert status == 200 and json.loads(body)['scope']['id'] == created['reader']['id']
            for host, extra in [(f'127.0.0.1:{app.transport.local_port}', {'X-Forwarded-Host': 'bee.example.test'}),
                ('wrong.example.test', {'Forwarded': 'host=bee.example.test;proto=https'}),
                ('bee.example.test', {'Origin': 'https://wrong.example.test'}), ('bee.example.test', {'Origin': 'null'})]:
                status, _, _ = await fetch(port, 'GET', REVIEW_PREFIX + '/catalog', host=host, token=token, extra=extra)
                assert status == 403
            cookie = app.cookie_name + '=' + app.config['browser_cookie']
            for origin in (None, 'https://wrong.example.test'):
                extra = {'Cookie': cookie}
                if origin: extra['Origin'] = origin
                status, _, _ = await fetch(port, 'POST', OWNER_PREFIX + '/preview', host='bee.example.test', data=profile(), extra=extra)
                assert status == 403
            status, _, _ = await fetch(port, 'POST', OWNER_PREFIX + '/preview', host='bee.example.test', data=profile(),
                extra={'Cookie': cookie, 'Origin': PRIVATE})
            assert status == 200
            status, _, _ = await fetch(port, 'POST', '/freebee/api/shutdown', host='bee.example.test', token=app.config['token'], data={})
            assert status == 403 and not app.stop_event.is_set()
            assert call(app, 'GET', REVIEW_PREFIX + '/catalog', token=token, listener='unknown').status == 403
        finally:
            listener.close(); await listener.wait_closed(); close(app)
    asyncio.run(run())


def test_private_review_route_allowlist_is_anchored_and_cannot_grow_owner_or_audio_families():
    transport = ListenerPolicy(8740, PRIVATE, 8741)
    id = '11111111-1111-4111-8111-111111111111'
    for method, path in [('GET', OWNER_PREFIX), ('POST', OWNER_PREFIX + '/preview'), ('DELETE', OWNER_PREFIX + '/' + id),
        ('GET', REVIEW_PREFIX + '/catalog'), ('GET', REVIEW_PREFIX + '/operations/' + id),
        ('GET', REVIEW_PREFIX + '/recordings/old-id/history/' + id),
        ('POST', REVIEW_PREFIX + '/recordings/old-id/watch/opened'), ('POST', REVIEW_PREFIX + '/recordings/old-id/tasks/task-1'),
        ('DELETE', REVIEW_PREFIX + '/recordings/old-id/contexts/' + 'a' * 64)]:
        assert transport.remote_route(method, path)
    for method, path in [('POST', REVIEW_PREFIX + '/catalog'), ('HEAD', REVIEW_PREFIX + '/recordings/old-id'),
        ('GET', OWNER_PREFIX + '/not-uuid'), ('POST', REVIEW_PREFIX + '/recordings/old-id/watch/opened/extra'),
        ('GET', REVIEW_PREFIX + '/catalogue'), ('GET', REVIEW_PREFIX + '/admin'),
        ('POST', REVIEW_PREFIX + '/recordings/old-id/reprocess'), ('GET', REVIEW_PREFIX + '/recordings/old-id/playback.wav'),
        ('GET', REVIEW_PREFIX + '/recordings/' + 'x' * 65), ('GET', REVIEW_PREFIX + '/operations/' + id + '/history')]:
        assert not transport.remote_route(method, path)
