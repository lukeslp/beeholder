#!/usr/bin/env python3
"""Offline, bounded evaluation of the exact prepared wake model on explicit WAVs."""
from __future__ import annotations

import argparse
import array
from concurrent.futures import ThreadPoolExecutor
import importlib.metadata
import json
import math
from pathlib import Path
import platform
import resource
import subprocess
import time
import wave

from prepare_wake_model import CATALOG, digest, verify, quality_summary, canonical_digest


def wav_info(path: Path) -> tuple[int, int]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Evaluation audio must be a regular file")
    if path.stat().st_size > 128 * 1024 * 1024:
        raise ValueError("Evaluation WAV exceeds bounded file size")
    with wave.open(str(path), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype()) != (1, 2, 16000, "NONE"):
            raise ValueError("Evaluation requires 16 kHz mono PCM16 WAV")
        return source.getnframes(), source.getframerate()


def load_dataset(path: Path) -> tuple[dict, list[dict]]:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Evaluation dataset exceeds bounded JSON size or is linked")
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or data.get("schema") not in (1, 2) or data.get("split") not in ("tuning", "held_out"):
        raise ValueError("Explicit evaluation split required")
    rows = data.get("items")
    if not isinstance(rows, list) or not rows or len(rows) > 1000:
        raise ValueError("Invalid evaluation item count")
    ids, positive_hashes = set(), set()
    result = []
    exposure_seconds = 0
    for item in rows:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] in ids:
            raise ValueError("Unique evaluation IDs required")
        ids.add(item["id"])
        if type(item.get("positive")) is not bool or type(item.get("repeat", 1)) is not int:
            raise ValueError("Explicit labels and integer repetitions required")
        if item.get("kind", "speech") not in ("speech", "non_speech"):
            raise ValueError("Evaluation kind must be speech or non_speech")
        repeat = item.get("repeat", 1)
        if repeat < 1 or repeat > 10000 or (item["positive"] and repeat != 1):
            raise ValueError("Invalid evaluation repetition")
        relative = Path(item.get("wav", ""))
        if relative.is_absolute() or ".." in relative.parts or not relative.name:
            raise ValueError("Evaluation paths must remain inside the dataset")
        audio = path.parent / relative
        if not audio.resolve().is_relative_to(path.parent.resolve()):
            raise ValueError("Evaluation audio escapes dataset")
        frames, rate = wav_info(audio)
        if frames <= 0 or frames > 16000 * 3600:
            raise ValueError("Invalid evaluation audio length")
        exposure_seconds += frames / rate * repeat
        if exposure_seconds > 8 * 3600:
            raise ValueError("Evaluation exposure exceeds eight-hour budget")
        sha = digest(audio)
        if sha != item.get("sha256"):
            raise ValueError("Evaluation audio digest mismatch")
        if item["positive"] and sha in positive_hashes:
            raise ValueError("Duplicate positive audio cannot count as held-out cases")
        if item["positive"]:
            positive_hashes.add(sha)
        result.append({**item, "path": audio, "repeat": repeat, "seconds": frames / rate})
    if data["schema"] == 2:
        from wake_phase import identity
        identity(data, result)
    return data, result


summarize = quality_summary

def dataset_evidence(spec: dict, inputs: list[dict]) -> dict:
    if spec.get("schema") == 2:
        from wake_phase import identity
        return identity(spec, inputs)
    return {"split": spec["split"], "kind": spec.get("kind"), "items": [
        {"id": i["id"], "positive": i["positive"], "kind": i.get("kind", "speech"),
         "repeat": i["repeat"], "sha256": i["sha256"], "source_seconds": i["seconds"]}
        for i in inputs]}


def evidence_bindings(dataset: Path, tuning_dataset: Path | None) -> dict:
    spec, inputs = load_dataset(dataset)
    identity = dataset_evidence(spec, inputs)
    tuning = None
    if spec["split"] == "held_out":
        if tuning_dataset is None:
            raise ValueError("Held-out evaluation requires --tuning-dataset for exclusion")
        tune_spec, tune_inputs = load_dataset(tuning_dataset)
        if tune_spec["split"] != "tuning":
            raise ValueError("Tuning exclusion dataset must have tuning split")
        tuning = dataset_evidence(tune_spec, tune_inputs)
        if spec.get("schema") == 2:
            from wake_phase import exclusion
            if tune_spec.get("schema") != 2 or spec.get("excluded_development_manifest_sha256") != digest(tuning_dataset):
                raise ValueError("Final corpus must bind the frozen development exclusion manifest")
            exclusion(identity, tuning)
        hashes = {i["sha256"] for i in tune_inputs}
        if any(i["sha256"] in hashes for i in inputs):
            raise ValueError("Held-out evaluation overlaps tuning audio")
    return {"dataset": identity, "dataset_sha256": canonical_digest(identity),
            "dataset_file_sha256": digest(dataset), "dataset_kind": spec.get("kind"),
            "tuning_dataset": tuning, "tuning_dataset_sha256": canonical_digest(tuning) if tuning else None}


def evaluate(prepared: Path, dataset: Path, tuning_dataset: Path | None = None) -> dict:
    import numpy as np
    import sherpa_onnx

    catalog = json.loads(CATALOG.read_text())
    model = verify(prepared, catalog)
    if importlib.metadata.version("sherpa-onnx") != model["runtime_version"]:
        raise ValueError("Evaluator runtime differs from prepared Android runtime")
    spec, inputs = load_dataset(dataset)
    bindings = evidence_bindings(dataset, tuning_dataset)
    directory = prepared / "model"
    parameters = model["detector"]
    spotter = sherpa_onnx.KeywordSpotter(
        tokens=str(directory / "tokens.txt"),
        encoder=str(directory / "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        decoder=str(directory / "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        joiner=str(directory / "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        keywords_file=str(directory / "keywords.txt"), provider="cpu", **parameters)
    rows = []
    start = time.monotonic()
    for item in inputs:
        stream = spotter.create_stream()
        detections, seen, first = 0, 0, None
        # Negatives repeat in one continuous stream, including joins; not independent trials.
        for _ in range(item["repeat"]):
            with wave.open(str(item["path"]), "rb") as source:
                while block := source.readframes(1024):
                    values = np.frombuffer(block, dtype="<i2").astype(np.float32) / 32768
                    seen += len(values)
                    stream.accept_waveform(16000, values)
                    while spotter.is_ready(stream):
                        spotter.decode_stream(stream)
                        if spotter.get_result(stream):
                            detections += 1
                            if first is None:
                                first = seen / 16000
                            spotter.reset_stream(stream)
        # Flush the model's right context; padding is excluded from measured negative hours.
        stream.accept_waveform(16000, np.zeros(16000, dtype=np.float32))
        stream.input_finished()
        while spotter.is_ready(stream):
            spotter.decode_stream(stream)
            if spotter.get_result(stream):
                detections += 1
                if first is None:
                    first = seen / 16000
                spotter.reset_stream(stream)
        rows.append({"id": item["id"], "positive": item["positive"],
                     "sha256": item["sha256"], "repeat": item["repeat"], "kind": item.get("kind", "speech"),
                     "seconds": seen / 16000, "detections": detections,
                     "first_detection_audio_seconds": first})
        print(json.dumps({"completed": item["id"], "detections": detections}), flush=True)
    elapsed = time.monotonic() - start
    total = sum(r["seconds"] for r in rows)
    return {"schema": 1, "model_id": model["model_id"], "runtime_version": model["runtime_version"],
            "model_manifest_sha256": digest(directory / "manifest.json"),
            "profile_sha256": model["profile_sha256"],
            **bindings, "split": spec["split"],
            "parameters": parameters, "elapsed_seconds": elapsed, "audio_seconds": total,
            "environment": {"system": platform.system(), "machine": platform.machine(),
                            "python": platform.python_version(), "runtime_distribution": "sherpa-onnx",
                            "max_rss_unit": "bytes" if platform.system() == "Darwin" else "KiB"},
            "real_time_factor": elapsed / total, "max_rss_platform_units": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "limits": ["Synthetic speech is not owner or physical-device acceptance.",
                       "Repeated negative audio measures a stress duration, not independent speech coverage.",
                       "Detection time is the input clock, not measured acoustic-end latency.",
                       "A positive success is exactly one hit in the whole phrase-plus-request utterance; acoustic wake boundary and request-front trimming were not measured."],
            **summarize(rows, spec["split"]), "results": rows}


REQUESTS = (
    "remember to water the plants tomorrow", "make a note about the blue notebook",
    "remind me to bring the library book", "save my idea for the weekend project",
    "what did I say about the garden", "take a note about the bus schedule",
    "remember that the spare cable is upstairs", "write down the question for our next meeting",
    "make a note to check the bicycle tires", "remember to pack the green jacket",
)
NEGATIVES = (
    "Hey keepers, please close the gate before leaving the garden.",
    "The beekeepers brought fresh honey to the market this morning.",
    "Hay fever is common when the grass starts growing in spring.",
    "We should keep her books on the shelf beside the window.",
    "The jeep is parked beside the road. Please keep it there.",
    "Hey people, the next meeting starts after lunch in the library.",
    "Paper clips and green pencils are waiting on the kitchen table.",
    "She asked whether the keeper had already fed the animals.",
    "A deeper understanding takes time and careful listening.",
    "The weather today is clear. Tomorrow may bring a little rain.",
    "I will water the plants, check the mail, and read a chapter.",
    "Please remember the notebook and the spare cable for tomorrow.",
    "Hey readers, our next book club meeting will be on Tuesday.",
    "We walked beside the river and watched a small boat pass.",
    "The kitchen clock was slow, so the bread baked a little longer.",
)


def add_signal_controls(directory: Path, rows: list[dict]) -> None:
    """Deterministic non-speech transients and gap silence; excluded from speech coverage."""
    samples = array.array("h", [0]) * (16000 * 12)
    for onset in (0, 10, 80, 320, 8000, 16000, 32001, 64000, 128000):
        for offset, amplitude in enumerate((30000, -22000, 14000, -6000, 2000)):
            samples[onset + offset] = amplitude
    source_row = next(r for r in rows if not r["positive"])
    with wave.open(str(directory / source_row["wav"]), "rb") as original:
        raw = original.readframes(16000 * 30)
    gaps = b"".join(raw[i:i + 16000 * 2 * 3] + b"\0\0" * 1600
                    for i in range(0, len(raw), 16000 * 2 * 3))
    for name, content in (("startup-clicks", samples.tobytes()), ("aac-gap-silence", gaps)):
        target = directory / (name + ".wav")
        with wave.open(str(target), "wb") as out:
            out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000)
            out.writeframes(content)
        rows.append({"id": name, "wav": target.name, "positive": False, "repeat": 1,
                     "sha256": digest(target), "kind": "non_speech",
                     "provenance": "Deterministic transients or existing synthetic negative speech with 100 ms gaps; excluded from speech-duration gate."})


def generate(directory: Path, split: str) -> Path:
    if directory.exists():
        raise ValueError("Generate fixtures into a new directory")
    directory.mkdir(mode=0o700, parents=True)
    voices = ("Samantha", "Daniel", "Karen")
    jobs = []
    if split == "held_out":
        for v, voice in enumerate(voices):
            for i, request in enumerate(REQUESTS):
                jobs.append((f"positive-{v}-{i}", voice, 145 + (i % 4) * 20,
                             f"Hey geepers, {request}.", True))
        for v, voice in enumerate(voices):
            # Different ordering across voices; no target phrase or exact phonetic equivalent.
            text = " ".join(NEGATIVES[v:] + NEGATIVES[:v])
            jobs.append((f"negative-{v}", voice, 160 + v * 15, text, False))
    else:
        for i, voice in enumerate(voices):
            jobs.append((f"tuning-positive-{i}", voice, 170, "Hey geepers, take a note about the red umbrella.", True))
            jobs.append((f"tuning-negative-{i}", voice, 170, "Hey keepers, bring the jeep around. Paper is cheaper today.", False))

    def render(job):
        name, voice, rate, text, positive = job
        output = directory / (name + ".wav")
        subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(output),
                        "--data-format=LEI16@16000", text], check=True, capture_output=True, timeout=120)
        frames, _ = wav_info(output)
        repeat = 1 if positive or split == "tuning" else math.ceil(2401 / (frames / 16000))
        return {"id": name, "wav": output.name, "positive": positive, "repeat": repeat,
                "sha256": digest(output), "kind": "speech", "voice": voice, "words_per_minute": rate,
                "authored_text": text}

    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(render, jobs))
    if split == "held_out":
        add_signal_controls(directory, rows)
    data = {"schema": 1, "split": split, "kind": "synthetic-macos-say",
            "source": "Original fictional prompts synthesized locally using installed macOS voices; no network audio.",
            "limitations": "Three synthetic voices; negative source passages repeated to exceed two hours.",
            "items": rows}
    target = directory / "dataset.json"
    target.write_text(json.dumps(data, indent=2) + "\n")
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    make = commands.add_parser("generate-synthetic")
    make.add_argument("--output", required=True, type=Path)
    make.add_argument("--split", choices=("tuning", "held_out"), required=True)
    run = commands.add_parser("run")
    run.add_argument("--prepared", required=True, type=Path)
    run.add_argument("--dataset", required=True, type=Path)
    run.add_argument("--output", required=True, type=Path)
    run.add_argument("--tuning-dataset", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "generate-synthetic":
            print(generate(args.output, args.split))
        else:
            if args.output.exists():
                raise ValueError("Keep prior evaluations; choose a new report path")
            result = evaluate(args.prepared, args.dataset, args.tuning_dataset)
            args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, indent=2) + "\n")
            print(json.dumps({k: v for k, v in result.items() if k not in ("results", "dataset", "tuning_dataset")}))
    except (OSError, ValueError, wave.Error, subprocess.SubprocessError) as error:
        parser.exit(2, f"Wake evaluation unavailable: {error}\n")


if __name__ == "__main__":
    main()
