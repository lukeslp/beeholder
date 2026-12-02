"""Synthetic source clocks, bounded encrypted playback, and invalidation races."""
import base64
import hashlib
import io
import threading
import wave

import numpy as np
import pytest

from freebee.audio import PCMStream, PCMWindow, UndecodableAudio, decode_bytes, transcribe_windows
from freebee.playback import PlaybackCache, PlaybackUnavailable
from freebee.storage import Store
from freebee.vault import Vault
from test_aac_decode_resilience import _encode_adts, _split_adts


def damaged(frame):
    return frame[:7] + bytes(b ^ 0xAA for b in frame[7:])


def source(tmp_path, raw):
    vault = Vault(tmp_path / 'vault', key=bytes(range(32)))
    store = Store(tmp_path / 'recordings', vault)
    store.create({'id': 'synthetic-source', 'kind': 'summary', 'status': 'queued', 'started_at': 1})
    journal = vault.journal('synthetic-source')
    for position in range(0, len(raw), 65536):
        journal.append(position, [{'seq': 0, 'captured_at_ms': 1,
                                  'data': base64.b64encode(raw[position:position + 65536]).decode()}])
    journal.append(len(raw), [], True)
    return store, PlaybackCache(store)


@pytest.mark.parametrize('positions', [(0,), (5,), (-1,), (0, 5, -1)])
def test_corrupt_head_middle_tail_preserve_framed_clock(positions):
    frames = _split_adts(_encode_adts())
    for i in positions: frames[i] = damaged(frames[i])
    pcm, info = decode_bytes(b''.join(frames))
    assert len(pcm) == len(frames) * 1024
    assert info['skipped_packets'] == len(positions)
    assert info['undecodable_duration_seconds'] == pytest.approx(len(positions) * 1024 / 16000)
    for i in positions:
        i %= len(frames)
        assert not np.any(pcm[i * 1024:(i + 1) * 1024])


@pytest.mark.parametrize('channels', range(1, 8))
def test_damaged_multichannel_header_keeps_clock_and_valid_tail(channels):
    # Corruption in the live source claimed ADTS channel config 7 (7.1).
    # Synthetic payload only: constructing its planar silence crashed PyAV at
    # the eighth plane and discarded the rest of an otherwise readable source.
    frames = _split_adts(_encode_adts())
    bad = bytearray(damaged(frames[5]))
    bad[2] = (bad[2] & 0xFE) | (channels >> 2)
    bad[3] = (bad[3] & 0x3F) | ((channels & 3) << 6)
    frames[5] = bytes(bad)
    pcm, info = decode_bytes(b''.join(frames))
    assert len(pcm) == len(frames) * 1024
    assert info['complete_frames'] == len(frames)
    assert info['decoded_frames'] == len(frames) - 1
    assert info['skipped_packets'] == 1
    assert info['undecodable_duration_seconds'] == pytest.approx(1024 / 16000)
    assert info['gaps'] == [{'start': 5 * 1024 / 16000,
                            'end': 6 * 1024 / 16000,
                            'reason': 'undecodable_packet'}]
    assert not np.any(pcm[5 * 1024:6 * 1024])
    assert np.any(pcm[7 * 1024:])


def test_repeated_rate_transitions_align_to_source_clock_without_accumulating_rounding():
    from fractions import Fraction
    from beekit.audio import adts_sample_rate
    # Many resampler flushes accumulated individually rounded samples in the
    # long recording; the final strict check then rejected the whole decode.
    raw = b''.join(_encode_adts(.25, rate=rate) for rate in [44100, 16000] * 64)
    frames = _split_adts(raw)
    expected = round(sum((Fraction(1024, adts_sample_rate(f)) for f in frames), Fraction(0)) * 16000)
    decoder = PCMStream((raw,))
    windows = list(decoder)
    assert sum(len(w.data) // 2 for w in windows) == expected
    assert decoder.info['total_samples'] == expected
    assert all(len(w.data) <= 960000 for w in windows)
    assert [w.sample_offset for w in windows] == list(range(0, expected, 480000))
    assert decoder.info['duration_seconds'] == pytest.approx(expected / 16000, abs=1 / 16000)


def test_resampler_discrepancy_beyond_rounding_still_fails_closed(monkeypatch):
    import av
    original = av.AudioResampler
    class ExtraSamples:
        def __init__(self, **kwargs): self.real = original(**kwargs)
        def resample(self, frame):
            outputs = self.real.resample(frame)
            if frame is None:
                extra = av.AudioFrame.from_ndarray(np.zeros((1, 10), dtype='<i2'),
                                                   format='s16', layout='mono')
                extra.sample_rate = 16000
                outputs.append(extra)
            return outputs
    monkeypatch.setattr(av, 'AudioResampler', ExtraSamples)
    with pytest.raises(ValueError, match='Decoded audio duration does not match framed source'):
        list(PCMStream((_encode_adts(),)))


def test_incremental_boundaries_unknown_bytes_and_partial_tail():
    frames = _split_adts(_encode_adts())
    raw = b'unknown' + b''.join(frames) + frames[0][:10]
    decoder = PCMStream(raw[i:i + 3] for i in range(0, len(raw), 3))
    pcm = b''.join(window.data for window in decoder)
    assert len(pcm) == len(frames) * 1024 * 2
    assert decoder.info['unknown_loss']
    assert decoder.info['resync_discarded_bytes'] == 7
    assert decoder.info['partial_tail_bytes'] == 10
    assert decoder.info['timeline'] == 'retained-framed-audio'


def test_all_bad_has_diagnostics_without_published_cache_or_model_call(tmp_path):
    raw = b''.join(damaged(frame) for frame in _split_adts(_encode_adts()))
    store, cache = source(tmp_path, raw)
    before = store.vault.journal('synthetic-source').path.read_bytes()
    with pytest.raises(UndecodableAudio) as error: cache.ensure('synthetic-source')
    assert error.value.info['decoded_frames'] == 0
    assert error.value.info['undecodable_duration_seconds'] > 0
    assert cache.ready('synthetic-source') is None
    assert not list(cache.root.rglob('*.box'))
    assert store.vault.journal('synthetic-source').path.read_bytes() == before
    class Speech:
        def pcm(self, *args): pytest.fail('Synthetic silence must not invoke speech')
    with pytest.raises(UndecodableAudio): transcribe_windows(Speech(), PCMStream((raw,)))


def test_empty_and_unframed_audio_never_get_invented_duration():
    for raw in (b'', b'unknown bytes'):
        with pytest.raises(UndecodableAudio) as error: list(PCMStream((raw,)))
        assert error.value.info['duration_seconds'] == 0
        assert error.value.info['total_samples'] == 0


def test_long_audio_bounded_chunks_and_shared_stt_playback(tmp_path):
    frames = _split_adts(_encode_adts(61))
    frames[470] = damaged(frames[470])
    raw = b''.join(frames)
    store, cache = source(tmp_path, raw)
    manifest = cache.ensure('synthetic-source')
    windows = list(cache.iter_pcm('synthetic-source', manifest))
    assert [window.offset for window in windows] == [0, 30, 60]
    assert all(len(window.data) <= 960000 for window in windows)
    assert manifest['raw_sha256'] == hashlib.sha256(raw).hexdigest()
    seen = []
    class Speech:
        def pcm(self, pcm, offset):
            seen.append((offset, pcm.copy()))
            return [{'start': offset, 'end': offset + 1, 'text': 'Synthetic tone'}]
    segments, _ = transcribe_windows(Speech(), cache.iter_pcm('synthetic-source', manifest))
    response = cache.wav_response('synthetic-source')
    pieces = list(response.body)
    assert max(map(len, pieces)) <= 65536
    full = b''.join(pieces)
    assert response.status == 200 and response.length == len(full)
    with wave.open(io.BytesIO(full)) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
        assert wav.getnframes() == len(frames) * 1024
        played = np.frombuffer(wav.readframes(wav.getnframes()), '<i2').astype(np.float32) / 32768
    assert np.array_equal(np.concatenate([pcm for _, pcm in seen]), played)
    assert [s['start'] for s in segments] == [0, 30, 60]
    for value in ('bytes=0-43', 'bytes=40-51', 'bytes=959999-960099', 'bytes=960044-', 'bytes=-77'):
        partial = cache.wav_response('synthetic-source', value)
        a, b = map(int, partial.headers['Content-Range'].split()[1].split('/')[0].split('-'))
        assert partial.status == 206 and b''.join(partial.body) == full[a:b + 1]
    for value in ('bytes=-0', 'bytes=999999999-', 'bytes=3-2', 'bytes=0-2,4-6', 'invalid'):
        partial = cache.wav_response('synthetic-source', value)
        assert partial.status == 416 and partial.length == 0 and list(partial.body) == []
    for path in cache.root.rglob('*'):
        if path.is_file():
            assert path.stat().st_mode & 0o777 == 0o600
            assert b'pcm-s16le' not in path.read_bytes()
            assert windows[0].data[:100] not in path.read_bytes()


@pytest.mark.parametrize('damage', ['chunk', 'manifest', 'version'])
def test_damaged_cache_rebuilds_without_changing_raw(tmp_path, damage):
    raw = _encode_adts(); store, cache = source(tmp_path, raw)
    original = store.vault.journal('synthetic-source').path.read_bytes()
    manifest = cache.ensure('synthetic-source'); directory = cache._directory('synthetic-source')
    if damage == 'chunk': (directory / manifest['build'] / '0.box').write_bytes(b'broken')
    elif damage == 'manifest': (directory / 'manifest.box').write_bytes(b'broken')
    else:
        import json
        saved = dict(manifest, decoder_version='old'); saved.pop('epoch')
        (directory / 'manifest.box').write_bytes(cache.vault.seal(cache._name('synthetic-source', 'manifest'), json.dumps(saved).encode()))
    rebuilt = cache.ensure('synthetic-source')
    assert rebuilt['build'] != manifest['build']
    assert rebuilt['raw_sha256'] == manifest['raw_sha256']
    assert store.vault.journal('synthetic-source').path.read_bytes() == original
    assert len(list(directory.iterdir())) == 2


@pytest.mark.parametrize('change', ['invalidate', 'delete', 'expire', 'generation'])
def test_stream_and_builder_cannot_outlive_source(tmp_path, change):
    store, cache = source(tmp_path, _encode_adts())
    response = cache.wav_response('synthetic-source')
    body = iter(response.body); assert next(body)[:4] == b'RIFF'
    if change == 'invalidate': cache.invalidate('synthetic-source')
    elif change == 'delete': store.delete('synthetic-source')
    elif change == 'expire': store.update('synthetic-source', audio_expired=True)
    else: store.gen['synthetic-source'] += 1
    with pytest.raises(PlaybackUnavailable): next(body)


def test_delete_during_build_never_publishes_or_deadlocks(tmp_path, monkeypatch):
    store, cache = source(tmp_path, _encode_adts())
    entered, proceed = threading.Event(), threading.Event()
    write = cache._write; failures = []
    def paused(path, name, data):
        write(path, name, data)
        if path.name == '0.box': entered.set(); assert proceed.wait(5)
    monkeypatch.setattr(cache, '_write', paused)
    def build():
        try: cache.ensure('synthetic-source')
        except Exception as error: failures.append(error)
    worker = threading.Thread(target=build); worker.start(); assert entered.wait(5)
    store.delete('synthetic-source'); cache.invalidate('synthetic-source'); proceed.set(); worker.join(5)
    assert not worker.is_alive() and failures
    assert cache.ready('synthetic-source') is None and not list(cache.root.rglob('*.box'))


def test_restart_reuses_committed_cache_and_callback_fences_every_block(tmp_path):
    store, cache = source(tmp_path, _encode_adts(5)); manifest = cache.ensure('synthetic-source')
    restarted = PlaybackCache(store)
    assert restarted.ensure('synthetic-source')['build'] == manifest['build']
    allowed = True
    def authorize():
        if not allowed: raise PermissionError('Source access revoked')
    body = iter(restarted.wav_response('synthetic-source', authorize=authorize).body)
    next(body); next(body); allowed = False
    with pytest.raises(PermissionError): next(body)


@pytest.mark.parametrize('rate', [8000, 24000, 44100, 48000])
def test_resampling_preserves_header_duration(rate):
    frames = _split_adts(_encode_adts(rate=rate))
    frames[0] = damaged(frames[0])
    pcm, info = decode_bytes(b''.join(frames))
    assert len(pcm) == round(len(frames) * 1024 * 16000 / rate)
    assert info['duration_seconds'] == pytest.approx(len(frames) * 1024 / rate)
    assert info['skipped_packets'] == 1


def test_range_reads_only_requested_chunk_and_repairs_damage(tmp_path, monkeypatch):
    store, cache = source(tmp_path, _encode_adts(61))
    manifest = cache.ensure('synthetic-source'); calls = []
    chunk = cache._chunk
    def counted(id, manifest, index): calls.append(index); return chunk(id, manifest, index)
    monkeypatch.setattr(cache, '_chunk', counted)
    first = cache.wav_response('synthetic-source', 'bytes=960044-960100')
    expected = b''.join(first.body)
    assert calls == [1]
    (cache._directory('synthetic-source') / manifest['build'] / '1.box').write_bytes(b'corrupt')
    assert b''.join(cache.wav_response('synthetic-source', 'bytes=960044-960100').body) == expected
    assert cache.ready('synthetic-source')['build'] != manifest['build']


def test_restart_completes_cache_cleanup_after_delete_crash(tmp_path):
    store, cache = source(tmp_path, _encode_adts())
    cache.ensure('synthetic-source')
    store.delete('synthetic-source')  # Crash before Engine.deleted can invalidate.
    assert list(cache.root.rglob('*.box'))
    PlaybackCache(store)
    assert not list(cache.root.rglob('*.box'))


def test_api_transcription_receives_identical_normalized_pcm(monkeypatch):
    from email import policy
    from email.parser import BytesParser
    from freebee.inference import ApiSpeech
    from test_inference import configured
    pcm = np.array([-32768, -32001, -1, 0, 1, 32001, 32767], dtype='<i2').tobytes() * 3000
    received = []
    def post(config, selected, path, body, content_type):
        message = BytesParser(policy=policy.default).parsebytes(('Content-Type: ' + content_type + '\r\n\r\n').encode() + body)
        part = next(p for p in message.iter_parts() if p.get_param('name', header='content-disposition') == 'file')
        with wave.open(io.BytesIO(part.get_payload(decode=True))) as wav: received.append(wav.readframes(wav.getnframes()))
        return {'segments': []}
    monkeypatch.setattr('freebee.inference.post', post)
    transcribe_windows(ApiSpeech(configured()), [PCMWindow(0, pcm)])
    assert received == [pcm]


def test_failed_publish_leaves_raw_intact_and_retry_recovers(tmp_path, monkeypatch):
    import freebee.playback as playback
    store, cache = source(tmp_path, _encode_adts())
    before = store.vault.journal('synthetic-source').path.read_bytes()
    replace = playback.os.replace
    def fail(*args): raise OSError('Synthetic interrupted manifest publication')
    monkeypatch.setattr(playback.os, 'replace', fail)
    with pytest.raises(OSError): cache.ensure('synthetic-source')
    assert cache.ready('synthetic-source') is None
    assert not list(cache.root.rglob('*.box'))
    monkeypatch.setattr(playback.os, 'replace', replace)
    assert cache.ensure('synthetic-source')['info']['decoded_frames'] > 0
    assert store.vault.journal('synthetic-source').path.read_bytes() == before


def test_engine_keeps_all_bad_diagnostics_without_inference(tmp_path):
    from freebee.engine import Engine
    from types import SimpleNamespace
    raw = b''.join(damaged(frame) for frame in _split_adts(_encode_adts()))
    store, cache = source(tmp_path, raw)
    engine = Engine.__new__(Engine)
    engine.store = store; engine.playback = cache; engine.ready = True; engine.closed = False; engine.config = {}
    engine.speech = SimpleNamespace(pcm=lambda *a: pytest.fail('All-bad source sent for inference'))
    engine._final('synthetic-source', 'vault:synthetic-source', {}, store.gen['synthetic-source'])
    entry = store.get('synthetic-source')
    assert entry['status'] == 'error' and entry['capture']['decoded_frames'] == 0
    assert entry['capture']['undecodable_duration_seconds'] > 0
    assert 'UndecodableAudio' in entry['error']


def test_valid_silence_is_playable_but_never_uploaded(tmp_path):
    store, cache = source(tmp_path, _encode_adts(freq=0))
    manifest = cache.ensure('synthetic-source')
    assert manifest['info']['decoded_frames'] > 0
    class Speech:
        def pcm(self, *args): pytest.fail('Silent audio sent for inference')
    assert transcribe_windows(Speech(), cache.iter_pcm('synthetic-source', manifest))[0] == []
    assert cache.wav_response('synthetic-source').status == 200
