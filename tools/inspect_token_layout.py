#!/usr/bin/env python3
"""Structural layout of a private Bee audio-provisioning token. Offline only.

Reads the owner's secrets file, extracts the SKV1 token bytes, and reports a
content-free structural map: segment lengths, empirical entropy, printability,
zero runs and repeated-window counts. It prints no token bytes, addresses, keys
or stable fingerprints. The trailer's semantic meaning is not determined here.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

TOKEN_MAGIC = b'SKV1'
PREFIX = 4
DEVICE_ID = 8
KEY = 16
MAX_TOKEN_BYTES = 4096
MAX_DOCUMENT_BYTES = 1024 * 1024
MAX_TOKENS = 100
MAX_DEPTH = 32


def entropy_bits_per_byte(data: bytes) -> float:
    if not data:
        return 0.0
    counts = {}
    for byte in data:
        counts[byte] = counts.get(byte, 0) + 1
    n = len(data)
    return round(-sum((c / n) * math.log2(c / n) for c in counts.values()), 3)


def structural_summary(data: bytes) -> dict:
    if not data:
        return {'distinct_byte_values': 0, 'printable_fraction': 0.0, 'entropy_bits_per_byte': 0.0,
                'zero_runs_2_or_longer': [], 'repeated_4_byte_windows': 0, 'max_abs_consecutive_delta': 0}
    distinct = len(set(data))
    printable = sum(1 for b in data if 0x20 <= b < 0x7f)
    zero_runs, index = [], 0
    while index < len(data):
        if data[index] == 0:
            run = index
            while index < len(data) and data[index] == 0:
                index += 1
            if index - run >= 2:
                zero_runs.append(index - run)
        else:
            index += 1
    windows = [data[i:i + 4] for i in range(len(data) - 3)]
    deltas = [abs(data[i + 1] - data[i]) for i in range(len(data) - 1)]
    return {'distinct_byte_values': distinct,
            'printable_fraction': round(printable / len(data), 3),
            'entropy_bits_per_byte': entropy_bits_per_byte(data),
            'zero_runs_2_or_longer': zero_runs,
            'repeated_4_byte_windows': len(windows) - len(set(windows)) if windows else 0,
            'max_abs_consecutive_delta': max(deltas, default=0)}


def high_entropy_regions(data: bytes, window: int = 16) -> list:
    """Merge contiguous 16-byte blocks whose entropy is at least 85% of that
    block size's information-theoretic maximum; report the merged regions."""
    regions = []
    if not data:
        return regions
    threshold = 0.85 * math.log2(min(256, window))
    blocks, index = [], 0
    while index < len(data):
        chunk = data[index:index + window]
        blocks.append((index, entropy_bits_per_byte(chunk) >= threshold))
        index += window
    start = None
    for offset, hot in blocks:
        if hot and start is None:
            start = offset
        elif not hot and start is not None:
            regions.append({'offset': start, 'length': offset - start,
                            'entropy_bits_per_byte': entropy_bits_per_byte(data[start:offset])})
            start = None
    if start is not None:
        regions.append({'offset': start, 'length': len(data) - start,
                        'entropy_bits_per_byte': entropy_bits_per_byte(data[start:])})
    return regions


def token_report(raw: bytes) -> dict:
    if raw[:4] != TOKEN_MAGIC or len(raw) < 28 or len(raw) > MAX_TOKEN_BYTES:
        raise ValueError('Not an SKV1 token of expected shape')
    device_id = raw[PREFIX:PREFIX + DEVICE_ID]
    key = raw[PREFIX + DEVICE_ID:PREFIX + DEVICE_ID + KEY]
    trailer = raw[PREFIX + DEVICE_ID + KEY:]
    report = {'token_bytes': len(raw), 'segments': {'magic': PREFIX, 'device_id': DEVICE_ID,
               'audio_key': KEY, 'trailer': len(trailer)},
               'device_id_bytes_present_in_trailer': device_id in trailer,
               'audio_key_bytes_present_in_trailer': key in trailer,
               'trailer_structural': structural_summary(trailer),
               'trailer_high_entropy_regions': high_entropy_regions(trailer),
               'semantics_determined': False}
    return report


def collect_tokens(document: dict) -> list:
    """Extract every SKV1 token from an owner secrets document, by position only.

    Accepts raw 'SKV1...' strings and hex-storage values ('token_hex' style:
    even-length hex whose decoded bytes start with the magic). Token bytes are
    returned to the caller only for structural mapping; never printed.
    """
    tokens = []

    def as_token(value: str):
        if len(value) > 2 * (MAX_TOKEN_BYTES + 2):
            raise ValueError('Stored value exceeds limit')
        if value.startswith(TOKEN_MAGIC.decode()):
            try:
                return value.encode('latin-1')
            except UnicodeEncodeError:
                raise ValueError('Raw token is not byte-preserving Latin-1') from None
        if len(value) >= 56 and len(value) % 2 == 0 and all(ch in '0123456789abcdefABCDEF' for ch in value):
            try:
                raw = bytes.fromhex(value)
            except ValueError:
                return None
            raw = raw[2:] if raw[:2] == b'\xc0\x18' else raw  # some storage keeps the ATT opcode prefix
            return raw if raw.startswith(TOKEN_MAGIC) else None
        return None

    def walk(node, depth=0):
        if depth > MAX_DEPTH:
            raise ValueError('Secrets structure exceeds depth limit')
        if isinstance(node, dict):
            for value in node.values():
                if isinstance(value, str):
                    raw = as_token(value)
                    if raw:
                        token_report(raw)
                        if raw not in tokens:
                            tokens.append(raw)
                        if len(tokens) > MAX_TOKENS:
                            raise ValueError('Too many tokens')
                elif isinstance(value, (dict, list)):
                    walk(value, depth + 1)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, str):
                    raw = as_token(item)
                    if raw:
                        token_report(raw)
                        if raw not in tokens:
                            tokens.append(raw)
                        if len(tokens) > MAX_TOKENS:
                            raise ValueError('Too many tokens')
                elif isinstance(item, (dict, list)):
                    walk(item, depth + 1)
    if not isinstance(document, (dict, list)):
        raise ValueError('Secrets document must be an object or list')
    walk(document)
    return tokens


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('secrets', type=Path)
    args = parser.parse_args()
    try:
        if args.secrets.stat().st_size > MAX_DOCUMENT_BYTES:
            raise ValueError('Secrets file exceeds limit')
        with args.secrets.open('rb') as source:
            blob = source.read(MAX_DOCUMENT_BYTES + 1)
        if len(blob) > MAX_DOCUMENT_BYTES:
            raise ValueError('Secrets file exceeds limit')
        document = json.loads(blob)
    except (ValueError, OSError, RecursionError):
        print('Token layout inspection refused: unreadable secrets file.', file=sys.stderr)
        return 1
    try:
        tokens = collect_tokens(document)
        if not tokens:
            raise ValueError('No SKV1 token found')
        report = {'token_count': len(tokens), 'tokens': [token_report(raw) for raw in tokens]}
    except (ValueError, TypeError, RecursionError):
        print('Token layout inspection refused: token shape unexpected.', file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
