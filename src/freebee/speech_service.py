"""Bounded loopback speech endpoint for an explicitly trusted SSH tunnel.

Reuse the local Speech implementation. No library, credentials, audio files,
transcripts or model downloads are managed by this process.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import math
from numbers import Real
import os
from socketserver import ThreadingMixIn
import threading
import time
import wave

import numpy as np

MAX_BODY = 1_000_000
MAX_SAMPLES = 30 * 16000


class DeadlineInput(io.RawIOBase):
    """An absolute read deadline, including clients that trickle header bytes."""
    def __init__(self, connection, seconds):
        self.connection = connection
        self.deadline = time.monotonic() + seconds
        self.remaining = MAX_BODY + 65536

    def readable(self):
        return True

    def readinto(self, buffer):
        remaining_time = self.deadline - time.monotonic()
        if remaining_time <= 0 or self.remaining <= 0:
            raise TimeoutError('Speech request budget exhausted')
        self.connection.settimeout(remaining_time)
        count = self.connection.recv_into(memoryview(buffer)[:self.remaining])
        self.remaining -= count
        return count


class SpeechServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    block_on_close = False
    request_seconds = 10

    def __init__(self, *args):
        self.slots = threading.BoundedSemaphore(4)
        # At most four HTTP workers can submit and wait; the model queue cannot
        # grow independently of those slots. All MLX work uses one thread.
        self.model_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='bee-speech')
        super().__init__(*args)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            try:
                request.settimeout(1)
                request.sendall(b'HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            except OSError:
                pass
            finally: self.shutdown_request(request)
            return
        try: super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try: super().process_request_thread(request, client_address)
        finally: self.slots.release()

    def handle_error(self, request, client_address):
        # Never log request data, model text or exception values.
        pass

    def server_close(self):
        super().server_close()
        self.model_worker.shutdown(wait=True, cancel_futures=True)


def decode_request(content_type, body, model, language):
    if len(body) > MAX_BODY or len(content_type) > 200:
        raise ValueError('Request exceeds its bound')
    message = BytesParser(policy=policy.default).parsebytes(
        b'Content-Type: ' + content_type.encode('ascii') + b'\r\nMIME-Version: 1.0\r\n\r\n' + body)
    if message.get_content_type() != 'multipart/form-data' or not message.is_multipart() or message.defects:
        raise ValueError('Expected multipart form')
    fields = {}
    for part in message.iter_parts():
        name = part.get_param('name', header='content-disposition')
        if (part.defects or part.is_multipart() or name in fields
                or name not in {'model', 'language', 'response_format', 'timestamp_granularities[]', 'file'}
                or part.get_content_disposition() != 'form-data'
                or part.get('Content-Transfer-Encoding') is not None):
            raise ValueError('Invalid multipart field')
        fields[name] = part.get_payload(decode=True)
    if (set(fields) != {'model', 'language', 'response_format', 'timestamp_granularities[]', 'file'}
            or fields['model'] != model.encode() or fields['language'] != language.encode()
            or fields['response_format'] != b'verbose_json'
            or fields['timestamp_granularities[]'] != b'segment'):
        raise ValueError('Unsupported speech profile')
    with wave.open(io.BytesIO(fields['file']), 'rb') as wav:
        count = wav.getnframes()
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, 16000, 'NONE'):
            raise ValueError('Expected 16 kHz mono PCM WAV')
        if not 0 < count <= MAX_SAMPLES:
            raise ValueError('Audio exceeds its bound')
        raw = wav.readframes(count + 1)
        if len(raw) != count * 2:
            raise ValueError('Incomplete WAV')
    return np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768


def validated_segments(segments, duration):
    if not isinstance(segments, list) or len(segments) > 2048:
        raise ValueError('Invalid speech result')
    clean, previous = [], 0
    for item in segments:
        if not isinstance(item, dict):
            raise ValueError('Invalid speech result')
        start, end, text = (item.get(k) for k in ('start', 'end', 'text'))
        # MLX emits NumPy float64 times. Normalize those real scalars at this
        # model boundary; the HTTP client still requires plain JSON numbers.
        if (not isinstance(start, Real) or not isinstance(end, Real)
                or isinstance(start, (bool, np.bool_)) or isinstance(end, (bool, np.bool_))
                or not math.isfinite(start) or not math.isfinite(end)
                or not previous <= start <= end <= duration + .1
                or not isinstance(text, str) or len(text) > 10000):
            raise ValueError('Invalid speech result')
        previous = start
        if text.strip():
            clean.append({'start': float(min(start, duration)), 'end': float(min(end, duration)), 'text': text.strip()})
    return clean


def make_server(port, speech, model, language):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.rfile.close()
            self.rfile = io.BufferedReader(DeadlineInput(self.connection, self.server.request_seconds))

        def log_message(self, *_):
            pass

        def send_json(self, status, value):
            raw = json.dumps(value, allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(raw)

        def browser_request(self):
            return any(self.headers.get(k) is not None for k in ('Origin', 'Sec-Fetch-Site'))

        def do_GET(self):
            if self.browser_request():
                return self.send_json(403, {'error': 'Browser access denied'})
            if self.path != '/health':
                return self.send_json(404, {'error': 'Not found'})
            self.send_json(200, {'ready': True, 'model': model, 'language': language,
                                 'max_seconds': 30, 'retains_audio': False})

        def do_POST(self):
            if self.browser_request():
                return self.send_json(403, {'error': 'Browser access denied'})
            if self.path != '/v1/audio/transcriptions':
                return self.send_json(404, {'error': 'Not found'})
            lengths = self.headers.get_all('Content-Length', [])
            if self.headers.get('Transfer-Encoding') or len(lengths) != 1 or not lengths[0].isdigit():
                return self.send_json(400, {'error': 'Explicit content length required'})
            if len(lengths[0]) > 9:
                return self.send_json(413, {'error': 'Request too large'})
            size = int(lengths[0])
            if not 0 < size <= MAX_BODY:
                return self.send_json(413, {'error': 'Request too large'})
            try:
                body = self.rfile.read(size)
                if len(body) != size:
                    raise ValueError('Incomplete request')
                pcm = decode_request(self.headers.get('Content-Type', ''), body, model, language)
            except (ValueError, UnicodeError, wave.Error, EOFError, OSError):
                return self.send_json(400, {'error': 'Invalid speech request'})
            try:
                # No upstream progress, provider exception text or transcript in logs.
                def infer():
                    with open(os.devnull, 'w') as sink, redirect_stdout(sink), redirect_stderr(sink):
                        return validated_segments(speech.pcm(pcm), len(pcm) / 16000)
                segments = self.server.model_worker.submit(infer).result()
                self.connection.settimeout(15)
                self.send_json(200, {'text': ' '.join(s['text'] for s in segments), 'segments': segments})
            except Exception:
                self.send_json(503, {'error': 'Speech unavailable'})

    return SpeechServer(('127.0.0.1', port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=18452)
    parser.add_argument('--model', required=True, help='Public model identifier accepted by the endpoint')
    parser.add_argument('--model-path', required=True, help='Verified local model directory; no downloads')
    parser.add_argument('--language', default='en')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Choose an unprivileged port')
    from .audio import Speech
    speech = Speech(args.model_path, args.language)
    with open(os.devnull, 'w') as sink, redirect_stdout(sink), redirect_stderr(sink):
        speech.warm()
    with make_server(args.port, speech, args.model, args.language) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
