#!/usr/bin/env python3
"""Offline GATT/ATT surface summary from an existing private HCI capture.

Reads one btsnoop capture, correlates the single application connection the same
way tools/inspect_ble_pairing.py does, and reports content-free evidence only:
characteristic declaration properties, ATT opcode/error histograms, pre-encryption
ATT activity, SMP opcode counts, and timing deltas relative to the provisioning
write. Prints no addresses, connection handles, attribute handles, packet bodies,
application data or absolute timestamps. It also states plainly that a capture
like this exposes properties, not ATT security permissions.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'upstream/beefree/mac/src'))
from beekit import hcilog  # noqa: E402

_spec = importlib.util.spec_from_file_location('_inspect_ble_pairing', ROOT / 'tools/inspect_ble_pairing.py')
pairing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pairing)

MAX_BYTES = 256 * 1024 * 1024
ATT_CID = hcilog.ATT_CID

ATT_NAMES = {
    0x01: 'error_response', 0x02: 'exchange_mtu_request', 0x03: 'exchange_mtu_response',
    0x04: 'find_information_request', 0x05: 'find_information_response',
    0x06: 'find_by_type_value_request', 0x07: 'find_by_type_value_response',
    0x08: 'read_by_type_request', 0x09: 'read_by_type_response', 0x0a: 'read_request',
    0x0b: 'read_response', 0x0c: 'read_blob_request', 0x0d: 'read_blob_response',
    0x10: 'read_by_group_request', 0x11: 'read_by_group_response',
    0x12: 'write_request', 0x13: 'write_response', 0x16: 'prepare_write_request',
    0x18: 'execute_write_request', 0x52: 'write_command', 0x1b: 'notifications',
    0x1d: 'indications',
}
ATT_ERRORS = {0x01: 'invalid_handle', 0x02: 'read_not_permitted', 0x03: 'write_not_permitted',
              0x05: 'insufficient_authentication', 0x08: 'insufficient_authorization',
              0x0a: 'attribute_not_found', 0x0f: 'insufficient_encryption',
              0x0c: 'key_size_too_short', 0x0d: 'invalid_attribute_value_length',
              0x0e: 'unlikely_error'}
PROPERTIES = ['broadcast', 'read', 'write_without_response', 'write_with_response',
              'notify', 'indicate', 'authenticated_signed_writes', 'extended_properties']
SMP_NAMES = {0x01: 'pairing_request', 0x02: 'pairing_response', 0x03: 'confirm',
             0x04: 'random', 0x05: 'pairing_failed', 0x06: 'encryption_information',
             0x07: 'master_identification', 0x08: 'identity_information',
             0x09: 'identity_address_information', 0x0a: 'signing_information',
             0x0b: 'security_request', 0x0c: 'public_key', 0x0d: 'dhkey_check',
             0x0e: 'keypress_notification'}


def uuid_text(raw: bytes) -> str:
    if len(raw) == 2:
        return f'0x{int.from_bytes(raw, "little"):04x}'
    if len(raw) == 16:
        return f'{int.from_bytes(raw, "little"):032x}'
    return 'reserved'


def characteristic_declarations(pdu: bytes):
    """Characteristic declarations (0x2803) inside one read-by-type response."""
    if len(pdu) < 2 or pdu[0] != 0x09:
        raise ValueError('Expected read by type response')
    item_length = pdu[1]
    if item_length not in (7, 21) or len(pdu) == 2 or (len(pdu) - 2) % item_length:
        raise ValueError('Malformed characteristic declaration response')
    out = []
    offset = 2
    while item_length and offset + item_length <= len(pdu):
        item = pdu[offset:offset + item_length]
        offset += item_length
        # Response item: attribute handle(2) + [properties(1) + defining handle(2) + uuid(2 or 16)].
        if len(item) == 7:
            out.append({'uuid': uuid_text(item[5:7]), 'properties_bits': item[2],
                        'properties': [PROPERTIES[i] for i in range(8) if item[2] & (1 << i)]})
        elif len(item) == 21:
            out.append({'uuid': uuid_text(item[5:21]), 'properties_bits': item[2],
                        'properties': [PROPERTIES[i] for i in range(8) if item[2] & (1 << i)]})
    return out


def first_encryption(event_list, start, anchor, connection):
    stamps = [ts for ts, code, data in event_list if start <= ts <= anchor
              and code in (8, 0x59) and len(data) == (4 if code == 8 else 5)
              and data[0] == 0 and data[3] != 0
              and int.from_bytes(data[1:3], 'little') == connection]
    return min(stamps) if stamps else None


def inspect(blob):
    if len(blob) > MAX_BYTES:
        raise ValueError('Capture exceeds limit')
    raw_records = list(pairing.records(blob))
    event_list = list(pairing.events(raw_records))
    for _ts, datalink, flags, data in raw_records:
        if datalink == 1002 and data[:1] == b'\x02':
            acl = data[1:]
        elif datalink == 1001 and not flags & 2:
            acl = data
        else:
            continue
        if len(acl) < 4 or len(acl) != 4 + int.from_bytes(acl[2:4], 'little'):
            raise ValueError('Incomplete ACL packet')
    frame_list = list(hcilog.l2cap_frames(hcilog.read_btsnoop(blob)))
    anchors = [(ts, conn) for ts, conn, _attr, value in hcilog.att_writes(f for f in frame_list if f[1])
               if value.startswith(hcilog.SET_KEY_PREFIX)]
    if len({conn for _ts, conn in anchors}) != 1:
        raise ValueError('Expected one application connection')
    anchor_ts, connection = anchors[0]
    starts = []
    for timestamp, code, data in event_list:
        if timestamp > anchor_ts:
            continue
        if (code == 0x3e and data and data[0] in (1, 10)
                and len(data) == (19 if data[0] == 1 else 31) and data[1] == 0):
            if int.from_bytes(data[2:4], 'little') == connection:
                starts.append(timestamp)
    if not starts:
        raise ValueError('Connection lifecycle absent; correlation unproven')
    start = max(starts)
    if any(start <= ts <= anchor_ts and code == 5 and len(data) >= 3
           and int.from_bytes(data[1:3], 'little') == connection
           for ts, code, data in event_list):
        raise ValueError('Connection ended before application anchor')

    att = [(ts, sent, pdu) for ts, sent, conn, cid, pdu in frame_list
           if cid == ATT_CID and conn == connection and start <= ts <= anchor_ts and pdu]
    smp_frames = [(ts, sent, pdu) for ts, sent, conn, cid, pdu in frame_list
                  if cid == 6 and conn == connection and start <= ts <= anchor_ts and pdu]

    opcode_counts = {}
    error_counts = {}
    declarations = {}
    pending_characteristic_request = False
    for _ts, sent, pdu in att:
        label = ATT_NAMES.get(pdu[0], f'opcode_0x{pdu[0]:02x}')
        side = 'sent' if sent else 'received'
        opcode_counts[f'{label}.{side}'] = opcode_counts.get(f'{label}.{side}', 0) + 1
        if sent:
            # ATT request/response correlation on the fixed bearer. Commands and
            # confirmations do not replace an outstanding Read By Type request.
            if not pdu[0] & 0x40 and pdu[0] != 0x1e:
                pending_characteristic_request = (len(pdu) == 7 and pdu[0] == 0x08
                                                  and pdu[5:7] == b'\x03\x28')
        elif pdu[0] == 0x01 and len(pdu) == 5:
            request = ATT_NAMES.get(pdu[1], f'opcode_0x{pdu[1]:02x}')
            code = ATT_ERRORS.get(pdu[4], f'error_0x{pdu[4]:02x}')
            key = f'{request}.{code}'
            error_counts[key] = error_counts.get(key, 0) + 1
            pending_characteristic_request = False
        elif pdu[0] == 0x09:
            matched = pending_characteristic_request
            pending_characteristic_request = False
            for decl in characteristic_declarations(pdu) if matched else ():
                key = f'{decl["uuid"]}.{decl["properties_bits"]}'
                entry = declarations.setdefault(key, {'uuid': decl['uuid'],
                                                      'properties_bits': decl['properties_bits'],
                                                      'properties': decl['properties'],
                                                      'declared_count': 0})
                entry['declared_count'] += 1
        elif pdu[0] not in (0x1b, 0x1d):
            pending_characteristic_request = False

    smp_counts = {}
    for _ts, sent, pdu in smp_frames:
        label = SMP_NAMES.get(pdu[0], f'smp_0x{pdu[0]:02x}')
        side = 'sent' if sent else 'received'
        key = f'{label}.{side}'
        smp_counts[key] = smp_counts.get(key, 0) + 1

    first_encrypt = first_encryption(event_list, start, anchor_ts, connection)
    pre_encryption_att = (None if first_encrypt is None else
                          sum(1 for ts, _s, _p in att if ts < first_encrypt))

    request_features = [pairing.features(pdu) for _ts, sent, pdu in smp_frames if sent and pdu[0] == 1]
    response_features = [pairing.features(pdu) for _ts, sent, pdu in smp_frames if not sent and pdu[0] == 2]
    association = None
    if len(request_features) == len(response_features) == 1:
        req, resp = request_features[0], response_features[0]
        if (req['secure_connections_supported'] and resp['secure_connections_supported']
                and req['oob_flag'] == resp['oob_flag'] == 0
                and 'NoInputNoOutput' in (req['io_capability'], resp['io_capability'])):
            association = 'LE Secure Connections Just Works'

    first_smp = min(smp_frames, default=(None,))[0]
    first_att = min(att, default=(None,))[0]
    timeline = {'pairing_first_pdu_to_encryption_enabled_s':
                None if (first_smp is None or first_encrypt is None) else round(first_encrypt - first_smp, 3),
                'encryption_enabled_to_provisioning_write_s':
                None if first_encrypt is None else round(anchor_ts - first_encrypt, 3),
                'connection_start_to_first_att_frame_s':
                None if first_att is None else round(first_att - start, 3)}

    return {'characteristic_declarations': sorted(declarations.values(),
                key=lambda d: (d['uuid'], d['properties_bits'])),
            'att_opcode_histogram': dict(sorted(opcode_counts.items())),
            'att_error_histogram': dict(sorted(error_counts.items())),
            'att_frames_before_first_successful_encryption': pre_encryption_att,
            'smp_pdu_histogram': dict(sorted(smp_counts.items())),
            'association_model_inference': association,
            'timeline_relative_s': timeline,
            'att_security_permissions_observed': False,
            'bond_gate_boundary_observed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    args = parser.parse_args()
    try:
        if not args.capture.is_file() or args.capture.stat().st_size > MAX_BYTES:
            raise ValueError('Invalid capture size')
        with args.capture.open('rb') as capture:
            result = inspect(capture.read(MAX_BYTES + 1))
    except (ValueError, OSError, struct.error, IndexError):
        print('Surface inspection refused: capture incomplete, ambiguous or unsupported.', file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
