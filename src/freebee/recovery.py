"""Independent age recovery: encrypted snapshots, verified new-directory restore.

The outer archive and the separate key capsule are age encrypted. Vault keys go
only through process memory and age stdin; subprocess diagnostics are suppressed.
"""
from __future__ import annotations
import base64
import contextlib
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile

from .snapshot import LimitedReader, SnapshotDeferred, safe_path, object_names, FIXED_CONFIG
from .vault import Vault, CorruptVault, AudioJournal, fsync_dir

FORMAT = 'bee-vault-backup-v2'
MAX_MANIFEST = 16 * 1024 * 1024
MAX_OBJECT = 256 * 1024 * 1024
MAX_ARCHIVE = 500 * 1024**3
ID = re.compile(r'\d{8}T\d{6}-[a-f0-9]{8}')


class RecoveryError(RuntimeError): pass


def require(condition, message):
    if not condition: raise RecoveryError(message)


def now(): return datetime.now(timezone.utc).isoformat()


def sha(path):
    digest = hashlib.sha256()
    with safe_path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''): digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    path = Path(path); temporary = path.with_name(path.name + '.tmp-' + secrets.token_hex(4))
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'w') as output:
            json.dump(value, output, sort_keys=True); output.flush(); os.fsync(output.fileno())
        os.replace(temporary, path); fsync_dir(path.parent)
    finally: temporary.unlink(missing_ok=True)


def age_bytes(args, data, age='age'):
    try:
        result = subprocess.run([age, *map(str, args)], input=data, capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError): raise RecoveryError('Age operation unavailable') from None
    require(result.returncode == 0, 'Age operation failed; diagnostic output suppressed')
    return result.stdout


def identity_recipients(path):
    # Compare public identities, not file paths or comments, before claiming
    # independent local recovery. SSH private keys never leave their host.
    for command in (['age-keygen', '-y', str(path)], ['ssh-keygen', '-y', '-f', str(path)]):
        try:
            result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        except (OSError, subprocess.SubprocessError): continue
        if result.returncode == 0 and result.stdout.strip():
            return set(result.stdout.decode().splitlines())
    raise RecoveryError('Recovery identity public key could not be verified')


class StoragePolicy:
    """Explicit namespace/volume identity and capacity guard; no unrelated pruning."""
    def __init__(self, root, volume, volume_uuid=None, *, quota_bytes=500 * 1024**3,
                 reserve_bytes=200 * 1024**3, volume_check=None, quota_root=None):
        self.root, self.volume = safe_path(root), safe_path(volume)
        self.volume_uuid, self.quota_bytes, self.reserve_bytes = volume_uuid, quota_bytes, reserve_bytes
        self.quota_root = safe_path(quota_root) if quota_root is not None else self.root
        require(self.root.is_relative_to(self.quota_root) and self.quota_root.is_relative_to(self.volume), 'Quota accounting must stay within the selected volume')
        self.volume_check = volume_check
        require(self.root != self.volume and self.root.is_relative_to(self.volume), 'Namespace must be inside the selected volume')
        require(quota_bytes > 0 and reserve_bytes >= 0, 'Invalid backup capacity policy')

    def check(self, amount=0):
        if self.volume_check: self.volume_check()
        else:
            require(self.volume.is_mount() and bool(self.volume_uuid), 'Selected backup volume is unavailable')
            import plistlib
            try:
                result = subprocess.run(['/usr/sbin/diskutil', 'info', '-plist', str(self.volume)], capture_output=True, timeout=15)
                info = plistlib.loads(result.stdout) if not result.returncode else {}
            except Exception: raise RecoveryError('Backup volume identity could not be checked') from None
            require(info.get('VolumeUUID') == self.volume_uuid, 'Backup volume identity changed')
        require(self.volume.is_dir(), 'Backup disk is missing')
        safe_path(self.root)
        used = 0
        if self.root.exists():
            for path in self.root.rglob('*'):
                require(not path.is_symlink(), 'Backup namespace contains a symlink')
        if self.quota_root.exists():
            for path in self.quota_root.rglob('*'):
                if path.is_file() and not path.is_symlink(): used += path.stat().st_size
        require(used + amount <= self.quota_bytes, 'Bee namespace capacity exceeded; nothing pruned')
        require(shutil.disk_usage(self.volume).free - amount >= self.reserve_bytes, 'Backup free-space reserve would be crossed')

    @contextlib.contextmanager
    def locked(self, amount=0):
        self.check(amount)
        marker = self.root / '.bee-backup-v2.json'
        if self.root.exists() and any(self.root.iterdir()):
            require(marker.is_file() and json.loads(marker.read_text()).get('format') == FORMAT, 'Unrecognized Bee backup namespace')
        require(self.root.parent.is_dir(), 'Backup namespace parent is missing')
        self.root.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(self.root / '.backup.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise SnapshotDeferred('Another Bee backup owns this namespace') from None
            self.check(amount)
            if not marker.exists(): write_json(marker, {'format': FORMAT})
            for name in ('incoming', 'snapshots'): (self.root / name).mkdir(mode=0o700, exist_ok=True)
            yield
        finally: os.close(fd)


class HashReader(LimitedReader):
    def __init__(self, file, size): super().__init__(file, size); self.digest = hashlib.sha256()
    def read(self, size=-1):
        value = super().read(size); self.digest.update(value); return value


def _tar_bytes(archive, name, data):
    member = tarfile.TarInfo(name); member.size = len(data); member.mode = 0o600
    archive.addfile(member, io.BytesIO(data))


def _archive(snapshot, target, capsule, snapshot_id, recipients, age, source_commit):
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    process = None
    try:
        with os.fdopen(fd, 'wb') as output:
            process = subprocess.Popen([age, '-e', '-R', str(recipients)], stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL)
            files = {}; objects = {}
            with tarfile.open(fileobj=process.stdin, mode='w|gz') as archive:
                for name, item in sorted(snapshot.files.items()):
                    item.file.seek(0); source = HashReader(item.file, item.size)
                    member = tarfile.TarInfo(name); member.size = item.size; member.mode = 0o600
                    archive.addfile(member, source)
                    require(source.left == 0, 'Pinned snapshot was incomplete')
                    files[name] = source.digest.hexdigest()
                    objects[name] = {'logical': item.logical, 'kind': item.kind, 'size': item.size, 'journal': item.journal}
                _tar_bytes(archive, 'keys.age', capsule)
                manifest = {'format': FORMAT, 'snapshot': snapshot_id, 'created_at': now(), 'files': files,
                            'objects': objects, 'mode': snapshot.mode, 'source_commit': source_commit,
                            'excluded': ['playback-cache', 'models', 'phone-outbox', 'device-provisioning'],
                            'authority': 'restore-disabled-until-owner-reestablishment'}
                payload = json.dumps(manifest, sort_keys=True).encode()
                require(len(payload) <= MAX_MANIFEST, 'Snapshot inventory exceeds its bound')
                _tar_bytes(archive, 'manifest.json', payload)
            process.stdin.close()
            require(process.wait(timeout=1800) == 0, 'Payload encryption failed')
            output.flush(); os.fsync(output.fileno())
            # Match fleet backup's durable external-disk write where supported.
            if hasattr(fcntl, 'F_FULLFSYNC'): fcntl.fcntl(output, fcntl.F_FULLFSYNC)
        return manifest
    finally:
        if process is not None and process.poll() is None:
            process.kill(); process.wait()


def _extract(payload, identity, target, age):
    process = subprocess.Popen([age, '-d', '-i', str(identity), str(payload)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    names = set(); total = 0
    try:
        with tarfile.open(fileobj=process.stdout, mode='r|*') as archive:
            for member in archive:
                name = member.name
                require(member.isfile() and name not in names and not Path(name).is_absolute()
                        and '..' not in Path(name).parts, 'Unsafe recovery archive member')
                require(name in ('manifest.json', 'keys.age', 'app-config.json') or bool(re.fullmatch(r'(library/vault|config-vault)/[0-9a-f]{64}\.box', name)), 'Unexpected recovery archive member')
                require(member.size >= 0, 'Invalid recovery member length')
                names.add(name); total += member.size
                require(total <= MAX_ARCHIVE and len(names) <= 200000, 'Recovery archive exceeds its bound')
                if name in ('manifest.json', 'keys.age', 'app-config.json'):
                    require(member.size <= MAX_MANIFEST, 'Recovery metadata exceeds its bound')
                require(shutil.disk_usage(target).free >= member.size + 16 * 1024**2, 'Insufficient recovery scratch space')
                path = target / name; path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, 'wb') as out:
                    source = archive.extractfile(member)
                    shutil.copyfileobj(source, out, 1024 * 1024); out.flush(); os.fsync(out.fileno())
        # Drain any tar padding to let age authenticate the complete ciphertext.
        while process.stdout.read(65536): pass
        require(process.wait(timeout=120) == 0, 'Payload decryption or authentication failed')
        return names
    except (tarfile.TarError, EOFError): raise RecoveryError('Invalid encrypted recovery archive') from None
    finally:
        process.stdout.close()
        if process.poll() is None: process.kill(); process.wait()


def _open_vault(root, key):
    root = safe_path(root)
    identity = root / (hashlib.sha256(b'identity').hexdigest() + '.box')
    require(identity.is_file(), 'Recovered vault identity is missing')
    return Vault(root, key)


def _history_valid(history):
    from .history import digest
    require(isinstance(history, dict) and history.get('version') == 1
            and isinstance(history.get('snapshots'), dict) and isinstance(history.get('references'), dict), 'Invalid historical envelope')
    referenced = set()
    for identity, refs in history['references'].items():
        require(isinstance(refs, list) and len(refs) == len(set(refs)), 'Invalid historical references')
        for reference in refs:
            item = history['snapshots'].get(reference)
            require(isinstance(item, dict) and item.get('recording_id') == identity
                    and item.get('version_id') == reference, 'Missing historical payload')
            require(digest(item.get('payload')) == item.get('payload_digest'), 'Historical payload digest mismatch')
            referenced.add(reference)
    require(referenced == set(history['snapshots']), 'Unreferenced historical payload')


def _validate(target, identity, age, names):
    manifest = json.loads((target / 'manifest.json').read_text())
    require(manifest.get('format') in (FORMAT, 'bee-vault-backup-v1'), 'Unsupported Bee recovery format')
    require(set(manifest['files']) | {'manifest.json', 'keys.age'} == names, 'Recovery inventory differs')
    for name, expected in manifest['files'].items(): require(sha(target / name) == expected, 'Recovered object hash mismatch')
    keybytes = age_bytes(['-d', '-i', identity], (target / 'keys.age').read_bytes(), age)
    values = json.loads(keybytes)
    require(set(values) == {'library', 'config'}, 'Invalid recovery key capsule')
    keys = {name: base64.b64decode(value, validate=True) for name, value in values.items()}
    require(all(len(value) == 32 for value in keys.values()), 'Invalid recovery key length')
    library = _open_vault(target / 'library/vault', keys['library'])
    config = _open_vault(target / 'config-vault', keys['config'])
    catalog = library.read_json('catalog')
    require(isinstance(catalog, dict) and isinstance(catalog.get('entries'), dict), 'Invalid recovered catalog')
    expected_names = {'library/vault/' + library.path(name).name: name for name in object_names(catalog)}
    expected_names.update({'config-vault/' + config.path(name).name: name for name in FIXED_CONFIG})
    objects = manifest.get('objects', {})
    journals = 0
    for path in sorted(names - {'manifest.json', 'keys.age', 'app-config.json'}):
        item = objects.get(path, {})
        logical = item.get('logical') or expected_names.get(path)
        require(isinstance(logical, str) and len(logical) <= 512, 'Unregistered recovered object')
        vault = library if path.startswith('library/') else config
        require(vault.path(logical).name == Path(path).name, 'Recovered object identity mismatch')
        if logical.startswith('audio/'):
            journal = object.__new__(AudioJournal)
            journal.vault = vault; journal.id = logical[6:]; journal.name = logical; journal.path = vault.path(logical)
            journal.next_offset = 0; journal.finalized = False; journal.receipts = {}; journal.count = 0
            for record in journal.records(recover=False):
                require(not journal.finalized, 'Audio exists after finalized journal')
                journal._remember(record)
            entry = catalog['entries'].get(journal.id)
            require(entry is not None, 'Recovered journal has no source entry')
            require(not entry.get('audio_expired'), 'Expired audio cleanup is incomplete; retry snapshot')
            require(journal.next_offset >= entry.get('durable_offset', 0), 'Recovered acknowledged audio is missing')
            require(not entry.get('durable_finalized') or journal.finalized, 'Recovered finality is missing')
            if item.get('journal'):
                require(item['journal'] == {'offset': journal.next_offset, 'records': journal.count, 'finalized': journal.finalized}, 'Captured journal bounds differ')
            journals += 1
        else:
            require(vault.path(logical).stat().st_size <= MAX_OBJECT, 'Recovered metadata object exceeds its bound')
            raw = vault.read(logical)
            if logical in ('catalog', 'episodes', 'integrations', 'recall'):
                document = json.loads(raw)
                if 'history' in document: _history_valid(document['history'])
            if logical == 'search':
                connection = sqlite3.connect(':memory:')
                try:
                    connection.deserialize(raw)
                    require(connection.execute('PRAGMA quick_check').fetchone()[0] == 'ok', 'Recovered search database failed validation')
                    if connection.execute("SELECT 1 FROM sqlite_master WHERE name='owner_history'").fetchone():
                        saved = connection.execute('SELECT document FROM owner_history WHERE id=1').fetchone()
                        if saved: _history_valid(json.loads(saved[0]))
                finally: connection.close()
    for identity, entry in catalog['entries'].items():
        if not entry.get('audio_expired') and entry.get('durable_offset', 0):
            require(library.exists('audio/' + identity), 'Retained original audio is missing')
    require(config.exists('runtime-auth'), 'Recovered authentication object is missing')
    return manifest, keys, {'entries_verified': len(catalog['entries']), 'audio_journals_authenticated': journals,
                            'objects_authenticated': len(names) - 3, 'all_file_hashes_match': True}


@contextlib.contextmanager
def verified_tree(payload, identity, expected_sha256, *, age='age', parent=None):
    payload, identity = safe_path(payload), safe_path(identity)
    require(bool(re.fullmatch('[0-9a-f]{64}', expected_sha256 or '')), 'An independently retained ciphertext hash is required')
    require(sha(payload) == expected_sha256, 'Recovery ciphertext hash differs from receipt')
    with tempfile.TemporaryDirectory(prefix='.bee-verify-', dir=parent) as temporary:
        target = Path(temporary).resolve(); target.chmod(0o700)
        names = _extract(payload, identity, target, age)
        manifest, keys, details = _validate(target, identity, age, names)
        try: yield target, manifest, keys, details
        finally: keys.clear()


def verify(payload, identity, expected_sha256, *, age='age'):
    with verified_tree(payload, identity, expected_sha256, age=age) as (_, manifest, _, details):
        return dict(details, format=manifest['format'], snapshot=manifest['snapshot'], ciphertext_sha256=expected_sha256)


def create(snapshot, destination_root, recipients_path, identity_path, *, storage_policy,
           recovery_identity=None, independent_verify=None, age='age', source_commit=None, prune=False, pins=(), active_run=False,
           receipt_directory=None, receipt_sink=None):
    """Create + locally verify + independently verify keys before publication/prune."""
    require(Path(destination_root).absolute() == storage_policy.root, 'Destination does not match storage policy')
    require(recovery_identity is not None or independent_verify is not None, 'Independent recovery key verification is required')
    require(receipt_directory is not None, 'An independent local receipt directory is required')
    receipt_directory = safe_path(receipt_directory)
    require(not receipt_directory.is_relative_to(storage_policy.volume), 'Receipts must be retained outside the backup volume')
    require(receipt_directory.parent.is_dir(), 'Receipt directory parent is missing')
    if recovery_identity is not None:
        require(not identity_recipients(safe_path(recovery_identity)) & identity_recipients(safe_path(identity_path)), 'Recovery identity must be independent')
    recipients_path, identity_path = safe_path(recipients_path), safe_path(identity_path)
    run = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S-') + secrets.token_hex(4)
    with storage_policy.locked(snapshot.size * 3 + 32 * 1024**2):
        incoming = storage_policy.root / 'incoming' / run; incoming.mkdir(mode=0o700)
        try:
            plaintext = json.dumps({k: base64.b64encode(v).decode() for k, v in snapshot.keys.items()}, sort_keys=True).encode()
            capsule = age_bytes(['-e', '-R', recipients_path], plaintext, age)
            require(age_bytes(['-d', '-i', identity_path], capsule, age) == plaintext, 'Key capsule verification failed')
            recovered = (independent_verify(capsule) if independent_verify is not None else
                         hashlib.sha256(age_bytes(['-d', '-i', recovery_identity], capsule, age)).hexdigest())
            require(recovered == hashlib.sha256(plaintext).hexdigest(), 'Independent recovery identity verification failed')
            payload = incoming / 'payload.tar.age'
            manifest = _archive(snapshot, payload, capsule, run, recipients_path, age, source_commit)
            digest = sha(payload)
            report = verify(payload, identity_path, digest, age=age)
            receipt = {'format': FORMAT, 'snapshot': run, 'created_at': manifest['created_at'],
                       'ciphertext_sha256': digest, 'ciphertext_bytes': payload.stat().st_size,
                       'verified': True, 'independent_keys_verified': True, 'details': report}
            write_json(incoming / 'receipt.json', receipt); fsync_dir(incoming)
            storage_policy.check()
            destination = storage_policy.root / 'snapshots' / run
            os.rename(incoming, destination); fsync_dir(destination.parent)
            # Verify bytes again through their promoted destination before current/prune.
            require(sha(destination / 'payload.tar.age') == digest, 'Promoted payload differs')
            receipt_directory.mkdir(mode=0o700, exist_ok=True)
            write_json(receipt_directory / (run + '.json'), receipt)
            if receipt_sink is not None:
                require(receipt_sink(dict(receipt)) is True, 'Independent receipt verification failed')
            write_json(storage_policy.root / 'latest.json', {'snapshot': run, 'ciphertext_sha256': digest})
            if prune and not active_run:
                from .backup_schedule import prune_verified
                receipt['pruned'] = prune_verified(storage_policy.root, run, pins=pins, receipt_directory=receipt_directory)
            return receipt
        except BaseException:
            # Failed encrypted material is retained separately for owner inspection;
            # it never advances latest or causes any pruning.
            raise


def _sanitize(target, keys):
    library = _open_vault(target / 'library/vault', keys['library'])
    config = _open_vault(target / 'config-vault', keys['config'])
    catalog = library.read_json('catalog'); catalog['generations'] = {id: value + 1 for id, value in catalog.get('generations', {}).items()}
    for entry in catalog['entries'].values():
        entry['inference_permissions'] = {}; entry['authority_epoch'] = secrets.token_hex(16); entry['source_epoch'] = secrets.token_hex(16)
        entry['recovery_review_required'] = True
        if entry.get('status') in ('recording', 'queued', 'transcribing', 'summarizing', 'diarizing'):
            entry['status'] = 'done'; entry['recovery_incomplete'] = not entry.get('durable_finalized', False)
        for field in ('device', 'device_id', 'ingest_principal', 'ingest_final_pending'): entry.pop(field, None)
        from .storage import revision
        entry['revision'] = revision(entry)
    library.write_json('catalog', catalog)
    library.write_json('shares', {})
    if library.exists('native-readers'):
        library.write_json('native-readers', {'version':1,'readers':{}})
    if library.exists('native-reviewers'):
        library.write_json('native-reviewers', {'version':1,'reviewers':{},'operations':{}})
    if library.exists('integrations'):
        data = library.read_json('integrations'); data['operations'] = {}; data['previews'] = {}
        data['recovery_review_required'] = True
        library.write_json('integrations', data)
    if library.exists('episodes'):
        data = library.read_json('episodes')
        for document in data.get('records', {}).values():
            document['metadata_epoch'] = secrets.token_hex(16); document['recovery_review_required'] = True
            from .episodes import _revision
            document['revision'] = _revision(document)
        library.write_json('episodes', data)
    if library.exists('backup-status'):
        previous = library.read_json('backup-status')
        library.write_json('backup-status', {'recovery_mode': True, 'jobs': {}, 'last_result': 'restored',
                                             'recovery_archive': previous})
    if library.exists('recall'):
        data = library.read_json('recall')
        data['recovery_archive'] = {key: data.get(key, {}) for key in ('jobs', 'answers', 'quality_gates')}
        data.update(jobs={}, answers={}, quality_gates={})
        library.write_json('recall', data)
    if library.exists('search'):
        db = sqlite3.connect(':memory:')
        try:
            db.deserialize(library.read('search'))
            columns = {row[1] for row in db.execute('PRAGMA table_info(tasks)')}
            if 'approved' in columns: db.execute('UPDATE tasks SET approved=0')
            if 'task_epoch' in columns: db.execute('UPDATE tasks SET task_epoch=?', (secrets.token_hex(16),))
            db.commit(); library.write('search', db.serialize())
        finally: db.close()
    # No old credential authenticates a recovered receiver. Enrollment is separate
    # from leaving recovery mode and does not itself start any service.
    config.write_json('runtime-auth', {key: secrets.token_hex(32) for key in ('token', 'collector_token', 'browser_cookie')})
    config.write_json('inference-keys', {})
    public = json.loads((target / 'app-config.json').read_text())
    public = {key: value for key, value in public.items() if key in ('port', 'language', 'speech_model', 'summary_model', 'caption_chunk_seconds')}
    public.update(recovery_mode=True, inference={}, auth_storage='os-keychain-vault')
    write_json(target / 'app-config.json', public)


def restore(payload, identity, expected_sha256, output, *, age='age'):
    """Only a NEW private directory; verify before sanitizing/publishing recovery."""
    output = safe_path(output)
    require(not output.exists() and output.parent.is_dir(), 'Restore requires a new directory with an existing parent')
    with verified_tree(payload, identity, expected_sha256, age=age, parent=output.parent) as (tree, manifest, keys, details):
        _sanitize(tree, keys)
        write_json(tree / 'RECOVERY.json', {'format': FORMAT, 'snapshot': manifest['snapshot'], 'ciphertext_sha256': expected_sha256,
                   'recovery_mode': True, 'enrolled': False, 'verified': details,
                   'source_manifest_preserved': True, 'restored_at': now(),
                   'restored_files': {str(path.relative_to(tree)): sha(path) for path in tree.rglob('*') if path.is_file()}})
        # A collision is never overwritten, including a directory created mid-restore.
        require(not output.exists(), 'Restore destination appeared during verification')
        output.mkdir(mode=0o700)
        write_json(output / 'INCOMPLETE.json', {'incomplete': True})
        try:
            for child in tree.iterdir(): shutil.move(str(child), output / child.name)
            fsync_dir(output)
            (output / 'INCOMPLETE.json').unlink(); fsync_dir(output); fsync_dir(output.parent)
        except BaseException:
            # Keep a clearly incomplete, private directory; never enroll or serve it.
            write_json(output / 'INCOMPLETE.json', {'incomplete': True})
            raise
    return {'output': str(output), 'config_path': str(output / 'app-config.json'),
            'data_path': str(output / 'library'), 'recovery_mode': True, **details}


def _enroll_key(identity, key):
    account = hashlib.sha256(identity.encode()).hexdigest()
    found = subprocess.run(['/usr/bin/security', 'find-generic-password', '-s', 'org.freebee.vault', '-a', account, '-w'], capture_output=True, timeout=20)
    if found.returncode == 0:
        require(found.stdout.decode().strip() == key.hex(), 'A different Keychain key already exists for this recovery path')
        return
    require(found.returncode == 44, 'Recovery Keychain is locked or unavailable')
    command = f'add-generic-password -s org.freebee.vault -a {account} -w {key.hex()}\n'
    saved = subprocess.run(['/usr/bin/security', '-i'], input=command.encode(), capture_output=True, timeout=20)
    require(saved.returncode == 0, 'Recovery key enrollment failed')
    check = subprocess.run(['/usr/bin/security', 'find-generic-password', '-s', 'org.freebee.vault', '-a', account, '-w'], capture_output=True, timeout=20)
    require(check.returncode == 0 and check.stdout.decode().strip() == key.hex(), 'Recovery key enrollment could not be verified')


def enroll(output, identity, *, age='age', key_enroller=None):
    output, identity = safe_path(output), safe_path(identity)
    require(not (output / 'INCOMPLETE.json').exists(), 'Incomplete recovery cannot be enrolled')
    report = json.loads((output / 'RECOVERY.json').read_text())
    require(report.get('recovery_mode') is True and report.get('verified', {}).get('all_file_hashes_match'), 'Recovery was not verified')
    require(isinstance(report.get('restored_files'), dict) and report['restored_files'], 'Recovery inventory is missing')
    for name, expected in report['restored_files'].items():
        require(not Path(name).is_absolute() and '..' not in Path(name).parts, 'Invalid recovery inventory path')
        path = safe_path(output / name)
        require(path.is_file() and sha(path) == expected, 'Recovered file is missing or changed before enrollment')
    require(json.loads((output / 'app-config.json').read_text()).get('recovery_mode') is True, 'Recovery mode must remain enabled during enrollment')
    values = json.loads(age_bytes(['-d', '-i', identity], (output / 'keys.age').read_bytes(), age))
    require(set(values) == {'library', 'config'}, 'Invalid recovery key capsule')
    keys = {name: base64.b64decode(value, validate=True) for name, value in values.items()}
    manifest = json.loads((output / 'manifest.json').read_text())
    require(set(manifest['files']) | {'manifest.json', 'keys.age'} <= set(report['restored_files']), 'Recovery inventory omits an original')
    registrations = []
    # Authenticate all current objects and journals before enrolling either key.
    for name, relative in [('library', 'library/vault'), ('config', 'config-vault')]:
        vault = _open_vault(output / relative, keys[name])
        catalog = vault.read_json('catalog') if name == 'library' else {}
        names = set(object_names(catalog)) if name == 'library' else set(FIXED_CONFIG)
        for path, item in manifest.get('objects', {}).items():
            if path.startswith(relative + '/') and item.get('logical'): names.add(item['logical'])
        known = {vault.path(logical).name: logical for logical in names}
        for path in vault.root.iterdir():
            require(path.name in known and path.is_file() and not path.is_symlink(), 'Unregistered recovered object')
            logical = known[path.name]
            if logical.startswith('audio/'):
                journal = object.__new__(AudioJournal)
                journal.vault = vault; journal.id = logical[6:]; journal.name = logical; journal.path = path
                journal.next_offset = 0; journal.finalized = False; journal.receipts = {}; journal.count = 0
                for record in journal.records(recover=False):
                    require(not journal.finalized, 'Recovered audio follows finality')
                    journal._remember(record)
                entry = catalog['entries'].get(journal.id)
                require(entry is not None and journal.next_offset >= entry.get('durable_offset', 0), 'Recovered original audio is incomplete')
                require(not entry.get('durable_finalized') or journal.finalized, 'Recovered audio finality is missing')
            else:
                require(path.stat().st_size <= MAX_OBJECT, 'Recovered metadata object exceeds its bound')
                vault.read(logical)
        registrations.append((str((output / relative).resolve()), keys[name]))
    enroll_key = key_enroller or _enroll_key
    for path, key in registrations: enroll_key(path, key)
    report['enrolled'] = True; report['enrolled_at'] = now(); write_json(output / 'RECOVERY.json', report)
    return {'enrolled': True, 'recovery_mode': True, 'services_started': False}
