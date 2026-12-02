import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("inspect_aac", ROOT / "tools/inspect_aac.py")
aac = importlib.util.module_from_spec(spec)
spec.loader.exec_module(aac)


def frame():
    # Synthetic framing fixture only; its payload is not valid AAC speech.
    return bytes([0xFF, 0xF1, 0x60, 0x40, 0x01, 0x7F, 0xFC]) + bytes(4)


def test_complete_framing_does_not_claim_speech_or_decode(tmp_path):
    p = tmp_path / "sample.aac"
    p.write_bytes(frame() * 3)
    result = aac.inspect(p)
    assert result["complete_adts_stream"]
    assert result["adts_frames"] == 3
    assert result["sample_rates_hz"] == {16000: 3}
    assert result["channel_configurations"] == {1: 3}
    assert result["adts_core_duration_seconds"] == 0.192
    assert not result["codec_decode_verified"] and not result["speech_verified"]


def test_truncation_is_not_a_complete_capture(tmp_path):
    p = tmp_path / "sample.aac"
    p.write_bytes(frame() + frame()[:-1])
    result = aac.inspect(p)
    assert result["adts_frames"] == 1
    assert result["trailing_unparsed_bytes"] == 10
    assert not result["complete_adts_stream"]


def test_resynchronized_garbage_is_reported(tmp_path):
    p = tmp_path / "sample.aac"
    p.write_bytes(b"garbage" + frame())
    result = aac.inspect(p)
    assert result["adts_frames"] == 1
    assert result["discarded_bytes"] == 7
    assert not result["complete_adts_stream"]
