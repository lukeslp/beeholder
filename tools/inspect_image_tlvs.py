#!/usr/bin/env python3
"""Inspect staged MCUboot package structure, offline; perform no signature check.

Parse the documented header, optional protected TLVs and one unprotected TLV
block. Require exact file closure: padded flash-slot dumps are unsupported.
Public image/key hashes may be reported; signatures and encrypted key records
are lengths only. ZIP members are bounded in memory and never extracted.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import struct
import sys
import zipfile
import zlib

IMAGE_MAGIC = 0x96F3B83D
TLV_MAGIC = 0x6907
PROTECTED_TLV_MAGIC = 0x6908
HASH_LENGTHS = {0x01: (32, 64), 0x10: (32,), 0x11: (48,), 0x12: (64,)}
SIGNATURE_TYPES = {0x20: 'rsa2048_pss', 0x22: 'ecdsa_p256', 0x23: 'rsa3072_pss', 0x24: 'ed25519'}
ENCRYPTION_TYPES = {0x30: 'rsa_oaep', 0x31: 'aes_kw', 0x32: 'ecies_ec256',
                    0x33: 'x25519_enc', 0x34: 'x25519_sha512_enc'}
DEPENDENCY_TYPES = {0x40}
COUNTER_TYPES = {0x50}
MAX_PACKAGE_BYTES = 32 * 1024 * 1024
MAX_MEMBERS = 128


def header_fields(blob: bytes) -> dict:
    if len(blob) < 32 or int.from_bytes(blob[:4], 'little') != IMAGE_MAGIC:
        raise ValueError('MCUboot header magic missing')
    _load, hdr_size, protected_size, img_size, flags = struct.unpack_from('<IHHII', blob, 4)
    version = struct.unpack_from('<BBHI', blob, 20)
    offset = hdr_size + img_size
    if hdr_size < 32 or offset + 4 > len(blob):
        raise ValueError('Image/header bounds invalid')
    return {'header_size': hdr_size, 'protected_tlv_size': protected_size,
            'image_size': img_size, 'flags': f'0x{flags:x}',
            'image_version': list(version), 'tlv_offset': offset}


def walk_tlvs(blob: bytes, tlv_offset: int, protected_size=None) -> tuple[list, int]:
    """Require optional protected block followed by one unprotected block and EOF."""
    if not 0 <= tlv_offset <= len(blob) - 4:
        raise ValueError('TLV offset outside image')
    blocks, offset = [], tlv_offset
    observed_protected = 0
    while offset < len(blob):
        if offset + 4 > len(blob):
            raise ValueError('Incomplete TLV block header')
        magic, total = struct.unpack_from('<HH', blob, offset)
        allowed = magic == TLV_MAGIC or (magic == PROTECTED_TLV_MAGIC and not blocks)
        if not allowed or total < 4 or offset + total > len(blob):
            raise ValueError('Unexpected or over-long TLV block')
        if blocks and blocks[-1]['magic'] == f'0x{TLV_MAGIC:x}':
            raise ValueError('Data after unprotected TLV block')
        if magic == PROTECTED_TLV_MAGIC:
            observed_protected = total
        end, cursor, entries = offset + total, offset + 4, []
        while cursor < end:
            if cursor + 4 > end:
                raise ValueError('Incomplete TLV record header')
            typ, length = struct.unpack_from('<HH', blob, cursor)
            value_start = cursor + 4
            if value_start + length > end or typ in (0, 0xffff):
                raise ValueError('TLV record crosses block boundary or is reserved')
            value = blob[value_start:value_start + length]
            entry = {'type': f'0x{typ:x}', 'length': length}
            if typ in HASH_LENGTHS:
                if length not in HASH_LENGTHS[typ]:
                    raise ValueError('Invalid known hash length')
                entry['hash'] = value.hex()
            entries.append(entry)
            cursor = value_start + length
        blocks.append({'magic': f'0x{magic:x}', 'total': total, 'tlvs': entries})
        offset = end
    if not blocks or blocks[-1]['magic'] != f'0x{TLV_MAGIC:x}':
        raise ValueError('Unprotected TLV block missing')
    if protected_size is not None and observed_protected != protected_size:
        raise ValueError('Protected TLV size disagrees with image header')
    return blocks, 0


def inspect_package(path: Path) -> dict:
    if path.stat().st_size > MAX_PACKAGE_BYTES:
        raise ValueError('Package exceeds limit')
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if (len(infos) > MAX_MEMBERS or len(set(names)) != len(names)
                or sum(info.file_size for info in infos) > MAX_PACKAGE_BYTES
                or any(info.flag_bits & 1 for info in infos)):
            raise ValueError('ZIP size, duplicate member or encryption unsupported')
        images = [info for info in infos if not info.is_dir() and info.filename.lower().endswith('.bin')]
        manifests = [info for info in infos if not info.is_dir() and
                     info.filename.lower().endswith('.json') and 'manifest' in info.filename.lower()]
        if len(images) != 1 or len(manifests) > 1:
            raise ValueError('Expected one image and at most one manifest')
        def read(info):
            with archive.open(info) as member:
                value = member.read(MAX_PACKAGE_BYTES + 1)
            if len(value) > MAX_PACKAGE_BYTES:
                raise ValueError('Expanded member exceeds limit')
            return value
        blob = read(images[0])
        manifest = json.loads(read(manifests[0])) if manifests else {}
        if not isinstance(manifest, dict):
            raise ValueError('Manifest must be an object')
    head = header_fields(blob)
    blocks, trailing = walk_tlvs(blob, head['tlv_offset'], head['protected_tlv_size'])
    def label(value):
        return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', value) else None
    return {'package': path.name, 'flags': head['flags'], 'header_size': head['header_size'],
            'protected_tlv_size': head['protected_tlv_size'], 'image_size': head['image_size'],
            'image_version': head['image_version'],
            'manifest_board': label(manifest.get('board') or manifest.get('target')),
            'manifest_soc': label(manifest.get('soc')),
            'tlv_blocks': blocks, 'unparsed_trailing_bytes': trailing}


def findings(blocks: list) -> dict:
    types = {int(entry['type'], 16) for block in blocks for entry in block['tlvs']}
    return {'dependency_tlv_present': bool(types & DEPENDENCY_TYPES),
            'security_counter_tlv_present': bool(types & COUNTER_TYPES),
            'signature_or_encryption_types': sorted(name for tag, name in
                {**SIGNATURE_TYPES, **ENCRYPTION_TYPES}.items() if tag in types)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packages', type=Path, nargs='+')
    args = parser.parse_args()
    try:
        report = [inspect_package(path) for path in args.packages]
    except (ValueError, OSError, struct.error, zipfile.BadZipFile, KeyError, RuntimeError,
            NotImplementedError, EOFError, zlib.error):
        print('Image TLV inspection refused: package incomplete or unsupported.', file=sys.stderr)
        return 1
    summary = {item['package']: findings(item['tlv_blocks']) for item in report}
    print(json.dumps({'packages': report, 'summary': summary}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
