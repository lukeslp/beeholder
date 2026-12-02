"""Private candidates and synthetic device races; no SDK/device/service required."""
import argparse
import hashlib
import json
from pathlib import Path

import pytest

from freebee import artifacts as a
from freebee import artifact_commands as commands


SIGNER = '1' * 64
PACKAGE = a.PACKAGES['gadget']


class Tools:
    def __init__(self, **changed):
        self.changed = changed
        self.after_inspect = None

    def inspect(self, path):
        assert Path(path).is_file()
        if self.after_inspect:
            self.after_inspect()
        return {'package': PACKAGE, 'version_code': 16, 'version_name': '0.11.1-bee.1',
                'signers': [SIGNER], 'debuggable': True, **self.changed}


@pytest.fixture
def candidate(tmp_path):
    apk = tmp_path / 'selected.apk'; apk.write_bytes(b'correct synthetic APK')
    evidence = tmp_path / 'build.json'
    evidence.write_text(json.dumps({'apk_sha256': hashlib.sha256(apk.read_bytes()).hexdigest(),
                                   'apk_bytes': apk.stat().st_size,
                                   'signer_certificate_sha256': [SIGNER],
                                   'package': PACKAGE, 'version_code': 16,
                                   'android_version': '0.11.1-bee.1'}))
    spec = tmp_path / 'spec.json'
    value = {'path': str(apk), 'package': PACKAGE, 'version_code': 16,
             'version_name': '0.11.1-bee.1', 'signers': [SIGNER], 'debuggable': True,
             'source_commit': 'a' * 40, 'evidence_path': str(evidence)}
    spec.write_text(json.dumps({'candidates': {'gadget': value}}))
    manifest = tmp_path / 'manifest.json'
    result = a.create_manifest(spec, manifest, tools=Tools())
    return {'apk': apk, 'evidence': evidence, 'spec': spec,
            'manifest': manifest, 'digest': result['manifest_sha256']}


def installed(**changed):
    return {'package': PACKAGE, 'version_code': 15, 'version_name': 'old',
            'signers': [SIGNER], 'debuggable': True, 'sha256': '2' * 64,
            '_uid': '12345', **changed}


@pytest.mark.parametrize('identity', ['userId=12345', 'appId=12345', 'userId=12345 appId=12345'])
def test_real_package_inspection_accepts_both_android_application_id_labels(tmp_path, monkeypatch, identity):
    device = a.Device()
    calls = []
    def run(*args, **kwargs):
        calls.append(args)
        if args[:3] == ('shell', 'dumpsys', 'package'): return identity
        if args[:3] == ('shell', 'pm', 'path'): return 'package:/data/app/~~example/app/base.apk\n'
        if args[0] == 'pull': Path(args[2]).write_bytes(b'installed synthetic APK'); return ''
        pytest.fail('Unexpected device operation')
    monkeypatch.setattr(device, 'run', run)
    result = device.installed(PACKAGE, Tools(), tmp_path)
    assert result['_uid'] == '12345' and len(calls) == 3


@pytest.mark.parametrize('identity', ['', 'userId=12345 appId=54321'])
def test_missing_or_conflicting_application_identity_stops_before_apk_pull(tmp_path, monkeypatch, identity):
    device = a.Device(); calls = []
    def run(*args, **kwargs): calls.append(args); return identity
    monkeypatch.setattr(device, 'run', run)
    with pytest.raises(a.ArtifactError, match='identity is incomplete'):
        device.installed(PACKAGE, Tools(), tmp_path)
    assert len(calls) == 1


class Device:
    def __init__(self, before, after=None):
        self.before = before; self.after = after; self.calls = []; self.reads = 0
        self.installed_bytes = None

    def installed(self, package, tools, directory):
        self.reads += 1
        return self.before if self.reads == 1 else self.after

    def run(self, *args, **kwargs):
        self.calls.append(args)
        assert args[:2] == ('install', '-r')
        self.installed_bytes = Path(args[2]).read_bytes()
        return 'Performing Streamed Install\nSuccess\n'


def operate(c, device, **kwargs):
    return a.device_operation(c['manifest'], 'gadget', tools=Tools(), device=device, **kwargs)


def test_offline_inspect_never_constructs_a_device_and_keeps_acceptance_separate(candidate, monkeypatch):
    monkeypatch.setattr(a, 'Device', lambda *x: pytest.fail('Offline inspection touched a phone'))
    result = a.inspect_manifest(candidate['manifest'], tools=Tools())
    assert result['manifest_sha256'] == candidate['digest']
    assert result['device_checked'] is False
    assert result['candidates']['gadget']['acceptance'] == 'unverified'
    assert result['candidates']['gadget']['signature_verified']
    assert candidate['manifest'].stat().st_mode & 0o777 == 0o600
    with pytest.raises(a.ArtifactError):
        a.create_manifest(candidate['spec'], candidate['manifest'], tools=Tools())


@pytest.mark.parametrize('change', [
    {'package': a.PACKAGES['collector']}, {'signers': ['3' * 64]},
    {'version_code': 15}, {'version_name': 'stale'}, {'debuggable': False}])
def test_sdk_identity_mismatch_cannot_be_enrolled(candidate, tmp_path, change):
    with pytest.raises(a.ArtifactError, match='identity'):
        a.create_manifest(candidate['spec'], tmp_path / 'other.json', tools=Tools(**change))


def test_stale_apk_and_changed_build_receipt_fail_before_device_access(candidate):
    original = candidate['apk'].read_bytes()
    candidate['apk'].write_bytes(b'stale generic build output')
    device = Device(installed())
    with pytest.raises(a.ArtifactError, match='APK changed'):
        operate(candidate, device)
    assert device.reads == 0 and not device.calls
    candidate['apk'].write_bytes(original)
    candidate['evidence'].write_text('{}')
    with pytest.raises(a.ArtifactError, match='evidence'):
        operate(candidate, device)
    assert device.reads == 0


def test_manifest_review_digest_fences_replacement_and_install_requires_review(candidate):
    with pytest.raises(a.ArtifactError, match='requires the manifest digest'):
        operate(candidate, Device(installed()), install=True)
    candidate['manifest'].write_text(candidate['manifest'].read_text() + ' ')
    with pytest.raises(a.ArtifactError, match='changed since review'):
        operate(candidate, Device(installed()), install=True, reviewed=candidate['digest'])


@pytest.mark.parametrize('before', [
    installed(signers=['4' * 64]), installed(version_code=17),
    installed(version_code=16, sha256='5' * 64)])
def test_incompatible_installations_are_preserved(candidate, before):
    device = Device(before)
    with pytest.raises(a.ArtifactError):
        operate(candidate, device, install=True, reviewed=candidate['digest'])
    assert not device.calls


def test_new_install_requires_explicit_action(candidate):
    device = Device(None)
    with pytest.raises(a.ArtifactError, match='allow-new'):
        operate(candidate, device)
    assert not device.calls
    assert operate(candidate, Device(None), allow_new=True)['state'] == 'compatible'


def test_verified_upgrade_uses_frozen_file_and_preserves_uid(candidate):
    digest = hashlib.sha256(candidate['apk'].read_bytes()).hexdigest()
    device = Device(installed(), installed(version_code=16, version_name='0.11.1-bee.1', sha256=digest))
    tools = Tools()
    tools.after_inspect = lambda: candidate['apk'].write_bytes(b'replacement after pinning')
    result = a.device_operation(candidate['manifest'], 'gadget', tools=tools, device=device,
                                install=True, reviewed=candidate['digest'])
    assert device.installed_bytes == b'correct synthetic APK'
    assert result['state'] == 'installed' and result['uid_preserved']
    assert result['acceptance'] == 'unverified'
    assert not Path(device.calls[0][2]).exists()
    assert '_uid' not in json.dumps(result) and '12345' not in json.dumps(result)


def test_exact_existing_candidate_is_a_noop(candidate):
    digest = hashlib.sha256(candidate['apk'].read_bytes()).hexdigest()
    device = Device(installed(version_code=16, sha256=digest))
    assert operate(candidate, device, install=True, reviewed=candidate['digest'])['state'] == 'already_installed'
    assert not device.calls


def test_changed_uid_fails_even_with_the_expected_apk(candidate):
    digest = hashlib.sha256(candidate['apk'].read_bytes()).hexdigest()
    device = Device(installed(), installed(version_code=16, version_name='0.11.1-bee.1', sha256=digest, _uid='changed'))
    with pytest.raises(a.ArtifactError, match='Post-install'):
        operate(candidate, device, install=True, reviewed=candidate['digest'])
    assert len(device.calls) == 1


@pytest.mark.parametrize('after', [None, installed(version_code=16, sha256='9' * 64),
                                   installed(version_code=16, sha256='9' * 64, _uid='22222')])
def test_uncertain_post_install_is_not_retried(candidate, after):
    device = Device(installed(), after)
    with pytest.raises(a.ArtifactError, match='Post-install'):
        operate(candidate, device, install=True, reviewed=candidate['digest'])
    assert len(device.calls) == 1


def test_symlinked_artifact_and_oversized_metadata_are_rejected(candidate, tmp_path):
    link = tmp_path / 'link.json'; link.symlink_to(candidate['manifest'])
    with pytest.raises(a.ArtifactError, match='symlink'):
        a.load_manifest(link)
    huge = tmp_path / 'huge.json'; huge.write_bytes(b' ' * (a.MAX_JSON + 1))
    with pytest.raises(a.ArtifactError, match='bounded'):
        a.read_json(huge)
    duplicate = tmp_path / 'duplicate.json'; duplicate.write_text('{"format":1,"format":2}')
    with pytest.raises(a.ArtifactError, match='Duplicate'):
        a.read_json(duplicate)
    fifo = tmp_path / 'pipe'
    __import__('os').mkfifo(fifo)
    with pytest.raises(a.ArtifactError, match='regular file'):
        a.read_json(fifo)


def test_malformed_paths_and_feature_omissions_fail(candidate):
    data = json.loads(candidate['manifest'].read_text())
    data['candidates']['gadget']['path'] = {'not': 'a path'}
    candidate['manifest'].write_text(json.dumps(data))
    with pytest.raises(a.ArtifactError, match='absolute paths'):
        a.load_manifest(candidate['manifest'])


def test_build_gate_cannot_be_omitted_from_manifest(candidate, tmp_path):
    spec = json.loads(candidate['spec'].read_text())['candidates']['gadget']
    spec.update(package=a.PACKAGES['collector'], version_code=15, version_name='0.4.3-freebee.9')
    evidence = json.loads(candidate['evidence'].read_text())
    evidence.update(package=spec['package'], version_code=15, android_version=spec['version_name'],
                    wake={'activation_approved': False})
    candidate['evidence'].write_text(json.dumps(evidence))
    candidate['spec'].write_text(json.dumps({'candidates': {'collector': spec}}))
    output = tmp_path / 'collector.json'
    tools = Tools(package=spec['package'], version_code=15, version_name=spec['version_name'])
    a.create_manifest(candidate['spec'], output, tools=tools)
    report = a.inspect_manifest(output, tools=tools)
    assert report['candidates']['collector']['enabled_features'] == {'wake': False}
    manifest = json.loads(output.read_text())
    manifest['candidates']['collector']['enabled_features'] = {}
    output.write_text(json.dumps(manifest))
    with pytest.raises(a.ArtifactError, match='Wake feature state'):
        a.inspect_manifest(output, tools=tools)


def test_sdk_verification_requires_one_signer_and_parses_actual_package(tmp_path, monkeypatch):
    sdk = tmp_path / 'sdk'; build = sdk / 'build-tools/36.0.0'; build.mkdir(parents=True)
    java = tmp_path / 'jdk'; (java / 'bin').mkdir(parents=True)
    for file in (build / 'aapt2', build / 'apksigner', java / 'bin/java'):
        file.write_text('fixture')
    outputs = iter(["package: name='"+PACKAGE+"' versionCode='16' versionName='0.11.1-bee.1'\napplication-debuggable\n",
                    'Signer #1 certificate SHA-256 digest: '+SIGNER+'\n'])
    monkeypatch.setattr(a, '_run', lambda *x, **kw: next(outputs))
    result = a.AndroidTools(sdk, java).inspect(tmp_path / 'synthetic.apk')
    assert result['debuggable'] and result['version_code'] == 16 and result['signers'] == [SIGNER]
    outputs = iter(["package: name='"+PACKAGE+"' versionCode='16' versionName='0.11.1-bee.1'\n",
                    'Signer #1 certificate SHA-256 digest: '+SIGNER+'\nSigner #2 certificate SHA-256 digest: '+SIGNER+'\n'])
    with pytest.raises(a.ArtifactError, match='one pinned'):
        a.AndroidTools(sdk, java).inspect(tmp_path / 'synthetic.apk')


def test_device_target_is_revalidated_before_each_operation(monkeypatch):
    values = iter(['first', 'second'])
    monkeypatch.setattr(a.adb_target, 'command', lambda *args, **kwargs: ['adb', '-d', '-s', next(values), *args])
    seen = []
    monkeypatch.setattr(a, '_run', lambda args, **kwargs: seen.append(args) or '')
    device = a.Device()
    device.run('get-state')
    with pytest.raises(a.ArtifactError, match='target changed'):
        device.run('install', '-r', 'selected.apk')
    assert len(seen) == 1


def test_device_redirection_is_rejected(monkeypatch):
    monkeypatch.setenv('ADB_SERVER_SOCKET', 'tcp:unselected:5037')
    with pytest.raises(a.ArtifactError, match='redirection'):
        a.Device()


def test_missing_selected_target_is_content_free(monkeypatch):
    def missing(*args, **kwargs):
        raise RuntimeError('SENSITIVE_PHONE_IDENTIFIER')
    monkeypatch.setattr(a.adb_target, 'command', missing)
    with pytest.raises(a.ArtifactError) as e:
        a.Device().run('get-state')
    assert 'SENSITIVE' not in str(e.value)


def test_cli_inspect_and_install_are_explicit_actions(candidate, monkeypatch):
    p = argparse.ArgumentParser(); sub = p.add_subparsers(dest='command', required=True)
    commands.add_commands(sub)
    monkeypatch.setattr(a, 'AndroidTools', lambda *x: Tools())
    args = p.parse_args(['artifacts', 'inspect', '--manifest', str(candidate['manifest'])])
    assert commands.run(args)['device_checked'] is False
    with pytest.raises(SystemExit):
        p.parse_args(['artifacts', 'install', '--manifest', str(candidate['manifest']), '--candidate', 'gadget'])


@pytest.mark.parametrize('listing,absent', [('', True), ('package:' + PACKAGE, False), ('package:other', False)])
def test_fire_package_absence_requires_exact_terminal_error_and_independent_empty_query(tmp_path, monkeypatch, listing, absent):
    device = a.Device(); calls = []
    def run(*args, **kwargs):
        calls.append(args)
        if args[:3] == ('shell', 'dumpsys', 'package'):
            return 'Synthetic resolver table\nUnable to find package: ' + PACKAGE + '\n'
        assert args == ('shell', 'pm', 'list', 'packages', '--user', '0', PACKAGE)
        return listing
    monkeypatch.setattr(device, 'run', run)
    if absent:
        assert device.installed(PACKAGE, Tools(), tmp_path) is None
    else:
        with pytest.raises(a.ArtifactError, match='absence is ambiguous'):
            device.installed(PACKAGE, Tools(), tmp_path)
    assert len(calls) == 2


def test_other_package_absence_does_not_bypass_identity_or_query_install(tmp_path, monkeypatch):
    device = a.Device(); calls = []
    def run(*args, **kwargs):
        calls.append(args)
        return 'Unable to find package: another.package\n'
    monkeypatch.setattr(device, 'run', run)
    with pytest.raises(a.ArtifactError, match='identity is incomplete'):
        device.installed(PACKAGE, Tools(), tmp_path)
    assert len(calls) == 1
