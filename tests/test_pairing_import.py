"""Offline acceptance tests: fragmented Android logs, ambiguity, and private output."""
import importlib.util
from pathlib import Path
import struct
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pairing_import", ROOT / "tools/import_pairing.py")
pairing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pairing)


def capture_for(token):
    # An ATT write split over multiple HCI ACL packets, as a small-MTU log can contain.
    att = b"\x12\x12\x00\x18\xc0" + token
    l2cap = struct.pack("<HH", len(att), 4) + att
    out = b"btsnoop\0" + struct.pack(">II", 1, 1002)
    for start in range(0, len(l2cap), 27):
        chunk = l2cap[start:start + 27]
        flags = 0 if start == 0 else 0x1000
        packet = b"\x02" + struct.pack("<HH", 0x40 | flags, len(chunk)) + chunk
        out += struct.pack(">IIIIq", len(packet), len(packet), 0, 0, 0) + packet
    return out


def test_imports_fragmented_zip_without_extracting_members(tmp_path):
    token = b"SKV1" + bytes(range(8)) + bytes(range(16)) + bytes(80)
    archive = tmp_path / "capture.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("../../FS/data/log/bt/btsnoop_hci.log", capture_for(token))
    output = tmp_path / "private/secrets.json"
    fingerprint = pairing.import_capture(archive, output)
    assert len(fingerprint) == 12
    assert (output.stat().st_mode & 0o777) == 0o600
    assert len(pairing.keystore.load_all(output)) == 1
    assert not (tmp_path / "FS").exists()


def test_ambiguous_capture_does_not_write_secrets(tmp_path):
    first = b"SKV1" + bytes(8) + bytes(16) + bytes(80)
    second = b"SKV1" + bytes(8) + bytes([1]) * 16 + bytes(80)
    archive = tmp_path / "capture.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("one/btsnoop_hci.log", capture_for(first))
        z.writestr("two/btsnoop_hci.log", capture_for(second))
    output = tmp_path / "secrets.json"
    with pytest.raises(ValueError, match="Multiple"):
        pairing.import_capture(archive, output)
    assert not output.exists()


def test_unrelated_raw_magic_is_not_imported(tmp_path):
    capture = tmp_path / "capture.log"
    capture.write_bytes(b"SKV1" + bytes(104))
    with pytest.raises(ValueError):
        pairing.import_capture(capture, tmp_path / "secrets.json")


def test_cli_never_prints_token_or_key(tmp_path, monkeypatch, capsys):
    token = b"SKV1" + bytes(range(8)) + bytes(range(16)) + bytes(80)
    capture = tmp_path / "capture.log"
    capture.write_bytes(capture_for(token))
    monkeypatch.setattr("sys.argv", ["import_pairing.py", str(capture), "--output", str(tmp_path / "secrets.json")])
    assert pairing.main() == 0
    output = capsys.readouterr()
    assert token.hex() not in output.out + output.err
    assert token[12:28].hex() not in output.out + output.err


def test_cli_handles_truncated_capture_without_traceback(tmp_path, monkeypatch, capsys):
    capture = tmp_path / "capture.log"
    capture.write_bytes(b"btsnoop\0")
    output = tmp_path / "secrets.json"
    monkeypatch.setattr("sys.argv", ["import_pairing.py", str(capture), "--output", str(output)])
    assert pairing.main() == 1
    assert not output.exists()
    assert "Traceback" not in capsys.readouterr().err
