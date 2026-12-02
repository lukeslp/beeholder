#!/usr/bin/env python3
"""Summarize Bee manufacturer advertisements in an existing capture, offline.

Uses standard HCI LE Advertising Report (0x02) and LE Extended Advertising
Report (0x0d) framing. Incomplete extended data is counted but not interpreted.
Only counts and structural fields of Bee reports are emitted, never addresses,
local names, device identifiers or hashes of them. No radio is opened.
"""
from __future__ import annotations

import argparse
from collections import Counter
import importlib.util
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('_inspect_ble_pairing', ROOT / 'tools/inspect_ble_pairing.py')
pairing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pairing)

FRONTIER_COMPANY_ID = 0xBEEF
LEGACY_COMPANY_ID = 0xBEEE
MAX_BYTES = 256 * 1024 * 1024
AD_NAME_TYPES = {0x08: 'short_local_name', 0x09: 'complete_local_name'}


def adv_structures(data: bytes):
    offset = 0
    while offset < len(data):
        length = data[offset]
        if length == 0:
            if any(data[offset:]):
                raise ValueError('Nonzero data after AD padding')
            return
        end = offset + 1 + length
        if end > len(data):
            raise ValueError('Truncated AD structure')
        yield data[offset + 1], data[offset + 2:end]
        offset = end


def advertising_reports(data):
    """Yield (AD bytes, data status, internal chain key); no key is reported."""
    if len(data) < 2 or data[0] not in (0x02, 0x0d):
        return
    extended = data[0] == 0x0d
    count, offset = data[1], 2
    for _ in range(count):
        # Extended: 23 fixed bytes including Direct_Address_Type and address,
        # then Data_Length. Legacy: eight fixed bytes, Data_Length, data, RSSI.
        fixed = 23 if extended else 8
        if offset + fixed + 1 > len(data):
            raise ValueError('Truncated advertising header')
        event_type = int.from_bytes(data[offset:offset + 2], 'little') if extended else 0
        chain = (data[offset + 2:offset + 9], data[offset + 9:offset + 12]) if extended else None
        length = data[offset + fixed]
        offset += fixed + 1
        end = offset + length
        if end + (0 if extended else 1) > len(data):
            raise ValueError('Truncated advertising data')
        status = (event_type >> 5) & 3
        if extended and status == 3:
            raise ValueError('Reserved advertising data status')
        yield data[offset:end], status if extended else 0, chain
        offset = end + (0 if extended else 1)
    if offset != len(data):
        raise ValueError('Trailing advertising event data')


def inspect(blob: bytes) -> dict:
    if len(blob) > MAX_BYTES:
        raise ValueError('Capture exceeds limit')
    shapes, identifiers, elements = Counter(), set(), Counter()
    fragmented = set()
    legacy, incomplete, malformed = 0, 0, 0
    for _ts, code, data in pairing.events(pairing.records(blob)):
        if code != 0x3e:
            continue
        for adv_data, status, chain in advertising_reports(data):
            if status or chain in fragmented:
                incomplete += 1
                if status == 1:
                    fragmented.add(chain)
                else:
                    fragmented.discard(chain)
                continue
            structures = list(adv_structures(adv_data))
            bee = False
            for kind, value in structures:
                if kind != 0xff:
                    continue
                if len(value) < 2:
                    raise ValueError('Truncated company identifier')
                company = int.from_bytes(value[:2], 'little')
                if company == LEGACY_COMPANY_ID:
                    legacy += 1
                elif company == FRONTIER_COMPANY_ID:
                    bee = True
                    payload = value[2:]
                    if len(payload) != 11:
                        malformed += 1
                        continue
                    identifiers.add(payload[:8])
                    shapes[(payload[8], payload[9], payload[10])] += 1
            if not bee:
                continue
            # Co-reported elements are scoped to Bee, not nearby devices.
            for kind, value in structures:
                if kind in (0x02, 0x03):
                    if len(value) % 2:
                        raise ValueError('Truncated 16-bit service UUID')
                    if any(value[i:i + 2] == b'\xc4\xd5' for i in range(0, len(value), 2)):
                        elements['service_uuid_0xd5c4'] += 1
                elif kind in AD_NAME_TYPES:
                    elements[AD_NAME_TYPES[kind]] += 1
    return {'bee_frontier_advertising_reports': sum(shapes.values()),
            'single_consistent_field_shape': len(shapes) == 1,
            'frontier_field_shapes': [dict(format_byte=f, hardware_revision=h, bonded_flag=b,
                                           report_count=n) for (f, h, b), n in sorted(shapes.items())],
            'distinct_frontier_device_ids': len(identifiers),
            'malformed_frontier_payloads': malformed,
            'incomplete_extended_reports_not_interpreted': incomplete,
            'legacy_bee_manufacturer_reports': legacy,
            'co_reported_elements': dict(sorted(elements.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    args = parser.parse_args()
    try:
        if not args.capture.is_file() or args.capture.stat().st_size > MAX_BYTES:
            raise ValueError('Invalid capture size')
        with args.capture.open('rb') as capture:
            result = inspect(capture.read(MAX_BYTES + 1))
    except (ValueError, OSError, IndexError, struct.error):
        print('Advertising inspection refused: capture incomplete or unsupported.', file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
