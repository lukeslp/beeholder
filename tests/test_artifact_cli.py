"""Offline artifact inspection cannot accidentally load owner authority."""
import json
import sys

import pytest

from freebee import artifact_commands, cli


def test_artifact_cli_runs_before_owner_configuration(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['freebee', 'artifacts', 'inspect', '--manifest', '/synthetic/manifest.json'])
    def forbidden(*args, **kwargs):
        raise AssertionError('Owner credentials must not be loaded')
    monkeypatch.setattr(cli, 'config', forbidden)
    monkeypatch.setattr(artifact_commands, 'run', lambda args: {'device_checked': False})
    cli.main()
    assert json.loads(capsys.readouterr().out) == {'device_checked': False}


def test_artifact_failure_is_content_free_and_does_not_suggest_vault_migration(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['freebee', 'artifacts', 'inspect', '--manifest', '/synthetic/manifest.json'])
    def fail(args):
        raise ValueError('sensitive diagnostic fixture')
    monkeypatch.setattr(artifact_commands, 'run', fail)
    with pytest.raises(SystemExit):
        cli.main()
    output = capsys.readouterr().err
    assert 'ValueError' in output and 'sensitive diagnostic fixture' not in output
    assert 'migrate' not in output and 'Preserve existing app data' in output
