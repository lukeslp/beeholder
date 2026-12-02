"""The debug bridge permission must protect the exact receiver, not another node."""
import importlib.util
from pathlib import Path
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("manifest_builder", ROOT / "tools/build_android.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def manifest(receiver='', application='', package=builder.PACKAGE, extra=''):
    return (f'<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}">'
            f'{extra}<application {application}>{receiver}</application></manifest>')


def receiver(name='.service.DebugReceiver', **attributes):
    attributes = {'name': name, 'exported': 'true', **attributes}
    return '<receiver ' + ' '.join(f'android:{key}="{value}"' for key, value in attributes.items()) + '/>'


@pytest.mark.parametrize('name', ['.service.DebugReceiver', builder.DEBUG_RECEIVER])
def test_exact_receiver_direct_permission(name):
    result = builder.validate_debug_manifest(manifest(receiver(name, permission='android.permission.DUMP')))
    assert result == {'package': builder.PACKAGE, 'receiver': builder.DEBUG_RECEIVER,
                      'effective_permission': 'android.permission.DUMP', 'enabled': True, 'exported': True}


def test_inherited_application_permission_is_effective():
    result = builder.validate_debug_manifest(manifest(receiver(), 'android:permission="android.permission.DUMP"'))
    assert result['effective_permission'] == 'android.permission.DUMP'


@pytest.mark.parametrize('xml', [
    manifest(receiver(), extra='<uses-permission android:name="android.permission.DUMP"/>'),
    manifest(receiver() + receiver('.OtherReceiver', permission='android.permission.DUMP')),
    manifest(receiver(permission=''), 'android:permission="android.permission.DUMP"'),
    manifest(receiver(permission='android.permission.INTERNET')),
    manifest(receiver(permission='@string/bridge_permission')),
    manifest(receiver(permission='android.permission.DUMP', enabled='false')),
    manifest(receiver(permission='android.permission.DUMP', enabled='@bool/bridge_enabled')),
    manifest(receiver(permission='android.permission.DUMP'), 'android:enabled="false"'),
    manifest(receiver(permission='android.permission.DUMP', exported='false')),
    manifest(receiver(permission='android.permission.DUMP', exported='@bool/exported')),
    manifest(receiver(permission='android.permission.DUMP'), package='com.example.other'),
    manifest(receiver('com.example.service.DebugReceiver', permission='android.permission.DUMP')),
    manifest(receiver('DebugReceiver', permission='android.permission.DUMP')),
    manifest(receiver(permission='android.permission.DUMP') * 2),
    manifest(),
    '<not-a-manifest/>',
    '<manifest>',
])
def test_unprotected_wrong_duplicate_or_unresolved_receiver_refused(xml):
    with pytest.raises(SystemExit):
        builder.validate_debug_manifest(xml)


def test_analyzer_result_is_parsed_without_printing_manifest(tmp_path, monkeypatch, capsys):
    analyzer = tmp_path / 'cmdline-tools/latest/bin/apkanalyzer'
    analyzer.parent.mkdir(parents=True)
    analyzer.touch()
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0, manifest(receiver(permission='android.permission.DUMP')), '')

    monkeypatch.setattr(builder.subprocess, 'run', run)
    environment = {'ANDROID_HOME': str(tmp_path)}
    result = builder.verify_debug_manifest(Path('synthetic.apk'), environment)
    assert result['receiver'] == builder.DEBUG_RECEIVER
    assert calls[0][0] == [str(analyzer), 'manifest', 'print', 'synthetic.apk']
    assert calls[0][1]['env'] is environment
    assert calls[0][1]['timeout'] == 60
    assert not capsys.readouterr().out


def test_analyzer_failure_or_missing_tool_does_not_claim_verification(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        builder.verify_debug_manifest(Path('synthetic.apk'), {'ANDROID_HOME': str(tmp_path)})
    analyzer = tmp_path / 'cmdline-tools/latest/bin/apkanalyzer'
    analyzer.parent.mkdir(parents=True)
    analyzer.touch()
    monkeypatch.setattr(builder.subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess([], 1, '', 'synthetic error'))
    with pytest.raises(SystemExit):
        builder.verify_debug_manifest(Path('synthetic.apk'), {'ANDROID_HOME': str(tmp_path)})


def test_analyzer_timeout_does_not_emit_its_captured_output(tmp_path, monkeypatch, capsys):
    analyzer = tmp_path / 'cmdline-tools/latest/bin/apkanalyzer'
    analyzer.parent.mkdir(parents=True)
    analyzer.touch()

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 60, output='synthetic-unprinted-manifest')

    monkeypatch.setattr(builder.subprocess, 'run', timeout)
    with pytest.raises(SystemExit, match='Could not read'):
        builder.verify_debug_manifest(Path('synthetic.apk'), {'ANDROID_HOME': str(tmp_path)})
    assert not capsys.readouterr().out


def test_run_helper_defaults_to_filtered_environment(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'synthetic-secret')
    seen = []
    monkeypatch.setattr(builder.subprocess, 'run', lambda args, **kw: seen.append(kw))
    builder.run(['synthetic-program'])
    assert seen[0]['check'] is True
    assert 'OPENAI_API_KEY' not in seen[0]['env']
