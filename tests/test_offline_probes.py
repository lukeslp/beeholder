"""Synthetic protocol fixtures; no private capture or credential is required."""
import importlib.util
import json
from pathlib import Path
import struct
import zipfile

import pytest

ROOT = Path(__file__).parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f'tools/{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


surface = load('inspect_ble_surface')
token_layout = load('inspect_token_layout')
image_tlvs = load('inspect_image_tlvs')
adverts = load('inspect_bee_adverts')


def capture(*packets):
    body = bytearray(b'btsnoop\0' + struct.pack('>II', 1, 1002))
    for i, (data, received) in enumerate(packets):
        body.extend(struct.pack('>IIIIq', len(data), len(data), int(received), 0, (i + 1) * 1000000))
        body.extend(data)
    return bytes(body)


def event(code, data):
    return bytes([4, code, len(data)]) + data, True


def acl(pdu, sent, cid=4, handle=7):
    l2 = struct.pack('<HH', len(pdu), cid) + pdu
    return b'\x02' + struct.pack('<HH', handle | 0x2000, len(l2)) + l2, not sent


def connected(handle=7):
    return event(0x3e, b'\x0a\x00' + struct.pack('<H', handle) + bytes(27))


def anchor(handle=7):
    return acl(b'\x12\x01\x00' + surface.hcilog.SET_KEY_PREFIX + b'synthetic-only', True, handle=handle)


def encryption_success(handle=7):
    return event(8, b'\x00' + struct.pack('<H', handle) + b'\x01')


CHAR_UUID = bytes.fromhex('3e3e1a4c9e3788ddd85ed0d83cf9e105')
DECLARATION = b'\x09\x15' + struct.pack('<HBH', 0x11, 0x1c, 0x12) + CHAR_UUID
CHAR_REQUEST = b'\x08' + struct.pack('<HHH', 1, 0x30, 0x2803)


def test_surface_reports_properties_errors_and_hides_values():
    result = surface.inspect(capture(connected(), acl(b'\x02\x01\x00', True),
        encryption_success(), acl(CHAR_REQUEST, True), acl(DECLARATION, False),
        acl(CHAR_REQUEST, True), acl(b'\x01\x08\x30\x00\x0a', False), anchor()))
    assert result['association_model_inference'] is None
    assert result['att_error_histogram'] == {'read_by_type_request.attribute_not_found': 1}
    assert result['characteristic_declarations'] == [{
        'uuid': surface.uuid_text(CHAR_UUID), 'properties_bits': 0x1c,
        'properties': ['write_without_response', 'write_with_response', 'notify'], 'declared_count': 1}]
    assert result['att_frames_before_first_successful_encryption'] == 1
    assert result['att_security_permissions_observed'] is False
    assert result['bond_gate_boundary_observed'] is False
    assert 'synthetic-only' not in json.dumps(result)


def test_surface_just_works_inference_and_timeline_ignores_other_connection():
    req = b'\x01' + bytes([4, 0, 0x2d, 16, 15, 15])
    resp = b'\x02' + bytes([3, 0, 9, 16, 2, 0])
    result = surface.inspect(capture(connected(), acl(req, True, 6),
        encryption_success(8), acl(resp, False, 6), encryption_success(), anchor()))
    assert result['association_model_inference'] == 'LE Secure Connections Just Works'
    assert result['timeline_relative_s']['pairing_first_pdu_to_encryption_enabled_s'] == 3.0
    assert result['timeline_relative_s']['encryption_enabled_to_provisioning_write_s'] == 1.0
    unknown = surface.inspect(capture(connected(), encryption_success(8), anchor()))
    assert unknown['timeline_relative_s']['encryption_enabled_to_provisioning_write_s'] is None
    assert unknown['att_frames_before_first_successful_encryption'] is None


@pytest.mark.parametrize('read_request', [None, b'\x08' + struct.pack('<HHH', 1, 0x30, 0x2800)])
def test_surface_requires_matching_characteristic_request(read_request):
    packets = [connected()]
    if read_request is not None:
        packets.append(acl(read_request, True))
    packets.extend([acl(DECLARATION, False), anchor()])
    assert surface.inspect(capture(*packets))['characteristic_declarations'] == []


def test_surface_rejects_malformed_declaration_and_disconnected_anchor():
    with pytest.raises(ValueError):
        surface.inspect(capture(connected(), acl(CHAR_REQUEST, True), acl(DECLARATION[:-1], False), anchor()))
    with pytest.raises(ValueError):
        surface.inspect(capture(connected(), event(5, b'\x00\x07\x00\x13'), anchor()))
    with pytest.raises(ValueError):
        surface.inspect(capture(connected(), anchor())[:-1])
    malformed_acl = b'\x02' + struct.pack('<HH', 7 | 0x2000, 100) + b'\x00'
    with pytest.raises(ValueError):
        surface.inspect(capture(connected(), (malformed_acl, False), anchor()))


@pytest.mark.parametrize('code,label', [(8, 'insufficient_authorization'), (12, 'key_size_too_short'),
                                      (13, 'invalid_attribute_value_length'), (15, 'insufficient_encryption')])
def test_surface_error_codes_are_not_misclassified(code, label):
    result = surface.inspect(capture(connected(), acl(bytes([1, 10, 1, 0, code]), False), anchor()))
    assert result['att_error_histogram'] == {f'read_request.{label}': 1}


def token():
    return b'SKV1' + bytes(range(0xa0, 0xa8)) + bytes(range(0x10, 0x20)) + bytes((i * 37 + 11) % 251 for i in range(80))


def test_token_layout_accepts_hex_and_latin1_without_values_or_fingerprints():
    raw = token()
    document = {'devices': {'X': {'token_hex': (b'\xc0\x18' + raw).hex(), 'other': raw.decode('latin-1')}}}
    tokens = token_layout.collect_tokens(document)
    assert tokens == [raw]  # same credential in two storage encodings is one token
    report = token_layout.token_report(tokens[0])
    assert report['segments'] == {'magic': 4, 'device_id': 8, 'audio_key': 16, 'trailer': 80}
    assert report['device_id_bytes_present_in_trailer'] is False
    assert report['audio_key_bytes_present_in_trailer'] is False
    assert report['trailer_structural']['entropy_bits_per_byte'] > 4.0
    assert report['semantics_determined'] is False
    text = json.dumps(report)
    assert all(part.hex() not in text for part in [raw, raw[4:12], raw[12:28], raw[28:]])
    assert 'fingerprint' not in text and 'sha256' not in text


@pytest.mark.parametrize('raw', [b'NOPE' + bytes(24), b'SKV1' + bytes(10), b'SKV1' + bytes(4096)])
def test_token_layout_refuses_wrong_shapes(raw):
    with pytest.raises(ValueError):
        token_layout.token_report(raw)


def test_token_layout_refuses_non_byte_unicode_and_excessive_depth():
    with pytest.raises(ValueError):
        token_layout.collect_tokens({'token': 'SKV1' + '\u0100' * 30})
    value = {}
    for _ in range(34):
        value = {'child': value}
    with pytest.raises(ValueError):
        token_layout.collect_tokens(value)


def tlv_block(records, magic=0x6907):
    entries = b''.join(struct.pack('<HH', typ, len(value)) + value for typ, value in records)
    return struct.pack('<HH', magic, 4 + len(entries)) + entries


def synthetic_image(records, protected=(), version=(0, 7, 0x1234, 0x12345678)):
    protected_block = tlv_block(protected, 0x6908) if protected else b''
    header = struct.pack('<IIHHII', 0x96f3b83d, 0, 32, len(protected_block), 64, 4)
    header += struct.pack('<BBHI', *version) + bytes(4)
    return header + bytes(64) + protected_block + tlv_block(records)


def package(tmp_path, blob, extra=()):
    path = tmp_path / 'probe-image.zip'
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('Firmware.signed.bin', blob)
        zf.writestr('manifest.json', json.dumps({'board': 'bee', 'soc': 'nrf52840'}))
        for name, value in extra:
            zf.writestr(name, value)
    return path


def test_image_tlvs_walks_protected_policy_fields_and_correct_version(tmp_path):
    sha = bytes((i * 11 + 5) % 251 for i in range(32))
    key_hash = bytes((i * 13 + 7) % 251 for i in range(32))
    protected = [(0x40, bytes(12)), (0x50, struct.pack('<I', 444))]
    result = image_tlvs.inspect_package(package(tmp_path, synthetic_image([(0x10, sha), (1, key_hash)], protected)))
    assert result['flags'] == '0x4' and result['header_size'] == 32 and result['image_size'] == 64
    assert result['image_version'] == [0, 7, 0x1234, 0x12345678]
    assert result['manifest_board'] == 'bee' and result['manifest_soc'] == 'nrf52840'
    assert result['unparsed_trailing_bytes'] == 0
    assert result['tlv_blocks'][0]['magic'] == '0x6908'
    assert [x['type'] for x in result['tlv_blocks'][0]['tlvs']] == ['0x40', '0x50']
    assert result['tlv_blocks'][1]['tlvs'][0]['hash'] == sha.hex()
    assert image_tlvs.findings(result['tlv_blocks']) == {
        'dependency_tlv_present': True, 'security_counter_tlv_present': True, 'signature_or_encryption_types': []}


def test_image_tlvs_policy_absence_does_not_assert_rollback_behavior(tmp_path):
    result = image_tlvs.inspect_package(package(tmp_path, synthetic_image([(0x24, bytes(64)), (0x34, bytes(80))])))
    assert image_tlvs.findings(result['tlv_blocks']) == {
        'dependency_tlv_present': False, 'security_counter_tlv_present': False,
        'signature_or_encryption_types': ['ed25519', 'x25519_sha512_enc']}


@pytest.mark.parametrize('trailing', [b'\x07\x69', b'\0', tlv_block([])])
def test_image_tlvs_requires_exact_closure(trailing):
    blob = synthetic_image([(0x10, bytes(32))]) + trailing
    with pytest.raises(ValueError):
        image_tlvs.walk_tlvs(blob, 96)


def test_image_tlvs_rejects_record_crossing_block_and_protected_size_mismatch(tmp_path):
    bad_block = struct.pack('<HHHH', 0x6907, 8, 0x24, 4) + bytes(4)
    with pytest.raises(ValueError):
        image_tlvs.walk_tlvs(bad_block, 0)
    blob = bytearray(synthetic_image([(0x10, bytes(32))], [(0x50, bytes(4))]))
    struct.pack_into('<H', blob, 10, 0)
    with pytest.raises(ValueError):
        image_tlvs.inspect_package(package(tmp_path, blob))


def test_image_tlvs_bounds_zip_expansion_and_duplicate_members(tmp_path, monkeypatch):
    path = package(tmp_path, synthetic_image([]))
    monkeypatch.setattr(image_tlvs, 'MAX_PACKAGE_BYTES', path.stat().st_size + 5)
    with zipfile.ZipFile(path, 'a', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('expanded.txt', bytes(10000))
    with pytest.raises(ValueError):
        image_tlvs.inspect_package(path)
    monkeypatch.setattr(image_tlvs, 'MAX_PACKAGE_BYTES', 32 * 1024 * 1024)
    with pytest.warns(UserWarning):
        duplicate = package(tmp_path, synthetic_image([]), [('Firmware.signed.bin', b'x')])
    with pytest.raises(ValueError):
        image_tlvs.inspect_package(duplicate)


def ad_element(kind, value):
    return bytes([len(value) + 1, kind]) + value


def bee_ad():
    return (ad_element(1, b'\x06') + ad_element(9, b'synthetic-name') + ad_element(3, b'\xc4\xd5') +
            ad_element(0xff, struct.pack('<H', 0xbeef) + bytes(range(0x20, 0x28)) + b'\x01\x04\x00'))


def extended_report(data, status=0):
    return struct.pack('<HB6sBBBBbHB6sB', 0x13 | (status << 5), 1, bytes(6),
                       1, 0, 0xff, 0x7f, -82, 0, 0, bytes(6), len(data)) + data


def legacy_report(data):
    return struct.pack('<BB6sB', 0, 1, bytes(6), len(data)) + data + b'\xae'


@pytest.mark.parametrize('kind,builder', [(0x0d, extended_report), (0x02, legacy_report)])
def test_adverts_reports_standard_bee_frames_without_identifiers(kind, builder):
    unrelated = ad_element(9, b'private-nearby-name')
    blob = capture(event(0x3e, bytes([kind, 2]) + builder(bee_ad()) + builder(unrelated)))
    result = adverts.inspect(blob)
    assert result['bee_frontier_advertising_reports'] == 1
    assert result['single_consistent_field_shape'] is True
    assert result['co_reported_elements'] == {'complete_local_name': 1, 'service_uuid_0xd5c4': 1}
    assert result['frontier_field_shapes'] == [{'format_byte': 1, 'hardware_revision': 4, 'bonded_flag': 0, 'report_count': 1}]
    assert result['legacy_bee_manufacturer_reports'] == 0
    assert result['distinct_frontier_device_ids'] == 1
    rendered = json.dumps(result)
    assert 'synthetic-name' not in rendered and 'private-nearby-name' not in rendered
    assert bytes(range(0x20, 0x28)).hex() not in rendered


def test_adverts_skips_incomplete_fragments_and_rejects_truncation():
    fragment = extended_report(b'\xff', status=1)
    result = adverts.inspect(capture(event(0x3e, b'\x0d\x01' + fragment)))
    assert result['incomplete_extended_reports_not_interpreted'] == 1
    assert result['bee_frontier_advertising_reports'] == 0
    with pytest.raises(ValueError):
        adverts.inspect(capture(event(0x3e, b'\x0d\x01' + extended_report(bee_ad())[:-1])))
    with pytest.raises(ValueError):
        list(adverts.adv_structures(b'\x05\xff\x01'))


def test_adverts_does_not_treat_final_fragment_as_complete_advertisement():
    first = event(0x3e, b'\x0d\x01' + extended_report(b'\xff', status=1))
    final = event(0x3e, b'\x0d\x01' + extended_report(bee_ad()))
    # Final fragment alone happens to contain valid AD elements. The preceding
    # incomplete report still means this is not a complete observed advertisement.
    result = adverts.inspect(capture(first, final))
    assert result['bee_frontier_advertising_reports'] == 0
    assert result['incomplete_extended_reports_not_interpreted'] == 2
    # A subsequent complete advertisement from the same address is independent.
    assert adverts.inspect(capture(first, final, final))['bee_frontier_advertising_reports'] == 1
