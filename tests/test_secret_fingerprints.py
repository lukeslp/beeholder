import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from freebee import secret_fingerprints as fingerprints


def git(root, *args):
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=root,
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "--quiet")
    return tmp_path


def metadata(repo):
    return fingerprints._locations(repo)[0] / fingerprints.NAME


def test_enrollment_has_only_fingerprints_and_detects_normalized_synthetic_values(repo):
    secret = "a1b2C3d4E5f6a7b8"
    fingerprints.enroll(repo, [secret])
    raw = metadata(repo).read_bytes()
    assert secret.encode() not in raw and secret.lower().encode() not in raw
    assert metadata(repo).stat().st_mode & 0o777 == 0o600
    assert not (metadata(repo).parent / fingerprints.LEGACY).exists()
    records = fingerprints.load(repo)
    variants = [secret.encode(), secret.upper().encode(),
                (" : - ".join(secret)).encode(),
                ('"' + secret[:8] + '" + "' + secret[8:] + '"').encode(),
                b"\xffprefix" + bytes.fromhex(secret) + b"suffix", bytes.fromhex(secret),
                b"\xff" + secret.upper().encode() + b"\xfe"]
    for value in variants:
        reasons = fingerprints.scan(b"prefix " + value + b" suffix", records)
        assert reasons and secret.lower() not in " ".join(reasons).lower()
    assert not fingerprints.scan(b"different harmless text", records)


def test_matching_equal_streams_combines_different_normalizations(repo):
    fingerprints.enroll(repo, ["0123456789abcdef", "target-abcd-1234"])
    assert fingerprints.scan(b"targetabcd1234", fingerprints.load(repo))


def test_unicode_casefold_and_quoted_separator_variants(repo):
    fingerprints.enroll(repo, ["Stra\u00dfeSecret42"])
    assert fingerprints.scan(b"STRASSESECRET42", fingerprints.load(repo))
    assert fingerprints.scan(b"strasse_' + 'secret42", fingerprints.load(repo))


def test_legacy_read_is_compatible_and_migration_does_not_copy_plaintext(repo):
    path = metadata(repo); old = path.parent / fingerprints.LEGACY
    old.write_text("# ignored comment\nshort\nAA:BB:CC:DD:EE:FF\n", encoding="utf-8")
    records = fingerprints.load(repo)
    assert not path.exists() and old.exists()
    assert fingerprints.scan(b"aa bb cc dd ee ff", records)
    fingerprints.enroll(repo)
    assert not old.exists() and fingerprints.load(repo) == records
    assert b"aabbccddeeff" not in path.read_bytes()


def test_legacy_punctuation_does_not_reduce_existing_raw_detection(repo):
    old = metadata(repo).parent / fingerprints.LEGACY
    old.write_text("'''abcd'''\n")
    records = fingerprints.load(repo)
    assert fingerprints.scan(b"'''ABCD'''", records)
    fingerprints.enroll(repo)
    assert fingerprints.scan(b"'''ABCD'''", fingerprints.load(repo))


def test_repeated_enrollment_does_not_rewrite_current_metadata(repo, monkeypatch):
    fingerprints.enroll(repo, ["synthetic-existing-value"])
    def unexpected(*args):
        raise AssertionError("Unchanged enrollment should not rewrite metadata")
    monkeypatch.setattr(fingerprints.os, "replace", unexpected)
    fingerprints.enroll(repo, ["synthetic-existing-value"])


def test_linked_worktrees_share_enrollment_lock_and_migrate_both_legacy_locations(repo, tmp_path):
    git(repo, "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.invalid",
        "commit", "--allow-empty", "--quiet", "-m", "synthetic")
    linked = tmp_path / "linked"
    git(repo, "worktree", "add", "--quiet", "--detach", str(linked))
    info, legacy_paths = fingerprints._locations(linked)
    assert metadata(repo) == info / fingerprints.NAME
    own = next(path for path in legacy_paths if path.parent != info)
    own.parent.mkdir(parents=True, exist_ok=True)
    own.write_text("worktree-synthetic-secret\n")
    common = info / fingerprints.LEGACY
    common.write_text("shared-synthetic-secret\n")
    fingerprints.enroll(linked, ["new-synthetic-secret"])
    assert not own.exists() and not common.exists()
    records = fingerprints.load(repo)
    assert records == fingerprints.load(linked)
    for value in (b"worktree-synthetic-secret", b"shared-synthetic-secret", b"new-synthetic-secret"):
        assert fingerprints.scan(value, records)


def test_process_enrollments_do_not_lose_records(repo):
    source = str(Path(__file__).resolve().parents[1] / "src")
    code = "import sys; from freebee.secret_fingerprints import enroll; enroll(sys.argv[1], [sys.stdin.read()])"
    values = ["parallel-synthetic-value-%02d" % index for index in range(8)]
    def run(value):
        subprocess.run([sys.executable, "-c", code, str(repo)], input=value, text=True,
                       env=dict(os.environ, PYTHONPATH=source), check=True, capture_output=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(run, values))
    records = fingerprints.load(repo)
    for value in values:
        assert fingerprints.scan(value.encode(), records)


@pytest.mark.parametrize("value", [
    {"version": True, "records": []}, {"version": 2, "records": []},
    {"version": 1, "records": [{"normalization": "bytes", "length": True, "sha256": "0" * 64}]},
    {"version": 1, "records": [{"normalization": "unknown", "length": 32, "sha256": "0" * 64}]},
    {"version": 1, "records": [{"normalization": "casefold", "length": 32, "sha256": "not-a-digest"}]},
    {"version": 1, "records": [], "unexpected": "synthetic-private-value"},
])
def test_invalid_records_fail_closed_without_replacing_legacy(repo, value):
    path = metadata(repo); path.write_text(json.dumps(value))
    old = path.parent / fingerprints.LEGACY; old.write_text("synthetic-private-value\n")
    before = path.read_bytes()
    for action in (lambda: fingerprints.load(repo), lambda: fingerprints.enroll(repo, ["another-synthetic-value"])):
        with pytest.raises(fingerprints.FingerprintError) as error:
            action()
        assert "synthetic-private-value" not in str(error.value)
        assert path.read_bytes() == before and old.exists()


def test_duplicate_json_keys_are_invalid(repo):
    metadata(repo).write_text('{"version":1,"records":[],"records":[]}')
    with pytest.raises(fingerprints.FingerprintError):
        fingerprints.load(repo)


@pytest.mark.parametrize("failure", ["replace", "sync"])
def test_failed_fingerprint_commit_preserves_legacy_and_is_content_free(repo, monkeypatch, failure):
    path = metadata(repo); old = path.parent / fingerprints.LEGACY
    old.write_text("legacy-synthetic-secret\n")
    def fail(*args):
        raise OSError("synthetic filesystem failure")
    if failure == "replace":
        monkeypatch.setattr(fingerprints.os, "replace", fail)
    else:
        monkeypatch.setattr(fingerprints, "_sync_dir", fail)
    with pytest.raises(fingerprints.FingerprintError) as error:
        fingerprints.enroll(repo, ["new-synthetic-secret"])
    assert "synthetic-secret" not in str(error.value) and old.exists()
    assert not list(path.parent.glob(fingerprints.NAME + ".*.tmp"))
    if path.exists():
        assert b"synthetic-secret" not in path.read_bytes()


def test_vault_and_runtime_use_fingerprints_with_injected_vault_key(repo, monkeypatch):
    from freebee import runtime, upstream, vault
    monkeypatch.setattr(upstream, "ROOT", repo)
    vault.enroll_secret("share-synthetic-credential")
    monkeypatch.setattr(runtime, "ROOT", repo)
    # Exercise the production key=None enrollment branch without a Keychain call.
    actual_vault = vault.Vault
    monkeypatch.setattr(vault, "Vault", lambda root, key: actual_vault(root, bytes(range(32))))
    values = runtime.config(repo / "private" / "app-config.json")
    records = fingerprints.load(repo)
    for value in ["share-synthetic-credential", *(values[key] for key in ("token", "browser_cookie", "collector_token"))]:
        assert fingerprints.scan(value.encode(), records)
        assert value.encode() not in metadata(repo).read_bytes()
    assert not (metadata(repo).parent / fingerprints.LEGACY).exists()
    def fail(*args):
        raise fingerprints.FingerprintError("synthetic enrollment failure")
    monkeypatch.setattr(fingerprints, "enroll", fail)
    with pytest.raises(fingerprints.FingerprintError):
        runtime.config(repo / "private" / "app-config.json")
    with pytest.raises(fingerprints.FingerprintError):
        vault.enroll_secret("new-synthetic-share-credential")
