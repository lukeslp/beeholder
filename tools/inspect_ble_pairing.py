#!/usr/bin/env python3
"""Summarize Bluetooth pairing metadata from one existing private HCI capture.

Offline only. Reuses the pinned ACL/L2CAP/ATT parser and prints no addresses,
connection handles, key material, packet bodies, timestamps or application data.
Bluetooth Security Manager (CID 6) is distinct from MCU firmware management SMP.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'upstream/beefree/mac/src'))
from beekit import hcilog  # noqa: E402

MAX_BYTES = 256 * 1024 * 1024
IO = {0: 'DisplayOnly', 1: 'DisplayYesNo', 2: 'KeyboardOnly',
      3: 'NoInputNoOutput', 4: 'KeyboardDisplay'}


def records(blob):
    if len(blob) < 16 or not blob.startswith(hcilog.BTSNOOP_MAGIC):
        raise ValueError('Invalid capture')
    version, datalink = struct.unpack_from('>II', blob, 8)
    if version != 1 or datalink not in (1001, 1002):
        raise ValueError('Unsupported capture')
    offset = 16
    while offset < len(blob):
        if offset + 24 > len(blob):
            raise ValueError('Incomplete record')
        original, size, flags, _drops, timestamp = struct.unpack_from('>IIIIq', blob, offset)
        offset += 24
        if size > original or offset + size > len(blob):
            raise ValueError('Incomplete record')
        data = blob[offset:offset + size]
        offset += size
        yield timestamp / 1e6, datalink, flags, data


def events(raw_records):
    for timestamp, datalink, flags, data in raw_records:
        if datalink == 1002:
            if data[:1] != b'\x04':
                continue
            data = data[1:]
        elif (flags & 3) != 3:
            continue  # Unencapsulated controller-to-host event, not command/ACL.
        if len(data) < 2 or len(data) != 2 + data[1]:
            raise ValueError('Incomplete event')
        yield timestamp, data[0], data[2:]


def features(pdu):
    if len(pdu) != 7 or pdu[0] not in (1, 2):
        raise ValueError('Invalid feature exchange')
    io, oob, auth, size, initiator, responder = pdu[1:]
    return {'io_capability': IO.get(io, 'Reserved'), 'oob_data_present': oob == 1,
            'oob_flag': oob, 'auth_req': auth, 'bonding_flags': auth & 3,
            'mitm_requested': bool(auth & 4), 'secure_connections_supported': bool(auth & 8),
            'keypress_supported': bool(auth & 16), 'ct2_supported': bool(auth & 32),
            'maximum_key_bytes': size, 'initiator_key_distribution': initiator,
            'responder_key_distribution': responder}


def inspect(blob):
    if len(blob) > MAX_BYTES:
        raise ValueError('Capture exceeds limit')
    raw_records = list(records(blob))
    event_list = list(events(raw_records))
    frames = list(hcilog.l2cap_frames(hcilog.read_btsnoop(blob)))
    # Identify the application connection without parsing or returning its token.
    anchors = [(ts, conn) for ts, conn, _attr, value in hcilog.att_writes(frame for frame in frames if frame[1])
               if value.startswith(hcilog.SET_KEY_PREFIX)]
    if len({conn for _ts, conn in anchors}) != 1:
        raise ValueError('Expected one application connection')
    anchor, connection = anchors[0]
    starts = []
    for timestamp, code, data in event_list:
        if timestamp > anchor:
            continue
        if (code == 0x3e and data and data[0] in (1, 10)
                and len(data) == (19 if data[0] == 1 else 31) and data[1] == 0):
            if int.from_bytes(data[2:4], 'little') == connection:
                starts.append(timestamp)
    if not starts:
        raise ValueError('Connection lifecycle absent; correlation unproven')
    start = max(starts)
    for timestamp, code, data in event_list:
        if start <= timestamp <= anchor and code == 5 and len(data) >= 3:
            if int.from_bytes(data[1:3], 'little') == connection:
                raise ValueError('Connection ended before anchor')
    smp = [(sent, pdu) for ts, sent, conn, cid, pdu in frames
           if conn == connection and cid == 6 and pdu and start <= ts <= anchor]
    requests = [features(pdu) for sent, pdu in smp if sent and pdu[0] == 1]
    responses = [features(pdu) for sent, pdu in smp if not sent and pdu[0] == 2]
    encryption = []
    for timestamp, code, data in event_list:
        if not start <= timestamp <= anchor or code not in (8, 0x59) or len(data) < 4:
            continue
        if int.from_bytes(data[1:3], 'little') == connection:
            encryption.append({'successful': data[0] == 0, 'enabled': data[3] != 0,
                               'key_bytes': data[4] if code == 0x59 and len(data) >= 5 else None})
    result = {'application_key_write_count': len(anchors), 'connection_lifecycle_correlated': True,
              'pairing_request_count': len(requests), 'pairing_response_count': len(responses),
              'requests': requests, 'responses': responses,
              'public_key_both_directions': all(any(sent == direction and pdu[0] == 12 and len(pdu) == 65 for sent, pdu in smp)
                                                for direction in (True, False)),
              'dhkey_check_both_directions': all(any(sent == direction and pdu[0] == 13 and len(pdu) == 17 for sent, pdu in smp)
                                                for direction in (True, False)),
              'pairing_failed_observed': any(pdu[0] == 5 for _sent, pdu in smp),
              'encryption_events_before_application_key_write': encryption,
              'association_model_inference': None, 'ownership_takeover_tested': False,
              'existing_bond_replacement_tested': False}
    if len(requests) == len(responses) == 1:
        a, b = requests[0], responses[0]
        result['negotiated_secure_connections'] = a['secure_connections_supported'] and b['secure_connections_supported']
        result['negotiated_maximum_key_bytes'] = min(a['maximum_key_bytes'], b['maximum_key_bytes'])
        result['bonding_requested_by_both'] = a['bonding_flags'] == b['bonding_flags'] == 1
        if (result['negotiated_secure_connections'] and a['oob_flag'] == b['oob_flag'] == 0
                and 'NoInputNoOutput' in (a['io_capability'], b['io_capability'])):
            result['association_model_inference'] = 'LE Secure Connections Just Works'
            result['authenticated_mitm_protection_inferred'] = False
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    args = parser.parse_args()
    try:
        if not args.capture.is_file() or args.capture.stat().st_size > MAX_BYTES:
            raise ValueError('Invalid capture size')
        result = inspect(args.capture.read_bytes())
    except (ValueError, OSError, struct.error, IndexError):
        print('Pairing inspection refused: capture incomplete, ambiguous or unsupported.', file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
