import importlib.util
from pathlib import Path
import struct

import pytest

spec = importlib.util.spec_from_file_location('inspect_ble_pairing', Path(__file__).parents[1] / 'tools/inspect_ble_pairing.py')
pairing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pairing)


def capture(*packets):
    body = bytearray(b'btsnoop\0' + struct.pack('>II', 1, 1002))
    for i, packet in enumerate(packets):
        data, received = packet
        body.extend(struct.pack('>IIIIq', len(data), len(data), int(received), 0, (i + 1) * 1000000))
        body.extend(data)
    return bytes(body)


def acl(pdu, sent, cid=6, handle=7):
    l2 = struct.pack('<HH', len(pdu), cid) + pdu
    return b'\x02' + struct.pack('<HH', handle | 0x2000, len(l2)) + l2, not sent


def connected(handle=7):
    return b'\x04\x3e\x1f\x0a\x00' + struct.pack('<H', handle) + bytes(27), True


def anchor(handle=7):
    return acl(b'\x12\x01\x00' + pairing.hcilog.SET_KEY_PREFIX + b'synthetic-only', True, 4, handle)


def test_synthetic_pairing_metadata_excludes_packet_values_and_other_connections():
    blob = capture(connected(), acl(bytes([1, 4, 0, 0x2d, 16, 15, 15]), True),
                   acl(bytes([2, 3, 0, 9, 16, 2, 0]), False),
                   acl(b'\x0c' + bytes(64), True),
                   acl(b'\x0c' + bytes([1]) * 64, False),
                   acl(b'\x0d' + bytes(16), True), acl(b'\x0d' + bytes(16), False),
                   acl(bytes([1, 0, 1, 0, 7, 0, 0]), True, handle=8),
                   (b'\x04\x59\x05\x00\x07\x00\x01\x10', True), anchor())
    result = pairing.inspect(blob)
    assert result['association_model_inference'] == 'LE Secure Connections Just Works'
    assert result['authenticated_mitm_protection_inferred'] is False
    assert result['negotiated_maximum_key_bytes'] == 16
    assert result['public_key_both_directions'] and result['dhkey_check_both_directions']
    assert result['requests'][0]['mitm_requested'] and not result['responses'][0]['mitm_requested']
    assert result['encryption_events_before_application_key_write'] == [{'successful': True, 'enabled': True, 'key_bytes': 16}]
    assert result['pairing_request_count'] == 1
    assert 'synthetic' not in str(result) and 'handle' not in str(result)


def test_missing_lifecycle_or_multiple_application_connections_refused():
    with pytest.raises(ValueError):
        pairing.inspect(capture(anchor()))
    with pytest.raises(ValueError):
        pairing.inspect(capture(connected(), anchor(), anchor(8)))


def test_handle_reuse_discards_pairing_from_previous_connection():
    blob = capture(connected(), acl(bytes([1, 4, 0, 0x2d, 16, 15, 15]), True),
                   (b'\x04\x05\x04\x00\x07\x00\x13', True), connected(), anchor())
    result = pairing.inspect(blob)
    assert result['pairing_request_count'] == 0
    assert result['association_model_inference'] is None


def test_truncated_capture_and_incomplete_pairing_refused():
    with pytest.raises(ValueError):
        pairing.inspect(capture(connected(), anchor())[:-1])
    with pytest.raises(ValueError):
        pairing.inspect(capture(connected(), acl(b'\x01\x04', True), anchor()))


def test_oob_or_other_io_does_not_claim_just_works():
    for response in (bytes([2, 3, 1, 9, 16, 2, 0]), bytes([2, 1, 0, 13, 16, 2, 0])):
        result = pairing.inspect(capture(connected(), acl(bytes([1, 4, 0, 0x2d, 16, 15, 15]), True),
                                         acl(response, False), anchor()))
        assert result['association_model_inference'] is None
