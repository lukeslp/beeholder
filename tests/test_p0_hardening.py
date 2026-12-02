"""Failure-boundary regressions using synthetic data and isolated loopback servers."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
import urllib.error

import pytest

from freebee import adb_target, cli, mcp_server, phone
from freebee.integrations import Integrations
from freebee.sharing import Shares
from freebee.storage import Store
from freebee.upstream import entries
from freebee.vault import Vault


ROOT = Path(__file__).parents[1]


def tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def library(tmp_path):
    vault = Vault(tmp_path / "vault", bytes(range(32)))
    store = Store(tmp_path / "library", vault)
    store.load()
    record = entries.new_entry("synthetic", None, started_at=1)
    record.update(status="done", title="Synthetic fixture", duration_s=6,
                  transcript={"segments": [{"start": 0, "end": 6, "text": "Synthetic source."}]})
    store.create(record)
    clock = [100]
    return SimpleNamespace(vault=vault, store=store, clock=clock)


def fail_first_write(monkeypatch, vault, name):
    original = vault.write_json
    failures = []

    def write(key, value):
        if key == name and not failures:
            failures.append(key)
            raise OSError("synthetic persistence failure")
        return original(key, value)

    monkeypatch.setattr(vault, "write_json", write)
    return failures


def test_expired_share_cleanup_retries_failed_commit_before_success(library, monkeypatch):
    shares = Shares(library.vault, library.store, lambda: library.clock[0])
    selection = {"recording_ids": ["synthetic"], "fields": ["title", "transcript"]}
    preview = shares.preview(selection["recording_ids"], selection["fields"])
    created = shares.create(dict(selection, preview_digest=preview["preview_digest"],
                                 reviewed=True, expires_in_seconds=60))
    identity = created["share"]["id"]
    library.clock[0] = 200
    fail_first_write(monkeypatch, library.vault, "shares")
    with pytest.raises(OSError):
        shares.list()
    # Refusal is immediate even while storage cannot commit the cleanup.
    assert shares.grants[identity]["snapshot"] == []
    assert library.vault.read_json("shares")[identity]["snapshot"]
    assert shares.list()[0]["active"] is False
    persisted = library.vault.read_json("shares")[identity]
    assert persisted["snapshot"] == []
    assert persisted["revisions"] == {}
    assert persisted["recording_ids"] == []
    assert Shares(library.vault, library.store, lambda: 200).grants[identity]["snapshot"] == []


def test_expired_context_cleanup_retries_after_failed_commit(library, monkeypatch):
    service = Integrations(library.vault, library.store, clock=lambda: library.clock[0])
    source = {"id": "synthetic-weather", "createdAt": 1, "observations": [
        {"key": "weather.temperature", "source": "Synthetic weather", "value": "17",
         "collectedAt": 1, "measuredAt": None, "status": "unknown"}]}
    preview = service.context_preview({"recording_id": "synthetic",
        "revision": library.store.get("synthetic")["revision"],
        "source_record": source, "selected_observations": [0]})
    identity = preview["preview_digest"]
    library.clock[0] = 200
    fail_first_write(monkeypatch, library.vault, "integrations")
    with pytest.raises(OSError):
        service.source_changed("synthetic")
    assert identity not in service.data["previews"]
    assert identity in library.vault.read_json("integrations")["previews"]
    service.source_changed("synthetic")
    assert identity not in library.vault.read_json("integrations")["previews"]
    assert identity not in Integrations(library.vault, library.store, clock=lambda: 200).data["previews"]


@pytest.mark.parametrize("transition", ["removed", "switched"])
def test_setup_does_not_change_phone_after_target_transition(tmp_path, monkeypatch, transition):
    target = tmp_path / "target.json"
    target.write_text(json.dumps({"serial": "synthetic-usb", "model": "Synthetic"}))
    monkeypatch.setattr(adb_target, "TARGET", target)
    monkeypatch.setattr(adb_target, "usb_phones", lambda: [
        {"serial": "synthetic-usb", "model": "Synthetic", "state": "device"},
        {"serial": "synthetic-other", "model": "Other", "state": "device"}])
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if transition == "removed":
            target.unlink(missing_ok=True)
        else:
            target.write_text(json.dumps({"serial": "synthetic-other", "model": "Other"}))
        return SimpleNamespace(returncode=0, stdout=b"")

    monkeypatch.setattr(phone.subprocess, "run", run)
    monkeypatch.setattr(phone.time, "sleep", lambda _: None)
    with pytest.raises(RuntimeError):
        phone.configure({"port": 8740, "collector_token": "synthetic-only"})
    assert calls, "The fixture must complete one selected-phone command before removing the target."
    assert all("-s" in command for command in calls)
    assert all(command[command.index("-s") + 1] == "synthetic-usb" for command in calls)


@pytest.mark.parametrize("action", ["tunnel", "dashboard"])
def test_cli_phone_mutations_require_selected_target(tmp_path, monkeypatch, action):
    monkeypatch.setattr(adb_target, "TARGET", tmp_path / "absent.json")
    monkeypatch.setattr(cli, "config", lambda: {"port": 8740})
    monkeypatch.setattr(cli, "browser_url", lambda _: "http://127.0.0.1:8740/freebee/?demo=1")
    monkeypatch.setattr("sys.argv", ["freebee", "phone", action])
    calls = []
    monkeypatch.setattr(phone.subprocess, "run", lambda args, **kwargs:
                        calls.append(args) or SimpleNamespace(returncode=0, stdout=b""))
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 1
    assert calls == []


@pytest.mark.parametrize("attribute", ["resource-id", "bounds"])
def test_phone_ui_never_echoes_unstructured_attribute_values(attribute):
    ui = tool("phone_ui_state")
    marker = "synthetic_value_" + "z" * 40
    xml = f'<hierarchy><node text="Connect Bee" {attribute}="{marker}"/></hierarchy>'
    assert marker not in json.dumps(ui.summarize(xml))


@pytest.mark.parametrize("field", ["text", "content-desc"])
def test_phone_ui_suppresses_words_split_across_static_nodes(field):
    ui = tool("phone_ui_state")
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf",
             "hotel", "india", "juliet", "kilo", "lima"]
    xml = '<hierarchy><node text="Continue" clickable="true"/>'
    xml += "".join(f'<node {field}="{word}" clickable="false"/>' for word in words)
    rendered = json.dumps(ui.summarize(xml + "</hierarchy>"))
    assert not any(word in rendered for word in words)


@contextmanager
def loopback_server(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_scoped_client_refuses_actual_redirect_without_forwarding_credential(tmp_path):
    original_authority = []
    redirected_authority = []

    class Downstream(BaseHTTPRequestHandler):
        def do_GET(self):
            redirected_authority.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            pass

    with loopback_server(Downstream) as downstream:
        class Original(BaseHTTPRequestHandler):
            def do_GET(self):
                original_authority.append(self.headers.get("Authorization"))
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{downstream}/unexpected")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        with loopback_server(Original) as original:
            grant = tmp_path / "synthetic-client.json"
            grant.write_text(json.dumps({"id": "synthetic", "token": "synthetic-grant",
                                         "base_url": f"http://127.0.0.1:{original}"}))
            grant.chmod(0o600)
            with pytest.raises(urllib.error.HTTPError) as error:
                mcp_server.share_request("/freebee/share/search?q=synthetic", grant)
            assert error.value.code == 302
            error.value.close()
    assert original_authority == ["Bearer synthetic-grant"]
    assert redirected_authority == []


@pytest.mark.parametrize("complete", [False, True])
def test_replay_preserves_legacy_named_source_and_writes_no_plaintext_temp(tmp_path, monkeypatch, complete):
    replay = tool("replay_stream")
    monkeypatch.setattr(replay, "ROOT", tmp_path)
    monkeypatch.setattr(replay, "config", lambda: {"port": 1, "token": "synthetic-only"})
    source = tmp_path / "private/replay-complete.aac"
    source.parent.mkdir()
    frame = bytes([0xFF, 0xF1, 0x60, 0x40, 0x01, 0x7F, 0xFC]) + bytes(4)
    raw = frame * 2 + frame[:4] if complete else b"synthetic-incomplete-framing"
    source.write_bytes(raw)
    calls = []

    async def refuse_connection(*args, **kwargs):
        calls.append(args)
        raise ConnectionError("Synthetic receiver unavailable")

    monkeypatch.setattr(replay.asyncio, "open_connection", refuse_connection)
    with pytest.raises(ConnectionError if complete else ValueError):
        asyncio.run(replay.replay(source, False))
    assert source.read_bytes() == raw
    assert len(calls) == (1 if complete else 0)
    assert list(source.parent.iterdir()) == [source]


def test_optimized_migration_preserves_originals_when_target_verification_fails(tmp_path):
    # Exercise the actual entrypoint under -O: a stripped assert must never permit
    # removal of originals after a corrupt encrypted catalog readback.
    script = r'''
import json
from pathlib import Path
import sys
from freebee.storage import migrate_legacy
from freebee.vault import Vault, VaultError
base = Path(sys.argv[1])
data = base / "legacy"
source = data / "recordings/synthetic.json"
source.parent.mkdir(parents=True)
source.write_text(json.dumps({"id":"synthetic", "kind":"summary", "status":"done",
    "title":"Synthetic migration fixture", "started_at":1}))
vault = Vault(base / "vault", bytes(range(32)))
read = vault.read_json
def mismatch(name, default=None):
    value = read(name, default)
    if name == "catalog":
        value["entries"] = {}
    return value
vault.read_json = mismatch
try:
    migrate_legacy(data, vault)
except VaultError:
    refused = True
else:
    refused = False
print(json.dumps({"refused":refused, "original_preserved":source.is_file(),
    "encrypted_staging_preserved":vault.exists("legacy-migration")}))
'''
    result = subprocess.run([sys.executable, "-O", "-c", script, str(tmp_path)],
                            capture_output=True, text=True, timeout=15, check=True)
    assert json.loads(result.stdout) == {"refused": True, "original_preserved": True,
                                        "encrypted_staging_preserved": True}
