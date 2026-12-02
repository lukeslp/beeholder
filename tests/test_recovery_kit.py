"""Offline synthetic kit construction, isolation and tampering; no owner data."""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
import zipfile

import pytest

from freebee import backup_commands as commands, recovery_kit as kit
from test_recovery import app, crypto, policy, backup


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def inputs(tmp_path):
    root = tmp_path / 'kit-source'
    source = root / 'src/freebee'
    source.mkdir(parents=True)
    for p in (ROOT / 'src/freebee').rglob('*'):
        if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc':
            target = source / p.relative_to(ROOT / 'src/freebee')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(p.read_bytes())
    for f in ('LICENSE', 'THIRD_PARTY.md'):
        (root / f).write_bytes((ROOT / f).read_bytes())
    upstream = root / 'upstream/release-the-bee'
    upstream.mkdir(parents=True)
    for f in (*kit.UPSTREAM, 'SOURCE_MANIFEST.json'):
        target = upstream / f
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / 'upstream/release-the-bee' / f).read_bytes())
    wheel = tmp_path / 'freebee_frontier-0.3.0-py3-none-any.whl'
    with zipfile.ZipFile(wheel, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for p in source.rglob('*'):
            if p.is_file():
                z.write(p, 'freebee/' + p.relative_to(source).as_posix())
        z.writestr('freebee_frontier-0.3.0.dist-info/METADATA', 'Metadata-Version: 2.1\nName: freebee-frontier\nVersion: 0.3.0\n')
    wheels = tmp_path / 'wheels'
    wheels.mkdir()
    lock = []
    for name in kit.DEPENDENCIES:
        version = importlib.metadata.version(name)
        path = wheels / f'{name}-{version}-py3-none-any.whl'
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr(f'{name}-{version}.dist-info/METADATA', f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n')
        lock.append(f'[[package]]\nname = "{name}"\nversion = "{version}"\nwheels = [{{ hash = "sha256:{kit._sha(path)}" }}]\n')
    (root / 'uv.lock').write_text('\n'.join(lock))
    return root, wheel, wheels, tmp_path / 'kit'


def build(inputs):
    root, wheel, wheels, output = inputs
    return kit.create(wheel, wheels, output, source_root=root)


def test_kit_has_pinned_receiver_code_and_dedicated_runtime_without_owner_config(inputs):
    report = build(inputs)
    output = inputs[-1]
    assert kit.verify(output, report['manifest_sha256'])['verified']
    assert set(p.name for p in (output / 'upstream/release-the-bee/receiver').iterdir()) == {
        'rtb_receiver.py', 'rtb_entries.py', 'rtb_process.py'}
    result = subprocess.run([sys.executable, '-I', str(output / 'recover.py'),
                             '--kit-sha256', report['manifest_sha256'], 'check'],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['runtime_verified'] and not json.loads(result.stdout)['receiver_started']
    assert not list(output.rglob('*.pyc'))
    assert not list(output.rglob('app-config.json'))


@pytest.mark.parametrize('kind', ['extra', 'tampered', 'incomplete', 'symlink', 'wrong_digest'])
def test_modified_incomplete_or_untrusted_kit_is_refused(inputs, kind):
    report = build(inputs)
    output = inputs[-1]
    digest = report['manifest_sha256']
    if kind == 'extra':
        (output / 'surprise').write_text('unexpected')
    elif kind == 'tampered':
        (output / 'upstream/release-the-bee/receiver/rtb_entries.py').write_text('changed')
    elif kind == 'incomplete':
        (output / 'INCOMPLETE').write_text('interrupted')
    elif kind == 'symlink':
        (output / 'unexpected-link').symlink_to(output / 'LICENSE')
    else:
        digest = '0' * 64
    with pytest.raises(ValueError):
        kit.verify(output, digest)


@pytest.mark.parametrize('kind', ['stale_wheel', 'receiver', 'dependency', 'traversal', 'wheel_link', 'existing_output'])
def test_build_refuses_ambiguous_or_unverified_inputs_before_publication(inputs, kind):
    root, wheel, wheels, output = inputs
    if kind == 'stale_wheel':
        (root / 'src/freebee/__init__.py').write_text('__version__ = "changed"')
    elif kind == 'receiver':
        (root / 'upstream/release-the-bee/receiver/rtb_entries.py').write_text('changed')
    elif kind == 'dependency':
        next(wheels.iterdir()).write_bytes(b'not the locked wheel')
    elif kind in ('traversal', 'wheel_link'):
        with zipfile.ZipFile(wheel, 'a') as z:
            info = zipfile.ZipInfo('../outside' if kind == 'traversal' else 'freebee/link')
            if kind == 'wheel_link':
                info.create_system = 3
                info.external_attr = 0o120777 << 16
            z.writestr(info, 'unsafe')
    else:
        output.mkdir()
    with pytest.raises((ValueError, zipfile.BadZipFile)):
        build(inputs)
    assert not (output / 'MANIFEST.json').exists()
    assert not (output.parent / 'outside').exists()


def test_offline_install_is_new_isolated_no_index_hash_required_and_failure_is_incomplete(inputs, monkeypatch, tmp_path):
    report = build(inputs)
    calls = []
    monkeypatch.setattr(kit.venv, 'EnvBuilder', lambda **kw: SimpleNamespace(create=lambda p: calls.append(('venv', kw))))
    monkeypatch.setattr(kit.subprocess, 'run', lambda argv, **kw: calls.append((argv, kw)) or SimpleNamespace(returncode=0))
    result = kit.install(inputs[-1], report['manifest_sha256'], tmp_path / 'environment')
    assert result['installed'] and not result['network_used'] and calls[0] == ('venv', {'with_pip': True, 'symlinks': os.name == 'posix'})
    command, options = calls[1]
    assert all(v in command for v in ('-I', '--isolated', '--no-index', '--no-deps', '--require-hashes'))
    assert 'OPENAI_API_KEY' not in options['env'] and 'PYTHONPATH' not in options['env']
    monkeypatch.setattr(kit.subprocess, 'run', lambda *a, **kw: SimpleNamespace(returncode=1))
    with pytest.raises(ValueError, match='could not be installed'):
        kit.install(inputs[-1], report['manifest_sha256'], tmp_path / 'failed-environment')
    assert (tmp_path / 'failed-environment/INCOMPLETE').exists()


@pytest.mark.skipif(os.name != 'posix', reason='POSIX recovery interpreter linkage')
def test_fresh_environment_interpreter_runs_with_its_existing_shared_libraries(inputs, monkeypatch, tmp_path):
    report = build(inputs)
    builder, run = kit.venv.EnvBuilder, kit.subprocess.run
    # Synthetic wheels are intentionally not installable. Exercise the real
    # interpreter at both command boundaries without bootstrapping packages.
    monkeypatch.setattr(kit.venv, 'EnvBuilder', lambda **kw: builder(**dict(kw, with_pip=False)))
    observed = []

    def command(argv, **options):
        probe = run([argv[0], '-I', '-c',
                     'import json,sys;print(json.dumps({"prefix":sys.prefix,"base":sys.base_prefix,"isolated":sys.flags.isolated}))'],
                    env=options['env'], capture_output=True, text=True, timeout=15)
        assert probe.returncode == 0, probe.stderr
        observed.append(json.loads(probe.stdout))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(kit.subprocess, 'run', command)
    output = tmp_path / 'environment'
    assert kit.install(inputs[-1], report['manifest_sha256'], output)['installed']
    assert len(observed) == 2
    assert all(Path(item['prefix']) == output and item['base'] != item['prefix']
               and item['isolated'] == 1 for item in observed)
    assert kit.verify(inputs[-1], report['manifest_sha256'])['verified']


def test_verified_kit_restores_a_real_synthetic_archive_without_checkout_or_live_keys(inputs, app, crypto, policy, tmp_path):
    report = build(inputs)
    receipt = backup(app, policy, crypto)
    payload = policy.root / 'snapshots' / receipt['snapshot'] / 'payload.tar.age'
    output = tmp_path / 'restored'
    result = subprocess.run([sys.executable, '-I', str(inputs[-1] / 'recover.py'),
        '--kit-sha256', report['manifest_sha256'], 'restore', '--archive', str(payload),
        '--identity', str(crypto[1][1]), '--sha256', receipt['ciphertext_sha256'],
        '--age', shutil.which('age'), '--output', str(output)],
        cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    restored = json.loads(result.stdout)
    assert restored['all_file_hashes_match']
    assert json.loads((output / 'app-config.json').read_text())['recovery_mode']
    assert not (output / 'library/.receiver.lock').exists()


def test_kit_cli_does_not_load_runtime_credentials(tmp_path, monkeypatch):
    import argparse
    from freebee import runtime
    monkeypatch.setattr(runtime, 'config', lambda *a, **k: pytest.fail('Kit loaded live credentials'))
    parser = argparse.ArgumentParser()
    commands.add_commands(parser.add_subparsers(dest='command', required=True))
    monkeypatch.setattr(kit, 'verify', lambda *a: {'verified': True})
    args = parser.parse_args(['backup', 'kit-verify', '--kit', str(tmp_path), '--sha256', 'a' * 64])
    assert commands.run(args, None, None) == {'verified': True}
