#!/usr/bin/env python3
"""Benchmark cached local ASR on fixed synthetic Mac TTS, never on owner recordings.

No model download, cloud inference or microphone input is supported. Generated
synthetic audio is temporary; the output contains metrics rather than hypotheses.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import importlib.metadata
import io
import json
import math
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import tempfile
import time
import unicodedata

SAMPLE_RATE = 16000
MODEL = "mlx-community/whisper-base-mlx"
FIXTURES = (
    ("garden", (("Please remind me to water the garden after lunch. The blue notebook stays on the kitchen table.", 0.0),)),
    ("boundary", (("When the receiver goes away, keep this recording on the phone. Send it once when the connection returns.", 0.0),)),
    ("pauses", (("Mark this moment so I can find it later.", 1.3), ("The meeting starts at eleven in the morning.", 4.5))),
)


def words(text):
    normalized = unicodedata.normalize("NFKC", text).lower().replace("’", "'")
    return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?", normalized)


def word_errors(reference, hypothesis):
    """Unit-cost word Levenshtein alignment with explicit S/D/I counts."""
    ref, hyp = words(reference), words(hypothesis)
    previous = [(i, 0, 0, i) for i in range(len(hyp) + 1)]
    for i, target in enumerate(ref, 1):
        current = [(i, 0, i, 0)]
        for j, actual in enumerate(hyp, 1):
            if target == actual:
                current.append(previous[j - 1])
                continue
            diagonal, deleted, inserted = previous[j - 1], previous[j], current[j - 1]
            candidates = (
                (diagonal[0] + 1, diagonal[1] + 1, diagonal[2], diagonal[3]),
                (deleted[0] + 1, deleted[1], deleted[2] + 1, deleted[3]),
                (inserted[0] + 1, inserted[1], inserted[2], inserted[3] + 1),
            )
            current.append(min(candidates, key=lambda v: v[0]))
        previous = current
    errors, substitutions, deletions, insertions = previous[-1]
    return {"reference_words": len(ref), "hypothesis_words": len(hyp), "errors": errors,
            "substitutions": substitutions, "deletions": deletions, "insertions": insertions,
            "wer": errors / len(ref) if ref else None,
            "silence_false_positive_words": len(hyp) if not ref else 0}


def seam_overlap(left, right, maximum=12):
    """Diagnostic longest repeated suffix/prefix; it is not a word aligner."""
    a, b = words(left), words(right)
    for count in range(min(maximum, len(a), len(b)), 0, -1):
        if a[-count:] == b[:count]:
            return count
    return 0


def stitched_words(texts):
    """Experimental seam-only text dedup; unsuitable for source timestamp edits."""
    merged = []
    removed = 0
    for text in texts:
        incoming = words(text)
        count = seam_overlap(" ".join(merged), text)
        # Single-word overlaps are too ambiguous (e.g. a genuinely repeated 'I').
        count = count if count >= 2 else 0
        merged.extend(incoming[count:])
        removed += count
    return " ".join(merged), removed


def fixed_windows(pcm, seconds, overlap=0, sample_rate=SAMPLE_RATE):
    """Mirror current fixed chunks/tail; optional left overlap is experimental."""
    size = int(seconds * sample_rate)
    shared = int(overlap * sample_rate)
    if size <= 0 or shared < 0 or shared >= size:
        raise ValueError("Chunk size must exceed a nonnegative overlap")
    step = size - shared
    for start in range(0, len(pcm), step):
        end = min(start + size, len(pcm))
        # Current Engine.finish emits a remaining tail only at >= 0.25 seconds.
        if end - start < sample_rate // 4:
            break
        yield start / sample_rate, end / sample_rate, pcm[start:end]
        if end == len(pcm):
            break


def pause_windows(pcm):
    from beekit.transcribe import Chunker
    chunker = Chunker(min_s=4, max_s=12, pause_s=0.6)
    for start in range(0, len(pcm), SAMPLE_RATE // 10):
        for offset, chunk in chunker.push(pcm[start:start + SAMPLE_RATE // 10]):
            yield offset, offset + len(chunk) / SAMPLE_RATE, chunk
    tail = chunker.flush()
    if tail is not None and len(tail[1]) >= SAMPLE_RATE // 4:
        yield tail[0], tail[0] + len(tail[1]) / SAMPLE_RATE, tail[1]


def percentile(values, proportion):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(proportion * len(ordered)) - 1)]


def scheduled_completion(available_at, processing_seconds, worker_free_at):
    return max(available_at, worker_free_at) + processing_seconds


def run_windows(transcriber, windows, reference):
    durations, texts, segments = [], [], []
    first = None
    worker_free = 0.0
    invalid = 0
    for start, available, pcm in windows:
        before = time.monotonic()
        result = [asdict(s) for s in transcriber.transcribe(pcm, start)]
        elapsed = time.monotonic() - before
        durations.append(elapsed)
        worker_free = scheduled_completion(available, elapsed, worker_free)
        if result and first is None:
            first = worker_free
        text = " ".join(s["text"] for s in result)
        texts.append(text)
        segments.extend(result)
        invalid += sum(not (math.isfinite(s["start"]) and math.isfinite(s["end"]) and
                            start - 0.1 <= s["start"] <= s["end"] <= available + 0.1) for s in result)
    hypothesis = " ".join(texts)
    joined, removed = stitched_words(texts)
    adjacent = lambda text: sum(a == b for a, b in zip(words(text), words(text)[1:]))
    return {**word_errors(reference, hypothesis), "chunks": len(durations), "segments": len(segments),
            "invalid_timestamp_segments": invalid,
            "boundary_repeated_words": sum(seam_overlap(a, b) for a, b in zip(texts, texts[1:])),
            "adjacent_repeat_excess": max(0, adjacent(hypothesis) - adjacent(reference)),
            "experimental_stitched_wer": word_errors(reference, joined)["wer"],
            "experimental_removed_words": removed,
            "processing_total_seconds": round(sum(durations), 6),
            "processing_median_seconds": round(statistics.median(durations), 6) if durations else None,
            "processing_p95_seconds": round(percentile(durations, 0.95), 6) if durations else None,
            "simulated_first_caption_seconds": round(first, 6) if first is not None else None,
            "simulated_last_completion_seconds": round(worker_free, 6),
            "last_segment_end_seconds": round(max((s["end"] for s in segments), default=0), 6)}


def encode_aac(pcm):
    """Synthetic source through the same AAC decoder family as the real stream."""
    import av
    target = io.BytesIO()
    with av.open(target, "w", format="adts") as output:
        stream = output.add_stream("aac", rate=SAMPLE_RATE)
        stream.layout = "mono"
        stream.bit_rate = 32000
        for start in range(0, len(pcm), 1024):
            frame = av.AudioFrame.from_ndarray(pcm[start:start + 1024].reshape(1, -1), format="fltp", layout="mono")
            frame.sample_rate = SAMPLE_RATE
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode(None):
            output.mux(packet)
    return target.getvalue()


def synthesize(directory, fixture_id, parts, voice, rate):
    import numpy as np
    from beekit.transcribe import load_audio
    samples = []
    for number, (text, pause) in enumerate(parts):
        path = directory / f"{fixture_id}-{number}.aiff"
        subprocess.run(["/usr/bin/say", "-v", voice, "-r", str(rate), "-o", str(path), text], check=True, capture_output=True)
        samples.append(load_audio(path))
        if pause:
            samples.append(np.zeros(round(pause * SAMPLE_RATE), np.float32))
    return np.concatenate(samples).astype(np.float32)


def benchmark(output, voice="Samantha", rate=165, overlap=False, trials=3):
    # Set before importing model/cache libraries. Resolve a cached snapshot only.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    if platform.system() != "Darwin":
        raise RuntimeError("This synthetic fixture generator requires installed Mac speech")
    installed = subprocess.run(["/usr/bin/say", "-v", "?"], check=True, capture_output=True, text=True).stdout
    if not any(line.startswith(voice + " ") for line in installed.splitlines()):
        raise RuntimeError("Requested local voice is not installed; no download attempted")
    from huggingface_hub import snapshot_download
    from beekit.transcribe import AacDecoder, Transcriber, load_audio
    import numpy as np
    snapshot = Path(snapshot_download(repo_id=MODEL, local_files_only=True))
    transcriber = Transcriber(str(snapshot), "en")
    before = time.monotonic()
    transcriber.warm_up()
    warm = time.monotonic() - before
    rows = []
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="synthetic-captions-", dir=output.parent) as temporary:
        directory = Path(temporary)
        fixtures = [(id, " ".join(text for text, _ in parts), synthesize(directory, id, parts, voice, rate)) for id, parts in FIXTURES]
        fixtures.append(("silence", "", np.zeros(8 * SAMPLE_RATE, np.float32)))
        for fixture_id, reference, source in fixtures:
            encoded = encode_aac(source)
            path = directory / (fixture_id + ".aac")
            path.write_bytes(encoded)
            final_pcm = load_audio(path)
            decoder = AacDecoder()
            pieces = [decoder.decode(encoded[start:start + 491]) for start in range(0, len(encoded), 491)]
            live_pcm = np.concatenate(pieces) if pieces else np.zeros(0, np.float32)
            factories = {"fixed_4s": lambda: fixed_windows(live_pcm, 4),
                         "fixed_6s": lambda: fixed_windows(live_pcm, 6),
                         "pause_4s_12s": lambda: pause_windows(live_pcm),
                         "final": lambda: fixed_windows(final_pcm, 30)}
            if overlap:
                factories["overlap_4s_1s"] = lambda: fixed_windows(live_pcm, 4, 1)
            modes=list(factories)
            for trial in range(trials):
                # Rotate order so one mode is not always the first measured shape.
                ordered=modes[trial % len(modes):]+modes[:trial % len(modes)]
                for mode in ordered:
                    rows.append({"fixture": fixture_id, "mode": mode, "trial": trial+1,
                        "source_seconds": round(len(source) / SAMPLE_RATE, 6),
                        "live_decoded_seconds": round(len(live_pcm) / SAMPLE_RATE, 6),
                        "final_decoded_seconds": round(len(final_pcm) / SAMPLE_RATE, 6),
                        "aac_bytes": len(encoded), **run_windows(transcriber, factories[mode](), reference)})
    aggregate = []
    for mode in sorted({row["mode"] for row in rows}):
        selected = [row for row in rows if row["mode"] == mode]
        count = sum(row["reference_words"] for row in selected)
        aggregate.append({"mode": mode, "reference_words": count,
            "errors": sum(row["errors"] for row in selected),
            "wer": sum(row["errors"] for row in selected) / count if count else None,
            "silence_false_positive_words": sum(row["silence_false_positive_words"] for row in selected),
            "boundary_repeated_words": sum(row["boundary_repeated_words"] for row in selected),
            "invalid_timestamp_segments": sum(row["invalid_timestamp_segments"] for row in selected),
            "processing_total_seconds": round(sum(row["processing_total_seconds"] for row in selected), 6)})
    report = {"schema_version": 1, "model": MODEL, "model_revision": snapshot.name,
              "platform": {"system": platform.system(), "version": platform.mac_ver()[0], "machine": platform.machine()},
              "versions": {name: importlib.metadata.version(name) for name in ("mlx-whisper", "av", "numpy")},
              "voice": voice, "rate_words_per_minute": rate, "warm_up_seconds": round(warm, 6),
              "offline": True, "synthetic_only": True, "trials": trials,
              "distinct_utterances": len(FIXTURES), "distinct_reference_words": sum(len(words(" ".join(text for text, _ in parts))) for _, parts in FIXTURES),
              "fixture_reference_sha256": hashlib.sha256(json.dumps(FIXTURES).encode()).hexdigest(),
              "rows": rows, "aggregate": aggregate,
              "limits": ["Synthetic TTS and synthetic AAC, not the physical Bee acoustic path.",
                  "Repeated trials reuse three utterances, not independent samples; ordering, thermal state and cache affect latency.",
                  "Model warm-up uses the existing one-second silence path; the first speech inference may still compile additional shapes.",
                  "Lexical WER counts numeral/spelled-number differences; it is not a semantic accuracy score.",
                  "First-caption times simulate real-time arrival plus one ASR worker; no real network, queue cap or UI delay.",
                  "Boundary repeated-word count is a text heuristic; overlap seam dedup can remove intentional speech and lacks word timestamps.",
                  "Timestamp bounds are window validity checks, not phonetic alignment accuracy."]}
    output.write_text(json.dumps(report, indent=2) + "\n")
    output.chmod(0o600)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("private/caption-benchmark/metrics.json"))
    parser.add_argument("--voice", default="Samantha")
    parser.add_argument("--rate", type=int, default=165)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--overlap", action="store_true", help="Include experimental overlapping windows and seam diagnostics")
    args = parser.parse_args()
    if not 80 <= args.rate <= 250:
        parser.error("Use a speech rate from 80 to 250 words/minute")
    if not 1 <= args.trials <= 5:
        parser.error("Use one to five bounded trials")
    result = benchmark(args.output, args.voice, args.rate, args.overlap, args.trials)
    print(json.dumps({"synthetic_only": True, "offline": True, "aggregate": result["aggregate"]}, indent=2))


if __name__ == "__main__":
    main()
