import copy
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from build_wake_corpus import source_frames, write_wav
from evaluate_wake import evidence_bindings, load_dataset
from prepare_wake_model import canonical_digest, digest, manifest
from wake_phase import CONTRACT, PHASE_ID, complete, coverage_assessment, exclusion, identity, reserve, summary, timing_success, validate_report


def hashed(text):
    return hashlib.sha256(text.encode()).hexdigest()


def row(name="negative", positive=False):
    parts = [{"source_id": name, "sha256": hashed(name), "text_sha256": hashed("text/" + name),
              "frames": 16000, "sample_rate": 16000}]
    result = {"id": name, "sha256": hashed("wav/" + name), "positive": positive,
              "kind": "speech", "repeat": 1, "seconds": 1.0, "components": parts}
    if positive:
        parts[0]["role"] = "wake_phrase"
        parts.append({"source_id": name + "/request", "role": "request", "sha256": hashed(name + "/request"),
                      "text_sha256": hashed("request/" + name), "frames": 16000, "sample_rate": 16000})
        result.update(seconds=2.6, padding_frames=9600,
                      wake_window={"start_seconds": .4, "end_seconds": 1.4})
    result["components_sha256"] = canonical_digest(parts)
    return result


def spec(split="tuning"):
    return {"schema": 2, "phase_id": PHASE_ID, "split": split, "kind": "licensed-speech",
            "positive_max_delay_seconds": .8}


def test_source_components_account_for_clock_and_cannot_repeat():
    first = row()
    assert identity(spec(), [first])["items"][0]["source_seconds"] == 1
    other = {**first, "id": "reencoded", "sha256": hashed("different encoding")}
    with pytest.raises(ValueError, match="Repeated source"):
        identity(spec(), [first, other])
    first["seconds"] = 2
    with pytest.raises(ValueError, match="complete retained audio clock"):
        identity(spec(), [first])


@pytest.mark.parametrize("change", ["padding", "duration", "role", "inventory"])
def test_source_coverage_rejects_inflation(change):
    item = row()
    if change == "padding":
        item.update(padding_frames=16000, seconds=2)
    elif change == "duration":
        item["components"][0]["frames"] = True
    elif change == "role":
        item["components"][0]["role"] = "wake_phrase"
    else:
        item["components_sha256"] = "0" * 64
    if change != "inventory":
        item["components_sha256"] = canonical_digest(item["components"])
    with pytest.raises(ValueError):
        identity(spec(), [item])


def test_final_excludes_reencoded_source_and_changed_voice_same_words():
    development = identity(spec(), [row("a")])
    final = identity(spec("held_out"), [row("b")])
    exclusion(final, development)
    final["items"][0]["components"][0]["text_sha256"] = development["items"][0]["components"][0]["text_sha256"]
    with pytest.raises(ValueError, match="source components"):
        exclusion(final, development)


def test_fresh_positive_requests_cannot_be_counted_by_voice_or_rate():
    first, second = row("a", True), row("b", True)
    second["components"][1]["text_sha256"] = first["components"][1]["text_sha256"]
    second["components_sha256"] = canonical_digest(second["components"])
    with pytest.raises(ValueError, match="fresh positive requests"):
        identity(spec(), [first, second])


def test_positive_requires_phrase_timing_and_bounded_buffering():
    item = row("positive", True)
    item.update(detections=1, hits=[{"token_timestamps": [.45, 1.2], "input_audio_seconds": 1.8}])
    assert timing_success(item)
    late = copy.deepcopy(item)
    late["hits"][0]["token_timestamps"] = [1.9, 2.1]  # Hit in the request is insufficient.
    late["hits"][0]["input_audio_seconds"] = 2.2
    assert not timing_success(late)
    late["hits"][0] = {"token_timestamps": [.45, 1.2], "input_audio_seconds": 2.3}
    assert not timing_success(late)
    item["detections"] = 2
    item["hits"] *= 2
    assert not timing_success(item)


@pytest.mark.parametrize("times", [[float("nan")], [-1], [.8, .5], []])
def test_unusable_timing_receipts_rejected(times):
    item = row("positive", True)
    item.update(detections=1, hits=[{"token_timestamps": times, "input_audio_seconds": 1.8}])
    with pytest.raises(ValueError, match="timing evidence"):
        timing_success(item)


def test_token_time_cannot_follow_the_detection_input_clock():
    item = row("positive", True)
    item.update(detections=1, hits=[{"token_timestamps": [.45, 1.2], "input_audio_seconds": .5}])
    with pytest.raises(ValueError, match="timing evidence"):
        timing_success(item)


def test_component_manifest_rechecked_when_loading_audio(tmp_path):
    wav = tmp_path / "negative.wav"
    write_wav(wav, b"\0\0" * 16000)
    item = row();item.update(wav=wav.name, sha256=digest(wav))
    item.pop("seconds")
    path = tmp_path / "dataset.json"
    data = {**spec(), "items": [item]}
    path.write_text(json.dumps(data))
    assert len(load_dataset(path)[1]) == 1
    data["items"][0]["components"][0]["frames"] -= 1
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="inventory digest"):
        load_dataset(path)


def phase_files(tmp_path):
    catalog = {"schema": 2, "phase_id": PHASE_ID, "archive": {"sha256": hashed("archive")},
               "runtime": {"sha256": hashed("runtime")}, "model_config": {"model_type": "zipformer2"},
               "files": {}, "keywords": "TEST @hey_geepers\n", "detector": {"sample_rate": 16000}}
    dev, final = tmp_path / "dev.json", tmp_path / "final.json"
    dev.write_text(json.dumps(spec()));final.write_text(json.dumps(spec("held_out")))
    protocol = {"phase_id": PHASE_ID, "evaluation_contract": CONTRACT,
                "development_dataset_sha256": digest(dev), "final_dataset_sha256": digest(final),
                "archive_sha256": catalog["archive"]["sha256"], "runtime_sha256": catalog["runtime"]["sha256"],
                "model_config": catalog["model_config"], "model_files": {},
                "allowed_keyword_sets": [catalog["keywords"]], "allowed_parameters": {"sample_rate": [16000]},
                "baseline_catalog_sha256": canonical_digest(catalog)}
    path = tmp_path / "protocol.json";path.write_text(json.dumps(protocol))
    return path, catalog, dev, final, tmp_path / "attempts.json"


def test_attempt_is_consumed_before_execution_even_after_crash(tmp_path):
    protocol, catalog, dev, final, ledger = phase_files(tmp_path)
    for attempt in range(1, 4):
        receipt = reserve(protocol, ledger, catalog, dev, None, None)
        assert receipt["attempt"] == attempt
        assert json.loads(ledger.read_text())["attempts"][-1]["status"] == "reserved"
    with pytest.raises(ValueError, match="refinements exhausted"):
        reserve(protocol, ledger, catalog, dev, None, None)


def test_final_requires_selection_then_closes_phase_without_retry(tmp_path):
    protocol, catalog, dev, final, ledger = phase_files(tmp_path)
    receipt = reserve(protocol, ledger, catalog, dev, None, None)
    report = tmp_path / "report.json";report.write_text("{}")
    complete(ledger, receipt, report)
    with pytest.raises(ValueError, match="frozen selection"):
        reserve(protocol, ledger, catalog, final, dev, None)
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"protocol_sha256": digest(protocol),
        "candidate_catalog_sha256": canonical_digest(catalog), "development_report_sha256": digest(report)}))
    assert reserve(protocol, ledger, catalog, final, dev, selection)["stage"] == "final"
    with pytest.raises(ValueError, match="already consumed"):
        reserve(protocol, ledger, catalog, final, dev, selection)
    with pytest.raises(ValueError, match="Development closed"):
        reserve(protocol, ledger, catalog, dev, None, None)


def test_changed_protocol_or_runtime_cannot_reuse_phase(tmp_path):
    protocol, catalog, dev, final, ledger = phase_files(tmp_path)
    reserve(protocol, ledger, catalog, dev, None, None)
    changed = copy.deepcopy(catalog);changed["runtime"]["sha256"] = hashed("new runtime")
    with pytest.raises(ValueError, match="frozen model"):
        reserve(protocol, ledger, changed, dev, None, None)
    protocol.write_text(protocol.read_text() + "\n")
    with pytest.raises(ValueError, match="protocol changed"):
        reserve(protocol, ledger, catalog, dev, None, None)


def test_flac_streaminfo_duration_is_checked_before_decode():
    packed = (16000 << 44) | (15 << 36) | 16000
    raw = b"fLaC" + bytes([128, 0, 0, 34]) + b"\0" * 10 + packed.to_bytes(8, "big") + b"\0" * 16
    assert source_frames(raw) == 16000
    with pytest.raises(ValueError, match="16 kHz"):
        source_frames(raw[:18] + ((8000 << 44) | (15 << 36) | 8000).to_bytes(8, "big") + raw[26:])


def test_original_manifest_contract_is_preserved():
    old = json.loads((Path(__file__).parents[1] / "tools/wake-model.json").read_text())
    assert manifest(old)["schema"] == 1
    assert "model_config" not in manifest(old)
    new = json.loads((Path(__file__).parents[1] / "tools/wake-model-phoneme.json").read_text())
    assert manifest(new)["schema"] == 2
    assert manifest(new)["catalog_sha256"] == canonical_digest(new)
    assert manifest(new)["activation_approved"] is False


@pytest.mark.parametrize("mutation", [None, "late", "summary", "tokens", "components", "receipt", "profile"])
def test_new_report_validation_binds_inputs_timing_profile_and_attempt(mutation):
    catalog = json.loads((Path(__file__).parents[1] / "tools/wake-model-phoneme.json").read_text())
    model = manifest(catalog)
    positive, negative = row("positive", True), row("negative")
    data = identity(spec(), [positive, negative])
    rows = [{k: v for k, v in item.items() if k != "source_seconds"}
            | {"seconds": item["source_seconds"], "detections": 0, "hits": []} for item in data["items"]]
    rows[0].update(detections=1, hits=[{"keyword": "hey_geepers", "tokens": catalog["keywords"].split(" @")[0].split(),
        "token_timestamps": [.45, .55, .65, .75, .85, .95, 1.2], "input_audio_seconds": 1.8}])
    report = {"schema": 2, "phase_id": PHASE_ID, "evaluation_contract": CONTRACT,
              "model_id": model["model_id"], "runtime_version": model["runtime_version"],
              "candidate_catalog_sha256": model["catalog_sha256"], "profile_sha256": model["profile_sha256"],
              "model_manifest_sha256": hashed(json.dumps(model, indent=2) + "\n"), "parameters": model["detector"],
              "dataset": data, "dataset_sha256": canonical_digest(data), "split": "tuning",
              "dataset_file_sha256": hashed("dataset file"), "results": rows,
              "phase_receipt": {"attempt": 1, "stage": "development", "status": "reserved",
                  "candidate_catalog_sha256": model["catalog_sha256"], "dataset_sha256": hashed("dataset file"),
                  "protocol_sha256": hashed("protocol")}, **summary(rows, "tuning")}
    if mutation == "late":
        report["results"][0]["hits"][0]["token_timestamps"] = [2.0] * 7
    elif mutation == "summary":
        report["positive_detection_rate"] = 0
    elif mutation == "tokens":
        report["results"][0]["hits"][0]["tokens"] = ["G"] * 7
    elif mutation == "components":
        report["results"][1]["components"] = []
    elif mutation == "receipt":
        report["phase_receipt"]["candidate_catalog_sha256"] = hashed("other")
    elif mutation == "profile":
        report["profile_sha256"] = hashed("different profile")
    if mutation:
        with pytest.raises(ValueError):
            validate_report(report, model)
    else:
        assert validate_report(report, model) is False  # Development never qualifies activation.


def test_different_requests_cannot_inflate_one_realized_wake_prefix():
    positives = [row(f"positive-{i}", True) for i in range(36)]
    shared = positives[0]["components"][0]["sha256"]
    for item in positives:
        item["components"][0]["sha256"] = shared
        item["components_sha256"] = canonical_digest(item["components"])
        item.update(detections=1, hits=[{"token_timestamps": [.45, 1.2], "input_audio_seconds": 1.8}])
    data = identity(spec("held_out"), positives)
    report = {"dataset": data, "results": positives, "split": "held_out", "bench_gate_passed": True}
    assessment = coverage_assessment(report)
    assert assessment["positive_file_cases"] == 36
    assert assessment["distinct_wake_prefix_sources"] == 1
    assert assessment["distinct_unseen_wake_prefix_success_rate"] == 1
    assert not assessment["activation_approved"]
    assert not assessment["independent_positive_coverage_met"]


def test_development_prefix_overlap_does_not_count_as_held_out_coverage():
    positives = [row(f"positive-{i}", True) for i in range(30)]
    for item in positives:
        item.update(detections=1, hits=[{"token_timestamps": [.45, 1.2], "input_audio_seconds": 1.8}])
    report = {"dataset": identity(spec("held_out"), positives), "results": positives,
              "split": "held_out", "bench_gate_passed": True}
    assert coverage_assessment(report)["activation_approved"]
    report["tuning_dataset"] = identity(spec(), [positives[0]])
    assessment = coverage_assessment(report)
    assert assessment["development_overlap_wake_prefix_sources"] == 1
    assert assessment["distinct_unseen_wake_prefix_sources"] == 29
    assert not assessment["activation_approved"]


def test_actual_final_receipt_stays_failed_and_exact_prefix_counts_are_bound():
    directory = Path(__file__).parents[1] / "docs/benchmarks/fixtures/wake-phoneme-2026-11-05"
    report_path = directory / "final-selected-report.json"
    report = json.loads(report_path.read_text())
    catalog = json.loads((Path(__file__).parents[1] / "tools/wake-model-phoneme.json").read_text())
    assert validate_report(report, manifest(catalog)) is False
    assessment = coverage_assessment(report)
    assert assessment["positive_file_cases"] == 36
    assert assessment["distinct_wake_prefix_sources"] == 9
    assert assessment["development_overlap_wake_prefix_sources"] == 3
    assert assessment["distinct_unseen_wake_prefix_sources"] == 6
    assert assessment["distinct_unseen_wake_prefix_successes"] == 2
    assert not assessment["activation_approved"]


def test_nominal_pass_cannot_admit_the_reused_prefix_corpus():
    directory = Path(__file__).parents[1] / "docs/benchmarks/fixtures/wake-phoneme-2026-11-05"
    report = json.loads((directory / "final-selected-report.json").read_text())
    catalog = json.loads((Path(__file__).parents[1] / "tools/wake-model-phoneme.json").read_text())
    # Counterfactual unit fixture only: keep the actual report file immutable.
    # Even perfect nominal hits cannot repair insufficient distinct wake sources.
    for item in report["results"]:
        if item["positive"]:
            window = item["wake_window"]
            start, end = window["start_seconds"] + .05, window["end_seconds"] - .05
            item.update(detections=1, hits=[{"keyword": "hey_geepers",
                "tokens": catalog["keywords"].split(" @")[0].split(),
                "token_timestamps": [start + (end - start) * i / 6 for i in range(7)],
                "input_audio_seconds": end + .2}])
    report.update(summary(report["results"], "held_out"))
    assert report["bench_gate_passed"] is True
    assert validate_report(report, manifest(catalog)) is False
