"""Local release-scanner fingerprints; never persist a credential or matched value.

Git worktrees share the common info directory and its enrollment lock. Legacy
plaintext inputs remain readable until explicit migration/enrollment commits every
fingerprint durably, then unlinks those inputs. Scanning itself is read-only.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

NAME = "rtb-secret-fingerprints.json"
LEGACY = "rtb-denylist"
COMPACT = re.compile(r"[\s:\-\"'+,_]")
MAX_LENGTH = 4096


class FingerprintError(RuntimeError):
    """A content-free failure: enrollment/scanning must not continue unchecked."""


def _locations(root):
    result = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir", "--git-dir"],
        cwd=root, capture_output=True, text=True, timeout=10,
    )
    if result.returncode or len(result.stdout.splitlines()) != 2:
        raise FingerprintError("Cannot resolve the release scanner's Git metadata")
    common, current = (Path(value) for value in result.stdout.splitlines())
    info = common / "info"
    legacy = {info / LEGACY, current / "info" / LEGACY}
    legacy.update((common / "worktrees").glob("*/info/" + LEGACY))
    return info, sorted(legacy)


@contextmanager
def _locked(root, exclusive=False):
    info, legacy = _locations(root)
    info.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(info / (NAME + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield info / NAME, legacy
    finally:
        os.close(fd)


def _record(normalization, value):
    return (normalization, len(value), hashlib.sha256(value).hexdigest())


def _fingerprints(values, legacy=False):
    records = set()
    for value in values:
        if not isinstance(value, str):
            raise FingerprintError("Invalid credential for scanner enrollment")
        plain = value.strip().casefold()
        compact = COMPACT.sub("", plain)
        # Retain the legacy scanner's eight-character cutoff even for values
        # containing punctuation that the broader candidate normalizer removes.
        significant = re.sub(r"[\s:\-]", "", plain) if legacy else compact
        if len(significant) < 8:
            if legacy:
                continue
            raise FingerprintError("Credential is too short for scanner enrollment")
        for mode, text in (("casefold", plain), ("compact", compact)):
            if len(text) < 8:
                continue
            encoded = text.encode("utf-8")
            if len(encoded) > MAX_LENGTH:
                raise FingerprintError("Credential exceeds scanner enrollment limit")
            records.add(_record(mode, encoded))
        if len(compact) >= 8 and re.fullmatch("[0-9a-f]+", compact) and len(compact) % 2 == 0:
            records.add(_record("bytes", bytes.fromhex(compact)))
    return records


def _read(path, legacy):
    records = set()
    if path.exists():
        value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
        if not isinstance(value, dict) or set(value) != {"version", "records"} or type(value["version"]) is not int or value["version"] != 1 or not isinstance(value["records"], list):
            raise FingerprintError("Invalid release scanner fingerprint metadata")
        for record in value["records"]:
            if not isinstance(record, dict) or set(record) != {"normalization", "length", "sha256"}:
                raise FingerprintError("Invalid release scanner fingerprint record")
            mode, length, digest = (record[key] for key in ("normalization", "length", "sha256"))
            minimum = 4 if mode == "bytes" else 8
            if mode not in ("casefold", "compact", "bytes") or type(length) is not int or not minimum <= length <= MAX_LENGTH or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                raise FingerprintError("Invalid release scanner fingerprint record")
            records.add((mode, length, digest))
    for old in legacy:
        if old.exists():
            lines = old.read_text(encoding="utf-8").splitlines()
            records.update(_fingerprints((line for line in lines if line.strip() and not line.strip().startswith("#")), legacy=True))
    return records


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise FingerprintError("Duplicate release scanner metadata field")
        result[key] = value
    return result


def load(root):
    """Read fingerprints plus legacy compatibility, without migrating metadata."""
    try:
        with _locked(root) as (path, legacy):
            return _read(path, legacy)
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        raise FingerprintError("Cannot read release scanner fingerprints") from None


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def enroll(root, values=()):
    """Commit hashes before removing legacy inputs; an empty values list migrates."""
    try:
        additions = _fingerprints(values)
        with _locked(root, exclusive=True) as (path, legacy):
            previous = _read(path, legacy)
            records = previous | additions
            if path.exists() and records == previous and not any(old.exists() for old in legacy):
                return len(records)
            payload = {"version": 1, "records": [dict(normalization=mode, length=length, sha256=digest) for mode, length, digest in sorted(records)]}
            fd, temporary = tempfile.mkstemp(prefix=NAME + ".", suffix=".tmp", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    json.dump(payload, out, separators=(",", ":"))
                    out.write("\n"); out.flush(); os.fsync(out.fileno())
                os.replace(temporary, path)
                _sync_dir(path.parent)
                for old in legacy:
                    if old.exists():
                        old.unlink()
                        _sync_dir(old.parent)
            finally:
                Path(temporary).unlink(missing_ok=True)
            return len(records)
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        raise FingerprintError("Cannot commit release scanner fingerprints") from None


def scan(data, records):
    """Match normalized sliding windows without retaining their original values.

    Cost is proportional to content size times distinct enrolled lengths, rather
    than number of credentials. Generic RTB-format detection stays upstream.
    """
    targets = {}
    for mode, length, digest in records:
        targets.setdefault(mode, {}).setdefault(length, set()).add(digest)
    streams = [(data, targets.get("bytes", {}))]
    # Preserve invalid binary bytes while still finding text pasted into a
    # binary file. Decoded-hex byte fingerprints are scanned independently.
    plain = data.decode("utf-8", errors="surrogateescape").casefold()
    streams.extend(((plain.encode("utf-8", errors="surrogateescape"), targets.get("casefold", {})),
                    (COMPACT.sub("", plain).encode("utf-8", errors="surrogateescape"), targets.get("compact", {}))))
    merged = {}
    for content, lengths in streams:
        combined = merged.setdefault(content, {})
        for length, hashes in lengths.items():
            combined.setdefault(length, set()).update(hashes)
    for content, lengths in merged.items():
        view = memoryview(content)
        for length, hashes in lengths.items():
            for start in range(len(content) - length + 1):
                if hashlib.sha256(view[start:start + length]).hexdigest() in hashes:
                    return ["enrolled secret fingerprint matched"]
    return []
