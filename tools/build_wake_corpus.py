#!/usr/bin/env python3
"""Prepare a new licensed/synthetic corpus without running a keyword detector."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import wave

from prepare_wake_model import canonical_digest, digest

ARCHIVES = {
    "dev-clean": {"bytes": 337926286, "sha256": "76f87d090650617fca0cac8f88b9416e0ebf80350acb97b343a85fa903728ab3"},
    "test-clean": {"bytes": 346663984, "sha256": "39fde525e59672dc6d1551919b1478f724438a95aa55f874b576be21967e6c23"},
}

# Fresh fictional requests; these are not the old experiment's held-out prompts.
DEV_REQUESTS = (
    "note that the violet folder belongs in drawer seven",
    "remember to ask about the evening ferry",
    "save the idea of using square wooden buttons",
    "write down that the west entrance is closed on Monday",
    "remember the spare umbrella is hanging beside the coat",
    "save the question about the museum opening hours",
    "note that the red envelope contains the sewing pattern",
    "remind me to measure the kitchen shelf tomorrow",
    "write down the suggestion for a quiet reading corner",
    "remember the bicycle pump is in the bottom cupboard",
    "save the thought about painting the little wooden box",
    "make a note that the train leaves from platform four",
)
FINAL_REQUESTS = (
    "remember the silver measuring spoon is beside the kettle",
    "save a note that the pottery class begins at eleven",
    "write down my idea for a folding map holder",
    "remember to bring a striped towel to the workshop",
    "make a note about replacing the cracked flowerpot",
    "remind me to ask which trail crosses the stone bridge",
    "note that the small parcel belongs to the downstairs neighbor",
    "save the idea for a paper lantern shaped like a cloud",
    "remember the library workshop moved to Thursday afternoon",
    "write down the dimensions of the blue storage basket",
    "remind me to return the borrowed garden shears",
    "make a note that the visitor entrance faces the courtyard",
    "remember to pack the round tin of watercolor pencils",
    "save my question about the missing page in the manual",
    "note that the orange cable runs underneath the table",
    "write down an idea for a shelf above the coat hooks",
    "remember to check the timetable before the evening walk",
    "make a note about repairing the loose drawer handle",
    "save the address of the pottery supply shop for later",
    "remind me to bring the wooden ruler to the design class",
    "note that the folded blanket is behind the spare chair",
    "remember the neighborhood picnic starts at the north gate",
    "write down the title of the book about old sailing maps",
    "make a note to replace the faded label on the seed jar",
    "save an idea for a lamp made with a paper shade",
    "remember to move the little fern away from the heater",
    "note that the repair instructions are in the purple binder",
    "remind me to ask about the next community choir rehearsal",
    "write down the recipe adjustment for the lemon biscuits",
    "make a note about the broken catch on the tool chest",
    "remember the wool scarves are stored in the upper drawer",
    "save the question about whether the studio has a loading door",
    "note that the bus stop moved beside the pharmacy",
    "remind me to photograph the carved sign near the harbor",
    "write down the idea for a window box full of herbs",
    "remember to collect the empty picture frames on Saturday",
)
NEAR_MATCHES = (
    "Hey sweepers, the hallway floor is dry now.",
    "The green jeepers creepers vine covered the old fence.",
    "Hey teachers, the art supplies are in the cupboard.",
    "Her deep purple sweater was still on the chair.",
    "Hey speakers, please wait until the music stops.",
    "We keep our spare paper underneath the desk.",
    "The gatekeeper was reading beside the little river.",
    "A cheerful group of hikers stopped near the bakery.",
    "Please leave the steep staircase clear for visitors.",
    "Hey sleepers, breakfast will be ready in ten minutes.",
    "She keeps her gardening gloves in a metal basket.",
    "The deeper channel carries boats around the island.",
)


def source_frames(raw: bytes) -> int:
    """Read only FLAC STREAMINFO, before any audio decoding."""
    if raw[:4] != b"fLaC" or len(raw) < 42 or raw[4] & 127 != 0:
        raise ValueError("Expected FLAC STREAMINFO")
    if int.from_bytes(raw[5:8], "big") != 34:
        raise ValueError("Invalid FLAC STREAMINFO size")
    packed = int.from_bytes(raw[18:26], "big")
    rate, channels, bits = packed >> 44, ((packed >> 41) & 7) + 1, ((packed >> 36) & 31) + 1
    if (rate, channels, bits) != (16000, 1, 16):
        raise ValueError("Corpus source must be 16 kHz mono PCM16 FLAC")
    frames = packed & ((1 << 36) - 1)
    if not 0 < frames <= 16000 * 60:
        raise ValueError("Corpus component duration exceeds one minute")
    return frames


def decode(raw: bytes) -> bytes:
    import av
    resample = av.AudioResampler(format="s16", layout="mono", rate=16000)
    parts = []
    with av.open(io.BytesIO(raw), format="flac") as source:
        for frame in source.decode(audio=0):
            for converted in resample.resample(frame):
                parts.append(converted.to_ndarray().astype("<i2", copy=False).tobytes())
    for converted in resample.resample(None):
        parts.append(converted.to_ndarray().astype("<i2", copy=False).tobytes())
    return b"".join(parts)


def write_wav(path: Path, pcm: bytes) -> None:
    with path.open("xb") as raw:
        with wave.open(raw, "wb") as target:
            target.setnchannels(1); target.setsampwidth(2); target.setframerate(16000)
            target.writeframes(pcm)


def librispeech(archive: Path, subset: str, directory: Path, target_seconds: int,
               excluded_text: set[str] | None = None) -> list[dict]:
    if subset not in ARCHIVES or archive.is_symlink() or not archive.is_file():
        raise ValueError("Choose an explicit regular pinned corpus archive")
    identity = ARCHIVES[subset]
    if archive.stat().st_size != identity["bytes"] or digest(archive) != identity["sha256"]:
        raise ValueError("Corpus archive differs from the inspected official source")
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    rows, total, text_seen = [], 0, set(excluded_text or ())
    with tarfile.open(archive, "r:gz") as source:
        members = source.getmembers()
        if len(members) > 20000 or len({m.name for m in members}) != len(members):
            raise ValueError("Invalid corpus inventory")
        transcripts, chapters = {}, defaultdict(list)
        prefix = f"LibriSpeech/{subset}/"
        for member in members:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or member.issym() or member.islnk():
                raise ValueError("Unsafe corpus archive member")
            if not member.isfile() or not member.name.startswith(prefix):
                continue
            if member.size > 16 * 1024 * 1024:
                raise ValueError("Oversized corpus component")
            if member.name.endswith(".trans.txt"):
                for line in source.extractfile(member).read().decode("utf-8").splitlines():
                    ident, text = line.split(" ", 1)
                    if ident in transcripts:
                        raise ValueError("Duplicate corpus transcript ID")
                    transcripts[ident] = " ".join(text.upper().split())
            elif member.name.endswith(".flac"):
                chapters[str(path.parent)].append(member)
        for chapter in sorted(chapters):
            pcm_parts, components = [], []
            for member in sorted(chapters[chapter], key=lambda m: m.name):
                ident = PurePosixPath(member.name).stem
                text = transcripts[ident]
                text_sha = hashlib.sha256(text.encode()).hexdigest()
                if text_sha in text_seen or "HEY JEEPERS" in text or "HEY GEEPERS" in text:
                    continue
                raw = source.extractfile(member).read()
                frames = source_frames(raw)
                pcm = decode(raw)
                if len(pcm) != frames * 2:
                    raise ValueError("Corpus decoded duration mismatch")
                text_seen.add(text_sha)
                components.append({"source_id": f"librispeech/{subset}/{ident}",
                    "sha256": hashlib.sha256(raw).hexdigest(), "text_sha256": text_sha,
                    "frames": frames, "sample_rate": 16000})
                pcm_parts.append(pcm)
            if not components:
                continue
            seconds = sum(c["frames"] for c in components) / 16000
            if seconds > 3600:
                raise ValueError("Corpus chapter exceeds bounded WAV duration")
            name = "negative-" + chapter.replace("/", "-")
            target = directory / (name + ".wav")
            write_wav(target, b"".join(pcm_parts))
            rows.append({"id": name, "wav": target.name, "sha256": digest(target),
                "positive": False, "kind": "speech", "repeat": 1,
                "components": components, "components_sha256": canonical_digest(components),
                "provenance": {"corpus": "LibriSpeech SLR12", "subset": subset,
                    "archive_sha256": identity["sha256"], "license": "CC-BY-4.0",
                    "source": "https://www.openslr.org/12"}})
            total += seconds
            if total >= target_seconds:
                break
    if total < target_seconds:
        raise ValueError("Insufficient distinct corpus duration")
    return rows


def speech(path: Path, voice: str, rate: int, text: str) -> bytes:
    if path.exists() or path.is_symlink():
        raise ValueError("Synthetic component must be new")
    subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(path),
                    "--data-format=LEI16@16000", text], check=True,
                   capture_output=True, timeout=120)
    with wave.open(str(path), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype()) != (1, 2, 16000, "NONE"):
            raise ValueError("Local synthesis did not produce 16 kHz mono PCM16")
        return source.readframes(source.getnframes())


def synthetic(directory: Path, split: str) -> list[dict]:
    rows = []
    requests = DEV_REQUESTS if split == "tuning" else FINAL_REQUESTS
    voices = ("Samantha", "Daniel", "Karen") if split == "tuning" else ("Fred", "Kathy", "Albert", "Samantha", "Daniel", "Karen")
    for n, request in enumerate(requests):
        voice = voices[n % len(voices)]
        rate = 165
        ident = f"positive-{n:02d}"
        phrase_path, request_path = directory / (ident + "-phrase.wav"), directory / (ident + "-request.wav")
        phrase = speech(phrase_path, voice, rate, "Hey jeepers.")
        response = speech(request_path, voice, rate, request + ".")
        lead = b"\0\0" * 6400
        target = directory / (ident + ".wav")
        write_wav(target, lead + phrase + b"\0\0" * 3200 + response)
        components = [{"source_id": f"synthetic/{split}/{ident}/{label}",
            "role": "wake_phrase" if label == "phrase" else "request",
            "sha256": digest(path), "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "frames": len(pcm) // 2, "sample_rate": 16000}
            for label, path, text, pcm in [("phrase", phrase_path, "Hey jeepers.", phrase),
                ("request", request_path, request + ".", response)]]
        rows.append({"id": ident, "wav": target.name, "sha256": digest(target),
            "positive": True, "kind": "speech", "repeat": 1,
            "padding_frames": 9600,
            "components": components, "components_sha256": canonical_digest(components),
            "wake_window": {"start_seconds": 0.4, "end_seconds": 0.4 + len(phrase) / 32000},
            "provenance": {"source": "Original fictional local synthesis", "voice": voice,
                "words_per_minute": rate, "spoken_form": "hey jeepers", "requested_phrase": "hey geepers",
                "limitation": "Separately rendered phrase and request; not owner/device speech."}})
    # These fresh near-matches augment, rather than substitute for, licensed speech.
    chosen = NEAR_MATCHES[:4] if split == "tuning" else NEAR_MATCHES[4:]
    for n, text in enumerate(chosen):
        voice = voices[n % len(voices)];rate = 170 + n
        ident = f"near-match-{n}";target = directory / (ident + ".wav")
        pcm = speech(target, voice, rate, text)
        component = {"source_id": f"synthetic/{split}/{ident}", "sha256": digest(target),
            "text_sha256": hashlib.sha256(text.upper().encode()).hexdigest(),
            "frames": len(pcm) // 2, "sample_rate": 16000}
        rows.append({"id": ident, "wav": target.name, "sha256": digest(target),
            "positive": False, "kind": "speech", "repeat": 1, "components": [component],
            "components_sha256": canonical_digest([component]),
            "provenance": {"source": "Original fictional local near-match synthesis", "voice": voice}})
    return rows


def build(archive: Path, subset: str, output: Path, split: str,
          exclude_dataset: Path | None = None) -> Path:
    if output.exists() or output.is_symlink():
        raise ValueError("Keep existing corpora; output must be new")
    target = 600 if split == "tuning" else 7300
    if (split, subset) not in {("tuning", "dev-clean"), ("held_out", "test-clean")}:
        raise ValueError("Development and final subsets must remain separate")
    excluded_text = set()
    if split == "held_out":
        if exclude_dataset is None or exclude_dataset.is_symlink():
            raise ValueError("Final corpus requires the frozen development manifest")
        previous = json.loads(exclude_dataset.read_text())
        if previous.get("schema") != 2 or previous.get("split") != "tuning":
            raise ValueError("Exclusion corpus must be the new development split")
        excluded_text = {c["text_sha256"] for item in previous["items"]
                         if not item["positive"] for c in item["components"]}
    rows = librispeech(archive, subset, output, target, excluded_text)
    rows.extend(synthetic(output, split))
    data = {"schema": 2, "phase_id": "wake-phoneme-2026-11-05", "split": split,
        "kind": "licensed-speech", "items": rows,
        "selection_rule": "Sorted chapter/utterance IDs, skip repeated text or literal target, stop after complete chapter reaches required duration; no detector outcomes used.",
        "license": {"corpus": "CC-BY-4.0", "source": "https://www.openslr.org/12"},
        "positive_max_delay_seconds": 0.8,
        "excluded_development_manifest_sha256": digest(exclude_dataset) if exclude_dataset else None,
        "limitations": ["Synthetic positive phrase timing includes renderer pauses.",
            "Distinct public audiobook speech does not model all daily noise or owner pronunciation."]}
    path = output / "dataset.json"
    with path.open("x") as stream:
        stream.write(json.dumps(data, indent=2) + "\n")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--subset", choices=tuple(ARCHIVES), required=True)
    parser.add_argument("--split", choices=("tuning", "held_out"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--exclude-dataset", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    path = build(args.archive, args.subset, args.output, args.split, args.exclude_dataset)
    print(json.dumps({"dataset": str(path), "sha256": digest(path), "detector_run": False}))


if __name__ == "__main__":
    main()
