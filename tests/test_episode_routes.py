"""Owner-only episode metadata and input previews against an isolated encrypted app."""
import asyncio
import json

import pytest

from test_composition import make_app, create, headers
from test_integrations import signal_record


BASE = '/freebee/api/episodes/recording-1'


def request(app, method, path=BASE, data=None, auth=None):
    response = app.route(method, path, headers() if auth is None else auth,
                         json.dumps(data).encode() if data is not None else b'')
    return response.status, json.loads(response.body)


def edit(document, **extra):
    return dict(source_revision=document['source_revision'], expected_revision=document['revision'],
                trip_label='Synthetic Saturday errands', episodes=[{
                    'id': 'garden-stop', 'start_s': 0, 'end_s': 5,
                    'label': 'Garden', 'purpose': 'Seed exchange', 'companions': 'Alex'}], **extra)


def preview(document, **extra):
    return dict(source_revision=document['source_revision'], revision=document['revision'],
                question='What should I bring?', episode_ids=['garden-stop'],
                include_labels=True, context_ids=[], **extra)


def test_episode_api_keeps_source_and_shares_independent(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        entry = app.store.get('recording-1')
        grant_preview = app.shares.preview(['recording-1'], ['transcript'])
        grant = app.shares.create({'recording_ids': ['recording-1'], 'fields': ['transcript'],
            'preview_digest': grant_preview['preview_digest'], 'reviewed': True, 'expires_in_seconds': 3600})
        _, document = request(app, 'GET')
        status, saved = request(app, 'PUT', data=edit(document))
        assert status == 200 and saved['trip_label'] == 'Synthetic Saturday errands'
        assert app.store.get('recording-1') == entry
        status, result = request(app, 'POST', BASE + '/preview', preview(saved))
        assert status == 200 and result['preview_digest'] and len(result['messages']) == 2
        assert result['manifest'] and result['profile']
        scope = app.shares.authenticate(grant['credential']['token'])
        records = app.shares.records(scope)
        assert 'Alex' not in json.dumps(records) and 'Seed exchange' not in json.dumps(records)
        assert request(app, 'GET', auth=headers(False))[0] == 401
        assert request(app, 'POST', BASE + '/preview', preview(saved),
                       auth=headers(False, authorization='Bearer synthetic-collector-only'))[0] == 401
        assert request(app, 'GET', auth=headers(host='other.example'))[0] == 403
        assert request(app, 'GET', '/freebee/share/episodes')[0] == 403
        app.engine.close()
    asyncio.run(run())


def test_episode_api_preserves_draft_conflicts_and_rejects_removed_context(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        _, document = request(app, 'GET')
        _, saved = request(app, 'PUT', data=edit(document))
        assert request(app, 'PUT', data=edit(document))[0] == 409
        app.store.update('recording-1', title='A generated replacement', summary='New note', notify=True)
        _, current = request(app, 'GET')
        assert not current['stale'] and current['revision'] == saved['revision']
        imported = app.integrations.context_preview({'recording_id': 'recording-1',
            'revision': app.store.get('recording-1')['revision'],
            'source_record': signal_record(), 'selected_observations': [0]})
        context = app.integrations.context_import({'preview_digest': imported['preview_digest'], 'reviewed': True})
        body = preview(current); body['context_ids'] = [context['id']]
        status, result = request(app, 'POST', BASE + '/preview', body)
        assert status == 200 and context['id'] in json.dumps(result['manifest'])
        app.integrations.delete_context(context['id'])
        assert request(app, 'POST', BASE + '/preview', body)[0] == 409
        app.store.update('recording-1', transcript={'segments': [{'start': 0, 'end': 5, 'text': 'Corrected synthetic words'}]}, notify=True)
        assert request(app, 'POST', BASE + '/preview', preview(current))[0] == 409
        _, stale = request(app, 'GET')
        assert stale['stale'] and stale['episodes'] == saved['episodes']
        app.store.delete('recording-1')
        assert request(app, 'GET')[0] == 404
        assert 'recording-1' not in json.dumps(app.vault.read_json('episodes', {}))
        app.engine.close()
    asyncio.run(run())


def test_episode_preview_requires_exact_current_selections_and_fields(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        _, document = request(app, 'GET')
        _, document = request(app, 'PUT', data=edit(document))
        body = preview(document); body['context_ids'] = ['missing-context']
        assert request(app, 'POST', BASE + '/preview', body)[0] == 409
        body = preview(document); body['context_ids'] = [None]
        assert request(app, 'POST', BASE + '/preview', body)[0] == 400
        body = preview(document); body['send'] = True
        assert request(app, 'POST', BASE + '/preview', body)[0] == 400
        body = preview(document); body['episode_ids'] = ['removed-range']
        assert request(app, 'POST', BASE + '/preview', body)[0] == 409
        body = preview(document); body['episode_ids'] = []
        assert request(app, 'POST', BASE + '/preview', body)[0] == 200
        assert request(app, 'DELETE')[0] == 405
        app.engine.close()
    asyncio.run(run())


def test_delete_retries_episode_purge_before_reporting_success(tmp_path, monkeypatch):
    async def run():
        app = make_app(tmp_path); create(app)
        _, document = request(app, 'GET')
        request(app, 'PUT', data=edit(document))
        original = app.vault.write_json
        def fail_metadata(name, data):
            if name == 'episodes': raise OSError('Synthetic disk failure')
            return original(name, data)
        monkeypatch.setattr(app.vault, 'write_json', fail_metadata)
        # The callback failure is suppressed upstream; the explicit route cleanup
        # must still fail, never acknowledge an uncommitted metadata deletion.
        with pytest.raises(OSError): request(app, 'DELETE', '/api/entries/recording-1')
        assert not app.store.get('recording-1')
        monkeypatch.setattr(app.vault, 'write_json', original)
        assert request(app, 'DELETE', '/api/entries/recording-1')[0] == 200
        assert 'recording-1' not in json.dumps(app.vault.read_json('episodes'))
        app.engine.close()
    asyncio.run(run())
