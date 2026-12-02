"""Purgeable encrypted source-aligned PCM, rebuilt solely from finalized journals.

Nothing here calls a model or writes plaintext. The manifest is the commit point;
partial builds and stale generations can never become a playable recording.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import struct
import threading

from .audio import DECODER_VERSION, PCMStream, PCMWindow, SAMPLE_RATE, WINDOW_SAMPLES
from .vault import CorruptVault, MAX_RECORD, fsync_dir

MAX_MANIFEST = 16 * 1024 * 1024
MAX_CHUNKS = 65536


class PlaybackUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class WavResponse:
    status: int
    headers: dict
    length: int
    body: object  # Iterator[bytes]; the HTTP adapter must stream, never join it.


class PlaybackCache:
    def __init__(self, store, root=None):
        self.store, self.vault = store, store.vault
        self.root = Path(root) if root is not None else self.vault.root.parent / 'playback-cache'
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.epochs = {}
        self.builders = {}
        # Complete derived-data deletion after a tombstone/unlink crash. No raw
        # objects or plaintext are opened by this sweep.
        with self.store.lock:
            retained = set()
            for id in self.store.entries:
                try: self._source(id)
                except (OSError, PlaybackUnavailable): continue
                retained.add(self._directory(id).name)
            for child in self.root.iterdir():
                if child.is_dir() and child.name not in retained:
                    shutil.rmtree(child)

    def _directory(self, id):
        return self.root / hashlib.sha256(id.encode()).hexdigest()

    def _name(self, id, suffix):
        return 'playback/' + id + '/' + suffix

    def _source(self, id):
        # Caller holds store.lock. Do not keep vault.lock across authorization
        # callbacks or while yielding PCM: other paths take store then vault.
        if id not in self.store.entries or self.store.is_deleted(id) or self.store.is_audio_expired(id):
            raise PlaybackUnavailable('Recording audio is unavailable')
        journal = self.vault.journal(id)
        if not journal.finalized or not journal.path.is_file():
            raise PlaybackUnavailable('Recording is not finalized')
        st = journal.path.stat()
        return {'generation': self.store.gen.get(id), 'size': st.st_size,
                'inode': st.st_ino, 'device': st.st_dev, 'mtime_ns': st.st_mtime_ns,
                'raw_bytes': journal.next_offset, 'records': journal.count}

    def _check(self, id, source, epoch, authorize=None):
        if authorize: authorize()
        with self.store.lock, self.lock:
            if self.epochs.get(id, 0) != epoch or self._source(id) != source:
                raise PlaybackUnavailable('Recording changed during audio processing')

    def _read(self, path, name, limit):
        with path.open('rb') as source:
            encrypted = source.read(limit + 37)
        if len(encrypted) > limit + 36:
            raise CorruptVault('Cached audio object exceeds its bound')
        return self.vault.unseal(name, encrypted)

    def _write(self, path, name, data):
        encrypted = self.vault.seal(name, data)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as output:
            output.write(encrypted); output.flush(); os.fsync(output.fileno())

    def _manifest(self, id):
        value = json.loads(self._read(self._directory(id) / 'manifest.box', self._name(id, 'manifest'), MAX_MANIFEST))
        if (not isinstance(value, dict) or value.get('version') != 1 or value.get('decoder_version') != DECODER_VERSION
                or value.get('format') != 'pcm-s16le-16000-mono'
                or not re.fullmatch('[0-9a-f]{32}', value.get('build', ''))
                or not re.fullmatch('[0-9a-f]{64}', value.get('raw_sha256', ''))
                or not isinstance(value.get('chunks'), list) or not 0 < len(value['chunks']) <= MAX_CHUNKS):
            raise CorruptVault('Invalid cached audio manifest')
        offset = 0
        for index, chunk in enumerate(value['chunks']):
            if (not isinstance(chunk, dict) or chunk.get('offset') != offset or type(chunk.get('samples')) is not int
                    or not 0 < chunk['samples'] <= WINDOW_SAMPLES
                    or (index < len(value['chunks']) - 1 and chunk['samples'] != WINDOW_SAMPLES)
                    or not re.fullmatch('[0-9a-f]{64}', chunk.get('sha256', ''))):
                raise CorruptVault('Invalid cached audio chunk manifest')
            offset += chunk['samples']
        if offset != value.get('total_samples') or not value.get('info', {}).get('decoded_frames'):
            raise CorruptVault('Invalid cached audio duration')
        return value

    def ready(self, id):
        """Return committed metadata or None; chunk integrity is checked on use."""
        with self.store.lock, self.lock:
            try:
                manifest = self._manifest(id)
                if manifest['source'] != self._source(id): return None
                return dict(manifest, epoch=self.epochs.get(id, 0))
            except (OSError, ValueError, KeyError, TypeError, CorruptVault):
                return None

    def _raw(self, id, source, epoch, digest, authorize):
        """Bounded read of immutable records, never the whole journal.audio()."""
        path = self.vault.path('audio/' + id)
        offset = index = 0
        final = False
        with path.open('rb') as stream:
            while header := stream.read(4):
                self._check(id, source, epoch, authorize)
                if final or len(header) != 4:
                    raise CorruptVault('Invalid finalized audio framing')
                length = struct.unpack('>I', header)[0]
                if not 36 <= length <= MAX_RECORD:
                    raise CorruptVault('Invalid encrypted audio length')
                body = stream.read(length)
                if len(body) != length:
                    raise CorruptVault('Incomplete encrypted audio record')
                value = json.loads(self.vault.unseal(f'audio/{id}/{index}', body))
                if value['offset'] != offset:
                    raise CorruptVault('Invalid encrypted audio ordering')
                for frame in value['frames']:
                    block = base64.b64decode(frame['data'], validate=True)
                    digest.update(block); offset += len(block)
                    yield block
                final = value['final']; index += 1
        self._check(id, source, epoch, authorize)
        if not final or offset != source['raw_bytes'] or index != source['records']:
            raise CorruptVault('Incomplete finalized audio')

    def _chunk(self, id, manifest, index):
        item = manifest['chunks'][index]
        name = f"{manifest['build']}/{index}"
        raw = self._read(self._directory(id) / manifest['build'] / f'{index}.box',
                         self._name(id, name), WINDOW_SAMPLES * 2)
        if len(raw) != item['samples'] * 2 or hashlib.sha256(raw).hexdigest() != item['sha256']:
            raise CorruptVault('Cached audio chunk failed verification')
        return raw

    def ensure(self, id, authorize=None, *, verify=True):
        """Build/verify cache synchronously. Run on a worker, never an event loop."""
        with self.lock:
            builder = self.builders.setdefault(id, threading.Lock())
        with builder:
            manifest = self.ready(id)
            if manifest:
                if not verify:
                    self._check(id, manifest['source'], manifest['epoch'], authorize)
                    return manifest
                try:
                    for _ in self.iter_pcm(id, manifest, authorize): pass
                    return manifest
                except (OSError, CorruptVault):
                    # Raw is untouched; replace only after a complete rebuild.
                    pass
            with self.store.lock, self.lock:
                source = self._source(id); epoch = self.epochs.get(id, 0)
                directory = self._directory(id)
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                build = secrets.token_hex(16)
                staging = directory / build
                staging.mkdir(mode=0o700)
            committed = False
            temporary = directory / (build + '.manifest.tmp')
            try:
                digest = hashlib.sha256()
                check = lambda: self._check(id, source, epoch, authorize)
                decoder = PCMStream(self._raw(id, source, epoch, digest, authorize), check)
                chunks = []
                for window in decoder:
                    if len(chunks) >= MAX_CHUNKS:
                        raise PlaybackUnavailable('Recording exceeds the playback cache limit')
                    check()
                    index = len(chunks)
                    self._write(staging / f'{index}.box', self._name(id, f'{build}/{index}'), window.data)
                    chunks.append({'offset': window.sample_offset, 'samples': len(window.data) // 2,
                                   'sha256': hashlib.sha256(window.data).hexdigest()})
                fsync_dir(staging)
                manifest = {'version': 1, 'decoder_version': DECODER_VERSION,
                            'format': 'pcm-s16le-16000-mono', 'build': build,
                            'source': source, 'raw_sha256': digest.hexdigest(),
                            'total_samples': decoder.info['total_samples'],
                            'chunks': chunks, 'info': decoder.info}
                data = json.dumps(manifest, separators=(',', ':')).encode()
                if len(data) > MAX_MANIFEST: raise PlaybackUnavailable('Audio manifest exceeds its bound')
                self._write(temporary, self._name(id, 'manifest'), data)
                check()
                with self.store.lock, self.lock:
                    self._check(id, source, epoch)
                    os.replace(temporary, directory / 'manifest.box'); fsync_dir(directory)
                    committed = True
                    # Purge orphaned partial builds and prior decoder generations.
                    for child in directory.iterdir():
                        if child.name not in (build, 'manifest.box'):
                            if child.is_dir(): shutil.rmtree(child)
                            else: child.unlink(missing_ok=True)
                return dict(manifest, epoch=epoch)
            finally:
                temporary.unlink(missing_ok=True)
                if not committed: shutil.rmtree(staging, ignore_errors=True)

    def iter_pcm(self, id, manifest, authorize=None):
        for index, item in enumerate(manifest['chunks']):
            self._check(id, manifest['source'], manifest['epoch'], authorize)
            raw = self._chunk(id, manifest, index)
            self._check(id, manifest['source'], manifest['epoch'], authorize)
            yield PCMWindow(item['offset'], raw)
        self._check(id, manifest['source'], manifest['epoch'], authorize)

    def invalidate(self, id):
        """Fence in-progress builders/readers, then purge this derived recording."""
        with self.store.lock, self.lock:
            self.epochs[id] = self.epochs.get(id, 0) + 1
            shutil.rmtree(self._directory(id), ignore_errors=True)
            fsync_dir(self.root)

    def wav_response(self, id, range_header=None, authorize=None):
        manifest = self.ensure(id, authorize, verify=False)
        pcm_bytes = manifest['total_samples'] * 2
        if pcm_bytes > 0xffffffff - 36:
            raise PlaybackUnavailable('Recording exceeds the WAV size limit')
        header = struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', pcm_bytes + 36, b'WAVE',
                             b'fmt ', 16, 1, 1, SAMPLE_RATE, SAMPLE_RATE * 2, 2, 16, b'data', pcm_bytes)
        total = 44 + pcm_bytes
        start, end, status = 0, total - 1, 200
        headers = {'Content-Type': 'audio/wav', 'Accept-Ranges': 'bytes',
                   'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
        if range_header is not None:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', range_header) if isinstance(range_header, str) and len(range_header) <= 128 else None
            if match and any(match.groups()):
                a, b = match.groups()
                if a: start, end = int(a), min(int(b) if b else total - 1, total - 1)
                else: start, end = max(0, total - int(b)), total - 1
            else: start, end = total, total - 1
            if start > end or start >= total:
                headers.update({'Content-Range': f'bytes */{total}', 'Content-Length': '0'})
                return WavResponse(416, headers, 0, iter(()))
            status = 206; headers['Content-Range'] = f'bytes {start}-{end}/{total}'
        length = end - start + 1
        headers['Content-Length'] = str(length)

        def body():
            nonlocal manifest
            check = lambda: self._check(id, manifest['source'], manifest['epoch'], authorize)
            check()
            if start < 44: yield header[start:min(end + 1, 44)]
            if end >= 44:
                low, high = max(0, start - 44), end - 44 + 1
                first, last = low // (WINDOW_SAMPLES * 2), (high - 1) // (WINDOW_SAMPLES * 2)
                for index in range(first, last + 1):
                    check()
                    try: raw = self._chunk(id, manifest, index)
                    except (OSError, CorruptVault):
                        rebuilt = self.ensure(id, authorize)
                        if any(rebuilt[key] != manifest[key] for key in ('source', 'raw_sha256', 'total_samples', 'epoch')):
                            raise PlaybackUnavailable('Recording changed during cache repair')
                        manifest = rebuilt
                        raw = self._chunk(id, manifest, index)
                    offset = manifest['chunks'][index]['offset'] * 2
                    selected = memoryview(raw)[max(0, low - offset):min(len(raw), high - offset)]
                    # Bound network writes too, including checks between writes.
                    for position in range(0, len(selected), 65536):
                        check(); yield bytes(selected[position:position + 65536])
            check()
        return WavResponse(status, headers, length, body())
