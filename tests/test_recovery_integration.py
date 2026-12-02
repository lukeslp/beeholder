import asyncio
import json

import pytest

from freebee import cli, backup_commands, history_migration
from freebee.server import App
from freebee.vault import VaultLocked
from test_composition import cfg, FakeEngine, make_app, create, headers


def test_cli_recovery_and_history_enrollment_precede_runtime_credentials(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs): raise AssertionError('Loaded active runtime credentials')
    monkeypatch.setattr(cli, 'config', forbidden)
    seen = []
    monkeypatch.setattr(backup_commands, 'run', lambda args, config, data: seen.append(args.backup_action) or {'isolated': True})
    monkeypatch.setattr('sys.argv', ['freebee', 'backup', 'verify', '--archive', str(tmp_path/'archive'), '--identity', str(tmp_path/'identity'), '--sha256', 'a'*64])
    cli.main(); assert json.loads(capsys.readouterr().out)['isolated'] and seen == ['verify']
    monkeypatch.setattr(history_migration, 'enroll', lambda data, config: {'enrolled': True})
    monkeypatch.setattr('sys.argv', ['freebee', '--data-dir', str(tmp_path), 'vault', 'enroll-history'])
    cli.main(); assert json.loads(capsys.readouterr().out)['enrolled']


def test_receiver_refuses_unenrolled_history_before_any_derived_write(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        catalog = app.vault.read_json('catalog')
        catalog.pop('history_schema')
        app.vault.write_json('catalog', catalog)
        before = {p.name:p.read_bytes() for p in app.vault.root.iterdir()}
        with pytest.raises(VaultLocked, match='History enrollment required'):
            App(cfg(), tmp_path, engine_factory=FakeEngine)
        assert {p.name:p.read_bytes() for p in app.vault.root.iterdir()} == before
        app.close_recall(); app.backups.close()
    asyncio.run(run())


def test_backup_http_hook_keeps_owner_local_authority_and_status_is_read_only(tmp_path):
    async def run():
        app = make_app(tmp_path)
        try:
            target='/freebee/api/backup/status'
            assert app.route('GET', target, headers(), b'').status == 200
            assert app.route('GET', target, headers(authorization='Bearer synthetic-collector'), b'').status == 401
            assert app.route('POST', '/freebee/api/backup/create', headers(), b'{"settings":"relative.json"}').status == 400
            status=json.loads(app.route('GET','/freebee/api/status',headers(),b'').body)
            assert status['backup']['last_result']=='not_started' and not status['backup']['running']
            assert 'settings' not in json.dumps(status['backup'])
        finally: app.close_recall(); app.backups.close()
    asyncio.run(run())
