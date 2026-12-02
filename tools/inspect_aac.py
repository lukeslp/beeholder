#!/usr/bin/env python3
"""Report AAC/ADTS structure without emitting audio, speech or device identifiers.

Uses the pinned FreeBee frame reassembler. This checks framing, not codec decoding
or whether the speech matches the owner's deliberate test sample.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "upstream/beefree/mac/src"))
from beekit.audio import AdtsReassembler, adts_sample_rate  # noqa: E402


def inspect(path: Path) -> dict:
    parser = AdtsReassembler(skip_frames=0)
    rates, channels, profiles = Counter(), Counter(), Counter()
    frame_count = byte_count = framed_bytes = 0
    duration = 0.0
    with path.open("rb") as source:
        while chunk := source.read(64 * 1024):
            byte_count += len(chunk)
            for frame in parser.feed(chunk):
                frame_count += 1
                framed_bytes += len(frame)
                rate = adts_sample_rate(frame)
                rates[rate] += 1
                channels[((frame[2] & 1) << 2) | (frame[3] >> 6)] += 1
                profiles[(frame[2] >> 6) + 1] += 1
                if rate:
                    duration += 1024 * ((frame[6] & 3) + 1) / rate
    unparsed = byte_count - framed_bytes - parser.resync_bytes
    complete = bool(frame_count and not parser.resync_bytes and not unparsed and 0 not in rates)
    return {
        "bytes": byte_count,
        "adts_frames": frame_count,
        "sample_rates_hz": dict(rates),
        "channel_configurations": dict(channels),
        "audio_object_types": dict(profiles),
        "adts_core_duration_seconds": round(duration, 6),
        "discarded_bytes": parser.resync_bytes,
        "trailing_unparsed_bytes": unparsed,
        "complete_adts_stream": complete,
        "codec_decode_verified": False,
        "speech_verified": False,
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("capture", type=Path)
    args = p.parse_args()
    try:
        result = inspect(args.capture)
    except (OSError, ValueError, IndexError):
        print(json.dumps({"error": "Could not inspect the file; no content emitted."}))
        return 1
    print(json.dumps(result, indent=2))
    return 0 if result["complete_adts_stream"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
