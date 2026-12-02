"""Synthetic HTTP finality and correction regressions; no inference or timers wait."""
import asyncio
import base64
import json

import pytest

from freebee.server import App, Stream
from freebee.upstream import receiver
from test_composition import FakeEngine, cfg, create, headers


class InspectEngine(FakeEngine):
    def __init__(self, store, index, emit, config):
        super().__init__(store, index, emit, config)
        self.store = store
        self.snapshots = []
        self.reject_next = False

    def finish(self, id, path):
        if self.reject_next:
            self.reject_next = False
            raise RuntimeError('Synthetic executor submission failure')
        super().finish(id, path)
        self.snapshots.append((id, self.store.audio_bytes(id), self.store.gen[id]))


def batch(raw=b'first', *, offset=0, seq=1, final=False):
    return {'session': {'id': 'one', 'started_at': 1}, 'offset': offset,
            'frames': [{'seq': seq, 'captured_at_ms': seq,
                        'data': base64.b64encode(raw).decode()}] if raw else [],
            'final': final}


def ingest(app, body):
    response = app.route('POST', '/freebee/api/ingest', headers(), json.dumps(body).encode())
    assert response.status == 200
    return json.loads(response.body)


def run_pending(rec):
    # Exercise the actual asyncio callback deterministically, without a 30 s wait.
    for timer in list(rec.pending.values()):
        timer._run()


@pytest.mark.parametrize('principal', ['owner', 'collector'])
def test_prior_http_recording_restart_waits_for_durable_final(tmp_path, principal):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        ingest(app, batch())
        # Prior versions already persisted this field for both HTTP principals.
        app.store.update('one', ingest_principal=principal)
        permissions = app.store.get('one')['inference_permissions']
        restarted = App(cfg(), tmp_path, engine_factory=InspectEngine)
        run_pending(restarted.rec)
        if restarted.engine.finished:  # Reproduce the old partial-job completion.
            restarted.store.update('one', status='done')
        final = batch(b'second', offset=5, seq=2, final=True)
        assert ingest(restarted, final) == {'next_offset': 11, 'deleted': False, 'finalized': True}
        assert [item[1] for item in restarted.engine.snapshots] == [b'firstsecond']
        assert 'one' not in restarted.rec.open_sessions and not restarted.rec.pending
        journal = restarted.vault.journal('one')
        assert [(record['offset'], record['final']) for record in journal.records()] == [(0, False), (5, True)]
        assert journal.next_offset == 11 and journal.finalized
        assert ingest(restarted, final)['finalized']
        assert ingest(restarted, batch()) == {'next_offset': 5, 'deleted': False, 'finalized': False}
        assert len(restarted.engine.snapshots) == 1
        assert restarted.store.get('one')['inference_permissions'] == permissions
    asyncio.run(run())


def test_late_http_final_supersedes_a_completed_partial_generation(tmp_path):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        ingest(app, batch())
        old_generation = app.store.gen['one']
        app.store.update('one', status='done', interrupted=True,
                         transcript={'segments': [{'start': 0, 'end': 1, 'text': 'Partial draft'}]})
        final = batch(b'second', offset=5, seq=2, final=True)
        ingest(app, final)
        assert app.store.gen['one'] > old_generation
        assert not app.store.update('one', gen=old_generation, status='done')
        assert app.engine.snapshots == [('one', b'firstsecond', app.store.gen['one'])]
        assert app.store.get('one')['status'] == 'queued'
        assert app.store.get('one')['interrupted'] is False
        app.store.update('one', status='done')
        ingest(app, final)
        assert len(app.engine.snapshots) == 1
    asyncio.run(run())


def test_legacy_websocket_restart_keeps_its_dropped_timer(tmp_path):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        stream = Stream(app)
        stream.session_start({'session': 'one', 'started_at': 1})
        stream.audio(receiver.AUDIO_HEADER.pack(1, 1) + b'legacy')
        restarted = App(cfg(), tmp_path, engine_factory=InspectEngine)
        assert 'one' in restarted.rec.pending
        run_pending(restarted.rec)
        assert restarted.engine.snapshots == [('one', b'legacy', 0)]
        assert restarted.store.get('one')['interrupted'] is True
        assert not restarted.vault.journal('one').finalized
    asyncio.run(run())


@pytest.mark.parametrize('restart', [False, True])
def test_committed_final_survives_checkpoint_failure(tmp_path, monkeypatch, restart):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        ingest(app, batch())
        # A completed partial job is the important crash case: Store.load does
        # not ordinarily requeue a "done" entry even if its journal is final.
        app.store.update('one', status='done', interrupted=True)
        update = app.store.update
        def fail_checkpoint(id, *args, **fields):
            if fields.get('durable_finalized'):
                raise OSError('Synthetic checkpoint interruption')
            return update(id, *args, **fields)
        monkeypatch.setattr(app.store, 'update', fail_checkpoint)
        final = batch(b'second', offset=5, seq=2, final=True)
        with pytest.raises(OSError):
            app.ingest(final)
        assert app.vault.journal('one').finalized
        assert not app.engine.finished
        monkeypatch.setattr(app.store, 'update', update)
        current = App(cfg(), tmp_path, engine_factory=InspectEngine) if restart else app
        ingest(current, final)
        assert [item[1] for item in current.engine.snapshots] == [b'firstsecond']
        assert current.store.get('one')['durable_offset'] == 11
        assert current.store.get('one')['durable_finalized'] is True
        assert not current.store.get('one').get('ingest_final_pending')
        assert len(current.engine.snapshots) == 1
    asyncio.run(run())


def test_failed_final_append_is_not_processed_after_restart(tmp_path, monkeypatch):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        ingest(app, batch())
        app.store.update('one', status='done', interrupted=True)
        journal = app.vault.journal('one')
        monkeypatch.setattr(journal, 'append', lambda *a, **kw: (_ for _ in ()).throw(OSError('Synthetic append interruption')))
        final = batch(b'second', offset=5, seq=2, final=True)
        with pytest.raises(OSError):
            app.ingest(final)
        assert app.store.get('one')['status'] == 'recording'
        edit = {'revision': app.store.get('one')['revision'], 'segments': []}
        assert app.route('POST', '/freebee/api/entries/one/correct', headers(), json.dumps(edit).encode()).status == 409
        restarted = App(cfg(), tmp_path, engine_factory=InspectEngine)
        assert not restarted.engine.finished and not restarted.rec.pending
        assert restarted.store.get('one')['status'] == 'recording'
        generation = restarted.store.gen['one']
        ingest(restarted, final)
        assert restarted.engine.snapshots == [('one', b'firstsecond', generation)]
    asyncio.run(run())


def test_failed_intent_write_is_persisted_again_before_retry_final_append(tmp_path, monkeypatch):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        ingest(app, batch())
        app.store.update('one', status='done', interrupted=True)
        write_json = app.vault.write_json
        interruptions = []

        def fail_catalog_writes(name, value):
            if name == 'catalog':
                entry = value['entries']['one']
                if not interruptions and entry.get('ingest_final_pending'):
                    interruptions.append('intent')
                    raise OSError('Synthetic intent catalog write failure')
                if interruptions == ['intent'] and entry.get('durable_finalized'):
                    interruptions.append('final checkpoint')
                    raise OSError('Synthetic post-append catalog write failure')
            return write_json(name, value)

        monkeypatch.setattr(app.vault, 'write_json', fail_catalog_writes)
        final = batch(b'second', offset=5, seq=2, final=True)
        with pytest.raises(OSError, match='intent catalog'):
            app.ingest(final)
        assert app.store.get('one')['ingest_final_pending']
        assert not app.vault.read_json('catalog')['entries']['one'].get('ingest_final_pending')
        assert not app.vault.journal('one').finalized
        generation = app.store.gen['one']
        with pytest.raises(OSError, match='post-append catalog'):
            app.ingest(final)
        assert app.store.gen['one'] == generation
        assert app.vault.journal('one').finalized
        assert interruptions == ['intent', 'final checkpoint']
        assert not app.engine.finished
        restarted = App(cfg(), tmp_path, engine_factory=InspectEngine)
        assert restarted.engine.snapshots == [('one', b'firstsecond', generation)]
        assert restarted.store.get('one')['durable_offset'] == 11
        assert restarted.store.get('one')['durable_finalized']
        assert not restarted.store.get('one')['ingest_final_pending']
        ingest(restarted, final)
        assert len(restarted.engine.snapshots) == 1
    asyncio.run(run())


@pytest.mark.parametrize('restart', [False, True])
def test_failed_enqueue_is_retryable_and_restart_recoverable(tmp_path, restart):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        ingest(app, batch())
        app.engine.reject_next = True
        final = batch(b'second', offset=5, seq=2, final=True)
        with pytest.raises(RuntimeError):
            app.ingest(final)
        assert app.store.get('one')['status'] == 'queued'
        generation = app.store.gen['one']
        current = App(cfg(), tmp_path, engine_factory=InspectEngine) if restart else app
        ingest(current, final)
        ingest(current, final)
        assert current.engine.snapshots == [('one', b'firstsecond', generation)]
        assert current.store.get('one')['durable_finalized']
    asyncio.run(run())


def test_empty_final_and_prior_completed_final_do_not_requeue(tmp_path):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        empty = batch(b'', final=True)
        assert ingest(app, empty)['finalized']
        assert app.store.get('one')['status'] == 'done' and not app.engine.finished
        # A finalized, completed record written by the prior HTTP implementation
        # has ingest_principal/durable_finalized but no new transition flag.
        other = App(cfg(), tmp_path / 'prior', engine_factory=InspectEngine)
        final = batch(final=True)
        ingest(other, final)
        other.store.update('one', status='done')
        restarted = App(cfg(), tmp_path / 'prior', engine_factory=InspectEngine)
        ingest(restarted, final)
        assert not restarted.engine.finished
        restarted.store.delete('one')
        assert ingest(restarted, final) == {'next_offset': 0, 'deleted': True, 'finalized': True}
        assert not restarted.vault.journal('one').path.exists()
    asyncio.run(run())


def test_final_replay_does_not_duplicate_explicit_reprocessing(tmp_path):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        final = batch(final=True)
        ingest(app, final)
        app.store.update('one', status='done')
        response = app.route('POST', '/api/entries/one/reprocess', headers(), b'{}')
        assert response.status == 202
        ingest(app, final)
        assert len(app.engine.snapshots) == 2
        assert app.engine.snapshots[0][2] < app.engine.snapshots[1][2]
    asyncio.run(run())


def correction(app, segments):
    body = {'revision': app.store.get('recording-1')['revision'], 'segments': segments}
    return app.route('POST', '/freebee/api/entries/recording-1/correct', headers(), json.dumps(body).encode())


def test_corrections_normalize_timestamps_and_allowlisted_shape_for_export(tmp_path):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        create(app)
        source = app.store.get('recording-1')['transcript']
        app.store.update('recording-1', transcript=dict(source, audio_timeline='retained-framed-audio'))
        segment = {'start': '1.25', 'end': '4.5', 'text': 'Normalized synthetic orchard words',
                   'speaker': 'S1', 'untrusted': {'nested': 'discard this'}}
        assert correction(app, [segment]).status == 200
        expected = {'start': 1.25, 'end': 4.5, 'text': segment['text'], 'speaker': 'S1'}
        assert app.store.get('recording-1')['transcript']['segments'] == [expected]
        response = app.route('GET', '/freebee/api/entries/recording-1/note.md', headers(), b'')
        assert response.status == 200 and '[1.2–4.5s]' in response.body.decode() and b'orchard' in response.body
        saved = App(cfg(), tmp_path, engine_factory=InspectEngine)
        assert saved.store.get('recording-1')['transcript']['segments'] == [expected]
    asyncio.run(run())


@pytest.mark.parametrize('field,value', [
    ('start', True), ('end', False), ('start', 'nan'), ('end', 'inf'),
    ('start', float('nan')), ('end', float('inf')), ('start', None),
    ('start', []), ('speaker', True), ('speaker', {'arbitrary': 'shape'}),
])
def test_invalid_correction_numbers_and_speaker_do_not_mutate_source(tmp_path, field, value):
    async def run():
        app = App(cfg(), tmp_path, engine_factory=InspectEngine)
        create(app)
        before = app.store.get('recording-1')
        generation = app.store.gen['recording-1']
        with pytest.raises(ValueError):
            correction(app, [dict({'start': 0, 'end': 1, 'text': 'Synthetic correction'}, **{field: value})])
        assert app.store.get('recording-1') == before
        assert app.store.gen['recording-1'] == generation
    asyncio.run(run())
