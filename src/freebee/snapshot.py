"""Pin committed encrypted objects briefly; stream them after releasing app locks."""
from __future__ import annotations
import contextlib
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import stat
from .lifecycle import ReceiverLease
from .vault import Vault, keychain_key


class SnapshotDeferred(RuntimeError): pass


FIXED_LIBRARY = ('identity', 'catalog', 'search', 'episodes', 'integrations', 'shares', 'native-readers', 'native-reviewers', 'preferences', 'recall', 'backup-status')
FIXED_CONFIG = ('identity', 'runtime-auth', 'inference-keys')


def safe_path(path):
    path = Path(os.path.abspath(os.fspath(path)))
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise SnapshotDeferred('Snapshot paths must not contain symlinks')
    return path


class LimitedReader(io.RawIOBase):
    def __init__(self, file, size): self.file, self.left = file, size
    def read(self, size=-1):
        if size < 0: size = self.left
        value = self.file.read(min(size, self.left))
        if not value and self.left: raise SnapshotDeferred('Pinned snapshot was truncated')
        self.left -= len(value)
        return value


@dataclass
class Pinned:
    file: object
    size: int
    logical: str | None = None
    kind: str = 'object'
    journal: dict | None = None


class Snapshot:
    def __init__(self, files, keys, mode): self.files, self.keys, self.mode = files, keys, mode
    @property
    def size(self): return sum(item.size for item in self.files.values())
    def close(self):
        for item in self.files.values(): item.file.close()
        self.keys.clear()
    def __enter__(self): return self
    def __exit__(self, *args): self.close()


def object_names(catalog, extra=()):
    names = set(FIXED_LIBRARY) | set(extra)
    for identity in catalog.get('entries', {}):
        names.update(('audio/' + identity, 'metadata/' + identity))
    return names


def _pin(path, **fields):
    path = safe_path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode): raise SnapshotDeferred('Snapshot member is not a regular file')
        return Pinned(os.fdopen(fd, 'rb'), info.st_size, **fields)
    except BaseException:
        os.close(fd); raise


def configuration_stamp(config_path):
    paths = [safe_path(config_path)]
    paths.extend(path for path in safe_path(config_path.parent / 'config-vault').iterdir()
                 if not path.name.endswith('.box.tmp'))
    result = {}
    for path in paths:
        path = safe_path(path); value = path.stat()
        if not stat.S_ISREG(value.st_mode): raise SnapshotDeferred('Configuration member is not a regular file')
        result[str(path)] = (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)
    return result


def _capture(store, config_path, config_vault, *, mode, extra_names=()):
    files = {}
    before_config = configuration_stamp(Path(config_path))
    try:
        files['app-config.json'] = _pin(config_path, kind='config')
        public = files['app-config.json']
        if public.size > 1024 * 1024: raise SnapshotDeferred('Configuration exceeds its bound')
        values = json.loads(public.file.read()); public.file.seek(0)
        allowed = {'port','speech_model','language','summary_model','caption_chunk_seconds','inference',
                   'auth_storage','private_origin','ingress_port','recovery_mode'}
        if not isinstance(values, dict) or set(values) - allowed:
            raise SnapshotDeferred('Migrate legacy credentials before encrypted backup')
        for settings in values.get('inference', {}).values():
            if not isinstance(settings, dict) or set(settings) - {'backend','model','base_url','allow_remote','remote_since','key_env','live'}:
                raise SnapshotDeferred('Configuration credentials must use the encrypted key store')
        for prefix, vault, names in [('library/vault', store.vault, object_names(store.entries and {'entries': store.entries} or {}, extra_names)),
                                     ('config-vault', config_vault, FIXED_CONFIG)]:
            known = {vault.path(name).name: name for name in names}
            for path in safe_path(vault.root).iterdir():
                # Atomic writer scratch is never a committed object.
                if path.name.endswith('.box.tmp'): continue
                if path.name not in known or path.suffix != '.box':
                    raise SnapshotDeferred('Unknown encrypted object; register its logical name before backup')
                logical = known[path.name]
                journal = None
                if logical.startswith('audio/'):
                    identity = logical[6:]
                    current = vault.journal(identity)
                    journal = {'offset': current.next_offset, 'finalized': current.finalized, 'records': current.count}
                files[prefix + '/' + path.name] = _pin(path, logical=logical,
                        kind='journal' if journal is not None else 'object', journal=journal)
        if configuration_stamp(Path(config_path)) != before_config:
            raise SnapshotDeferred('Configuration changed during snapshot; retry')
        return Snapshot(files, {'library': store.vault.key, 'config': config_vault.key}, mode)
    except BaseException:
        for item in files.values(): item.file.close()
        raise


def capture_live(app, config_path, *, config_key=None, extra_names=(), extra_locks=()):
    """Call inside the receiver. Existing Store -> Index -> Vault lock order.

    Only immutable-object fd opens and journal-bound capture happen under locks.
    Existing transactions own serialization; this does not checkpoint/rewrite them.
    The returned Snapshot must be closed by its caller after encryption.
    """
    config_path = safe_path(config_path)
    config_root = config_path.parent / 'config-vault'
    if not config_root.is_dir(): raise SnapshotDeferred('Configuration vault is unavailable')
    key = config_key if config_key is not None else keychain_key(str(config_root.resolve()), create=False)
    if not (config_root / (__import__('hashlib').sha256(b'identity').hexdigest() + '.box')).is_file():
        raise SnapshotDeferred('Configuration vault identity is missing')
    config_vault = Vault(config_root, key)
    locks = [app.store.lock, app.index.lock]
    for name in ('episodes', 'integrations', 'recall'):
        lock = getattr(getattr(app, name, None), 'lock', None)
        if lock is not None: locks.append(lock)
    locks.extend(extra_locks); locks.extend((app.store.vault.lock, config_vault.lock))
    with contextlib.ExitStack() as stack:
        seen = set()
        for lock in locks:
            if id(lock) not in seen: stack.enter_context(lock); seen.add(id(lock))
        return _capture(app.store, config_path, config_vault, mode='cooperative', extra_names=extra_names)


def capture_stopped(data_path, config_path, *, injected_keys=None, extra_names=()):
    """Require an unowned library, pin under ReceiverLease; never stop a receiver."""
    from types import SimpleNamespace
    data_path, config_path = safe_path(data_path), safe_path(config_path)
    if not data_path.is_dir() or not config_path.is_file(): raise SnapshotDeferred('Backup source is unavailable')
    with ReceiverLease(data_path):
        roots = {'library': data_path / 'vault', 'config': config_path.parent / 'config-vault'}
        if any(not root.is_dir() for root in roots.values()): raise SnapshotDeferred('Backup vault is unavailable')
        vaults = {}
        for name, root in roots.items():
            key = injected_keys[name] if injected_keys is not None else keychain_key(str(root.resolve()), create=False)
            # Identity must already exist: read-only backup never initializes one.
            if not (root / (__import__('hashlib').sha256(b'identity').hexdigest() + '.box')).is_file():
                raise SnapshotDeferred('Backup vault identity is missing')
            vaults[name] = Vault(root, key)
        catalog = vaults['library'].read_json('catalog')
        if not isinstance(catalog, dict) or not isinstance(catalog.get('entries'), dict):
            raise SnapshotDeferred('Committed catalog is unavailable')
        store = SimpleNamespace(entries=catalog['entries'], vault=vaults['library'])
        # Load journals without AudioJournal's torn-tail recovery: the verifier
        # checks the pinned exact bounds instead of changing originals.
        for identity in store.entries:
            name = 'audio/' + identity
            if vaults['library'].exists(name) and identity not in vaults['library'].journals:
                from .vault import AudioJournal
                journal = object.__new__(AudioJournal)
                journal.vault = vaults['library']; journal.id = identity; journal.name = name
                journal.path = vaults['library'].path(name)
                journal.next_offset = 0; journal.finalized = False; journal.receipts = {}; journal.count = 0
                for value in journal.records(recover=False): journal._remember(value)
                vaults['library'].journals[identity] = journal
        return _capture(store, config_path, vaults['config'], mode='stopped', extra_names=extra_names)
