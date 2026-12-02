import asyncio
import json
from pathlib import Path
import struct
from types import SimpleNamespace

import pytest

from freebee.audio import complete_audio
from freebee.engine import Engine, short_note, grounded_actions
from freebee.library import Index, calendar, markdown
from freebee.server import App, Stream
from freebee.upstream import entries, receiver


class FakeEngine:
    def __init__(self, store, index, emit, config):
        self.ready = True
        self.live, self.finished = {}, []
        self.notes = SimpleNamespace(submit=lambda *a: None)
    def open(self, id): self.live[id] = True
    def audio(self, *a): pass
    def finish(self, id, path): self.live.pop(id, None); self.finished.append((id, path))
    def deleted(self, id): self.live.pop(id, None)
    def close(self): pass


def cfg():
    return {"port": 8740, "token": "synthetic-access-for-testing-only", "browser_cookie": "synthetic-cookie-only",
            "speech_model": "fake", "summary_model": "fake", "_vault_key": bytes(range(32))}


def headers(auth=True, **extra):
    h = {"host": "127.0.0.1:8740"}
    if auth: h["authorization"] = "Bearer " + cfg()["token"]
    return dict(h, **extra)


def make_app(tmp):
    return App(cfg(), tmp, engine_factory=FakeEngine)


def create(app, id="recording-1"):
    stem = app.data / "recordings" / id
    stem.parent.mkdir(parents=True, exist_ok=True)
    import base64
    app.vault.journal(id).append(0,[{"seq":0,"captured_at_ms":0,"data":base64.b64encode(b"synthetic audio").decode()}],True)
    entry = entries.new_entry(id, "synthetic-device", started_at=1)
    entry.update(status="done", title="Garden plan", duration_s=10,
                 transcript={"segments": [{"start": 0, "end": 5, "text": "Bring seeds to the garden"}]})
    app.store.create(entry, str(stem))
    return stem


def test_http_auth_local_origin_and_login(tmp_path):
    async def run():
        app = make_app(tmp_path)
        assert app.route("GET", "/api/entries", headers(False), b"").status == 401
        assert app.route("GET", "/api/entries", headers(host="evil.test"), b"").status == 403
        assert app.route("POST", "/freebee/api/shutdown", headers(origin="https://evil.test"), b"{}").status == 403
        ticket = json.loads(app.route("POST", "/freebee/api/browser-session", headers(), b"{}").body)["ticket"]
        response = app.route("POST", "/freebee/login", headers(False), json.dumps({"ticket": ticket}).encode())
        assert response.status == 200 and "HttpOnly" in response.headers["Set-Cookie"]
        cookie = "freebee_session=" + cfg()["browser_cookie"]
        assert app.route("GET", "/api/entries", headers(False, cookie=cookie), b"").status == 200
    asyncio.run(run())


def test_fixture_cookie_namespace_does_not_replace_normal_owner_access(tmp_path):
    async def run():
        config=cfg();config['browser_cookie_name']='bee_synthetic_session'
        app=App(config,tmp_path,engine_factory=FakeEngine)
        ticket=json.loads(app.route('POST','/freebee/api/browser-session',headers(),b'{}').body)['ticket']
        response=app.route('POST','/freebee/login',headers(False),json.dumps({'ticket':ticket}).encode())
        assert response.headers['Set-Cookie'].startswith('bee_synthetic_session=')
        assert app.authorized(headers(False,cookie='bee_synthetic_session='+config['browser_cookie']))
        assert not app.authorized(headers(False,cookie='freebee_session='+config['browser_cookie']))
        config['browser_cookie_name']='invalid\r\nSet-Cookie: injected'
        with pytest.raises(ValueError):App(config,tmp_path,engine_factory=FakeEngine)
    asyncio.run(run())


def test_corrections_replace_search_and_deletion_removes_derived_data(tmp_path):
    async def run():
        app = make_app(tmp_path); stem = create(app)

        assert app.index.search("garden")
        body = {"revision":app.store.get("recording-1")["revision"],"segments": [{"start": 0, "end": 5, "text": "Bring plums to the orchard"}]}
        assert app.route("POST", "/freebee/api/entries/recording-1/correct", headers(), json.dumps(body).encode()).status == 200
        assert app.index.search("orchard") and not app.index.search("seeds")
        app.index.propose("recording-1", ["Bring seeds"], body["segments"])
        assert app.index.tasks()
        assert app.route("DELETE", "/api/entries/recording-1", headers(), b"").status == 200
        assert not app.index.search("orchard") and not app.index.tasks()
        assert not Path(str(stem) + ".aac").exists()
        assert not app.vault.path("audio/recording-1").exists()
        await asyncio.sleep(0)
    asyncio.run(run())


def test_task_exports_require_explicit_review_and_timezone(tmp_path):
    idx = Index(tmp_path / "index.sqlite3")
    idx.propose("one", ["Bring seeds", "Buy compost"], [{"text": "Bring seeds", "start": 6}])
    assert idx.tasks(approved_only=True) == []
    task = idx.tasks()[0]
    with pytest.raises(ValueError): idx.review(task["id"], task["text"], True, "2026-11-03T15:00")
    idx.review(task["id"], "Bring seeds; tomatoes\nthen water", True, "2026-11-03T15:00:00-08:00")
    cal = calendar(idx.tasks())
    assert cal.count("BEGIN:VEVENT") == 1
    assert "DTSTART:20261103T230000Z" in cal and "Buy compost" not in cal
    assert "seeds\\; tomatoes\\nthen water" in cal
    idx.propose("one", ["New draft"], [])
    assert any(t["approved"] for t in idx.tasks())
    assert all(t["text"] != "Buy compost" for t in idx.tasks())


def test_task_approval_rejects_source_changes_after_the_displayed_revision(tmp_path):
    async def run():
        app=make_app(tmp_path);create(app)
        shown=app.store.get('recording-1')
        app.index.propose('recording-1',['Bring seeds'],shown['transcript']['segments'])
        task=app.index.tasks()[0]
        correction={'revision':shown['revision'],'segments':[{'start':0,'end':5,'text':'Bring plums to the orchard'}]}
        assert app.route('POST','/freebee/api/entries/recording-1/correct',headers(),json.dumps(correction).encode()).status==200
        current=app.index.tasks()[0]
        assert current['current_source_revision']!=shown['revision'] and current['source_changed']
        review={'text':task['text'],'approved':True,'source_revision':shown['revision']}
        assert app.route('PATCH','/freebee/api/tasks/'+task['id'],headers(),json.dumps(review).encode()).status==409
        assert not app.index.tasks()[0]['approved']
        review['source_revision']=app.store.get('recording-1')['revision']
        assert app.route('PATCH','/freebee/api/tasks/'+task['id'],headers(),json.dumps(review).encode()).status==200
        assert app.index.tasks()[0]['approved'] and not app.index.tasks()[0]['source_changed']
        await asyncio.sleep(0)
    asyncio.run(run())


def test_source_faithful_short_notes_and_explicit_task_gate():
    calibration = [{"start": 0, "end": 3, "text": "Testing one two three."}]
    assert short_note(calibration)["summary"] == calibration[0]["text"]
    assert short_note(calibration)["action_items"] == []
    assert grounded_actions(["Buy a car"], calibration) == []
    intent = [{"start": 2, "end": 6, "text": "Remind me to bring the seed packets."}]
    assert short_note(intent)["action_items"] == ["bring the seed packets"]
    assert grounded_actions(["Bring seed packets", "Delete the accounting database"], intent) == ["Bring seed packets"]


def test_clean_audio_preserves_raw_fragment_and_reports_it(tmp_path):
    frame = bytes([0xFF, 0xF1, 0x60, 0x40, 0x01, 0x7F, 0xFC]) + bytes(4)
    raw = tmp_path / "raw.aac"; raw.write_bytes(frame * 2 + frame[:8])
    clean = tmp_path / "complete.aac"
    result = complete_audio(raw, clean)
    assert clean.read_bytes() == frame * 2
    assert raw.read_bytes() == frame * 2 + frame[:8]
    assert result["partial_tail_bytes"] == 8 and result["complete_frames"] == 2
    with pytest.raises(ValueError): complete_audio(raw, raw)


def test_private_audio_ranges_never_allow_browser_disk_caching(tmp_path):
    async def run():
        app=make_app(tmp_path)
        frame=bytes([0xFF,0xF1,0x60,0x40,0x01,0x7F,0xFC])+bytes(4)
        app.store.create(entries.new_entry('audio-cache-test','synthetic-device',started_at=1))
        app.vault.journal('audio-cache-test').append(0,[{'seq':0,'captured_at_ms':0,'data':__import__('base64').b64encode(frame*2).decode()}],True)
        for requested,status in ((None,200),('bytes=0-3',206),('bytes=999-',416)):
            response=app.audio_response('audio-cache-test',requested)
            assert response.status==status and response.headers['Cache-Control']=='no-store'
    asyncio.run(run())


def test_delete_during_caption_inference_does_not_restore_text(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        emitted = []
        def inference(*args):
            app.store.delete("recording-1")
            return [{"start": 0, "end": 1, "text": "Removed private text"}]
        engine = Engine.__new__(Engine)
        engine.store, engine.ready, engine.emit = app.store, True, emitted.append
        engine.speech = SimpleNamespace(pcm=inference)
        engine.asr = SimpleNamespace(submit=lambda work: work())
        engine._caption("recording-1", SimpleNamespace(pending=0), None, 0)
        app.emit({"type": "caption", "id": "recording-1", "segments": [{"text": "Already queued text"}]})
        await asyncio.sleep(0)
        assert not emitted
        assert not any(event["type"] == "caption" for event in app.events)
    asyncio.run(run())


def test_old_summary_cannot_restore_tasks_after_reopen_or_delete(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        engine = Engine.__new__(Engine)
        engine.store, engine.index = app.store, app.index
        gen = app.store.gen["recording-1"]
        app.store.reopen("recording-1")
        assert not engine._save_note("recording-1", gen, ["Old draft"], [], status="done")
        assert not app.index.tasks()
        app.store.delete("recording-1")
        assert not engine._save_note("recording-1", None, ["Deleted draft"], [], status="done")
        assert not app.index.tasks()
        await asyncio.sleep(0)
    asyncio.run(run())


def test_composed_stream_reuses_rtb_sessions_and_queues_final_processing(tmp_path):
    async def run():
        app = make_app(tmp_path); stream = Stream(app)
        stream.hello({"device": "synthetic-device"})
        stream.session_start({"session": "test-session", "started_at": 1})
        stream.audio(receiver.AUDIO_HEADER.pack(1, 100) + b"synthetic audio")
        stream.session_end({"session": "test-session", "reason": "muted"})
        assert app.engine.finished[0][0] == "test-session"
        assert app.store.audio_bytes("test-session") == b"synthetic audio"
        assert app.store.get("test-session")["status"] == "queued"
        await asyncio.sleep(0)
    asyncio.run(run())


def test_correction_rejects_invalid_timestamps_and_import_traversal(tmp_path):
    async def run():
        app = make_app(tmp_path); create(app)
        with pytest.raises(ValueError):
            app.route("POST", "/freebee/api/entries/recording-1/correct", headers(), json.dumps(
                {"revision":app.store.get("recording-1")["revision"],"segments": [{"start": -1, "end": 4, "text": "invalid"}]}).encode())
        with pytest.raises(ValueError):
            app.route("POST", "/freebee/api/import", headers(), b'{"file":"../outside.aac"}')
    asyncio.run(run())


def test_authenticated_websocket_captures_one_session_over_real_socket(tmp_path):
    def frame(op, payload):
        mask = b"test"
        if len(payload) < 126:
            header = bytes([0x80 | op, 0x80 | len(payload)])
        else:
            header = bytes([0x80 | op, 0x80 | 126]) + struct.pack(">H", len(payload))
        return header + mask + bytes(v ^ mask[i % 4] for i, v in enumerate(payload))
    async def run():
        app = make_app(tmp_path)
        server = await asyncio.start_server(app.connection, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]; app.config["port"] = port
        app.transport = __import__("dataclasses").replace(app.transport, local_port=port)
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write((f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Authorization: Bearer {cfg()['token']}\r\nSec-WebSocket-Key: synthetic-test-key\r\n\r\n").encode())
        await writer.drain()
        assert (await reader.readuntil(b"\r\n\r\n")).startswith(b"HTTP/1.1 101")
        for msg in ({"type": "hello", "device": "synthetic"}, {"type": "session_start", "session": "wire-test", "started_at": 1}):
            writer.write(frame(1, json.dumps(msg).encode()))
        writer.write(frame(2, receiver.AUDIO_HEADER.pack(1, 1) + b"synthetic AAC"))
        writer.write(frame(1, b'{"type":"session_end","session":"wire-test","reason":"muted"}'))
        await writer.drain()
        for _ in range(30):
            if app.engine.finished: break
            await asyncio.sleep(.01)
        assert app.engine.finished and app.store.audio_bytes("wire-test") == b"synthetic AAC"
        writer.close(); await writer.wait_closed()
        server.close(); await server.wait_closed(); await asyncio.sleep(.01)
    asyncio.run(run())
