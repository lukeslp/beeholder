#!/usr/bin/env python3
"""Check release candidates with the pinned Release the Bee token scanner.

Adds this project's artifact exclusions. Findings never include matched content.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "upstream/release-the-bee/tools/secret_guard.py"
spec = importlib.util.spec_from_file_location("rtb_secret_guard", SOURCE)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
# This entrypoint also runs under system Python from Git hooks: stdlib only.
sys.path.insert(0, str(ROOT / "src"))
from freebee import secret_fingerprints

EXCLUDED = [
    "private/*", "captures/*", "recordings/*", "**/.venv/*", ".venv/*",
    "*.apk", "*.bin", "*.hex", "*.zip", "*.log", "*.btsnoop", "*.pklg",
    "*.aac", "*.wav", "*.m4a", "*.mp3", "*.xml", "*.pem", "*.key",
    "*secrets*.json", "*.sqlite", "*.sqlite3", "*.db", "*.jsonl", "*.srt", "*.vtt",
    ".env", ".env.*", ".DS_Store",
]

# Conventional, reviewed Android source only. Phone UI dumps and generated build
# XML remain artifacts, even when placed somewhere under android/. Allowed source
# still passes through the exact same token/fingerprint content scanner.
ANDROID_SOURCE_XML = re.compile(
    r"android/(?:app|collector-core)/src/(?:main|debug|test|androidTest)/"
    r"(?:AndroidManifest\.xml|res/(?:values|drawable|mipmap)(?:-[a-zA-Z0-9+]+)*/"
    r"[a-z][a-z0-9_]*\.xml)"
)


def blocked(path: str) -> bool:
    if ANDROID_SOURCE_XML.fullmatch(path):
        return bool(guard.path_blocked(path))
    return bool(guard.path_blocked(path) or any(
        guard.fnmatch.fnmatch(path, pattern)
        or guard.fnmatch.fnmatch(Path(path).name, pattern) for pattern in EXCLUDED
    ))


def scan_content(data: bytes, fingerprints) -> list[str]:
    reasons = guard.scan_bytes(data, [])
    reasons.extend(secret_fingerprints.scan(data, fingerprints))
    # Upstream treats UTF-8-decodable data as text. A raw binary token can still
    # decode as UTF-8 (for example one containing NULs), so cover that case too.
    start = data.find(guard.MAGIC)
    while start >= 0:
        candidate = data[start:start + guard.TOKEN_LEN]
        if len(candidate) == guard.TOKEN_LEN and any(
            byte < 32 and byte not in (9, 10, 13) for byte in candidate
        ):
            reasons.append("raw token with binary control bytes")
            break
        start = data.find(guard.MAGIC, start + 1)
    return reasons


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--staged", action="store_true")
    modes.add_argument("--all", action="store_true")
    modes.add_argument("--history", action="store_true")
    args = parser.parse_args()
    os.chdir(ROOT)
    if Path(guard.repo_root()).resolve() != ROOT:
        print("Release check requires this project's own Git repository.", file=sys.stderr)
        return 1
    count = 0
    findings = []
    try:
        fingerprints = secret_fingerprints.load(ROOT)
        items = (guard.staged_items() if args.staged else
                 guard.range_items("HEAD") if args.history else guard.tracked_items())
        for label, read in items:
            count += 1
            path = label.split(":", 1)[-1]
            if blocked(path):
                findings.append((label, "excluded private/artifact path"))
            else:
                findings.extend((label, reason) for reason in scan_content(read(), fingerprints))
    except (OSError, subprocess.SubprocessError, secret_fingerprints.FingerprintError):
        print("Release check failed; no file content emitted.", file=sys.stderr)
        return 1
    if findings:
        print("Release check refused these candidates:", file=sys.stderr)
        for label, reason in findings:
            print(f"  {label}: {reason}", file=sys.stderr)
        return 1
    print(f"Release check passed: {count} file revisions scanned.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
