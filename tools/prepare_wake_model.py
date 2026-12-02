#!/usr/bin/env python3
"""Prepare pinned public wake assets; never contact a phone or enable listening."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import urllib.request

CATALOG = Path(__file__).with_name("wake-model.json")


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def check_file(path: Path, expected: dict) -> None:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Wake asset must be a regular file")
    if path.stat().st_size != expected["bytes"] or digest(path) != expected["sha256"]:
        raise ValueError("Wake asset identity mismatch")


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write(path: Path, data: bytes) -> None:
    with path.open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    path.chmod(0o600)


def manifest(catalog: dict) -> dict:
    keywords = catalog["keywords"].encode("utf-8")
    base = {
        "schema": 1, "model_id": catalog["model_id"], "phrase": catalog["phrase"],
        "runtime_version": catalog["runtime"]["version"],
        "runtime_sha256": catalog["runtime"]["sha256"],
        "archive_sha256": catalog["archive"]["sha256"],
        "license": catalog["license"], "detector": catalog["detector"],
        "files": {**catalog["files"], "keywords.txt": {
            "bytes": len(keywords), "sha256": hashlib.sha256(keywords).hexdigest()}},
    }
    if catalog.get("schema") == 2:
        base.update(schema=2, phase_id=catalog["phase_id"], model_config=catalog["model_config"],
                    evaluation_contract=catalog["evaluation_contract"],
                    keyword_specification=catalog["keywords"], catalog_sha256=canonical_digest(catalog))
    profile = hashlib.sha256(json.dumps(base, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {**base, "profile_sha256": profile, "activation_approved": False, "evaluation_sha256": None}


def quality_summary(rows: list[dict], split: str) -> dict:
    positive = [r for r in rows if r["positive"]]
    negative = [r for r in rows if not r["positive"]]
    correct = sum(r["detections"] == 1 for r in positive)
    false = sum(r["detections"] for r in negative)
    total_hours = sum(r["seconds"] for r in negative) / 3600
    speech_hours = sum(r["seconds"] for r in negative if r.get("kind", "speech") == "speech") / 3600
    recall = correct / len(positive) if positive else 0
    # Replaying one passage is useful stress exposure, not independent coverage.
    distinct = {}
    for i, row in enumerate(negative):
        if row.get("kind", "speech") == "speech":
            key = row.get("sha256", str(i))
            distinct[key] = max(distinct.get(key, 0), row["seconds"] / row.get("repeat", 1))
    distinct_seconds = sum(distinct.values())
    rate = false / speech_hours if speech_hours else None
    qualification_rate = false / (distinct_seconds / 3600) if distinct_seconds else None
    qualifies = split == "held_out" and len(positive) >= 30 and distinct_seconds >= 7200
    return {"positive_cases": len(positive), "positive_exactly_one_detection": correct,
            "positive_detection_rate": recall, "negative_hours": speech_hours,
            "negative_total_hours": total_hours,
            "negative_speech_hours": speech_hours,
            "distinct_negative_speech_seconds": distinct_seconds,
            "false_activations": false, "false_activations_per_hour": rate,
            "qualification_false_activations_per_hour": qualification_rate,
            "sample_requirement_met": qualifies,
            "bench_gate_passed": qualifies and recall >= .9 and qualification_rate is not None and qualification_rate <= 1,
            "physical_acceptance": "unavailable"}


def canonical_digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def bind_dataset(report: dict, rows: list[dict]) -> None:
    dataset = report.get("dataset")
    if (not isinstance(dataset, dict) or dataset.get("split") != report.get("split")
            or dataset.get("kind") != report.get("dataset_kind")
            or dataset.get("kind") not in ("synthetic-macos-say", "licensed-speech")
            or canonical_digest(dataset) != report.get("dataset_sha256")):
        raise ValueError("Evaluation dataset identity mismatch")
    inputs = dataset.get("items")
    if not isinstance(inputs, list) or len(inputs) != len(rows):
        raise ValueError("Evaluation dataset/result count mismatch")
    for item, row in zip(inputs, rows):
        if not isinstance(item, dict) or any(item.get(k) != row[k] for k in
                ("id", "sha256", "positive", "kind", "repeat")):
            raise ValueError("Evaluation dataset/result binding mismatch")
        seconds = item.get("source_seconds")
        if (type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 3600
                or abs(seconds * row["repeat"] - row["seconds"]) > 1 / 16000):
            raise ValueError("Evaluation dataset duration mismatch")
    tuning = report.get("tuning_dataset")
    if report.get("split") == "held_out":
        if (not isinstance(tuning, dict) or tuning.get("split") != "tuning"
                or tuning.get("kind") not in ("synthetic-macos-say", "licensed-speech")
                or canonical_digest(tuning) != report.get("tuning_dataset_sha256")
                or not isinstance(tuning.get("items"), list) or not tuning["items"]):
            raise ValueError("Held-out evaluation requires tuning exclusion identity")
        tuning_hashes = {item.get("sha256") for item in tuning["items"] if isinstance(item, dict)}
        if None in tuning_hashes or not tuning_hashes or any(row["sha256"] in tuning_hashes for row in rows):
            raise ValueError("Held-out evaluation overlaps tuning audio")


def evaluation_status(report: dict, expected: dict) -> bool:
    if expected.get("schema") == 2:
        from wake_phase import validate_report
        return validate_report(report, expected)
    if not isinstance(report, dict):
        raise ValueError("Invalid evaluation report")
    if (report.get("schema") != 1 or report.get("profile_sha256") != expected["profile_sha256"]
            or report.get("model_id") != expected["model_id"]
            or report.get("runtime_version") != expected["runtime_version"]
            or report.get("parameters") != expected["detector"]):
        raise ValueError("Evaluation differs from pinned model profile")
    pristine = {**expected, "activation_approved": False, "evaluation_sha256": None}
    pristine_digest = hashlib.sha256((json.dumps(pristine, indent=2) + "\n").encode()).hexdigest()
    if report.get("model_manifest_sha256") != pristine_digest:
        raise ValueError("Evaluation pristine manifest identity mismatch")
    rows = report.get("results")
    if not isinstance(rows, list) or not rows or len(rows) > 1000:
        raise ValueError("Invalid evaluation results")
    ids, positive_hashes = set(), set()
    exposure_seconds = 0
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] in ids:
            raise ValueError("Invalid evaluation result identity")
        ids.add(row["id"])
        sha = row.get("sha256")
        if not isinstance(sha, str) or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("Invalid evaluation audio identity")
        if (type(row.get("positive")) is not bool or type(row.get("detections")) is not int
                or row["detections"] < 0 or type(row.get("repeat")) is not int
                or row["repeat"] < 1 or row["repeat"] > 10000
                or type(row.get("seconds")) not in (int, float)
                or not math.isfinite(row["seconds"]) or row["seconds"] <= 0
                or row.get("kind") not in ("speech", "non_speech")):
            raise ValueError("Invalid evaluation result measurements")
        exposure_seconds += row["seconds"]
        if exposure_seconds > 8 * 3600:
            raise ValueError("Evaluation receipt exceeds eight-hour budget")
        if row["positive"]:
            if row["repeat"] != 1 or sha in positive_hashes or row["kind"] != "speech":
                raise ValueError("Invalid positive evaluation coverage")
            positive_hashes.add(sha)
    bind_dataset(report, rows)
    summary = quality_summary(rows, report.get("split"))
    if any(report.get(k) != v for k, v in summary.items()):
        raise ValueError("Evaluation summary differs from measurements")
    return summary["bench_gate_passed"]


def _read_report(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Evaluation report missing or invalid")
    return json.loads(path.read_text())


def qualify(source: Path, report_path: Path, output: Path, catalog: dict) -> dict:
    expected = verify(source, catalog)
    if expected["evaluation_sha256"] is not None:
        raise ValueError("Qualify a pristine prepared bundle; retain prior evaluations")
    approved = evaluation_status(_read_report(report_path), expected)
    if output.exists() or output.is_symlink():
        raise ValueError("Qualified output must be new")
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".wake-qualify-", dir=output.parent) as temporary:
        stage = Path(temporary) / "bundle"
        shutil.copytree(source, stage)
        _write(stage / "model/evaluation.json", report_path.read_bytes())
        expected.update(activation_approved=approved, evaluation_sha256=digest(report_path))
        (stage / "model/manifest.json").unlink()
        _write(stage / "model/manifest.json", (json.dumps(expected, indent=2) + "\n").encode())
        verify(stage, catalog)
        for directory in (stage / "model", stage / "runtime"):
            for file in directory.iterdir():
                with file.open("rb") as stream:
                    os.fsync(stream.fileno())
        _sync_directory(stage / "model")
        _sync_directory(stage / "runtime")
        _sync_directory(stage)
        os.rename(stage, output)
        _sync_directory(output.parent)
    return verify(output, catalog)


def verify(output: Path, catalog: dict) -> dict:
    if output.is_symlink() or not output.is_dir():
        raise ValueError("Wake preparation directory missing or linked")
    if {p.name for p in output.iterdir()} != {"model", "runtime"}:
        raise ValueError("Unexpected wake preparation files")
    model = output / "model"
    if model.is_symlink() or not model.is_dir():
        raise ValueError("Wake model directory missing or linked")
    expected = manifest(catalog)
    m = model / "manifest.json"
    if m.is_symlink() or not m.is_file() or m.stat().st_size > 64 * 1024:
        raise ValueError("Wake model manifest missing or invalid")
    actual = json.loads(m.read_text())
    if not isinstance(actual, dict):
        raise ValueError("Wake model manifest must be an object")
    report_sha = actual.get("evaluation_sha256")
    report_file = model / "evaluation.json"
    extras = {"manifest.json"}
    if report_sha is not None:
        report = _read_report(report_file)
        if digest(report_file) != report_sha:
            raise ValueError("Evaluation report identity mismatch")
        expected.update(evaluation_sha256=report_sha, activation_approved=evaluation_status(report, expected))
        extras.add("evaluation.json")
    if actual != expected:
        raise ValueError("Wake model manifest differs from pinned catalog")
    if {p.name for p in model.iterdir()} != set(expected["files"]) | extras:
        raise ValueError("Unexpected wake model files")
    for name, identity in expected["files"].items():
        check_file(model / name, identity)
    runtime = output / "runtime"
    if runtime.is_symlink() or not runtime.is_dir():
        raise ValueError("Wake runtime directory missing or linked")
    if {p.name for p in runtime.iterdir()} != {catalog["runtime"]["name"]}:
        raise ValueError("Unexpected wake runtime files")
    check_file(runtime / catalog["runtime"]["name"], catalog["runtime"])
    return expected


def prepare(archive: Path, aar: Path, output: Path, catalog: dict) -> dict:
    check_file(archive, catalog["archive"])
    check_file(aar, catalog["runtime"])
    if output.exists() or output.is_symlink():
        return verify(output, catalog)  # Idempotent only for the exact committed bundle.
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".wake-stage-", dir=output.parent) as temporary:
        stage = Path(temporary)
        model = stage / "model"
        runtime = stage / "runtime"
        model.mkdir(mode=0o700)
        runtime.mkdir(mode=0o700)
        with tarfile.open(archive, "r:bz2") as source:
            members = source.getmembers()
            if len(members) > 256 or len({m.name for m in members}) != len(members):
                raise ValueError("Unexpected wake archive members")
            by_name = {m.name: m for m in members}
            for name, identity in catalog["files"].items():
                member = by_name.get(catalog["archive"]["root"] + "/" + name)
                if member is None or not member.isfile() or member.size != identity["bytes"]:
                    raise ValueError("Wake archive missing an expected regular member")
                contents = source.extractfile(member)
                if contents is None:
                    raise ValueError("Wake archive unreadable")
                _write(model / name, contents.read(identity["bytes"] + 1))
                check_file(model / name, identity)
        _write(model / "keywords.txt", catalog["keywords"].encode("utf-8"))
        expected = manifest(catalog)
        _write(model / "manifest.json", (json.dumps(expected, indent=2) + "\n").encode())
        shutil.copyfile(aar, runtime / catalog["runtime"]["name"])
        (runtime / catalog["runtime"]["name"]).chmod(0o600)
        with (runtime / catalog["runtime"]["name"]).open("rb") as f:
            os.fsync(f.fileno())
        verify(stage, catalog)
        # Publish the entire verified bundle together; never merge into an old model.
        for directory in (stage / "model", stage / "runtime"):
            for file in directory.iterdir():
                with file.open("rb") as stream:
                    os.fsync(stream.fileno())
        _sync_directory(stage / "model")
        _sync_directory(stage / "runtime")
        _sync_directory(stage)
        os.rename(stage, output)
        _sync_directory(output.parent)
    return verify(output, catalog)


def download(path: Path, expected: dict) -> None:
    request = urllib.request.Request(expected["url"], headers={"User-Agent": "FreeBee-wake-preparation/1"})
    with urllib.request.urlopen(request, timeout=60) as response, path.open("xb") as out:
        total = 0
        while block := response.read(1024 * 1024):
            total += len(block)
            if total > expected["bytes"]:
                raise ValueError("Wake download exceeded pinned size")
            out.write(block)
    check_file(path, expected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify", "qualify"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--aar", type=Path)
    parser.add_argument("--download", action="store_true", help="Explicitly download only pinned public assets")
    parser.add_argument("--catalog", type=Path, default=CATALOG,
                        help="Explicit candidate catalog; default preserves the original failed phase")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text())
    try:
        if args.action == "verify":
            result = verify(args.output, catalog)
        elif args.action == "qualify":
            if not args.source or not args.report:
                raise ValueError("Supply --source and --report for quality receipt")
            result = qualify(args.source, args.report, args.output, catalog)
        elif args.download:
            if args.archive or args.aar:
                raise ValueError("Choose local assets or explicit download")
            with tempfile.TemporaryDirectory(prefix="freebee-wake-download-") as temporary:
                archive, aar = Path(temporary) / "model.tar.bz2", Path(temporary) / "runtime.aar"
                download(archive, catalog["archive"])
                download(aar, catalog["runtime"])
                result = prepare(archive, aar, args.output, catalog)
        else:
            if not args.archive or not args.aar:
                raise ValueError("Supply both --archive and --aar, or --download")
            result = prepare(args.archive, args.aar, args.output, catalog)
    except (OSError, ValueError, tarfile.TarError) as error:
        parser.exit(2, f"Wake assets unavailable: {error}\n")
    print(json.dumps({"verified": True, "enabled": False, "activation_approved": result["activation_approved"], "model_id": result["model_id"],
                      "runtime_version": result["runtime_version"], "output": str(args.output.resolve())}))


if __name__ == "__main__":
    main()
