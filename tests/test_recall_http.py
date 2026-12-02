"""Owner HTTP contracts; synthetic generation only, never a provider call."""
import asyncio
import json
import threading
import pytest

from freebee.inference import profile
from freebee.recall_validator import CONTRACT
from test_composition import make_app, create, headers
from test_recall import gate, request as answer_request

BASE = '/freebee/api/episodes/recording-1'


def call(app, method, path, data=None, auth=None, listener='local'):
    response = app.route(method, path, auth or headers(), json.dumps(data).encode() if data else b'', listener=listener)
    return response.status, json.loads(response.body)


def preview(app):
    _, document = call(app, 'GET', BASE)
    status, result = call(app, 'POST', BASE + '/context-preview', {
        'source_revision': document['source_revision'], 'revision': document['revision'],
        'question': 'What should I bring to the garden?', 'episode_ids': [], 'context_ids': []})
    assert status == 200
    return result


def test_quote_first_http_does_not_dispatch_and_other_roles_have_no_authority(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        try:
            app.recall.generate = lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('Unexpected inference'))
            evidence = preview(app)
            assert evidence['preview_id'] and not evidence['generated_answers_enabled']
            assert 'Bring seeds' in json.dumps(evidence['messages'])
            exported = app.route('GET', '/freebee/api/entries/recording-1/note.md', headers(), b'')
            assert b'Bring seeds' in exported.body and b'[0.0' not in exported.body
            assert call(app, 'POST', BASE + '/answers', answer_request(evidence))[0] == 409
            assert call(app, 'GET', BASE + '/answers')[1]['jobs'] == []
            for token in ('synthetic-collector', 'synthetic-scoped'):
                auth = headers(authorization='Bearer ' + token)
                assert call(app, 'GET', BASE + '/answers', auth=auth)[0] == 401
                assert call(app, 'POST', BASE + '/answers', answer_request(evidence), auth)[0] == 401
        finally: app.close_recall()
    asyncio.run(run())


def test_http_duplicate_job_single_dispatch_support_history_and_source_delete(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        started, release = threading.Event(), threading.Event()
        sends = []
        def generate(config, messages, schema, authorize):
            authorize(); sends.append(messages); started.set()
            assert release.wait(5)
            authorize()
            return {'contract': CONTRACT, 'status': 'answered', 'claims': [{'statement': 'to bring seeds to the garden.', 'origin': 'transcript', 'citations': ['S0']}]}, {'served_model': profile(config, 'summary').model}
        try:
            app.recall.generate = generate
            app.recall.install_quality_gate(gate(profile(app.config, 'summary')))
            evidence = preview(app); payload = answer_request(evidence)
            status, first = call(app, 'POST', BASE + '/answers', payload)
            assert status == 202
            assert await asyncio.to_thread(started.wait, 5)
            for _ in range(8):
                status, duplicate = call(app, 'POST', BASE + '/answers', payload)
                assert status == 202 and duplicate['id'] == first['id']
            assert len(app._recall_futures) == 1
            release.set()
            await asyncio.to_thread(app._recall_futures[first['id']].result, 5)
            status, result = call(app, 'GET', BASE + '/answers/' + first['id'])
            assert status == 200 and result['state'] == 'completed' and len(sends) == 1
            support = result['answer']['claims'][0]['support'][0]
            assert support['excerpt']['text'] == 'Bring seeds to the garden'
            assert 'at=' not in support['source_url']  # Legacy timestamps are unverified.
            assert any(v['kind'] == 'recall' for v in app.history.list('recording-1'))
            assert call(app, 'DELETE', '/api/entries/recording-1')[0] == 200
            assert call(app, 'GET', BASE + '/answers/' + first['id'])[0] == 404
            assert not app.recall.data['answers'] and not app.recall.data['history']['snapshots']
        finally:
            release.set(); app.close_recall()
    asyncio.run(run())


def test_shutdown_joins_recall_workers_even_when_interrupt_commit_fails(tmp_path, monkeypatch):
    async def run():
        app = make_app(tmp_path)
        joined = []
        original = app.recall_executor.shutdown
        def shutdown(**kwargs):
            joined.append(kwargs); original(**kwargs)
        def fail(): raise OSError('Synthetic interruption commit failure')
        monkeypatch.setattr(app.recall, 'close', fail)
        monkeypatch.setattr(app.recall_executor, 'shutdown', shutdown)
        with pytest.raises(OSError): app.close_recall()
        assert joined == [{'wait': True, 'cancel_futures': True}]
    asyncio.run(run())
