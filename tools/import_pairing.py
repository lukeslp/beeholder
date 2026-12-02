#!/usr/bin/env python3
"""Import a Bee token from a local capture without printing token or key material.

Reuses pinned FreeBee's HCI/ATT reassembler and token store. Adds Android bugreport
ZIP support and refuses ambiguous captures. No Bluetooth or network operations.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import struct
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "upstream/beefree/mac/src"))
from beekit import hcilog, keystore  # noqa: E402
from beekit import protocol as p  # noqa: E402

MAX_CAPTURE_BYTES = 256 * 1024 * 1024


def tokens_from_blob(blob: bytes) -> list[p.SealedToken]:
    if not blob.startswith(hcilog.BTSNOOP_MAGIC):
        raise ValueError("Expected a raw BTSnoop capture in the ZIP member")
    if len(blob) < 16:
        raise ValueError("Truncated BTSnoop header")
    tokens = []
    frames = hcilog.l2cap_frames(hcilog.read_btsnoop(blob))
    for _ts, _conn, _attr, value in hcilog.att_writes(frames):
        if value.startswith(hcilog.SET_KEY_PREFIX):
            tokens.append(p.SealedToken.parse(value[2:]))
    return tokens


def collect_tokens(capture: Path) -> list[p.SealedToken]:
    if not capture.is_file():
        raise ValueError("Capture must be a file")
    if zipfile.is_zipfile(capture):
        tokens = []
        with zipfile.ZipFile(capture) as archive:
            members = [m for m in archive.infolist()
                       if not m.is_dir() and "btsnoop" in Path(m.filename).name.lower()]
            if not members:
                raise ValueError("Bugreport has no BTSnoop member; logging may not have been enabled")
            if sum(m.file_size for m in members) > MAX_CAPTURE_BYTES:
                raise ValueError("BTSnoop members exceed 256 MiB; select a smaller raw log")
            for member in members:
                if member.flag_bits & 0x1:
                    raise ValueError("Encrypted BTSnoop members are not supported")
                with archive.open(member) as handle:
                    blob = handle.read(MAX_CAPTURE_BYTES + 1)
                if len(blob) > MAX_CAPTURE_BYTES:
                    raise ValueError("BTSnoop member exceeds 256 MiB; select a smaller raw log")
                if blob.startswith(hcilog.BTSNOOP_MAGIC):
                    tokens.extend(tokens_from_blob(blob))
        return tokens
    if capture.stat().st_size > MAX_CAPTURE_BYTES:
        raise ValueError("Capture exceeds 256 MiB; select a smaller raw log")
    return [hit.token for hit in hcilog.find_key_tokens(capture)]


def import_capture(capture: Path, output: Path) -> str:
    unique = {token.raw: token for token in collect_tokens(capture)}
    if not unique:
        raise ValueError("No complete SetEncryptionKey token found; preserve the capture and inspect logging")
    if len(unique) != 1:
        raise ValueError("Multiple distinct tokens found; select one pairing capture before importing")
    token = next(iter(unique.values()))
    keystore.save(token, source=str(capture.resolve()), path=output)
    return hashlib.sha256(token.raw).hexdigest()[:12]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "private/beekit-secrets.json")
    args = parser.parse_args()
    try:
        fingerprint = import_capture(args.capture, args.output)
    except (ValueError, OSError, zipfile.BadZipFile, struct.error, RuntimeError, IndexError, KeyError, UnicodeError):
        # Do not echo binary parser errors: malformed input could contain secrets.
        print("Import failed: no single valid token could be imported. Preserve the capture locally.", file=sys.stderr)
        return 1
    print(f"Imported one token (fingerprint {fingerprint}) to {args.output}; permissions 0600.")
    print("Token and AES key were not printed. Keep this file and the original capture private.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
