"""Synthetic receipt copies only; no network, real archive, identity or key."""
import hashlib
import json
from pathlib import Path
import sys
import time

import pytest

from freebee import backup_commands as commands, recovery
from freebee.recovery_receipts import callback, encoded_receipt
from test_recovery import app, crypto, policy, backup


def receipt():
    return {'format': recovery.FORMAT, 'snapshot': '20261105T030000-12345678',
            'created_at': '2026-11-05T03:00:00+00:00', 'ciphertext_sha256': 'a' * 64,
            'ciphertext_bytes': 100, 'verified': True, 'independent_keys_verified': True,
            'details': {'entries_verified': 1, 'audio_journals_authenticated': 1,
                        'objects_authenticated': 4, 'all_file_hashes_match': True,
                        'format': recovery.FORMAT, 'snapshot': '20261105T030000-12345678',
                        'ciphertext_sha256': 'a' * 64}}


def executable(tmp_path, body):
    p = tmp_path / 'reviewed-receipt-sink'
    p.write_text('#!' + sys.executable + '\n' + body)
    p.chmod(0o700)
    return p


def test_exact_json_readback_is_idempotent_private_and_has_no_inherited_secrets(tmp_path, monkeypatch):
    destination = tmp_path / 'independent.json'
    marker = tmp_path / 'environment.json'
    sink = executable(tmp_path, '''import sys,json,hashlib,os
from pathlib import Path
raw=sys.stdin.buffer.read()
receipt=json.loads(raw)
p=Path(%r)
if p.exists(): assert p.read_bytes()==raw
else:
 with p.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
Path(%r).write_text(json.dumps({'argv':sys.argv[1:],'secret':'OPENAI_API_KEY' in os.environ,'bash_env':'BASH_ENV' in os.environ}))
print(json.dumps({'snapshot':receipt['snapshot'],'receipt_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'retained':True}))
''' % (str(destination), str(marker)))
    monkeypatch.setenv('OPENAI_API_KEY', 'synthetic-secret')
    monkeypatch.setenv('BASH_ENV', 'untrusted')
    retain = callback(sink, recovery.sha(sink), commands.safe_environment())
    assert retain(receipt()) and retain(receipt())
    assert destination.read_bytes() == encoded_receipt(receipt())
    local = tmp_path / 'local-receipt.json'
    recovery.write_json(local, receipt())
    assert destination.read_bytes() == local.read_bytes()
    assert destination.stat().st_mode & 0o777 == 0o600
    assert json.loads(marker.read_text()) == {'argv': [], 'secret': False, 'bash_env': False}


@pytest.mark.parametrize('body', [
    "import sys;sys.stdin.buffer.read();print('not JSON')",
    "import sys,json;sys.stdin.buffer.read();print(json.dumps({'retained':True}))",
    "import sys;sys.stdin.buffer.read();sys.stdout.write('x'*1000000)",
    "import sys;sys.stdin.buffer.read();sys.exit(7)",
])
def test_invalid_or_unbounded_ack_cannot_claim_independent_retention(tmp_path, body):
    sink = executable(tmp_path, body)
    retain = callback(sink, recovery.sha(sink), commands.safe_environment(), timeout=2)
    with pytest.raises(recovery.RecoveryError):
        retain(receipt())


def test_a_trickling_or_stalled_sink_has_an_absolute_deadline(tmp_path):
    sink = executable(tmp_path, 'import time;time.sleep(5)')
    retain = callback(sink, recovery.sha(sink), commands.safe_environment(), timeout=.1)
    start = time.monotonic()
    with pytest.raises(recovery.RecoveryError, match='timed out'):
        retain(receipt())
    assert time.monotonic() - start < 2


def test_changed_executable_or_unverified_oversized_receipt_is_not_sent(tmp_path):
    sink = executable(tmp_path, "raise AssertionError('must not run')")
    retain = callback(sink, recovery.sha(sink), commands.safe_environment())
    with pytest.raises(recovery.RecoveryError, match='Only verified'):
        retain(dict(receipt(), verified=False))
    with pytest.raises(recovery.RecoveryError, match='bound'):
        retain(dict(receipt(), unexpected='x' * 65536))
    sink.write_text('#!changed\n')
    with pytest.raises(recovery.RecoveryError, match='changed'):
        retain(receipt())


def test_lost_or_invalid_readback_keeps_the_previous_latest_and_never_prunes(tmp_path, app, crypto, policy, monkeypatch):
    previous = backup(app, policy, crypto)
    sink = executable(tmp_path, "import sys;sys.stdin.buffer.read();print('{}')")
    retain = callback(sink, recovery.sha(sink), commands.safe_environment())
    from freebee import backup_schedule
    monkeypatch.setattr(backup_schedule, 'prune_verified', lambda *a, **k: pytest.fail('Failed receipt pruned backups'))
    with pytest.raises(recovery.RecoveryError, match='readback'):
        backup(app, policy, crypto, receipt_sink=retain, prune=True)
    assert json.loads((policy.root / 'latest.json').read_text())['snapshot'] == previous['snapshot']
    assert (policy.root / 'snapshots' / previous['snapshot'] / 'payload.tar.age').is_file()
