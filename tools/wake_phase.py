"""Strict, offline evidence and attempt accounting for the new phoneme phase.

These receipts bind local inputs and enforce this runner's budget. They are not
cryptographic proof that nobody ran a detector outside the reviewed runner.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import tempfile

from prepare_wake_model import canonical_digest, digest

PHASE_ID = "wake-phoneme-2026-11-05"
CONTRACT = "source-components-phrase-window-v2"


def sha(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def finite(value) -> bool:
    return type(value) in (float, int) and math.isfinite(value)


def components(item: dict, seconds: float) -> None:
    parts = item.get("components")
    if not isinstance(parts, list) or not parts or len(parts) > 10000:
        raise ValueError("Explicit bounded source components required")
    if canonical_digest(parts) != item.get("components_sha256"):
        raise ValueError("Source component inventory digest mismatch")
    ids = set()
    for part in parts:
        if (not isinstance(part, dict) or not isinstance(part.get("source_id"), str)
                or not part["source_id"] or part["source_id"] in ids
                or not sha(part.get("sha256")) or not sha(part.get("text_sha256"))
                or type(part.get("frames")) is not int or not 0 < part["frames"] <= 16000 * 60
                or part.get("sample_rate") != 16000):
            raise ValueError("Invalid source component identity or duration")
        ids.add(part["source_id"])
        if not item["positive"] and part.get("role") not in (None, "speech"):
            raise ValueError("Negative speech cannot masquerade as the shared wake phrase")
    padding = item.get("padding_frames", 0)
    if type(padding) is not int or padding < 0 or (not item["positive"] and padding):
        raise ValueError("Padding must not inflate distinct negative coverage")
    if abs((sum(p["frames"] for p in parts) + padding) / 16000 - seconds) > 1 / 16000:
        raise ValueError("Components must account for the complete retained audio clock")
    if item["positive"]:
        window = item.get("wake_window")
        if (not isinstance(window, dict) or set(window) != {"start_seconds", "end_seconds"}
                or not all(finite(x) for x in window.values())
                or not 0 <= window["start_seconds"] < window["end_seconds"] <= seconds):
            raise ValueError("Annotated positive wake phrase window required")
        phrase = [p for p in parts if p.get("role") == "wake_phrase"]
        request = [p for p in parts if p.get("role") == "request"]
        if len(phrase) != 1 or len(request) != 1 or len(parts) != 2:
            raise ValueError("Positive requires separately identified phrase and request")
        if abs((window["end_seconds"] - window["start_seconds"]) * 16000 - phrase[0]["frames"]) > 1:
            raise ValueError("Wake annotation differs from rendered phrase duration")


def identity(spec: dict, inputs: list[dict]) -> dict:
    if (spec.get("schema") != 2 or spec.get("phase_id") != PHASE_ID
            or spec.get("split") not in {"tuning", "held_out"}
            or spec.get("positive_max_delay_seconds") != 0.8):
        raise ValueError("New phase and frozen timing contract required")
    items, negative_keys, requests, ids, positive_hashes = [], set(), set(), set(), set()
    if not inputs or len(inputs) > 1000:
        raise ValueError("Phase requires 1–1000 bounded items")
    exposure = 0
    for item in inputs:
        if (not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]
                or item["id"] in ids or not sha(item.get("sha256"))
                or type(item.get("positive")) is not bool or type(item.get("repeat")) is not int
                or item["repeat"] != 1 or item.get("kind") != "speech"
                or not finite(item.get("seconds")) or not 0 < item["seconds"] <= 3600):
            raise ValueError("New phase uses non-repeated speech only")
        ids.add(item["id"]);exposure += item["seconds"]
        if exposure > 8 * 3600:
            raise ValueError("Phase exceeds eight-hour budget")
        if item["positive"]:
            if item["sha256"] in positive_hashes:
                raise ValueError("Duplicate positive audio")
            positive_hashes.add(item["sha256"])
        components(item, item["seconds"])
        for part in item["components"]:
            if not item["positive"]:
                keys = {("id", part["source_id"]), ("sha", part["sha256"]), ("text", part["text_sha256"])}
                if keys & negative_keys:
                    raise ValueError("Repeated source speech cannot count as distinct coverage")
                negative_keys |= keys
            elif part.get("role") == "request":
                if part["text_sha256"] in requests:
                    raise ValueError("Voice or speed changes cannot create fresh positive requests")
                requests.add(part["text_sha256"])
        items.append({k: item[k] for k in ("id", "sha256", "positive", "kind", "repeat",
                                           "components", "components_sha256")}
                     | {"source_seconds": item["seconds"], "padding_frames": item.get("padding_frames", 0)}
                     | ({"wake_window": item["wake_window"]} if item["positive"] else {}))
    return {"schema": 2, "phase_id": PHASE_ID, "split": spec["split"], "kind": spec["kind"],
            "positive_max_delay_seconds": 0.8, "items": items}


def exclusion(final: dict, development: dict) -> None:
    if final.get("split") != "held_out" or development.get("split") != "tuning":
        raise ValueError("Explicit development/final exclusion required")
    keys = set()
    for item in development["items"]:
        keys.add(("wav", item["sha256"]))
        for part in item["components"]:
            if part.get("role") != "wake_phrase":
                keys |= {("source", part["source_id"]), ("sha", part["sha256"]), ("text", part["text_sha256"])}
    for item in final["items"]:
        if ("wav", item["sha256"]) in keys:
            raise ValueError("Final evaluation overlaps development WAVs")
        for part in item["components"]:
            if part.get("role") != "wake_phrase" and ({("source", part["source_id"]),
                    ("sha", part["sha256"]), ("text", part["text_sha256"])} & keys):
                raise ValueError("Final evaluation overlaps development source components")


def timing_success(row: dict) -> bool:
    hits = row.get("hits")
    if not isinstance(hits, list) or len(hits) != row.get("detections"):
        raise ValueError("Every detection requires timing evidence")
    for hit in hits:
        times = hit.get("token_timestamps") if isinstance(hit, dict) else None
        if (not isinstance(times, list) or not times or not all(finite(t) and t >= 0 for t in times)
                or times != sorted(times) or not finite(hit.get("input_audio_seconds"))
                or not times[-1] <= hit["input_audio_seconds"] <= row["seconds"] + 1):
            raise ValueError("Invalid detector token/input timing evidence")
    if not row["positive"] or len(hits) != 1:
        return False
    hit, window = hits[0], row["wake_window"]
    # Token timestamps bind the hit to the annotated phrase; input-clock latency
    # separately bounds buffering. The 160 ms tolerance is frozen before runs.
    return (hit["token_timestamps"][0] >= window["start_seconds"] - 0.16
            and hit["token_timestamps"][-1] <= window["end_seconds"] + 0.16
            and hit["input_audio_seconds"] <= window["end_seconds"] + 0.8)


def summary(rows: list[dict], split: str) -> dict:
    correct = sum(timing_success(r) for r in rows if r["positive"])
    # Validate negative timing receipts too.
    for row in rows:
        if not row["positive"]:
            timing_success(row)
    positives = sum(r["positive"] for r in rows)
    negative_seconds = sum(sum(p["frames"] / 16000 for p in r["components"])
                           for r in rows if not r["positive"])
    false = sum(r["detections"] for r in rows if not r["positive"])
    recall = correct / positives if positives else 0
    rate = false / (negative_seconds / 3600) if negative_seconds else None
    enough = split == "held_out" and positives >= 30 and negative_seconds >= 7200
    return {"positive_cases": positives, "positive_phrase_window_successes": correct,
            "positive_detection_rate": recall, "distinct_negative_speech_seconds": negative_seconds,
            "false_activations": false, "qualification_false_activations_per_hour": rate,
            "sample_requirement_met": enough,
            "bench_gate_passed": enough and recall >= .9 and rate is not None and rate <= 1,
            "physical_acceptance": "unavailable"}


def read_json(path: Path, limit: int = 4 * 1024 * 1024) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Expected a bounded regular JSON file")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("Expected JSON object")
    return value


@contextmanager
def locked_ledger(path: Path):
    if path.is_symlink():
        raise ValueError("Attempt ledger must not be linked")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = path.with_suffix(path.suffix + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        value = read_json(path) if path.exists() else {"schema": 1, "phase_id": PHASE_ID, "attempts": []}
        yield value
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
            json.dump(value, temporary, indent=2, allow_nan=False);temporary.write("\n")
            temporary.flush();os.fsync(temporary.fileno());name = temporary.name
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def reserve(protocol_path: Path, ledger: Path, catalog: dict, dataset_path: Path,
            tuning_path: Path | None, selection_path: Path | None) -> dict:
    protocol = read_json(protocol_path)
    if protocol.get("phase_id") != PHASE_ID or protocol.get("evaluation_contract") != CONTRACT:
        raise ValueError("Frozen new-phase protocol required")
    split = read_json(dataset_path)["split"]
    stage = "development" if split == "tuning" else "final"
    if digest(dataset_path) != protocol[stage + "_dataset_sha256"]:
        raise ValueError("Dataset differs from frozen phase protocol")
    if stage == "final" and (tuning_path is None or digest(tuning_path) != protocol["development_dataset_sha256"]):
        raise ValueError("Final requires frozen development exclusion manifest")
    if (catalog.get("phase_id") != PHASE_ID or catalog.get("archive", {}).get("sha256") != protocol["archive_sha256"]
            or catalog.get("runtime", {}).get("sha256") != protocol["runtime_sha256"]
            or catalog.get("model_config") != protocol["model_config"]
            or catalog.get("files") != protocol["model_files"]
            or catalog.get("keywords") not in protocol["allowed_keyword_sets"]):
        raise ValueError("Candidate is outside the frozen model/keyword family")
    parameters = catalog.get("detector", {})
    allowed = protocol["allowed_parameters"]
    if set(parameters) != set(allowed) or any(parameters[k] not in allowed[k] for k in allowed):
        raise ValueError("Candidate exceeds frozen development parameter space")
    candidate = canonical_digest(catalog)
    selection = read_json(selection_path) if selection_path else None
    with locked_ledger(ledger) as state:
        if state.get("phase_id") != PHASE_ID or state.get("schema") != 1:
            raise ValueError("Attempt ledger phase mismatch")
        if state.get("protocol_sha256", digest(protocol_path)) != digest(protocol_path):
            raise ValueError("Attempt ledger protocol changed")
        attempts = state["attempts"]
        if stage == "development":
            if any(a["stage"] == "final" for a in attempts):
                raise ValueError("Development closed after final evaluation")
            if sum(a["stage"] == stage for a in attempts) >= 3:
                raise ValueError("Baseline plus two development refinements exhausted")
            if not attempts and candidate != protocol["baseline_catalog_sha256"]:
                raise ValueError("First development attempt must be frozen baseline")
        else:
            if catalog["keywords"] not in protocol.get("allowed_final_keyword_sets", protocol["allowed_keyword_sets"]):
                raise ValueError("This pronunciation candidate is development-only")
            if any(a["stage"] == "final" for a in attempts):
                raise ValueError("Final evaluation already consumed; no tuning on final")
            if (not selection or selection.get("protocol_sha256") != digest(protocol_path)
                    or selection.get("candidate_catalog_sha256") != candidate
                    or not any(a.get("report_sha256") == selection.get("development_report_sha256")
                               and a["candidate_catalog_sha256"] == candidate and a["stage"] == "development"
                               and a["status"] == "complete" for a in attempts)):
                raise ValueError("Final requires a frozen selection from completed development evidence")
        receipt = {"attempt": len(attempts) + 1, "stage": stage, "status": "reserved",
                   "candidate_catalog_sha256": candidate, "dataset_sha256": digest(dataset_path),
                   "protocol_sha256": digest(protocol_path),
                   "selection_sha256": digest(selection_path) if selection_path else None}
        state["protocol_sha256"] = digest(protocol_path)
        attempts.append(receipt)
    return receipt.copy()


def complete(ledger: Path, receipt: dict, report_path: Path) -> None:
    with locked_ledger(ledger) as state:
        attempt = state["attempts"][receipt["attempt"] - 1]
        if attempt != receipt or attempt["status"] != "reserved":
            raise ValueError("Attempt completion identity mismatch")
        attempt.update(status="complete", report_sha256=digest(report_path))


def validate_report(report: dict, expected: dict) -> bool:
    if (report.get("schema") != 2 or report.get("phase_id") != PHASE_ID
            or report.get("evaluation_contract") != CONTRACT
            or report.get("profile_sha256") != expected["profile_sha256"]
            or report.get("candidate_catalog_sha256") != expected["catalog_sha256"]
            or report.get("model_id") != expected["model_id"]
            or report.get("runtime_version") != expected["runtime_version"]
            or report.get("parameters") != expected["detector"]):
        raise ValueError("Evaluation differs from frozen new model profile")
    pristine = {**expected, "activation_approved": False, "evaluation_sha256": None}
    import hashlib
    if report.get("model_manifest_sha256") != hashlib.sha256((json.dumps(pristine, indent=2) + "\n").encode()).hexdigest():
        raise ValueError("Evaluation pristine manifest identity mismatch")
    data, rows = report.get("dataset"), report.get("results")
    if (not isinstance(data, dict) or not isinstance(rows, list) or not 0 < len(rows) <= 1000
            or len(data.get("items", [])) != len(rows) or data.get("split") != report.get("split")
            or canonical_digest(data) != report.get("dataset_sha256")):
        raise ValueError("Invalid new phase dataset/result binding")
    evidence_inputs = [{**item, "seconds": item["source_seconds"]} for item in data["items"]]
    if identity(data, evidence_inputs) != data:
        raise ValueError("Dataset evidence is not canonical")
    exposure = 0
    ids = set()
    token_sets = [line.split(" @", 1)[0].split() for line in expected["keyword_specification"].strip().splitlines()]
    for item, row in zip(data["items"], rows):
        if (not isinstance(row, dict) or row.get("id") in ids
                or any(row.get(k) != v for k, v in item.items() if k != "source_seconds")
                or not finite(row.get("seconds")) or row["seconds"] != item["source_seconds"]
                or type(row.get("detections")) is not int or row["detections"] < 0):
            raise ValueError("New phase result differs from immutable dataset inputs")
        ids.add(row["id"]);exposure += row["seconds"]
        if exposure > 8 * 3600:
            raise ValueError("Evaluation exposure exceeds eight hours")
        for hit in row.get("hits", []):
            if (hit.get("keyword") != "hey_geepers" or hit.get("tokens") not in token_sets
                    or len(hit.get("token_timestamps", [])) != len(hit["tokens"])):
                raise ValueError("Detected keyword/tokens differ from frozen candidate")
    tuning = report.get("tuning_dataset")
    if report["split"] == "held_out":
        if (not isinstance(tuning, dict) or canonical_digest(tuning) != report.get("tuning_dataset_sha256")
                or identity(tuning, [{**i, "seconds": i["source_seconds"]} for i in tuning["items"]]) != tuning):
            raise ValueError("Final report requires canonical development exclusion identity")
        exclusion(data, tuning)
    receipt = report.get("phase_receipt")
    if (not isinstance(receipt, dict) or receipt.get("candidate_catalog_sha256") != expected["catalog_sha256"]
            or receipt.get("dataset_sha256") != report.get("dataset_file_sha256")
            or not sha(receipt.get("protocol_sha256"))
            or receipt.get("stage") != ("final" if report["split"] == "held_out" else "development")
            or type(receipt.get("attempt")) is not int or not 1 <= receipt["attempt"] <= 4
            or receipt.get("status") != "reserved"
            or (report["split"] == "held_out" and not sha(receipt.get("selection_sha256")))):
        raise ValueError("Report requires pre-construction phase reservation")
    measured = summary(rows, report["split"])
    if any(report.get(k) != v for k, v in measured.items()):
        raise ValueError("New phase summary differs from measurements")
    # Preserve the originally frozen report's nominal metrics. Admission also
    # requires enough distinct held-out wake clips; changing trailing requests
    # cannot turn one realized wake prefix into independent positive evidence.
    coverage = coverage_assessment(report)
    return measured["bench_gate_passed"] and coverage["positive_admission_passed"]


def coverage_assessment(report: dict) -> dict:
    """Assess source coverage separately, without rewriting a frozen report.

    Unique source-clip hashes are a necessary lower bound, not proof of
    statistical independence. Actual owner/device evidence remains separate.
    Call validate_report first when admitting a bundle from an untrusted file.
    """
    groups = {}
    for item, row in zip(report["dataset"]["items"], report["results"]):
        if item["positive"]:
            phrase = next(p for p in item["components"] if p.get("role") == "wake_phrase")
            groups.setdefault(phrase["sha256"], []).append(row)
    development = {p["sha256"] for item in (report.get("tuning_dataset") or {}).get("items", [])
                   if item["positive"] for p in item["components"] if p.get("role") == "wake_phrase"}
    novel = set(groups) - development
    # Require all repetitions of a source prefix to pass; do not pick a lucky
    # request suffix when the same phrase source has inconsistent outcomes.
    successes = sum(all(timing_success(row) for row in groups[sha]) for sha in novel)
    recall = successes / len(novel) if novel else 0
    enough = report["split"] == "held_out" and len(novel) >= 30
    reasons = []
    if not report["bench_gate_passed"]:
        reasons.append("nominal_quality_gate_failed")
    if not enough:
        reasons.append("fewer_than_30_distinct_unseen_wake_prefix_sources")
    if recall < .9:
        reasons.append("distinct_unseen_wake_prefix_success_rate_below_90_percent")
    return {"schema": 1, "phase_id": PHASE_ID, "assessment": "wake-prefix-coverage-admission-v1",
            "positive_file_cases": sum(len(rows) for rows in groups.values()),
            "distinct_wake_prefix_sources": len(groups),
            "development_overlap_wake_prefix_sources": len(set(groups) & development),
            "distinct_unseen_wake_prefix_sources": len(novel),
            "distinct_unseen_wake_prefix_successes": successes,
            "distinct_unseen_wake_prefix_success_rate": recall,
            "minimum_distinct_unseen_wake_prefix_sources": 30,
            "independent_positive_coverage_met": enough,
            "positive_admission_passed": enough and recall >= .9,
            "nominal_bench_gate_passed": report["bench_gate_passed"],
            "activation_approved": report["bench_gate_passed"] and enough and recall >= .9,
            "reasons": reasons, "physical_acceptance": "unavailable",
            "limitations": ["Distinct source hashes do not prove statistical independence.",
                           "No new model evaluation or tuning is performed by this assessment.",
                           "Synthetic acoustic sources do not establish owner/device acceptance."]}


def assess_main() -> None:
    import argparse
    from prepare_wake_model import manifest
    parser = argparse.ArgumentParser(description="Assess frozen wake evidence without model inference")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    report, catalog = read_json(args.report), read_json(args.catalog)
    admitted = validate_report(report, manifest(catalog))
    assessment = coverage_assessment(report) | {"report_sha256": digest(args.report),
        "candidate_catalog_sha256": canonical_digest(catalog),
        "protocol_sha256": report["phase_receipt"]["protocol_sha256"],
        "dataset_file_sha256": report["dataset_file_sha256"]}
    assert assessment["activation_approved"] == admitted
    with args.output.open("x") as stream:
        json.dump(assessment, stream, indent=2, allow_nan=False);stream.write("\n")
        stream.flush();os.fsync(stream.fileno())
    print(json.dumps(assessment))


if __name__ == "__main__":
    assess_main()
