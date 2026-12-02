"""Authenticated private files and crash-safe encrypted audio, with no disk key fallback."""
from __future__ import annotations
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import struct
import subprocess
import sys
import threading
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b'FBVLT01\0'
MAX_RECORD = 2 * 1024 * 1024

class VaultError(RuntimeError): pass
class VaultLocked(VaultError): pass
class CorruptVault(VaultError): pass


def enroll_secret(value):
    """Enroll a credential fingerprint without a plaintext scanner copy."""
    from .upstream import ROOT
    from .secret_fingerprints import enroll
    enroll(ROOT, [value])


def keychain_key(identity: str, create=True) -> bytes:
    """Use the login Keychain. No key is passed in argv or persisted beside data."""
    if sys.platform != 'darwin':
        raise VaultLocked('A configured OS key provider is required on this platform')
    account = hashlib.sha256(identity.encode()).hexdigest()
    args = ['/usr/bin/security', 'find-generic-password', '-s', 'org.freebee.vault', '-a', account, '-w']
    found = subprocess.run(args, capture_output=True, timeout=20)
    if found.returncode == 0:
        try:
            key = bytes.fromhex(found.stdout.decode().strip())
            if len(key) == 32: return key
        except ValueError: pass
        raise VaultLocked('The saved vault key is invalid')
    if found.returncode != 44 or not create:
        raise VaultLocked('The login Keychain is locked or unavailable')
    key = secrets.token_bytes(32)
    command = f'add-generic-password -s org.freebee.vault -a {account} -w {key.hex()}\n'
    saved = subprocess.run(['/usr/bin/security', '-i'], input=command.encode(), capture_output=True, timeout=20)
    if saved.returncode:
        raise VaultLocked('Could not save a vault key in the login Keychain')
    # Read back before creating any vault content.
    check = subprocess.run(args, capture_output=True, timeout=20)
    if check.returncode or check.stdout.decode().strip() != key.hex():
        raise VaultLocked('Could not verify the saved vault key')
    return key


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)


class Vault:
    def __init__(self, root, key=None):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.injected = key is not None
        self.key = bytes(key) if key is not None else keychain_key(str(self.root.resolve()), create=not any(self.root.glob('*.box')))
        if len(self.key) != 32: raise ValueError('A 256-bit key is required')
        self.aes = AESGCM(self.key)
        self.lock = threading.RLock()
        self.journals = {}
        # A wrong key fails before any load/rewrite rather than looking like an empty library.
        if self.exists('identity'): self.read_json('identity')
        else: self.write_json('identity', {'version': 1})

    def path(self, name):
        return self.root / (hashlib.sha256(name.encode()).hexdigest() + '.box')

    def exists(self, name): return self.path(name).exists()

    def seal(self, name, data):
        nonce = secrets.token_bytes(12)
        return MAGIC + nonce + self.aes.encrypt(nonce, data, name.encode())

    def unseal(self, name, data):
        if not data.startswith(MAGIC) or len(data) < 36: raise CorruptVault('Invalid encrypted object')
        try: return self.aes.decrypt(data[8:20], data[20:], name.encode())
        except Exception: raise CorruptVault('Encrypted object authentication failed') from None

    def write(self, name, data):
        with self.lock:
            target = self.path(name); temporary = target.with_suffix('.box.tmp')
            encrypted = self.seal(name, data)
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                with os.fdopen(fd, 'wb') as out: out.write(encrypted); out.flush(); os.fsync(out.fileno())
                os.replace(temporary, target); fsync_dir(self.root)
            finally: temporary.unlink(missing_ok=True)

    def read(self, name):
        with self.lock: return self.unseal(name, self.path(name).read_bytes())
    def write_json(self, name, value): self.write(name, json.dumps(value, ensure_ascii=False, separators=(',',':')).encode())
    def read_json(self, name, default=None): return json.loads(self.read(name)) if self.exists(name) else default
    def delete(self, name):
        with self.lock:
            self.path(name).unlink(missing_ok=True); self.path(name).with_suffix('.box.tmp').unlink(missing_ok=True); fsync_dir(self.root)
    def journal(self, id):
        with self.lock:
            if id not in self.journals: self.journals[id] = AudioJournal(self, id)
            return self.journals[id]
    def delete_audio(self, id):
        with self.lock:
            self.journals.pop(id, None)
            self.delete('audio/'+id)


class AudioJournal:
    """Each acknowledged batch is one AEAD record and one fsync. Torn tails recover."""
    def __init__(self, vault, id):
        self.vault, self.id = vault, id
        self.name = 'audio/'+id
        self.path = vault.path(self.name)
        self.next_offset = 0; self.finalized = False; self.receipts = {}; self.count = 0
        for value in self.records(recover=True): self._remember(value)

    def records(self, recover=False):
        if not self.path.exists(): return
        with self.vault.lock, self.path.open('rb') as src:
            position = 0; index = 0
            while True:
                header = src.read(4)
                if not header: return
                if len(header) < 4:
                    if recover: self._truncate(position); return
                    raise CorruptVault('Incomplete encrypted audio header')
                length = struct.unpack('>I', header)[0]
                if not 36 <= length <= MAX_RECORD: raise CorruptVault('Invalid encrypted audio length')
                body = src.read(length)
                if len(body) != length:
                    if recover: self._truncate(position); return
                    raise CorruptVault('Incomplete encrypted audio record')
                value = json.loads(self.vault.unseal(f'{self.name}/{index}', body))
                yield value
                position += 4 + length; index += 1

    def _truncate(self, position):
        with self.path.open('r+b') as out: out.truncate(position); out.flush(); os.fsync(out.fileno())

    def _remember(self, value):
        if value['offset'] != self.next_offset: raise CorruptVault('Invalid encrypted audio ordering')
        size = sum(len(base64.b64decode(f['data'], validate=True)) for f in value['frames'])
        self.receipts[(value['offset'], value['final'])] = value['digest']
        self.next_offset += size; self.finalized = value['final']; self.count += 1

    def append(self, offset, frames, final=False):
        payload = {'offset': offset, 'frames': frames, 'final': final}
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True,separators=(',',':')).encode()).hexdigest()
        with self.vault.lock:
            if (offset, final) in self.receipts:
                if self.receipts[(offset, final)] != digest: raise ValueError('offset_conflict')
                with self.path.open('ab') as out:out.flush();os.fsync(out.fileno())
                fsync_dir(self.vault.root)
                return False
            if offset != self.next_offset or self.finalized: raise ValueError('offset_conflict')
            value = dict(payload, digest=digest)
            encrypted = self.vault.seal(f'{self.name}/{self.count}', json.dumps(value,separators=(',',':')).encode())
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                with os.fdopen(fd,'ab') as out:
                    out.write(struct.pack('>I',len(encrypted))+encrypted);out.flush();os.fsync(out.fileno())
                fsync_dir(self.vault.root)
            except OSError:
                self.next_offset=0;self.finalized=False;self.receipts={};self.count=0
                for recovered in self.records(recover=True):self._remember(recovered)
                raise
            self._remember(value)
            return True

    def audio(self):
        return b''.join(base64.b64decode(f['data']) for value in self.records() for f in value['frames'])
