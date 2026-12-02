#!/usr/bin/env python3
"""Run one reserved development/final trial of the new reviewed wake phase.

Only explicit public/synthetic manifests are accepted. A reservation is durable
before the detector constructor, including for failed or interrupted attempts.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import resource
import time
import wave

from evaluate_wake import evidence_bindings, load_dataset
from prepare_wake_model import canonical_digest, digest, verify
from wake_phase import CONTRACT, PHASE_ID, complete, read_json, reserve, summary, validate_report


def run(prepared: Path, catalog_path: Path, dataset: Path, protocol: Path,
        ledger: Path, output: Path, tuning: Path | None = None,
        selection: Path | None = None) -> dict:
    if output.exists() or output.is_symlink():
        raise ValueError("Preserve every trial; report output must be new")
    catalog = read_json(catalog_path)
    if catalog.get("schema") != 2 or catalog.get("phase_id") != PHASE_ID:
        raise ValueError("Only the new reviewed phase is supported")
    model = verify(prepared, catalog)
    if model["evaluation_sha256"] is not None:
        raise ValueError("Evaluate a pristine prepared candidate")
    spec, inputs = load_dataset(dataset)
    bindings = evidence_bindings(dataset, tuning)
    if importlib.metadata.version("sherpa-onnx") != "2.0.1" or model["runtime_version"] != "2.0.1":
        raise ValueError("Keep the reviewed 2.0.1 runtime")
    # No constructor or decoding may precede this durable budget reservation.
    receipt = reserve(protocol, ledger, catalog, dataset, tuning, selection)
    import numpy as np
    import sherpa_onnx
    directory = prepared / "model"
    config = model["model_config"]
    spotter = sherpa_onnx.KeywordSpotter(
        **{key: str(directory / config[key]) for key in ("tokens", "encoder", "decoder", "joiner")},
        keywords_file=str(directory / "keywords.txt"), provider="cpu", **model["detector"])
    rows = []
    started = time.monotonic()
    for item, evidence in zip(inputs, bindings["dataset"]["items"]):
        stream, hits, seen = spotter.create_stream(), [], 0

        def drain(clock):
            while spotter.is_ready(stream):
                spotter.decode_stream(stream)
                # The public Python convenience method returns only a string.
                # The pinned binding exposes token timestamps on KeywordResult.
                result = spotter.keyword_spotter.get_result(stream)
                if result.keyword:
                    hits.append({"keyword": result.keyword.strip(), "tokens": list(result.tokens),
                                 "token_timestamps": list(result.timestamps),
                                 "input_audio_seconds": clock / 16000})
                    spotter.reset_stream(stream)

        with wave.open(str(item["path"]), "rb") as source:
            while block := source.readframes(1024):
                values = np.frombuffer(block, dtype="<i2").astype(np.float32) / 32768
                seen += len(values)
                stream.accept_waveform(16000, values)
                drain(seen)
        # Flush is excluded from distinct speech coverage but included in the
        # detection input clock, so a late buffered hit cannot appear earlier.
        stream.accept_waveform(16000, np.zeros(16000, dtype=np.float32))
        stream.input_finished()
        drain(seen + 16000)
        row = {k: v for k, v in evidence.items() if k != "source_seconds"}
        row.update(seconds=seen / 16000, detections=len(hits), hits=hits)
        rows.append(row)
        print(json.dumps({"completed": item["id"], "detections": len(hits)}), flush=True)
    elapsed, audio = time.monotonic() - started, sum(r["seconds"] for r in rows)
    report = {"schema": 2, "phase_id": PHASE_ID, "evaluation_contract": CONTRACT,
              "model_id": model["model_id"], "runtime_version": model["runtime_version"],
              "candidate_catalog_sha256": canonical_digest(catalog),
              "model_manifest_sha256": digest(directory / "manifest.json"),
              "profile_sha256": model["profile_sha256"], "phase_receipt": receipt,
              **bindings, "split": spec["split"], "parameters": model["detector"],
              "elapsed_seconds": elapsed, "audio_seconds": audio, "real_time_factor": elapsed / audio,
              "max_rss_platform_units": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "environment": {"system": platform.system(), "machine": platform.machine(),
                              "python": platform.python_version(), "runtime_distribution": "sherpa-onnx",
                              "max_rss_unit": "bytes" if platform.system() == "Darwin" else "KiB"},
              "limits": ["Public audiobook and synthetic speech do not close owner/device acceptance.",
                         "Phrase timing uses separately rendered components, including renderer pauses.",
                         "Token timestamps identify the first segment before reset; input-clock buffering is measured separately.",
                         "Local attempt receipts enforce this runner, not unobserved external executions."],
              **summary(rows, spec["split"]), "results": rows}
    validate_report(report, model)
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with output.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False);stream.write("\n")
        stream.flush();os.fsync(stream.fileno())
    complete(ledger, receipt, output)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("prepared", "catalog", "dataset", "protocol", "ledger", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--tuning-dataset", type=Path)
    parser.add_argument("--selection", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        report = run(args.prepared, args.catalog, args.dataset, args.protocol, args.ledger,
                     args.output, args.tuning_dataset, args.selection)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(2, f"Wake phase stopped: {error}\n")
    print(json.dumps({"report": str(args.output), "report_sha256": digest(args.output),
                      "bench_gate_passed": report["bench_gate_passed"],
                      "phone_changed": False}))


if __name__ == "__main__":
    main()
