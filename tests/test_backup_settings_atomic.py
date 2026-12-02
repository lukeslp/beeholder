"""Synthetic settings commits must never publish a missing receipt gate."""
import copy
import json
import threading

import pytest

from freebee import backup_commands as commands, recovery
from test_backup_commands import parse, selected


def hooks(selected, tmp_path):
    path, settings = selected
    sink = tmp_path / 'reviewed-sink'; sink.write_text('#!/bin/sh\nexit 0\n'); sink.chmod(0o700)
    verifier = tmp_path / 'reviewed-verifier'; verifier.write_text('#!/bin/sh\nexit 0\n'); verifier.chmod(0o700)
    settings.update(receipt_sink=str(sink), receipt_sink_sha256=recovery.sha(sink),
        recovery_identity=None, independent_verifier=str(verifier), independent_verifier_sha256=recovery.sha(verifier),
        state_path=str(tmp_path/'explicit.state.json'), timezone='UTC', hour=7)
    recovery.write_json(path, settings)
    return path, settings, sink, verifier


def run_schedule(path, settings, *flags):
    return commands.run(parse(['schedule', '--settings', str(path), *flags]), settings['config_path'], settings['data_path'])


def intercept_writes(monkeypatch, writer):
    # The old implementation used both entry points for its two separate writes.
    monkeypatch.setattr(commands.backup_schedule, 'write_json', writer)
    monkeypatch.setattr(commands.recovery, 'write_json', writer)


@pytest.mark.parametrize('after_replace', [False, True])
def test_crash_during_settings_commit_keeps_complete_old_or_new_receipt_gate(selected, tmp_path, monkeypatch, after_replace):
    path, before, _, _ = hooks(selected, tmp_path)
    original_bytes = path.read_bytes(); real_write = recovery.write_json; commits = []
    def crash(target, value):
        commits.append(copy.deepcopy(value))
        if after_replace: real_write(target, value)
        raise OSError('Synthetic settings write or directory-fsync interruption')
    intercept_writes(monkeypatch, crash)
    with pytest.raises(OSError): run_schedule(path, before, '--pin', '20261105T030000-00000002')
    saved = json.loads(path.read_bytes())
    for key in ('receipt_sink', 'receipt_sink_sha256', 'independent_verifier', 'independent_verifier_sha256'):
        assert saved[key] == before[key]
        assert commits[0][key] == before[key]
    assert len(commits) == 1
    if after_replace: assert saved['pins'] == ['20261105T030000-00000002']
    else: assert path.read_bytes() == original_bytes


def test_concurrent_scheduler_reader_sees_complete_gate_at_first_atomic_publication(selected, tmp_path, monkeypatch):
    path, before, _, _ = hooks(selected, tmp_path)
    real_write = recovery.write_json; entered, release = threading.Event(), threading.Event()
    commits, errors = [], []
    def paused(target, value):
        real_write(target, value)
        commits.append(copy.deepcopy(value)); entered.set()
        assert release.wait(3)
    intercept_writes(monkeypatch, paused)
    def edit():
        try: run_schedule(path, before, '--quota-gib', '450')
        except BaseException as error: errors.append(error)
    writer = threading.Thread(target=edit); writer.start()
    try:
        assert entered.wait(3)
        # This is the same reader the scheduled job and receiver use. It must
        # never accept a valid-looking intermediate settings file without sink.
        seen = commands.read_settings(path)
        assert seen['receipt_sink'] == before['receipt_sink']
        assert seen['receipt_sink_sha256'] == before['receipt_sink_sha256']
        assert seen['independent_verifier_sha256'] == before['independent_verifier_sha256']
        assert seen['quota_bytes'] == 450 * 1024**3
    finally:
        release.set(); writer.join(3)
    assert not writer.is_alive() and not errors and len(commits) == 1


@pytest.mark.parametrize('flags', [('--pin', '20261105T030000-00000003'), ('--reserve-gib', '150'), ('--no-enabled',)])
def test_non_hook_edits_preserve_reviewed_hook_pins_and_existing_schedule(selected, tmp_path, flags):
    path, before, _, _ = hooks(selected, tmp_path)
    run_schedule(path, before, *flags)
    saved = commands.read_settings(path)
    for key in ('receipt_sink', 'receipt_sink_sha256', 'independent_verifier_sha256', 'state_path', 'timezone', 'hour', 'enabled_at'):
        assert saved[key] == before[key]


@pytest.mark.parametrize('kind', ['receipt_sink', 'independent_verifier'])
def test_script_changed_during_non_hook_edit_is_not_silently_repinned(selected, tmp_path, monkeypatch, kind):
    path, before, sink, verifier = hooks(selected, tmp_path)
    original = path.read_bytes(); real_read = commands.read_settings; seen = []
    def concurrent_change(*args, **kwargs):
        value = real_read(*args, **kwargs)
        if not seen:
            seen.append(1)
            (sink if kind == 'receipt_sink' else verifier).write_text('#!/bin/sh\nexit 1\n')
        return value
    monkeypatch.setattr(commands, 'read_settings', concurrent_change)
    with pytest.raises(commands.BackupCommandError, match='changed'):
        run_schedule(path, before, '--pin', '20261105T030000-00000004')
    assert path.read_bytes() == original


def test_only_explicit_receipt_removal_drops_both_hook_fields_and_keeps_verifier_pin(selected, tmp_path):
    path, before, _, _ = hooks(selected, tmp_path)
    run_schedule(path, before, '--no-receipt-sink')
    saved = commands.read_settings(path)
    assert 'receipt_sink' not in saved and 'receipt_sink_sha256' not in saved
    assert saved['independent_verifier_sha256'] == before['independent_verifier_sha256']


def test_actual_directory_fsync_failure_leaves_full_gate_in_published_settings(selected, tmp_path, monkeypatch):
    path, before, _, _ = hooks(selected, tmp_path)
    def uncertain(_): raise OSError('Synthetic directory fsync failure after atomic rename')
    monkeypatch.setattr(recovery, 'fsync_dir', uncertain)
    with pytest.raises(OSError): run_schedule(path, before, '--pin', '20261105T030000-00000005')
    saved = commands.read_settings(path)
    assert saved['pins'] == ['20261105T030000-00000005']
    for key in ('receipt_sink', 'receipt_sink_sha256', 'independent_verifier_sha256'):
        assert saved[key] == before[key]
    assert not list(tmp_path.glob('backup.json.tmp-*'))


def test_oversized_candidate_fails_before_any_settings_write(selected, tmp_path, monkeypatch):
    path, before, _, _ = hooks(selected, tmp_path)
    original = path.read_bytes()
    def unexpected(*args): pytest.fail('Oversized candidate was published')
    intercept_writes(monkeypatch, unexpected)
    with pytest.raises(commands.BackupCommandError, match='exceed'):
        run_schedule(path, before, '--volume-uuid', 'x' * commands.MAX_SETTINGS)
    assert path.read_bytes() == original


def test_explicit_verifier_reconfiguration_changes_only_its_reviewed_pin(selected, tmp_path):
    path, before, _, verifier = hooks(selected, tmp_path)
    verifier.write_text('#!/bin/sh\nexit 1\n')
    run_schedule(path, before, '--independent-verifier', str(verifier))
    saved = commands.read_settings(path)
    assert saved['independent_verifier_sha256'] == recovery.sha(verifier) != before['independent_verifier_sha256']
    assert saved['receipt_sink_sha256'] == before['receipt_sink_sha256']


def test_explicit_receipt_removal_works_when_old_hook_is_unavailable(selected, tmp_path):
    path, before, sink, _ = hooks(selected, tmp_path)
    sink.unlink()
    run_schedule(path, before, '--no-receipt-sink')
    saved = commands.read_settings(path)
    assert 'receipt_sink' not in saved and 'receipt_sink_sha256' not in saved
    assert saved['independent_verifier_sha256'] == before['independent_verifier_sha256']
