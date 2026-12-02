"""Synthetic endpoint and direct-route boundaries; no model or private library."""
import http.client
import io
import json
import socket
import threading
import time

import numpy as np
import pytest

from freebee.inference import ApiSpeech, InferenceError
from freebee.inference_tunnel import bridge_source, direct_candidates
from freebee.speech_service import MAX_BODY, DeadlineInput, make_server, validated_segments


@pytest.fixture
def endpoint():
    class Calls(list): pass
    calls = Calls();calls.threads = set()
    class Speech:
        def pcm(self, pcm):
            calls.threads.add(threading.get_ident())
            calls.append(pcm.copy())
            return [{'start': 0., 'end': len(pcm) / 16000, 'text': 'synthetic marker'}]
    server = make_server(0, Speech(), 'test-model', 'en')
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port, calls
    finally:
        server.shutdown(); server.server_close(); thread.join()


def config(port, **extra):
    return {'language': 'en', 'inference': {'speech': {
        'backend': 'openai', 'model': 'test-model', 'base_url': f'http://127.0.0.1:{port}/v1', **extra}}}


def test_actual_adapter_round_trip_preserves_clock_and_pcm(endpoint):
    port, calls = endpoint
    pcm = np.full(16000, .2, np.float32)
    result = ApiSpeech(config(port)).pcm(pcm, offset=30.)
    assert result == [{'start': 30., 'end': 31., 'text': 'synthetic marker'}]
    np.testing.assert_allclose(calls[0], pcm, atol=1/32768)


@pytest.mark.parametrize('change', [{'model': 'another-model'}, {'language': 'fr'}])
def test_profile_cannot_select_another_model_or_language(endpoint, change):
    port, calls = endpoint
    cfg = config(port)
    if 'model' in change: cfg['inference']['speech'].update(change)
    else: cfg.update(change)
    with pytest.raises(InferenceError, match='400'):
        ApiSpeech(cfg).pcm(np.full(16000, .2, np.float32))
    assert not calls


def test_browser_and_oversized_requests_never_reach_model(endpoint):
    port, calls = endpoint
    for headers, expected in [({'Origin': 'https://example.invalid'}, 403),
                               ({'Content-Length': str(MAX_BODY + 1)}, 413),
                               ({'Transfer-Encoding': 'chunked'}, 400)]:
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
        conn.request('POST', '/v1/audio/transcriptions', body=b'', headers=headers)
        assert conn.getresponse().status == expected
        conn.close()
    assert not calls


def test_health_and_malformed_body(endpoint):
    port, calls = endpoint
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    conn.request('GET', '/health')
    assert json.loads(conn.getresponse().read())['model'] == 'test-model'
    conn.close()
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    conn.request('POST', '/v1/audio/transcriptions', b'not wav', {'Content-Type': 'multipart/form-data; boundary=test'})
    assert conn.getresponse().status == 400
    conn.close()
    assert not calls


@pytest.mark.parametrize('segment', [
    {'start': 0., 'end': 35., 'text': 'invalid'},
    {'start': float('nan'), 'end': 1., 'text': 'invalid'},
    {'start': False, 'end': 1., 'text': 'invalid'},
])
def test_invalid_model_timing_is_rejected(segment):
    with pytest.raises(ValueError): validated_segments([segment], 1.)


def test_mlx_numpy_times_are_normalized_without_loosening_json_bounds():
    result = validated_segments([{'start': np.float64(0), 'end': np.float64(.9), 'text': 'marker'}], 1.)
    assert result == [{'start': 0., 'end': .9, 'text': 'marker'}]
    assert type(result[0]['start']) is float and type(result[0]['end']) is float
    with pytest.raises(ValueError):
        validated_segments([{'start': np.float64(0), 'end': np.float64(5), 'text': 'marker'}], 1.)


def test_tunnel_never_selects_lan_tailnet_or_wrong_interface():
    seen = []
    def route(address):
        seen.append(address)
        return ' interface: ' + ('bridge0' if address.endswith('.2') else 'en0') + '\n'
    assert direct_candidates(['192.168.0.5', '100.64.0.5', '169.254.1.2', '169.254.1.3'], 'bridge0', route) == ['169.254.1.2']
    assert seen == ['169.254.1.2', '169.254.1.3']


def test_tunnel_refuses_inactive_or_ambiguous_source():
    active = 'bridge0: flags=UP\n inet 169.254.1.1 netmask 0xffff0000\n status: active\n'
    assert bridge_source('bridge0', active) == '169.254.1.1'
    for value in (active.replace('active', 'inactive'), active + ' inet 169.254.1.2 netmask 0xffff0000\n', active.replace('bridge0:', 'en0:')):
        with pytest.raises(ValueError): bridge_source('bridge0', value)


def test_idle_client_cannot_block_an_independent_health_request(endpoint):
    port, calls = endpoint
    stalled = socket.create_connection(('127.0.0.1', port), timeout=1)
    try:
        stalled.sendall(b'POST /v1/audio/transcriptions HTTP/1.1\r\n')
        time.sleep(.03)
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=.5)
        try:
            conn.request('GET', '/health')
            assert conn.getresponse().status == 200
        finally: conn.close()
    finally: stalled.close()
    assert not calls


def test_trickled_bytes_cannot_extend_the_absolute_deadline():
    client, accepted = socket.socketpair()
    reader = io.BufferedReader(DeadlineInput(accepted, .15))
    done = threading.Event()
    def trickle():
        while not done.wait(.025):
            try: client.sendall(b'x')
            except OSError: return
    thread = threading.Thread(target=trickle);thread.start()
    start = time.monotonic()
    try:
        with pytest.raises(TimeoutError): reader.readline(100)
        assert time.monotonic() - start < .6
    finally:
        done.set();thread.join();reader.close();client.close();accepted.close()


def test_inference_is_serialized_on_one_model_thread(endpoint):
    from concurrent.futures import ThreadPoolExecutor
    port, calls = endpoint
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(ApiSpeech(config(port)).pcm, np.full(16000, .2, np.float32)) for _ in range(3)]
        assert all(f.result()[0]['text'] == 'synthetic marker' for f in futures)
    assert len(calls) == 3
    assert len(calls.threads) == 1


def test_connection_capacity_is_bounded_and_recovers_after_clients_close(endpoint):
    port, calls = endpoint
    stalled = []
    try:
        for _ in range(4):
            conn = socket.create_connection(('127.0.0.1', port), timeout=1)
            conn.sendall(b'GET /health HTTP/1.1\r\nX-Incomplete: ')
            stalled.append(conn)
        time.sleep(.1)
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
        try:
            conn.request('GET', '/health')
            assert conn.getresponse().status == 503
        finally: conn.close()
    finally:
        for conn in stalled: conn.close()
    time.sleep(.05)
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
    try:
        conn.request('GET', '/health')
        assert conn.getresponse().status == 200
    finally: conn.close()
    assert not calls
