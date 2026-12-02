"""Build and check an offline recovery-only kit; this module is stdlib-only.

The explicit application wheel supplies code, not an installed full application.
Only the recovery dependency closure is installed. No model, receiver or owner
configuration is initialized by preparation or the dedicated kit entry point.
"""
from __future__ import annotations

import argparse
from email.parser import BytesParser
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tomllib
import venv
import zipfile

FORMAT = 'freebee-offline-recovery-kit-1'
DEPENDENCIES = ('cryptography', 'cffi', 'pycparser')
UPSTREAM = ('receiver/rtb_receiver.py', 'receiver/rtb_entries.py', 'receiver/rtb_process.py', 'LICENSE')
MAX_MEMBER = 128 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024


def _require(value, message):
    if not value:
        raise ValueError(message)


def _safe(path):
    p = Path(os.path.abspath(os.fspath(path)))
    _require(not any(x.is_symlink() for x in (p, *p.parents)), 'Kit paths must not contain symlinks')
    return p


def _sha(path):
    h = hashlib.sha256()
    with _safe(path).open('rb') as stream:
        for b in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def _name(name):
    p = PurePosixPath(name)
    _require(name == p.as_posix() and not p.is_absolute() and '\\' not in name
             and all(x not in ('', '.', '..') for x in p.parts), 'Invalid kit member path')
    return p


def _wheel(path):
    path = _safe(path)
    _require(path.is_file() and path.suffix == '.whl' and path.stat().st_size <= MAX_TOTAL, 'Select a regular wheel')
    result = {}
    with zipfile.ZipFile(path) as archive:
        total = 0
        for info in archive.infolist():
            _name(info.filename.rstrip('/'))
            mode = stat.S_IFMT(info.external_attr >> 16)
            _require(mode in (0, stat.S_IFREG, stat.S_IFDIR), 'Wheel links or special files are not supported')
            if info.is_dir():
                continue
            total += info.file_size
            _require(info.file_size <= MAX_MEMBER and total <= MAX_TOTAL and info.filename not in result,
                     'Wheel inventory exceeds its bound or repeats a member')
            result[info.filename] = archive.read(info)
    metadata = [v for k, v in result.items() if k.endswith('.dist-info/METADATA')]
    _require(len(metadata) == 1, 'Wheel metadata is ambiguous')
    meta = BytesParser().parsebytes(metadata[0])
    return result, meta['Name'], meta['Version']


def _locked(root):
    lock = tomllib.loads((root / 'uv.lock').read_text())
    result = {}
    for package in lock['package']:
        if package['name'] in DEPENDENCIES:
            _require(package['name'] not in result, 'Recovery dependency lock is ambiguous')
            result[package['name']] = {'version': package['version'],
                'hashes': {x['hash'].removeprefix('sha256:') for x in package.get('wheels', [])}}
    _require(set(result) == set(DEPENDENCIES), 'Recovery dependency lock is incomplete')
    return result


def create(application_wheel, wheelhouse, output, *, source_root=None):
    """No downloads/builds: copy only exact current source and lock-matched wheels."""
    root = _safe(source_root or Path(__file__).resolve().parents[2])
    wheelhouse, output = _safe(wheelhouse), _safe(output)
    _require(output.parent.is_dir() and not output.exists(), 'Kit output must be a new directory')
    app, name, version = _wheel(application_wheel)
    _require(name == 'freebee-frontier', 'Select the FreeBee application wheel')
    code = {k: v for k, v in app.items() if k.startswith('freebee/')}
    source = {}
    for p in (root / 'src/freebee').rglob('*'):
        _require(not p.is_symlink(), 'Application source contains a link')
        if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc':
            source['freebee/' + p.relative_to(root / 'src/freebee').as_posix()] = p.read_bytes()
    _require(code == source and code, 'Application wheel differs from the selected source')
    init = re.search(rb'__version__\s*=\s*[\'"]([^\'"]+)[\'"]', code['freebee/__init__.py'])
    _require(init is not None and init.group(1).decode() == version, 'Application wheel version differs')
    files = {'runtime/' + k: v for k, v in code.items()}
    files['wheels/' + Path(application_wheel).name] = Path(application_wheel).read_bytes()
    files['recover.py'] = code['freebee/recovery_kit.py']
    for f in ('LICENSE', 'THIRD_PARTY.md', 'uv.lock'):
        p = _safe(root / f)
        _require(p.is_file(), 'Kit provenance file is missing')
        files[f] = p.read_bytes()
    manifest_path = root / 'upstream/release-the-bee/SOURCE_MANIFEST.json'
    upstream = json.loads(_safe(manifest_path).read_text())
    pinned = {x['path']: x for x in upstream['files']}
    for name in UPSTREAM:
        p = _safe(root / 'upstream/release-the-bee' / name)
        raw = p.read_bytes()
        _require(name in pinned and len(raw) == pinned[name]['bytes']
                 and hashlib.sha256(raw).hexdigest() == pinned[name]['sha256'], 'Pinned receiver source differs')
        files['upstream/release-the-bee/' + name] = raw
    files['upstream/release-the-bee/SOURCE_MANIFEST.json'] = manifest_path.read_bytes()
    locked, found = _locked(root), {}
    _require(wheelhouse.is_dir(), 'Select an offline dependency wheel directory')
    for p in wheelhouse.iterdir():
        _require(p.is_file() and not p.is_symlink() and p.suffix == '.whl', 'Wheelhouse must contain only selected regular wheels')
        _, name, selected_version = _wheel(p)
        name = name.replace('_', '-').lower()
        _require(name in locked and name not in found and selected_version == locked[name]['version']
                 and _sha(p) in locked[name]['hashes'], 'Dependency wheel does not match the lock or is ambiguous')
        found[name] = {'version': selected_version, 'wheel': p.name, 'sha256': _sha(p)}
        files['wheels/' + p.name] = p.read_bytes()
    _require(set(found) == set(DEPENDENCIES), 'Recovery dependency wheels are incomplete')
    files['recovery-requirements.txt'] = ''.join(
        f"{name}=={found[name]['version']} --hash=sha256:{found[name]['sha256']}\n" for name in DEPENDENCIES).encode()
    manifest = {'format': FORMAT, 'python_min': [3, 11], 'application_version': version,
                'application_wheel': Path(application_wheel).name, 'receiver_commit': upstream['commit'],
                'dependencies': found,
                'files': {k: {'bytes': len(v), 'sha256': hashlib.sha256(v).hexdigest()} for k, v in sorted(files.items())}}
    _require(sum(len(v) for v in files.values()) <= MAX_TOTAL, 'Kit exceeds its bound')
    raw = (json.dumps(manifest, sort_keys=True, separators=(',', ':')) + '\n').encode()
    output.mkdir(mode=0o700)
    (output / 'INCOMPLETE').write_text('Recovery kit construction is incomplete.\n')
    for name, value in files.items():
        p = output.joinpath(*_name(name).parts)
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with p.open('xb') as stream:
            stream.write(value)
        p.chmod(0o600)
    (output / 'MANIFEST.json').write_bytes(raw)
    (output / 'MANIFEST.json').chmod(0o600)
    (output / 'INCOMPLETE').unlink()
    digest = hashlib.sha256(raw).hexdigest()
    return dict(verify(output, digest), manifest_sha256=digest)


def verify(directory, expected_sha256):
    root = _safe(directory)
    _require(isinstance(expected_sha256, str) and re.fullmatch('[a-f0-9]{64}', expected_sha256), 'A retained kit manifest SHA-256 is required')
    p = _safe(root / 'MANIFEST.json')
    _require(p.is_file() and p.stat().st_size <= 2 * 1024 * 1024, 'Kit manifest is missing or oversized')
    raw = p.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == expected_sha256, 'Kit manifest differs from its retained digest')
    manifest = json.loads(raw)
    _require(manifest.get('format') == FORMAT and manifest.get('python_min') == [3, 11]
             and isinstance(manifest.get('files'), dict), 'Unsupported kit manifest')
    expected = set(manifest['files']) | {'MANIFEST.json'}
    actual = set()
    total = 0
    for p in root.rglob('*'):
        _require(not p.is_symlink(), 'Kit contains a link')
        if p.is_dir():
            continue
        _require(p.is_file(), 'Kit member is not a regular file')
        name = p.relative_to(root).as_posix()
        _name(name)
        actual.add(name)
        total += p.stat().st_size
        _require(total <= MAX_TOTAL and name in expected, 'Kit inventory differs or exceeds its bound')
        if name != 'MANIFEST.json':
            item = manifest['files'][name]
            _require(p.stat().st_size == item['bytes'] and _sha(p) == item['sha256'], 'Kit member hash differs')
    _require(actual == expected, 'Kit inventory is incomplete')
    _require(set(manifest.get('dependencies', {})) == set(DEPENDENCIES), 'Kit dependency set differs')
    return {'format': FORMAT, 'verified': True, 'files_verified': len(manifest['files']),
            'application_version': manifest['application_version'], 'receiver_commit': manifest['receiver_commit'],
            'dependencies': {k: v['version'] for k, v in manifest['dependencies'].items()}}


def install(directory, expected_sha256, output):
    """Create only a new isolated venv, using supplied wheels and no index/deps."""
    directory, output = _safe(directory), _safe(output)
    verify(directory, expected_sha256)
    _require(sys.version_info >= (3, 11), 'Recovery needs Python 3.11 or newer')
    _require(output.parent.is_dir() and not output.exists() and not output.is_relative_to(directory),
             'Recovery environment must be a new directory outside the immutable kit')
    output.mkdir(mode=0o700)
    marker = output / 'INCOMPLETE'
    marker.write_text('Recovery environment installation is incomplete.\n')
    # The existing interpreter remains a prerequisite. Binary-only copies of
    # uv-managed macOS Python lose the relative shared-library location.
    venv.EnvBuilder(with_pip=True, symlinks=os.name == 'posix').create(output)
    python = output / 'bin/python'
    environment = {'PATH': '/usr/bin:/bin:/opt/homebrew/bin', 'HOME': str(Path.home()),
                   'PYTHONNOUSERSITE': '1', 'PIP_CONFIG_FILE': os.devnull}
    command = [str(python), '-I', '-m', 'pip', 'install', '--isolated', '--no-index', '--no-deps',
               '--require-hashes', '--find-links', str(directory / 'wheels'),
               '-r', str(directory / 'recovery-requirements.txt')]
    result = subprocess.run(command, env=environment, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    _require(result.returncode == 0, 'Offline recovery dependencies could not be installed')
    result = subprocess.run([str(python), '-I', str(directory / 'recover.py'), '--kit-sha256', expected_sha256, 'check'],
                            env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=30)
    _require(result.returncode == 0, 'Recovery runtime validation failed')
    marker.unlink()
    return {'installed': True, 'network_used': False, 'python': str(python), 'receiver_started': False}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Verified offline recovery only; never starts a receiver or inference')
    parser.add_argument('--kit-sha256', required=True)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('check')
    setup = sub.add_parser('install'); setup.add_argument('--output', type=Path, required=True)
    for action in ('verify', 'restore', 'enroll-keychain'):
        p = sub.add_parser(action); p.add_argument('--identity', type=Path, required=True)
        p.add_argument('--age', type=Path, required=True)
        if action != 'enroll-keychain':
            p.add_argument('--archive', type=Path, required=True); p.add_argument('--sha256', required=True)
        if action != 'verify':
            p.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parent
    try:
        report = verify(root, args.kit_sha256)
        if args.action == 'install':
            result = install(root, args.kit_sha256, args.output)
        else:
            _require(sys.version_info >= (3, 11), 'Recovery needs Python 3.11 or newer')
            _require(all(importlib.metadata.version(k) == v for k, v in report['dependencies'].items()),
                     'Installed recovery dependencies differ from the kit')
            sys.dont_write_bytecode = True
            sys.path.insert(0, str(root / 'runtime'))
            from freebee import recovery
            _require(Path(recovery.__file__).resolve().is_relative_to(root / 'runtime/freebee'),
                     'Recovery code did not load from the verified kit')
            if args.action == 'check':
                from freebee.upstream import receiver, entries, processing
                _require(all(Path(m.__file__).resolve().is_relative_to(root / 'upstream/release-the-bee/receiver')
                             for m in (receiver, entries, processing)), 'Receiver modules did not load from the verified kit')
                result = dict(report, runtime_verified=True, receiver_started=False)
            else:
                age = str(args.age.absolute())
                _require(args.age.is_file() and os.access(args.age, os.X_OK), 'Select the existing age executable')
                if args.action == 'enroll-keychain':
                    result = recovery.enroll(_safe(args.output), _safe(args.identity), age=age)
                else:
                    values = (_safe(args.archive), _safe(args.identity), args.sha256)
                    result = (recovery.verify(*values, age=age) if args.action == 'verify' else
                              recovery.restore(*values, _safe(args.output), age=age))
        print(json.dumps(result))
        return 0
    except Exception:
        print(json.dumps({'error': 'recovery_kit_operation_failed'}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
