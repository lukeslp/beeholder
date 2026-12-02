"""Malformed-AAC resilience: an undecodable head must not lose the valid tail.

Reproduces the November 4 finding - a recording whose ADTS framing is complete
but whose leading AAC payloads do not decode (capture began mid-stream) - and
pins that decode_bytes recovers the decodable audio and reports the gap instead
of aborting the whole recording the way the former whole-container decode did.
"""
from __future__ import annotations

import io

import av
import numpy as np

from freebee.audio import decode_bytes

SR = 16000


def _encode_adts(seconds: float = 0.6, freq: int = 440, rate: int = SR) -> bytes:
    buf = io.BytesIO()
    out = av.open(buf, mode="w", format="adts")
    stream = out.add_stream("aac", rate=rate)
    stream.layout = "mono"
    samples = int(rate * seconds)
    tone = (0.2 * np.sin(2 * np.pi * freq * np.arange(samples) / rate)).astype(np.float32)
    frame = av.AudioFrame.from_ndarray(tone.reshape(1, -1), format="fltp", layout="mono")
    frame.sample_rate = rate
    for packet in stream.encode(frame):
        out.mux(packet)
    for packet in stream.encode(None):
        out.mux(packet)
    out.close()
    return buf.getvalue()


def _split_adts(data: bytes) -> list[bytes]:
    frames, i = [], 0
    while i + 7 <= len(data):
        if data[i] != 0xFF or (data[i + 1] & 0xF0) != 0xF0:
            break
        length = ((data[i + 3] & 0x03) << 11) | (data[i + 4] << 3) | ((data[i + 5] & 0xE0) >> 5)
        if length < 7 or i + length > len(data):
            break
        frames.append(data[i:i + length])
        i += length
    return frames


def _corrupt_head(frames: list[bytes], k: int) -> bytes:
    # Keep each ADTS header + length intact (framing stays complete) but damage
    # the leading AAC payloads so the decoder rejects them, like a mid-stream start.
    out = []
    for index, frame in enumerate(frames):
        if index < k and len(frame) > 7:
            out.append(frame[:7] + bytes(byte ^ 0xAA for byte in frame[7:]))
        else:
            out.append(frame)
    return b"".join(out)


def test_clean_audio_decodes_with_no_skips():
    frames = _split_adts(_encode_adts())
    assert len(frames) >= 4
    pcm, info = decode_bytes(b"".join(frames))
    assert info["skipped_packets"] == 0
    assert info["decoded_frames"] == len(frames)
    assert len(pcm) == len(frames) * 1024


def test_undecodable_head_recovers_valid_tail_and_reports_the_gap():
    frames = _split_adts(_encode_adts())
    skip = 3
    assert len(frames) > skip
    corrupt = _corrupt_head(frames, skip)

    # The former whole-container decode aborts the entire recording on this input.
    with av.open(io.BytesIO(corrupt), format="aac") as container:
        try:
            list(container.decode(audio=0))
            container_failed = False
        except av.error.FFmpegError:
            container_failed = True
    assert container_failed, "fixture no longer exercises the undecodable-head failure"

    pcm, info = decode_bytes(corrupt)
    assert info["skipped_packets"] == skip
    assert info["decoded_frames"] == len(frames) - skip
    assert len(pcm) == len(frames) * 1024
    assert not np.any(pcm[:skip * 1024])
    assert info["gaps"] == [{"start": 0.0, "end": skip * 1024 / SR, "reason": "undecodable_packet"}]
    assert np.any(pcm != 0)  # the recovered tail carries the tone, not silence
