import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import wave

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from prepare_wake_model import prepare, verify, digest
from evaluate_wake import load_dataset, summarize


def identity(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def fixture_bundle(tmp_path, *, linked=False):
    archive = tmp_path / "model.tar.bz2"
    contents = b"synthetic model"
    with tarfile.open(archive, "w:bz2") as tar:
        info = tarfile.TarInfo("model/encoder.onnx")
        info.size = len(contents)
        if linked:
            info.type = tarfile.SYMTYPE
            info.linkname = "../../outside"
        tar.addfile(info, None if linked else io.BytesIO(contents))
    aar = tmp_path / "runtime.aar"
    aar.write_bytes(b"synthetic runtime")
    catalog = {"model_id": "synthetic", "phrase": "hey geepers", "archive": {
        **identity(archive.read_bytes()), "root": "model"}, "runtime": {
        **identity(aar.read_bytes()), "name": aar.name, "version": "test"},
        "files": {"encoder.onnx": identity(contents)}, "license": {"identifier": "test"},
        "keywords": "TEST\n", "detector": {"sample_rate": 16000}}
    return archive, aar, catalog


def test_exact_assets_atomic_and_idempotent(tmp_path):
    archive, aar, catalog = fixture_bundle(tmp_path)
    output = tmp_path / "prepared"
    result = prepare(archive, aar, output, catalog)
    assert result == verify(output, catalog) == prepare(archive, aar, output, catalog)
    assert (output / "model/keywords.txt").read_text() == "TEST\n"
    assert not list(tmp_path.glob(".wake-stage-*"))


def test_archive_tamper_never_publishes(tmp_path):
    archive, aar, catalog = fixture_bundle(tmp_path)
    archive.write_bytes(archive.read_bytes() + b"bad")
    with pytest.raises(ValueError, match="identity mismatch"):
        prepare(archive, aar, tmp_path / "prepared", catalog)
    assert not (tmp_path / "prepared").exists()


def test_linked_archive_member_refused(tmp_path):
    archive, aar, catalog = fixture_bundle(tmp_path, linked=True)
    with pytest.raises(ValueError, match="regular member"):
        prepare(archive, aar, tmp_path / "prepared", catalog)
    assert not (tmp_path / "prepared").exists()


@pytest.mark.parametrize("change", ["weights", "manifest", "extra", "symlink", "runtime"])
def test_prepared_corruption_cannot_become_ready(tmp_path, change):
    archive, aar, catalog = fixture_bundle(tmp_path)
    output = tmp_path / "prepared"
    prepare(archive, aar, output, catalog)
    if change == "weights":
        (output / "model/encoder.onnx").write_bytes(b"different bytes")
    elif change == "manifest":
        m = output / "model/manifest.json"
        data = json.loads(m.read_text()); data["phrase"] = "something else"; m.write_text(json.dumps(data))
    elif change == "extra":
        (output / "model/extra").write_text("unverified")
    elif change == "runtime":
        (output / "runtime/runtime.aar").write_bytes(b"changed runtime")
    else:
        target = output / "model/encoder.onnx"
        preserved = tmp_path / "outside.onnx"
        target.rename(preserved)
        target.symlink_to(preserved)
    with pytest.raises(ValueError):
        verify(output, catalog)
    with pytest.raises(ValueError):
        prepare(archive, aar, output, catalog)  # Never silently overwrite a damaged bundle.


def test_quality_gate_requires_coverage_and_exactly_one_positive_hit():
    rows = [{"positive": True, "detections": 1, "seconds": 5} for _ in range(30)]
    rows += [{"positive": False, "detections": 2, "seconds": 7200}]
    assert summarize(rows, "held_out")["bench_gate_passed"]
    assert not summarize(rows, "tuning")["bench_gate_passed"]
    rows[0]["detections"] = 2
    rows[1]["detections"] = 0
    rows[2]["detections"] = 0
    assert summarize(rows, "held_out")["positive_detection_rate"] == .9
    rows[3]["detections"] = 0
    assert not summarize(rows, "held_out")["bench_gate_passed"]
    rows[-1]["detections"] = 3
    assert not summarize(rows, "held_out")["bench_gate_passed"]


def dataset(tmp_path):
    wav = tmp_path / "positive.wav"
    with wave.open(str(wav), "wb") as target:
        target.setnchannels(1); target.setsampwidth(2); target.setframerate(16000)
        target.writeframes(b"\0\0" * 1600)
    data = {"schema": 1, "split": "held_out", "items": [
        {"id": "one", "wav": wav.name, "positive": True, "sha256": digest(wav)}]}
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(data))
    return path, data


def test_dataset_is_hash_bound_and_cannot_duplicate_positive_cases(tmp_path):
    path, data = dataset(tmp_path)
    assert len(load_dataset(path)[1]) == 1
    data["items"].append({**data["items"][0], "id": "two"})
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Duplicate positive"):
        load_dataset(path)


@pytest.mark.parametrize("key,value", [("wav", "../outside.wav"), ("sha256", "bad"), ("positive", "true"), ("repeat", True), ("repeat", 2)])
def test_invalid_dataset_cannot_qualify(tmp_path, key, value):
    path, data = dataset(tmp_path)
    data["items"][0][key] = value
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        load_dataset(path)


def qualifying_report(model):
    rows = [{"id": f"positive-{i}", "sha256": hashlib.sha256(str(i).encode()).hexdigest(),
             "positive": True, "kind": "speech", "detections": 1, "repeat": 1, "seconds": 5}
            for i in range(30)]
    rows += [{"id": "negative", "sha256": "a" * 64, "positive": False, "kind": "speech",
              "detections": 0, "repeat": 1, "seconds": 7200}]
    from prepare_wake_model import canonical_digest
    dataset_identity = {"kind": "synthetic-macos-say", "split": "held_out", "items": [
        {k: r[k] for k in ("id", "sha256", "positive", "kind", "repeat")} | {"source_seconds": r["seconds"] / r["repeat"]} for r in rows]}
    # Two independent one-hour negative files satisfy bounded individual-source duration.
    rows[-1]["seconds"] = 3600
    dataset_identity["items"][-1]["source_seconds"] = 3600
    rows.append({**rows[-1], "id": "negative-two", "sha256": "b" * 64})
    dataset_identity["items"].append({**dataset_identity["items"][-1], "id": "negative-two", "sha256": "b" * 64})
    tuning_identity = {"kind": "synthetic-macos-say", "split": "tuning", "items": [{"sha256": "c" * 64}]}
    return {"dataset": dataset_identity, "dataset_sha256": canonical_digest(dataset_identity),
            "dataset_kind": "synthetic-macos-say", "tuning_dataset": tuning_identity,
            "tuning_dataset_sha256": canonical_digest(tuning_identity),
            "model_manifest_sha256": hashlib.sha256((json.dumps(model, indent=2) + "\n").encode()).hexdigest(),
            "schema": 1, "model_id": model["model_id"], "runtime_version": model["runtime_version"],
            "profile_sha256": model["profile_sha256"], "parameters": model["detector"],
            "split": "held_out", "results": rows, **summarize(rows, "held_out")}


def test_only_bound_qualifying_receipt_can_approve_activation(tmp_path):
    from prepare_wake_model import qualify
    archive, aar, catalog = fixture_bundle(tmp_path)
    prepared = tmp_path / "prepared"
    model = prepare(archive, aar, prepared, catalog)
    assert model["activation_approved"] is False
    report = tmp_path / "report.json"
    report.write_text(json.dumps(qualifying_report(model)))
    ready = tmp_path / "ready"
    approved = qualify(prepared, report, ready, catalog)
    assert approved["activation_approved"] is True
    assert approved["evaluation_sha256"] == digest(report)
    assert verify(ready, catalog) == approved
    (ready / "model/evaluation.json").write_text("{}")
    with pytest.raises(ValueError, match="identity mismatch"):
        verify(ready, catalog)
    assert verify(prepared, catalog)["activation_approved"] is False


@pytest.mark.parametrize("change", ["profile", "duplicate", "duration", "silence", "summary", "tuning"])
def test_invalid_or_insufficient_receipt_cannot_approve(tmp_path, change):
    from prepare_wake_model import qualify
    archive, aar, catalog = fixture_bundle(tmp_path)
    prepared = tmp_path / "prepared"
    model = prepare(archive, aar, prepared, catalog)
    data = qualifying_report(model)
    if change == "profile":
        data["profile_sha256"] = "wrong"
    elif change == "duplicate":
        data["results"][1]["sha256"] = data["results"][0]["sha256"]
    elif change == "duration":
        data["results"][-1]["seconds"] = float("nan")
    elif change == "silence":
        data["results"][-1]["kind"] = "non_speech"
        data["dataset"]["items"][-1]["kind"] = "non_speech"
        from prepare_wake_model import canonical_digest
        data["dataset_sha256"] = canonical_digest(data["dataset"])
        data.update(summarize(data["results"], data["split"]))
    elif change == "summary":
        data["false_activations"] = 42
    else:
        data["split"] = "tuning"
        data["dataset"]["split"] = "tuning"
        from prepare_wake_model import canonical_digest
        data["dataset_sha256"] = canonical_digest(data["dataset"])
        data.update(summarize(data["results"], data["split"]))
    report = tmp_path / "report.json"
    report.write_text(json.dumps(data))
    if change in ("silence", "tuning"):
        result = qualify(prepared, report, tmp_path / "qualified", catalog)
        assert result["activation_approved"] is False
    else:
        with pytest.raises(ValueError):
            qualify(prepared, report, tmp_path / "qualified", catalog)
        assert not (tmp_path / "qualified").exists()


def test_cannot_toggle_manifest_approval_without_receipt(tmp_path):
    archive, aar, catalog = fixture_bundle(tmp_path)
    output = tmp_path / "prepared"
    prepare(archive, aar, output, catalog)
    path = output / "model/manifest.json"
    data = json.loads(path.read_text()); data["activation_approved"] = True
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="differs"):
        verify(output, catalog)


@pytest.mark.parametrize("area", ["runtime", "root"])
def test_extra_files_outside_model_are_rejected(tmp_path, area):
    archive, aar, catalog = fixture_bundle(tmp_path)
    output = tmp_path / "prepared"
    prepare(archive, aar, output, catalog)
    directory = output / "runtime" if area == "runtime" else output
    (directory / "extra").write_text("unverified")
    with pytest.raises(ValueError, match="Unexpected"):
        verify(output, catalog)


def test_repeated_speech_and_silence_cannot_inflate_quality_gate():
    rows = [{"positive": True, "detections": 1, "seconds": 5} for _ in range(30)]
    rows += [{"positive": False, "detections": 2, "seconds": 7200, "repeat": 100, "sha256": "x"}]
    summary = summarize(rows, "held_out")
    assert summary["negative_speech_hours"] == 2
    assert summary["distinct_negative_speech_seconds"] == 72
    assert not summary["bench_gate_passed"]
    rows += [{"positive": False, "detections": 0, "seconds": 7200, "kind": "non_speech"}]
    assert summarize(rows, "held_out")["false_activations_per_hour"] == 1
    rows += [{"positive": False, "detections": 0, "seconds": 7200, "repeat": 100, "sha256": "x"}]
    assert summarize(rows, "held_out")["distinct_negative_speech_seconds"] == 72


def test_aggregate_evaluation_exposure_is_bounded(tmp_path):
    path, data = dataset(tmp_path)
    data["items"] = [{**data["items"][0], "id": str(i), "positive": False, "repeat": 10000}
                     for i in range(30)]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="eight-hour"):
        load_dataset(path)


@pytest.mark.parametrize("change", ["manifest", "dataset", "source", "tuning", "overlap", "duration"])
def test_stale_or_reused_evidence_is_refused(tmp_path, change):
    from prepare_wake_model import qualify, canonical_digest
    archive, aar, catalog = fixture_bundle(tmp_path)
    prepared = tmp_path / "prepared"
    model = prepare(archive, aar, prepared, catalog)
    data = qualifying_report(model)
    if change == "manifest":
        data["model_manifest_sha256"] = "0" * 64
    elif change == "dataset":
        data["dataset_sha256"] = "0" * 64
    elif change == "source":
        data["dataset"]["items"][0]["sha256"] = "0" * 64
        data["dataset_sha256"] = canonical_digest(data["dataset"])
    elif change == "tuning":
        data.pop("tuning_dataset")
    elif change == "overlap":
        data["tuning_dataset"]["items"][0]["sha256"] = data["results"][0]["sha256"]
        data["tuning_dataset_sha256"] = canonical_digest(data["tuning_dataset"])
    else:
        data["dataset"]["items"][0]["source_seconds"] = 100
        data["dataset_sha256"] = canonical_digest(data["dataset"])
    report = tmp_path / "report.json"
    report.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        qualify(prepared, report, tmp_path / "qualified", catalog)
    assert not (tmp_path / "qualified").exists()



def test_easy_repeats_cannot_dilute_distinct_false_activation_gate():
    rows = [{"positive": True, "detections": 1, "seconds": 5} for _ in range(30)]
    rows += [{"positive": False, "detections": 7, "seconds": 7200, "repeat": 1, "sha256": "x"},
             {"positive": False, "detections": 0, "seconds": 21600, "repeat": 100, "sha256": "y"}]
    result = summarize(rows, "held_out")
    assert result["false_activations_per_hour"] < 1
    assert result["qualification_false_activations_per_hour"] > 1
    assert not result["bench_gate_passed"]



def test_imported_receipt_has_same_aggregate_budget(tmp_path):
    from prepare_wake_model import qualify, canonical_digest
    archive, aar, catalog = fixture_bundle(tmp_path)
    prepared = tmp_path / "prepared"
    model = prepare(archive, aar, prepared, catalog)
    data = qualifying_report(model)
    data["results"][-1].update(repeat=9, seconds=32400)
    data["dataset"]["items"][-1]["repeat"] = 9
    data["dataset_sha256"] = canonical_digest(data["dataset"])
    data.update(summarize(data["results"], data["split"]))
    report = tmp_path / "report.json"
    report.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="eight-hour"):
        qualify(prepared, report, tmp_path / "qualified", catalog)
