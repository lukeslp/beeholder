"""Explicit private Android candidates, frozen before SDK checks or installation.

This module never imports runtime configuration, opens a vault or selects a phone.
Device access is confined to the explicit check/install functions.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from . import adb_target

FORMAT = 'freebee-android-artifacts-1'
MAX_JSON = 1024 * 1024
MAX_APK = 512 * 1024 * 1024
PACKAGES = {'collector': 'io.github.pablocollantes.releasethebee',
            'gadget': 'com.lukesteuber.gadgetwatch'}
HEX = re.compile(r'[0-9a-f]{64}')
COMMIT = re.compile(r'[0-9a-f]{40}')
CANDIDATE_FIELDS = {'path', 'sha256', 'bytes', 'package', 'version_code', 'version_name',
                    'signers', 'debuggable', 'source_commit', 'evidence_path',
                    'evidence_sha256', 'enabled_features', 'acceptance'}


class ArtifactError(ValueError):
    """Content-free failure suitable for owner CLI output."""


def safe_path(value):
    if not isinstance(value, (str, os.PathLike)):
        raise ArtifactError('Artifact paths must be explicit absolute paths')
    path = Path(value).expanduser()
    if not path.is_absolute() or '..' in path.parts:
        raise ArtifactError('Artifact paths must be explicit absolute paths')
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ArtifactError('Artifact paths must not contain symlinks')
    return path


def _open(value, bound):
    path = safe_path(value)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= bound:
            os.close(fd)
            raise ArtifactError('Artifact input must be a bounded regular file')
        return os.fdopen(fd, 'rb'), info
    except OSError:
        raise ArtifactError('Artifact input is unavailable') from None


def read_json(value):
    source, info = _open(value, MAX_JSON)
    with source:
        raw = source.read(MAX_JSON + 1)
    if len(raw) != info.st_size:
        raise ArtifactError('Artifact metadata changed while reading')
    try:
        # Duplicate fields must not give a reviewer and installer different views.
        def unique(pairs):
            result = {}
            for key, item in pairs:
                if key in result:
                    raise ArtifactError('Duplicate artifact metadata field')
                result[key] = item
            return result
        value = json.loads(raw, object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError):
        raise ArtifactError('Artifact metadata is invalid') from None
    if not isinstance(value, dict):
        raise ArtifactError('Artifact metadata must be an object')
    return value, hashlib.sha256(raw).hexdigest()


def _signers(value):
    if (not isinstance(value, list) or len(value) != 1 or
            not isinstance(value[0], str) or not HEX.fullmatch(value[0])):
        raise ArtifactError('Exactly one pinned Android signer is required')
    return value


def _candidate(name, value):
    if name not in PACKAGES or not isinstance(value, dict) or set(value) != CANDIDATE_FIELDS:
        raise ArtifactError('Unrecognized Android candidate')
    if value['package'] != PACKAGES[name]:
        raise ArtifactError('Candidate package differs from its selected role')
    if (type(value['bytes']) is not int or not 0 < value['bytes'] <= MAX_APK or
            type(value['version_code']) is not int or not 0 < value['version_code'] <= 2100000000 or
            not isinstance(value['version_name'], str) or not 0 < len(value['version_name']) <= 128 or
            any(ord(c) < 32 for c in value['version_name']) or
            type(value['debuggable']) is not bool or value['acceptance'] != 'unverified'):
        raise ArtifactError('Candidate identity or acceptance metadata is invalid')
    for key in ('sha256', 'evidence_sha256'):
        if not isinstance(value[key], str) or not HEX.fullmatch(value[key]):
            raise ArtifactError('Candidate digest is invalid')
    if not isinstance(value['source_commit'], str) or not COMMIT.fullmatch(value['source_commit']):
        raise ArtifactError('Candidate source revision is invalid')
    _signers(value['signers'])
    safe_path(value['path']); safe_path(value['evidence_path'])
    features = value['enabled_features']
    if (not isinstance(features, dict) or set(features) - {'wake'} or
            any(type(x) is not bool for x in features.values()) or
            name == 'gadget' and features):
        raise ArtifactError('Candidate feature metadata is invalid')
    return value


def load_manifest(path, reviewed=None):
    manifest, digest = read_json(path)
    if reviewed is not None and (not isinstance(reviewed, str) or not HEX.fullmatch(reviewed) or reviewed != digest):
        raise ArtifactError('Manifest changed since review; inspect it again')
    if (set(manifest) != {'format', 'candidates'} or manifest['format'] != FORMAT or
            not isinstance(manifest['candidates'], dict) or not 1 <= len(manifest['candidates']) <= 2):
        raise ArtifactError('Unrecognized artifact manifest')
    for name, value in manifest['candidates'].items():
        _candidate(name, value)
    return manifest, digest


def _environment(java_home=None):
    env = {'PATH': '/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin',
           'HOME': str(Path.home()), 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8'}
    if java_home is not None:
        env['JAVA_HOME'] = str(java_home)
    return env


def _run(args, *, env=None, timeout=60):
    try:
        result = subprocess.run(args, capture_output=True, text=True,
                                env=env or _environment(), timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        raise ArtifactError('Android verification or operation was unavailable; no automatic retry') from None
    if result.returncode or len(result.stdout) > 2 * MAX_JSON:
        raise ArtifactError('Android verification or operation failed; diagnostics suppressed')
    return result.stdout


class AndroidTools:
    """Use the existing Android SDK verifiers; never download or build anything."""
    def __init__(self, sdk=None, java_home=None):
        self.sdk = safe_path(sdk or Path.home() / 'Library/Android/sdk')
        # The installed Homebrew toolchain uses a symlink; data inputs never do.
        try:
            self.java_home = Path(java_home or '/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home').expanduser().resolve(strict=True)
        except OSError:
            raise ArtifactError('Existing Android SDK tools and a JDK are required') from None
        folders = [p for p in (self.sdk / 'build-tools').glob('*')
                   if re.fullmatch(r'\d+(?:\.\d+){1,2}', p.name)]
        folders.sort(key=lambda p: tuple(int(x) for x in p.name.split('.')), reverse=True)
        self.build = next((p for p in folders if all((p / n).is_file() for n in ('aapt2', 'apksigner'))), None)
        if self.build is None or not (self.java_home / 'bin/java').is_file():
            raise ArtifactError('Existing Android SDK tools and a JDK are required')

    def inspect(self, path):
        env = _environment(self.java_home)
        badging = _run([str(self.build / 'aapt2'), 'dump', 'badging', str(path)], env=env)
        match = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']*)'", badging, re.M)
        if not match:
            raise ArtifactError('APK package/version metadata is incomplete')
        signed = _run([str(self.build / 'apksigner'), 'verify', '--print-certs', str(path)], env=env)
        signers = re.findall(r'^Signer #\d+ certificate SHA-256 digest: ([0-9a-fA-F]{64})$', signed, re.M)
        signers = _signers([s.lower() for s in signers])
        return {'package': match[1], 'version_code': int(match[2]), 'version_name': match[3],
                'signers': signers, 'debuggable': bool(re.search(r'^application-debuggable(?:\s|$)', badging, re.M))}


def _evidence(candidate):
    evidence, digest = read_json(candidate['evidence_path'])
    if (digest != candidate['evidence_sha256'] or evidence.get('apk_sha256') != candidate['sha256'] or
            evidence.get('apk_bytes') != candidate['bytes']):
        raise ArtifactError('Build evidence does not match this candidate')
    signers = evidence.get('signer_certificate_sha256')
    if signers is None and isinstance(evidence.get('signer_sha256'), str):
        signers = [evidence['signer_sha256']]
    if signers != candidate['signers']:
        raise ArtifactError('Build evidence signer differs from this candidate')
    for key, field in (('package', 'package'), ('version_code', 'version_code'), ('android_version', 'version_name')):
        if key in evidence and evidence[key] != candidate[field]:
            raise ArtifactError('Build evidence identity differs from this candidate')
    wake = evidence.get('wake')
    features = {'wake': wake['activation_approved']} if isinstance(wake, dict) and type(wake.get('activation_approved')) is bool else {}
    if candidate['enabled_features'] != features:
        raise ArtifactError('Wake feature state differs from its build evidence')


@contextmanager
def frozen_apk(candidate, tools):
    """Copy one already pinned descriptor, then verify and install only that copy."""
    source, before = _open(candidate['path'], MAX_APK)
    with source, tempfile.TemporaryDirectory(prefix='freebee-apk-', dir=Path(tempfile.gettempdir()).resolve()) as temp:
        os.chmod(temp, 0o700)
        path = Path(temp) / 'candidate.apk'
        digest = hashlib.sha256(); total = 0
        with path.open('xb') as out:
            path.chmod(0o600)
            while block := source.read(1024 * 1024):
                total += len(block)
                if total > MAX_APK:
                    raise ArtifactError('APK exceeded its size bound')
                digest.update(block); out.write(block)
            out.flush(); os.fsync(out.fileno())
        after = os.fstat(source.fileno())
        if ((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) or
                total != candidate['bytes'] or digest.hexdigest() != candidate['sha256']):
            raise ArtifactError('APK changed or differs from the selected candidate')
        identity = tools.inspect(path)
        if any(identity.get(k) != candidate[k] for k in ('package', 'version_code', 'version_name', 'signers', 'debuggable')):
            raise ArtifactError('Verified APK identity differs from the selected candidate')
        _evidence(candidate)
        yield path


def inspect_manifest(path, *, tools, candidate=None):
    manifest, digest = load_manifest(path)
    names = [candidate] if candidate is not None else list(manifest['candidates'])
    result = {}
    for name in names:
        if name not in manifest['candidates']:
            raise ArtifactError('Candidate is not in this manifest')
        value = manifest['candidates'][name]
        with frozen_apk(value, tools):
            result[name] = {k: value[k] for k in ('package', 'version_code', 'version_name', 'sha256',
                                                 'bytes', 'signers', 'debuggable', 'source_commit', 'enabled_features', 'acceptance')}
            result[name]['signature_verified'] = True
    return {'manifest_sha256': digest, 'candidates': result, 'device_checked': False}


class Device:
    """Every operation revalidates the existing selected USB target policy."""
    def __init__(self, target=None):
        if any(os.environ.get(k) for k in ('ADB_SERVER_SOCKET', 'ANDROID_ADB_SERVER_ADDRESS', 'ANDROID_ADB_SERVER_PORT', 'ANDROID_SERIAL')):
            raise ArtifactError('ADB redirection must be removed before device access')
        self.target = target
        self.prefix = None

    def run(self, *args, timeout=60):
        try:
            command = adb_target.command(*args, target=self.target, require_target=True)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            raise ArtifactError('The explicitly selected USB phone is unavailable') from None
        prefix = command[:-len(args)]
        if self.prefix is not None and prefix != self.prefix:
            raise ArtifactError('USB target changed during the operation')
        self.prefix = prefix
        return _run(command, timeout=timeout)

    def installed(self, package, tools, directory):
        dump = self.run('shell', 'dumpsys', 'package', package)
        absent = 'Unable to find package: ' + package
        if dump.strip() == absent:
            return None
        # Some Fire OS versions print resolver tables before the terminal absence
        # line. Confirm the exact package independently; never infer absence from
        # an empty/partial dump or another package's error.
        if absent in (line.strip() for line in dump.splitlines()):
            listing = self.run('shell', 'pm', 'list', 'packages', '--user', '0', package)
            if not listing.strip():
                return None
            raise ArtifactError('Installed package absence is ambiguous')
        # Newer Android releases call the package's stable application ID appId.
        # Keep this private identity check independent of Android's label change.
        identities = set(re.findall(r'\b(?:userId|appId)=(\d+)\b', dump))
        if len(identities) != 1:
            raise ArtifactError('Installed application identity is incomplete')
        paths = self.run('shell', 'pm', 'path', package).strip().splitlines()
        if not paths:
            raise ArtifactError('Installed APK path is unavailable')
        bases = [line[8:] for line in paths if line.startswith('package:') and line.endswith('/base.apk')]
        if len(bases) != 1 or not re.fullmatch(r'/data/app/[A-Za-z0-9_./=+~@-]+/base\.apk', bases[0]):
            raise ArtifactError('Installed APK path is ambiguous or unsupported')
        pulled = Path(directory) / 'installed.apk'
        pulled.unlink(missing_ok=True)
        self.run('pull', bases[0], str(pulled))
        source, info = _open(pulled, MAX_APK)
        with source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        identity = tools.inspect(pulled)
        if identity['package'] != package:
            raise ArtifactError('Installed package identity differs')
        return {**identity, 'sha256': digest, '_uid': identities.pop()}


def _compatible(candidate, installed, allow_new):
    if installed is None:
        if not allow_new:
            raise ArtifactError('Package is not installed; a new installation requires --allow-new')
        return
    if installed['package'] != candidate['package']:
        raise ArtifactError('Installed package differs from this candidate')
    if installed['signers'] != candidate['signers']:
        raise ArtifactError('Installed signer differs; preserve the existing application')
    if installed['version_code'] > candidate['version_code']:
        raise ArtifactError('Installed version is newer; reconcile it instead of downgrading')
    if installed['version_code'] == candidate['version_code'] and installed['sha256'] != candidate['sha256']:
        raise ArtifactError('Same version has different content; create a distinct upgrade version')


def device_operation(path, name, *, tools, install=False, reviewed=None, allow_new=False, device=None, target=None):
    if install and reviewed is None:
        raise ArtifactError('Installation requires the manifest digest returned by inspection')
    manifest, digest = load_manifest(path, reviewed)
    if name not in manifest['candidates']:
        raise ArtifactError('Candidate is not in this manifest')
    candidate = manifest['candidates'][name]
    device = device or Device(target)
    with frozen_apk(candidate, tools) as frozen, tempfile.TemporaryDirectory(prefix='freebee-installed-', dir=Path(tempfile.gettempdir()).resolve()) as temp:
        os.chmod(temp, 0o700)
        before = device.installed(candidate['package'], tools, temp)
        _compatible(candidate, before, allow_new)
        same = before is not None and before['sha256'] == candidate['sha256']
        if install and not same:
            # The target is revalidated by Device.run immediately before install.
            # Android enforces signer and no-downgrade policy again; -d/-t/uninstall are never added.
            output = device.run('install', '-r', str(frozen), timeout=180)
            if not re.search(r'^Success\s*$', output, re.M):
                raise ArtifactError('Installation result is uncertain; inspect the selected phone before retrying')
            after = device.installed(candidate['package'], tools, temp)
            if (after is None or any(after.get(k) != candidate[k] for k in ('package', 'version_code', 'version_name', 'signers', 'sha256')) or
                    before is not None and after['_uid'] != before['_uid']):
                raise ArtifactError('Post-install verification failed; inspect the selected phone before retrying')
        return {'manifest_sha256': digest, 'candidate': name, 'package': candidate['package'],
                'candidate_version_code': candidate['version_code'],
                'previous_version_code': before['version_code'] if before else None,
                'installed_version_code': candidate['version_code'] if install else (before['version_code'] if before else None),
                'state': 'already_installed' if same else ('installed' if install else 'compatible'),
                'device_checked': True, 'installed': bool(install or same),
                'installation_performed': bool(install and not same), 'acceptance': 'unverified',
                'uid_preserved': bool(install and before is not None)}


def create_manifest(spec_path, output, *, tools):
    """Enroll explicit expected identities, with existing build receipts bound by hash."""
    spec, _ = read_json(spec_path)
    if set(spec) != {'candidates'} or not isinstance(spec['candidates'], dict) or not 1 <= len(spec['candidates']) <= 2:
        raise ArtifactError('Candidate specification must contain one or two explicit roles')
    manifest = {'format': FORMAT, 'candidates': {}}
    fields = {'path', 'package', 'version_code', 'version_name', 'signers', 'debuggable', 'source_commit', 'evidence_path'}
    for name, selected in spec['candidates'].items():
        if not isinstance(selected, dict) or set(selected) != fields or name not in PACKAGES:
            raise ArtifactError('Candidate specification fields differ')
        evidence, evidence_sha = read_json(selected['evidence_path'])
        wake = evidence.get('wake')
        features = {'wake': wake['activation_approved']} if isinstance(wake, dict) and type(wake.get('activation_approved')) is bool else {}
        value = {**selected, 'sha256': evidence.get('apk_sha256'), 'bytes': evidence.get('apk_bytes'),
                 'evidence_sha256': evidence_sha, 'enabled_features': features, 'acceptance': 'unverified'}
        _candidate(name, value)
        with frozen_apk(value, tools):
            manifest['candidates'][name] = value
    output = safe_path(output)
    if not output.parent.is_dir():
        raise ArtifactError('Create the private manifest directory explicitly first')
    raw = (json.dumps(manifest, indent=2) + '\n').encode()
    try:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as out:
            out.write(raw); out.flush(); os.fsync(out.fileno())
    except OSError:
        raise ArtifactError('Manifest output already exists or is unavailable') from None
    return {'manifest_sha256': hashlib.sha256(raw).hexdigest(), 'candidate_count': len(manifest['candidates']), 'device_checked': False}
