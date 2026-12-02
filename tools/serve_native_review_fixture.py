#!/usr/bin/env python3
"""Explicit isolated synthetic reviewer server for browser/emulator acceptance.

No owner configuration, Keychain, model, device or deployed library is opened.
Requires the project's development/test environment and a new private output path.
The output contains disposable synthetic enrollment credentials. Bind loopback only;
use an explicitly selected emulator reverse for the printed port. Stop with Ctrl-C.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
from pathlib import Path
import secrets
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_composition import FakeEngine, cfg
from test_aac_decode_resilience import _encode_adts
from freebee.server import App


async def serve(output: Path):
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    config = cfg()
    config.update(port=0, browser_cookie_name="beeholder_synthetic_review",
                  browser_cookie=secrets.token_urlsafe(32),
                  collector_token="synthetic-review-fixture-collector")
    app = App(config, output / "data", engine_factory=FakeEngine)
    listener = await asyncio.start_server(app.connection, "127.0.0.1", 0)
    port = listener.sockets[0].getsockname()[1]
    app.bind_local_port(port)
    raw = _encode_adts(seconds=6)

    def saved(id, legacy=False):
        app.vault.journal(id).append(0, [{"seq": 0, "captured_at_ms": 1000,
            "data": base64.b64encode(raw).decode()}], True)
        app.store.create({"id": id, "kind": "summary", "status": "done",
            "started_at": 1793916000000, "duration_s": 6.0, "title": "Synthetic " + id,
            "summary": "This is a synthetic implementation fixture." if legacy else "Synthetic review summary.",
            "summary_method": "extractive", "summary_stale": False,
            "transcript": {"language": "en", "audio_timeline": "retained-framed-audio", "segments": [
                {"start": 0, "end": 2, "text": "Bring seeds."},
                {"start": 2, "end": 4, "text": "Selected synthetic excerpt."},
                {"start": 4, "end": 6, "text": "Outside the selected synthetic excerpt."}]}})
        if legacy:
            # The original native-reader protocol case deliberately expects one segment.
            app.store.update(id, transcript={"language": "en", "segments": [{"start": 0, "end": 6, "text": "Synthetic implementation fixture."}]})
        app.index.propose(id, ["Bring seeds."], app.store.get(id)["transcript"]["segments"])

    def export(name, value):
        path = output / name
        path.write_text(json.dumps(value, indent=2) + "\n")
        path.chmod(0o600)

    def enrollment(service, args):
        preview = service.preview(args)
        return service.create({"preview_id": preview["preview_id"],
            "preview_digest": preview["preview_digest"], "reviewed": True})["credential"]

    try:
        for prefix in ("review", "workflow"):
            for kind in ("correct", "context", "watch"):
                saved(prefix + "-" + kind)
        saved("synthetic-native-1", legacy=True)
        export("synthetic-native-reader.json", enrollment(app.native_readers, {
            "recording_ids": ["synthetic-native-1"], "fields": ["title", "summary", "transcript"],
            "audio": True, "expires_in_seconds": 10800, "label": "Synthetic audio regression"}))
        for name, prefix, label in [
            ("synthetic-native-reviewer.json", "review", "Synthetic client"),
            ("synthetic-workflow-reviewer.json", "workflow", "Synthetic coordinator"),
            ("synthetic-workflow-second-reviewer.json", "workflow", "Synthetic second coordinator")]:
            export(name, enrollment(app.native_reviewers, {
                "recording_ids": [prefix + "-" + suffix for suffix in ("correct", "context", "watch")],
                "fields": ["title", "summary", "transcript"], "audio": False,
                "expires_in_seconds": 10800, "label": label,
                "capabilities": ["corrections", "tasks", "history", "context", "watch"]}))
        for prefix, name in [("review", "synthetic-review-watch.json"),
                             ("workflow", "synthetic-workflow-watch.json")]:
            id = prefix + "-watch"
            args = {"recording_ids": [id], "fields": ["title", "transcript"],
                    "segment_indexes": {id: [1]}, "max_characters": 8000}
            preview = app.shares.preview(args["recording_ids"], args["fields"],
                                         args["max_characters"], args["segment_indexes"])
            grant = app.shares.create(dict(args, preview_digest=preview["preview_digest"],
                                          reviewed=True, expires_in_seconds=10800))
            export(name, {"grant_id": grant["share"]["id"], "recording_id": id,
                "revision": app.store.get(id)["revision"], "start": 2.0,
                "request_id": str(uuid.uuid4()), "watch_request_id": 42})
        ticket = json.loads(app.route("POST", "/freebee/api/browser-session",
            {"host": f"127.0.0.1:{port}", "authorization": "Bearer " + config["token"]}, b"{}").body)["ticket"]
        export("browser-url.json", {"url": f"http://127.0.0.1:{port}/freebee/#ticket={ticket}"})
        (output / "port.txt").write_text(str(port))
        print(f"Synthetic native review fixture ready on loopback port {port}; seven fictional sources.", flush=True)
        await app.stop_event.wait()
    finally:
        listener.close()
        await listener.wait_closed()
        app.close_recall()
        app.engine.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New explicit absolute private directory")
    args = parser.parse_args()
    path = args.output
    if not path.is_absolute() or ".." in path.parts or any(p.is_symlink() for p in (path, *path.parents)):
        parser.error("Output must be a new absolute directory without symlink parents")
    asyncio.run(serve(path))


if __name__ == "__main__":
    main()
