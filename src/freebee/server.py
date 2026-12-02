"""Authenticated loopback receiver composing the pinned RTB protocol and store."""
from __future__ import annotations

import asyncio
import base64
import secrets
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import hmac
from http.cookies import SimpleCookie
import json
import math
from pathlib import Path
import re
import urllib.parse
import uuid

from .engine import Engine
from .transport import ListenerPolicy
from .playback import PlaybackCache, PlaybackUnavailable
from .audio import UndecodableAudio
from dataclasses import dataclass
from .library import Index, markdown, calendar, task_source_time
from .upstream import receiver as r, entries as e
from .vault import Vault, VaultLocked
from .storage import Store, legacy_inventory, source_revision
from .sharing import Shares, ShareDenied
from .native_readers import NativeReaders, route_native_readers, OWNER_PREFIX, READ_PREFIX
from .native_review import NativeReviewers, route_native_review, OWNER_PREFIX as REVIEW_OWNER_PREFIX, REVIEW_PREFIX
from .integrations import Integrations, route_integrations
from .inference import describe as inference_description, recording_permissions
from .episodes import EpisodeStore
from .recall import RecallService, RecallConflict
from .backup_api import BackupCoordinator
from .history import HistoryReader
try:
    from .status import HealthStore
except ImportError:
    HealthStore = None

_WAKE_INTERRUPTED = {'audio_gap','audio_stale','buffer_overflow','decoder_unavailable',
                     'detector_failed','not_connected','storage_unavailable','hardware_unconfirmed',
                     'collector_restarted'}
_WAKE_NORMAL_END = {'silence','limit','muted','collector_stopped','no_speech','cancelled'}


@dataclass(frozen=True)
class AudioStreamRequest:
    build: object


@dataclass(frozen=True)
class ReviewWorkRequest:
    build: object


async def send_audio(writer, response, *, head_only=False):
    lines = [f"HTTP/1.1 {response.status} {r.REASONS.get(response.status, '')}", "Connection: close"]
    lines += [f"{key}: {value}" for key,value in response.headers.items()]
    writer.write(("\r\n".join(lines)+"\r\n\r\n").encode())
    await writer.drain()
    if head_only:return
    iterator=iter(response.body)
    sentinel=object()
    try:
        while True:
            block=await asyncio.to_thread(next,iterator,sentinel)
            if block is sentinel:break
            writer.write(block);await writer.drain()
    finally:
        if hasattr(iterator,'close'):await asyncio.to_thread(iterator.close)


class Recorder(r.Recorder):
    def __init__(self, app):
        super().__init__(str(app.data / "recordings"), app.store, finish_after=30)
        self.app = app

    def open(self, device, session, started_at_ms, kind="summary", trigger=None, parent=None):
        timer = self.pending.pop(session, None)
        if timer: timer.cancel()
        if session in self.open_sessions: return self.open_sessions[session]["path"]
        deleted = self.store.is_deleted(session) or self.store.is_audio_expired(session)
        if not deleted:
            entry = self.store.get(session)
            if entry: self.store.reopen(session)
            else:
                created = e.new_entry(session, device, kind, trigger, parent, started_at_ms)
                created['inference_permissions'] = recording_permissions(self.app.config, started_at_ms)
                self.store.create(created)
            self.app.engine.open(session)
        path = "vault:" + session
        self.open_sessions[session] = {"path": path, "parent": parent, "last_at": None, "deleted": deleted}
        return path

    def adopt(self, id):
        # Durable HTTP uploads resume from offsets and their explicit final
        # marker. ingest_principal is also present in pre-fix HTTP catalogs.
        if self.store.get(id).get('ingest_principal') in ('owner', 'collector'):
            return
        self.open_sessions[id] = {"path": "vault:"+id, "parent": None, "last_at": None, "deleted": False}
        self.dropped(id)

    def finish(self, session, reason):
        timer = self.pending.pop(session, None)
        if timer: timer.cancel()
        item = self.open_sessions.pop(session, None)
        if not item or item["deleted"] or self.store.is_deleted(session): return
        journal = self.app.vault.journal(session)
        interrupted = reason in ("not resumed","receiver stopped")
        if not journal.finalized and not interrupted: journal.append(journal.next_offset, [], True)
        self.store.update(session, status="queued" if journal.next_offset else "done", ended_at=item["last_at"] or e.now_ms(),
                          audio={"bytes": journal.next_offset, "mime": "audio/aac"}, interrupted=interrupted,
                          durable_offset=journal.next_offset,durable_finalized=journal.finalized)
        if journal.next_offset: self.app._queue_final(session)


class Stream(r.Stream):
    def __init__(self, app):
        super().__init__(app.rec, "local phone")
        self.app = app

    def _switch(self): self.f = None

    def session_start(self, msg):
        validate_session(msg)
        return super().session_start(msg)

    def audio(self, data):
        if len(data) <= r.AUDIO_HEADER.size or not self.current(): return
        id = self.current()
        if self.app.store.is_deleted(id) or self.app.store.is_audio_expired(id): return
        seq, captured = r.AUDIO_HEADER.unpack_from(data)
        raw = data[r.AUDIO_HEADER.size:]
        journal = self.app.vault.journal(id)
        frame = {"seq":seq,"captured_at_ms":captured,"data":base64.b64encode(raw).decode()}
        journal.append(journal.next_offset, [frame])
        self.rec.touch(id, captured)
        self.app.engine.audio(id, raw, seq)
        self.frames += 1
        live = self.app.engine.live.get(id)
        if hasattr(live, "counter"): self.gaps = live.counter.gap_events


def validate_session(msg):
    id = msg.get("id", msg.get("session")); parent = msg.get("parent")
    if not isinstance(id,str) or not r.ID.fullmatch(id) or (parent and (not isinstance(parent,str) or not r.ID.fullmatch(parent))):
        raise ValueError("Invalid session identity")
    timestamp = msg.get("started_at",0)
    if isinstance(timestamp,bool) or not isinstance(timestamp,(int,float)) or not 0 <= timestamp <= 4102444800000:
        raise ValueError("Invalid recording time")


def correction_segments(segments, duration):
    if not isinstance(segments, list) or len(segments) > 10000:
        raise ValueError("Invalid segments")
    normalized = []
    for segment in segments:
        if not isinstance(segment, dict) or not isinstance(segment.get('text'), str) or len(segment['text']) > 10000:
            raise ValueError("Invalid segment")
        times = []
        for field in ('start', 'end'):
            value = segment.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                raise ValueError("Invalid segment time")
            try: value = float(value)
            except (ValueError, OverflowError): raise ValueError("Invalid segment time") from None
            if not math.isfinite(value): raise ValueError("Invalid segment time")
            times.append(value)
        if not 0 <= times[0] <= times[1] <= duration + 5:
            raise ValueError("Invalid segment time")
        clean = dict(start=times[0], end=times[1], text=segment['text'])
        # Legacy diarization uses an optional string label, or None.
        if 'speaker' in segment:
            speaker = segment['speaker']
            if speaker is not None and (not isinstance(speaker, str) or len(speaker) > 100):
                raise ValueError("Invalid speaker")
            clean['speaker'] = speaker
        normalized.append(clean)
    return normalized


class App:
    def __init__(self, config, data, engine_factory=Engine):
        self.config, self.data = config, Path(data)
        from .build_identity import source_identity
        self.build_identity = source_identity()
        self.transport = ListenerPolicy.from_config(config)
        self.public_origin = self.transport.public_origin
        if config.get("recovery_mode"):
            raise VaultLocked("Recovery mode: re-establish local configuration before starting workers or sessions")
        self.cookie_name=config.get('browser_cookie_name','freebee_session')
        if not isinstance(self.cookie_name,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,63}',self.cookie_name):raise ValueError('Invalid browser cookie namespace')
        self.data.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.loop = asyncio.get_running_loop()
        self.events = deque(maxlen=300)
        self._derived_pending = set()
        self.serial = 0
        self.instance_id = str(uuid.uuid4())
        self.clients = set()
        self.connections = set()
        self.client_roles = {}
        self.collector_sessions = set()
        self.stop_event = asyncio.Event()
        self.vault = Vault(self.data / "vault", config.get("_vault_key"))
        from .history_migration import pending as history_pending
        if history_pending(self.vault):
            raise VaultLocked("History enrollment required: stop the receiver, verify a checkpoint, then run freebee vault enroll-history with explicit paths")
        self.preferences=self.vault.read_json('preferences',{})
        if self.preferences.get('caption_chunk_seconds') in (4,6):self.config['caption_chunk_seconds']=self.preferences['caption_chunk_seconds']
        if legacy_inventory(self.data):
            raise VaultLocked("Legacy application files require verified migration before opening")
        self.index = Index(self.data / "search.sqlite3", vault=self.vault)
        self.store = Store(str(self.data / "recordings"), self.vault, on_change=self.changed)
        unfinished = self.store.load(recent_s=30)
        # Validate a configured reader registry before starting worker threads.
        # Port zero has no credential origin yet and is initialized after bind.
        self.native_readers = (NativeReaders(self.vault,self.store,None,base_url=self.public_origin)
                               if self.transport.local_port else None)
        self.shares = Shares(self.vault, self.store)
        self.integrations = Integrations(self.vault,self.store,base_url=self.public_origin)
        self.episodes = EpisodeStore(self.vault, self.store)
        self.recall = RecallService(self.vault,self.store,self.episodes,self.integrations,config,base_url=self.public_origin)
        self.integrations.on_context_deleted = self.recall.purge_context
        self.recall_executor = ThreadPoolExecutor(max_workers=1,thread_name_prefix='bee-recall')
        self._recall_futures = {}
        self.backups = BackupCoordinator(self)
        self.history = HistoryReader(self.store,self.index,self.episodes,self.integrations,self.recall)
        self.native_reviewers = NativeReviewers(self,base_url=self.public_origin) if self.transport.local_port else None
        for id in {v['receipt'].get('recording_id') for v in self.integrations.data['operations'].values()} | {v.get('recording_id') for v in self.integrations.data['contexts'].values()} | {v.get('recording_id') for v in self.integrations.data['previews'].values()}:
            if id:self.integrations.source_changed(id)
        self.tickets = {}
        self.retention_previews = {}
        self.health = HealthStore() if HealthStore else None
        self.engine = engine_factory(self.store, self.index, self.emit, config)
        self.playback = getattr(self.engine,"playback",None) or PlaybackCache(self.store)
        if self.native_readers is not None:
            self.native_readers.playback = self.playback
        self._final_jobs = {}
        self.rec = Recorder(self)
        # A final journal append can commit before the queued catalog checkpoint.
        # The pre-append flag makes even an older partial "done" entry recoverable.
        for id, entry in list(self.store.entries.items()):
            if entry.get('ingest_final_pending') and self.vault.journal(id).finalized:
                self._commit_ingest_final(id, self.vault.journal(id))
        self.index.reconcile(list(self.store.entries.values()))
        for grant in list(self.shares.grants.values()):
            for id in list(grant["recording_ids"]):self.shares.source_changed(id)
        if self.native_readers is not None:
            for id in {id for grant in self.native_readers.readers.values() for id in grant['recordings']}:
                self.native_readers.source_changed(id)
        if self.native_reviewers is not None:
            for id in {id for grant in self.native_reviewers.reviewers.values() for id in grant['recordings']}:
                self.native_reviewers.source_changed(id)
        for id in unfinished:
            self.rec.adopt(id)
        for id in list(self.store.queue):
            self._queue_final(id)

    def initialize_native_readers(self):
        """Only a bound origin can issue credentials; corruption never resets authority."""
        if not self.transport.local_port:
            return
        readers = NativeReaders(self.vault, self.store, self.playback, base_url=self.public_origin)
        for id in {id for grant in readers.readers.values() for id in grant['recordings']}:
            readers.source_changed(id)
        self.native_readers = readers
        reviewers = NativeReviewers(self,base_url=self.public_origin)
        for id in {id for grant in reviewers.reviewers.values() for id in grant['recordings']}:
            reviewers.source_changed(id)
        self.native_reviewers = reviewers

    def bind_local_port(self, port):
        """Complete port=0 startup before exposing enrollment or source links."""
        from dataclasses import replace
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError('Choose an actual bound receiver port')
        self.native_readers = None
        self.native_reviewers = None
        self.config['port'] = port
        self.transport = replace(self.transport, local_port=port)
        self.public_origin = self.transport.public_origin
        self.integrations.base_url = self.public_origin
        self.recall.base_url = self.public_origin
        self.initialize_native_readers()

    def _queue_final(self, id):
        generation = self.store.gen.get(id)
        if generation is None or self._final_jobs.get(id) == generation:
            return
        # Record success only after submission: a synchronous executor failure
        # remains retryable, and persisted queued status recovers on restart.
        self.engine.finish(id, "vault:" + id)
        self._final_jobs[id] = generation

    def _commit_ingest_final(self, id, journal):
        timer = self.rec.pending.pop(id, None)
        if timer: timer.cancel()
        self.rec.open_sessions.pop(id, None)
        entry = self.store.get(id)
        end_reason = entry.get('ingest_final_reason') if entry.get('trigger') == 'wake_word' else None
        capture = dict(entry.get('capture') or {})
        if end_reason is not None:
            capture.update(end_reason=end_reason, incomplete=end_reason in _WAKE_INTERRUPTED)
        self.store.update(id, durable_offset=journal.next_offset, durable_finalized=True,
                          ingest_final_pending=False, status="queued" if journal.next_offset else "done",
                          ended_at=e.now_ms(), audio={"bytes": journal.next_offset, "mime": "audio/aac"},
                          interrupted=end_reason in _WAKE_INTERRUPTED, error=None,
                          **({'capture':capture} if capture else {}))

    def emit(self, event):
        def append():
            if event.get('generation') is not None and self.store.gen.get(event.get('id'))!=event['generation']:return
            if event.get("id") and self.store.is_deleted(event["id"]) and event.get("type") != "entry_changed":
                return
            self.serial += 1
            self.events.append(dict(event, cursor=self.serial))
        self.loop.call_soon_threadsafe(append)

    def reconcile_source(self, id):
        """Try every derived purge; the catalog remains authoritative on failure."""
        with self.store.lock:
            full=self.store.get(id)
            errors=[]
            callbacks=[lambda:self.index.sync(full or {'id':id,'status':'deleted'})]
            if hasattr(self,'playback') and (not full or full.get('audio_expired')):
                callbacks.append(lambda:self.playback.invalidate(id))
            for name in ('shares','native_readers','native_reviewers','integrations','episodes','watch_review','recall'):
                owner=getattr(self,name,None)
                if owner is not None:callbacks.append(lambda owner=owner:owner.source_changed(id))
            for callback in callbacks:
                try:callback()
                except Exception as error:errors.append(error)
            if errors:
                self._derived_pending.add(id)
                raise errors[0]
            self._derived_pending.discard(id)

    def retry_derived(self):
        for id in tuple(self._derived_pending):
            try:self.reconcile_source(id)
            except Exception:pass  # Reads below filter against the authoritative catalog.

    def current_tasks(self, entry_id=None, approved_only=False):
        with self.store.lock:
            self.retry_derived()
            result=[]
            for task in self.index.tasks(entry_id):
                current=self.store.get(task['entry_id'])
                if not current:continue
                task['current_source_revision']=current.get('revision','')
                task['source_changed']=task['source_revision']!=task['current_source_revision']
                task['source_timing_available']=not task['source_changed'] and task.get('source_time_revision')==source_revision(current) and (current.get('transcript') or {}).get('audio_timeline')=='retained-framed-audio'
                if task['source_changed']:
                    task['previously_approved']=task.get('previously_approved',task['approved'])
                    task['approved']=0
                if not approved_only or task['approved']:result.append(task)
            return result

    def current_search(self, query):
        with self.store.lock:
            self.retry_derived()
            return [row for row in self.index.search(query) if (entry:=self.store.get(row['id']))
                    and entry.get('revision')==self.index.indexed_revision(row['id'])]

    def changed(self, light):
        error=None
        try:self.reconcile_source(light['id'])
        except Exception as failure:error=failure
        def notify():
            if light.get("status") == "deleted":
                self.engine.deleted(light["id"])
                self.events = deque((v for v in self.events if v.get("id") != light["id"]), maxlen=300)
            self.emit({"type": "entry_changed", "id": light["id"], "status": light["status"]})
            for writer in list(self.clients):
                if not writer.is_closing():
                    if self.client_roles.get(writer) == 'collector':
                        if light.get('status') != 'deleted' or light['id'] not in self.collector_sessions:continue
                        payload={'type':'entry','id':light['id'],'status':'deleted'}
                    else:payload={"type":"entry",**light}
                    msg=r.ws_frame(1,json.dumps(payload).encode())
                    writer.write(msg)
        self.loop.call_soon_threadsafe(notify)
        if error:raise error

    def authorized(self, headers):
        if r.authorized(headers, self.config["token"]):
            return True
        try:
            cookie = SimpleCookie(headers.get("cookie", ""))
            value = cookie.get(self.cookie_name)
            return bool(value and hmac.compare_digest(value.value, self.config["browser_cookie"]))
        except Exception:
            return False

    def host_ok(self, headers, listener='local'):
        return self.transport.accepts(headers, listener)

    def route(self, method, target, headers, body, *, listener='local'):
        path = urllib.parse.urlsplit(target).path
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(target).query)
        if not self.host_ok(headers, listener):
            return r.json_response(403, {"error": "Configured origin required"})
        if listener == 'ingress' and not self.transport.remote_route(method, path):
            return r.json_response(403, {"error": "Local interface required"})
        if not self.transport.browser_mutation_ok(headers, method, path, listener):
            return r.json_response(403, {"error": "Exact browser origin required"})
        data = json.loads(body) if body else {}
        if not isinstance(data, dict):
            raise ValueError("Expected an object")
        if method == "GET" and path in ("/freebee/assets/web.css","/freebee/assets/web.js",
                "/freebee/assets/native_reader_web.css","/freebee/assets/native_reader_web.js"):
            name=path.rsplit('/',1)[1]
            mime="text/css; charset=utf-8" if name.endswith(".css") else "text/javascript; charset=utf-8"
            return r.Response(200,Path(__file__).with_name(name).read_bytes(),mime,{"Cache-Control":"no-store"})
        if method == "GET" and path in ("/", "/freebee/", "/freebee"):
            page = Path(__file__).with_name("web.html").read_bytes()
            return r.Response(200, page, "text/html; charset=utf-8", {
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
                "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
        if method == "GET" and path == "/freebee/ready":
            return r.json_response(200, {"ok": True})
        if method == "POST" and path == "/freebee/login":
            ticket = data.get("ticket", "")
            receipt = self.tickets.pop(ticket, None) if isinstance(ticket, str) else None
            if not receipt or receipt[0] < time.monotonic() or receipt[1] != self.transport.origin(listener):
                return r.json_response(401, {"error": "Access denied"})
            return r.Response(200, b'{"ok":true}', headers={"Set-Cookie":
                f"{self.cookie_name}={self.config['browser_cookie']}; Path=/; HttpOnly; SameSite=Strict" + ("; Secure" if listener == "ingress" else ""), "Cache-Control": "no-store"})
        integration_response=route_integrations(self,method,target,headers,body,listener=listener)
        if integration_response is not None:return integration_response
        if self.native_reviewers is None and (path in (REVIEW_OWNER_PREFIX,REVIEW_PREFIX)
                or path.startswith(REVIEW_OWNER_PREFIX+'/') or path.startswith(REVIEW_PREFIX+'/')):
            response=r.json_response(503,{'error':'Native review awaits a valid bound listener','code':'native_review_not_ready'})
            response.headers['Cache-Control']='no-store'
            return response
        review_response=route_native_review(self,method,target,headers,body,listener=listener,review_request=ReviewWorkRequest)
        if review_response is not None:return review_response
        if self.native_readers is None and (path in (OWNER_PREFIX,READ_PREFIX)
                or path.startswith(OWNER_PREFIX+'/') or path.startswith(READ_PREFIX+'/')):
            response = r.json_response(503, {'error':'Native read enrollment awaits a valid bound listener', 'code':'native_not_ready'})
            response.headers['Cache-Control'] = 'no-store'
            return response
        native_response=route_native_readers(self,method,target,headers,body,listener=listener,audio_request=AudioStreamRequest)
        if native_response is not None:return native_response
        if path.startswith("/freebee/share/"):
            try:
                bearer = headers.get("authorization", "")
                grant = self.shares.authenticate(bearer[7:] if bearer.startswith("Bearer ") else "")
                if method != "GET": return r.json_response(405,{"error":"Read-only share"})
                if path == "/freebee/share/search":
                    return r.json_response(200,self.shares.search(grant,query.get("q",[""])[0]))
                if path.startswith("/freebee/share/entries/"):
                    return r.json_response(200,self.shares.get(grant,path.rsplit("/",1)[1]))
                return r.json_response(404,{"error":"Unavailable"})
            except ShareDenied:
                return r.json_response(403,{"error":"Share unavailable or expired"})
        collector_ingest = path == "/freebee/api/ingest" and method == "POST" and bool(self.config.get("collector_token")) and r.authorized(headers,self.config["collector_token"])
        if not self.authorized(headers) and not collector_ingest:
            return r.json_response(401, {"error": "Open this dashboard with freebee open"})
        backup_response=self.backups.route(method,path,data,listener=listener)
        if backup_response is not None:return backup_response
        parts = [p for p in path.split("/") if p]
        if len(parts) in (5,6) and parts[:3]==['freebee','api','entries'] and parts[4]=='history':
            if method != 'GET':return r.json_response(405,{'error':'History is read-only'})
            try:
                if len(parts)==5:
                    return r.json_response(200,{'versions':self.history.list(parts[3]),'baseline_note':'Older overwritten versions before history enrollment are unavailable.'})
                return r.json_response(200,self.history.get(parts[3],parts[5]))
            except KeyError:return r.json_response(404,{'error':'Historical version unavailable'})
        if parts[:3] == ['freebee', 'api', 'episodes']:
            return self.episode_route(method, parts, data)
        if path == "/freebee/api/browser-session" and method == "POST":
            audience = data.get("origin", self.transport.local_origin)
            if not isinstance(audience, str) or audience not in {self.transport.local_origin, self.transport.private_origin}:
                raise ValueError("Choose the configured destination origin")
            self.tickets = {k:v for k,v in self.tickets.items() if v[0] > time.monotonic()}
            if len(self.tickets) >= 64:return r.json_response(429, {"error":"Too many pending tickets"})
            ticket = secrets.token_urlsafe(32); self.tickets[ticket] = (time.monotonic()+60, audience)
            return r.json_response(200,{"ticket":ticket,"expires_in_seconds":60})
        if path == "/freebee/api/privacy" and method == "GET":
            return r.json_response(200,{"vault":{"state":"unlocked","encrypted":True,
                "key_provider":"injected-test" if self.config.get("_vault_key") else "macos-keychain","records":len(self.store.entries)},
                "retention":self.store.retention,"sharing":{"active":sum(g["active"] for g in self.shares.list())},
                "boundaries":{"phone_copies":"separate","exports":"outside_vault","research_artifacts":"separate"},"legacy_files":len(legacy_inventory(self.data))})
        if path == "/freebee/api/privacy/retention" and method == "PUT":
            return r.json_response(200,self.store.set_retention(data.get("days"),data.get("audio_days")))
        if path == "/freebee/api/privacy/retention/preview" and method == "POST":
            plan=self.store.expiration_plan();self.retention_previews[plan["preview_digest"]]=(time.monotonic()+60,plan)
            return r.json_response(200,{k:v for k,v in dict(plan,expires_in_seconds=60).items() if k not in ("sources","retention")})
        if path == "/freebee/api/privacy/retention/apply" and method == "POST":
            expires,plan=self.retention_previews.pop(data.get("preview_digest"),(0,None))
            if plan is None or expires < time.monotonic():raise ValueError("Preview retention changes first")
            result=self.store.apply_expiration(plan)
            for id in result['deleted'] + result['audio_removed']:self.playback.invalidate(id)
            # Also retry a prior purge whose source tombstone already committed.
            for id in set(result['deleted']) | set(result['audio_removed']) | set(self._derived_pending):
                self.reconcile_source(id)
            return r.json_response(200,result)
        if path == "/freebee/api/shares/preview" and method == "POST":
            return r.json_response(200,self.shares.preview(data.get("recording_ids"),data.get("fields",["title","summary"]),data.get("max_characters",8000),data.get("segment_indexes")))
        if path == "/freebee/api/shares":
            if method == "GET": return r.json_response(200,{"shares":self.shares.list()})
            if method == "POST": return r.json_response(200,self.shares.create(data))
        if path.startswith("/freebee/api/shares/") and method == "DELETE":
            self.shares.revoke(parts[-1]); return r.json_response(200,{"revoked":True})
        if path == "/freebee/api/ingest" and method == "POST":
            response=self.ingest(data,principal='collector' if collector_ingest else 'owner')
            if collector_ingest and response.status==200:
                result=json.loads(response.body);id=data['session']['id']
                if result.get('deleted') or result.get('finalized'):self.collector_sessions.discard(id)
                else:self.collector_sessions.add(id)
            return response
        if len(parts)==4 and parts[:2]==['api','entries'] and parts[3]=='playback.wav' and method in ('GET','HEAD'):
            id=parts[2]
            if not self.store.get(id) or self.store.is_audio_expired(id):return r.json_response(404,{'error':'Audio unavailable'})
            def authorize():
                if not self.authorized(headers):raise PermissionError('Owner access changed')
            playback_generation=self.store.gen.get(id)
            def build():
                try:return self.playback.wav_response(id,headers.get('range'),authorize=authorize)
                except UndecodableAudio as exc:
                    with self.store.lock:
                        if self.store.get(id):self.store.update(id,gen=playback_generation,capture=dict(self.store.get(id).get('capture') or {},**exc.info),notify=True)
                    raise
            return AudioStreamRequest(build)
        if len(parts)==4 and parts[:2]==["api","entries"] and parts[3]=="audio" and method in ("GET","HEAD"):
            if not self.store.get(parts[2]): return r.json_response(404,{"error":"No recording"})
            return self.audio_response(parts[2],headers.get("range"))
        if path == "/freebee/api/status" and method == "GET":
            inference = inference_description(self.config)
            return r.json_response(200, {"build":self.build_identity, "interface":listener, "public_origin":self.public_origin, "model_ready": self.engine.ready, "worker_state": getattr(self.engine,'state','ready' if self.engine.ready else 'loading'), "phone_connections": sum(self.client_roles.get(w)=='collector' for w in self.clients),
                "recording_sessions": list(self.engine.live), "speech_model": inference['speech']['requested_model'],
                "summary_model": inference['summary']['requested_model'], "inference": inference,
                "caption_chunk_seconds": self.config.get("caption_chunk_seconds", 4),
                "backup":self.backups.public_status(),"recall":self.recall.quality(),"health":self.health.snapshot() if self.health else None,"vault":{"state":"unlocked","encrypted":True}})
        if path == '/freebee/api/preferences':
            if method == 'PUT':
                seconds=data.get('caption_chunk_seconds')
                if type(seconds) is not int or seconds not in (4,6):raise ValueError('Choose four or six seconds')
                self.preferences={'caption_chunk_seconds':seconds}
                self.vault.write_json('preferences',self.preferences)
                self.config.update(self.preferences)
            if method in ('GET','PUT'):return r.json_response(200,{'caption_chunk_seconds':self.config.get('caption_chunk_seconds',4)})
        if path == "/freebee/api/import" and method == "POST":
            name = data.get("file", "")
            if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9-]{1,64}\.aac", name):
                raise ValueError("Invalid import")
            source = self.data / "inbox" / name
            id = self.import_file(source)
            source.unlink()
            return r.json_response(202, {"id": id, "status": "queued"})
        if path == "/freebee/api/events" and method == "GET":
            after = int(query.get("after", [0])[0])
            reset=query.get('instance',[''])[0] != self.instance_id or after>self.serial
            if reset:after=0
            return r.json_response(200, {"events": [v for v in self.events if v["cursor"] > after], "cursor": self.serial,
                'instance_id':self.instance_id,'reset':reset})
        if path == "/freebee/api/search" and method == "GET":
            return r.json_response(200, {"results": self.current_search(query.get("q", [""])[0])})
        if path == "/freebee/api/tasks" and method == "GET":
            return r.json_response(200, {"tasks": self.current_tasks(query.get("entry", [None])[0])})
        if len(parts) == 4 and parts[:3] == ["freebee", "api", "tasks"] and method == "PATCH":
            with self.store.lock:
                task=self.index.task_record(parts[3])
                entry=self.store.get(task['entry_id']) if task else None
                if not entry:return r.json_response(404,{'error':'Task source unavailable'})
                if 'dismissed' in data:
                    self.index.dismiss(parts[3],data['dismissed'])
                else:
                    if not isinstance(data.get('source_revision'),str) or data['source_revision']!=entry.get('revision'):
                        return r.json_response(409,{'error':'Review the current source before changing this task'})
                    self.index.sync(entry)
                    self.index.review(parts[3],data.get('text',''),data.get('approved'),data.get('due'),data['source_revision'])
            return r.json_response(200, {"ok": True})
        if len(parts) == 5 and parts[:3] == ["freebee", "api", "entries"]:
            id, action = parts[3:]
            entry = self.store.get(id)
            if not entry:
                return r.json_response(404, {"error": "No recording"})
            if action == "correct" and method == "POST":
                with self.store.lock:
                    entry = self.store.get(id)
                    if not entry:return r.json_response(404,{"error":"No recording"})
                    if not isinstance(data.get("revision"),str) or data["revision"] != entry.get("revision"):
                        return r.json_response(409,{"error":"The recording changed. Load its current version before saving corrections."})
                    if entry["status"] == "recording":return r.json_response(409,{"error":"Finish the recording before correcting its transcript."})
                    segs = correction_segments(data.get("segments"), entry.get("duration_s") or 0)
                    # An older inference job must not replace an owner's correction.
                    self.store.gen[id] = self.store.gen.get(id,0) + 1
                    timeline={k:entry.get('transcript',{}).get(k) for k in ('audio_timeline','decoder_version') if entry.get('transcript',{}).get(k)}
                    self.store.update(id, transcript={"language": "edited", "segments": segs, **timeline}, status="done", summary_stale=True, notify=True)
                return r.json_response(200, {"ok": True})
            if action == "summarize" and method == "POST":
                self.engine.notes.submit(self.engine.summarize, id, self.store.gen.get(id))
                return r.json_response(202, {"ok": True})
            if action == "note.md" and method == "GET":
                return r.Response(200, markdown(self.store.get(id), self.current_tasks(id)).encode(), "text/markdown; charset=utf-8", {"Content-Disposition": 'attachment; filename="freebee-note.md"'})
        if path.startswith("/freebee/export/") and method == "GET":
            tasks = self.current_tasks(approved_only=True)
            if path.endswith("tasks.json"):
                payload, mime = json.dumps(tasks, indent=2), "application/json"
            elif path.endswith("tasks.ics"):
                payload, mime = calendar(tasks), "text/calendar"
            elif path.endswith("tasks.md"):
                payload, mime = "# Reviewed FreeBee tasks\n\n" + "\n".join(f"- [ ] {t['text']} (source {t['entry_id']}; {task_source_time(t)})" for t in tasks), "text/markdown"
            else:
                return r.json_response(404, {"error": "No export"})
            return r.Response(200, payload.encode(), mime, {"Content-Disposition": f'attachment; filename="{Path(path).name}"'})
        if path == '/freebee/api/delivery/retry' and method == 'POST':
            writer = self.health.active_client if self.health else None
            if writer is None or writer.is_closing():return r.json_response(503,{'error':'Collector unavailable'})
            try:receipt = self.health.request_retry(str(uuid.uuid4()),data.get('session_id'),data.get('conflict_id'))
            except ValueError:return r.json_response(409,{'error':'Refresh the current delivery conflict before retrying'})
            message = dict(receipt, type='delivery_retry');message.pop('state')
            writer.write(r.ws_frame(1,json.dumps(message).encode()))
            return r.json_response(202,receipt)
        if path == "/freebee/api/phone" and method == "POST":
            action = data.get("action")
            if action not in ("connect","stop","record","mute","arm_wake","disarm_wake"): raise ValueError("Invalid action")
            writer = self.health.active_client if self.health else None
            if writer is None or writer.is_closing(): return r.json_response(503,{"error":"Collector unavailable"})
            id = str(uuid.uuid4())
            try:receipt = self.health.request_command(id,action)
            except ValueError as exc:return r.json_response(409,{"error":str(exc)})
            writer.write(r.ws_frame(1,json.dumps({"type":"device_command","id":id,"action":action}).encode()))
            return r.json_response(202,dict(receipt,command_id=id))
        if path == "/freebee/api/shutdown" and method == "POST":
            self.stop_event.set()
            return r.json_response(200, {"ok": True})
        if method == "POST" and len(parts) == 4 and parts[:2] == ["api","entries"] and parts[3] == "reprocess" and self.store.is_audio_expired(parts[2]):
            return r.json_response(409,{"error":"audio_expired","message":"Source audio expired; saved notes remain available."})
        if method == 'POST' and len(parts)==4 and parts[:2]==['api','entries'] and parts[3]=='reprocess' and 'revision' in data:
            current=self.store.get(parts[2])
            if not current or data['revision']!=current.get('revision'):return r.json_response(409,{'error':'Recording changed before reprocessing'})
        delegated = dict(headers, authorization="Bearer " + self.config["token"])
        response = r.route(method, target, delegated, self.store, self.config["token"], body, self.rec)
        if method == 'DELETE' and response.status == 200 and len(parts) == 3 and parts[:2] == ['api', 'entries']:
            # The upstream notification callback suppresses errors. Do not report
            # success until every derived owner has durably completed its purge;
            # the existing source tombstone makes a retry idempotent.
            self.reconcile_source(urllib.parse.unquote(parts[2]))
        if method == "POST" and response.status == 202 and len(parts) == 4 and parts[:2] == ["api", "entries"] and parts[3] == "reprocess":
            self._queue_final(parts[2])
        response.headers["Cache-Control"] = "no-store"
        return response

    def episode_route(self, method, parts, data):
        """Owner-only evidence previews, metadata and explicitly reviewed recall."""
        if len(parts) not in (4, 5, 6):
            return r.json_response(404, {'error': 'No episode route'})
        id = parts[3]
        with self.store.lock:
            if not self.store.get(id):
                self.episodes.source_changed(id)
                self.recall.source_changed(id)
                return r.json_response(404, {'error': 'No recording'})
            try:
                if len(parts) == 4:
                    if method == 'GET':return r.json_response(200, self.episodes.get(id))
                    if method == 'PUT':return r.json_response(200, self.episodes.save(id, data))
                if len(parts) == 5 and parts[4] in ('preview','context-preview') and method == 'POST':
                    return r.json_response(200,self.recall.preview(id,data))
                if len(parts) == 5 and parts[4] == 'answers':
                    if method == 'GET':return r.json_response(200,{'jobs':self.recall.list(id),'quality_gate':self.recall.quality()})
                    if method == 'POST':
                        job=self.recall.submit(id,data)
                        pending=self._recall_futures.get(job['id'])
                        if job['state']=='queued' and (pending is None or pending.done()):
                            self._recall_futures={key:future for key,future in self._recall_futures.items() if not future.done()}
                            self._recall_futures[job['id']]=self.recall_executor.submit(self.recall.run,job['id'])
                        return r.json_response(202 if job['state'] in ('queued','running') else 200,job)
                if len(parts) == 6 and parts[4] == 'answers' and method == 'GET':
                    return r.json_response(200,self.recall.get(id,parts[5]))
            except RecallConflict as error:
                return r.json_response(409, {'error': str(error)})
            except PermissionError:
                return r.json_response(409, {'error': 'Source, ranges or context changed. Reload and review before previewing or saving.'})
            except KeyError:
                return r.json_response(404, {'error': 'Selected evidence or answer unavailable'})
            except (ValueError, TypeError):
                return r.json_response(400, {'error': 'Invalid episode or recall request. Check ranges and selected evidence.'})
        return r.json_response(405, {'error': 'Method unavailable'})

    def close_recall(self):
        try:self.recall.close()
        finally:self.recall_executor.shutdown(wait=True,cancel_futures=True)

    async def connection(self, reader, writer, *, listener="local"):
        stream = None
        self.connections.add(writer)
        try:
            method, target, headers = await r.read_request(reader)
            if not self.host_ok(headers, listener):
                await r.send_response(writer, r.json_response(403, {"error": "Local origin required"})); return
            if headers.get("upgrade", "").lower() == "websocket":
                if not (r.authorized(headers,self.config["token"]) or (bool(self.config.get("collector_token")) and r.authorized(headers,self.config["collector_token"]))):
                    await r.send_response(writer, r.json_response(401, {"error": "Access denied"})); return
                await r.ws_accept(writer, headers)
                stream = Stream(self); self.clients.add(writer)
                self.client_roles[writer]='owner' if r.authorized(headers,self.config['token']) else 'collector'
                if self.health and self.client_roles[writer]=='collector': self.health.add_client(writer)
                while True:
                    op, payload = await r.ws_message(reader, writer)
                    if op == 1:
                        msg = json.loads(payload)
                        if not isinstance(msg, dict):
                            raise ValueError("Expected a stream message")
                        if self.health and msg.get("type") in ("device_status","command_receipt","delivery_retry_receipt"):
                            if self.client_roles[writer]=='collector':self.health.consume(writer,msg)
                            continue
                        if self.client_roles[writer]=='collector':
                            if msg.get('type')=='hello':continue
                            raise ValueError('Collector socket is metadata only')
                        handler = {"hello": stream.hello, "session_start": stream.session_start, "session_end": stream.session_end}.get(msg.get("type"))
                        if handler:
                            handler(msg)
                            if msg.get('type')=='session_start' and self.client_roles[writer]=='collector':self.collector_sessions.add(msg.get('session',msg.get('id')))
                    else:
                        if self.client_roles[writer]=='collector':raise ValueError('Collector socket is metadata only')
                        stream.audio(payload)
            else:
                n = int(headers.get("content-length", "0"))
                if not 0 <= n <= (131072 if urllib.parse.urlsplit(target).path == "/freebee/api/ingest" else r.MAX_BODY):
                    response = r.json_response(413, {"error": "Request too large"})
                else:
                    body = await asyncio.wait_for(reader.readexactly(n), 10) if n else b""
                    try:
                        response = self.route(method, target, headers, body, listener=listener)
                    except (ValueError, KeyError, TypeError):
                        response = r.json_response(400, {"error": "Invalid request"})
                    except Exception:
                        response = r.json_response(500, {"error": "Operation failed. Check private diagnostics."})
                if isinstance(response,ReviewWorkRequest):
                    try:review_response=await asyncio.to_thread(response.build)
                    except Exception:
                        review_response=r.json_response(503,{'error':'Review outcome unavailable; reconcile request status before another mutation','code':'native_review_request_incomplete'})
                        review_response.headers['Cache-Control']='no-store'
                    await r.send_response(writer,review_response,head_only=method=='HEAD')
                elif isinstance(response,AudioStreamRequest):
                    try:audio_response=await asyncio.to_thread(response.build)
                    except UndecodableAudio:await r.send_response(writer,r.json_response(422,{'error':'Audio could not be decoded; raw journal retained'}))
                    except (PlaybackUnavailable,PermissionError):await r.send_response(writer,r.json_response(409,{'error':'Audio is unavailable or changed'}))
                    except Exception:await r.send_response(writer,r.json_response(503,{'error':'Playback preparation failed; raw journal retained'}))
                    else:
                        try:
                            if isinstance(audio_response,r.Response):
                                await r.send_response(writer,audio_response,head_only=method=='HEAD')
                            else:await send_audio(writer,audio_response,head_only=method=='HEAD')
                        except Exception:pass  # Close truncated stream; never emit a second HTTP response.
                else:
                    await r.send_response(writer, response, head_only=method == "HEAD")
        except (asyncio.IncompleteReadError, ConnectionError, r.WsClosed, asyncio.TimeoutError, ValueError):
            pass
        finally:
            if stream: stream.close()
            self.clients.discard(writer)
            self.connections.discard(writer)
            self.client_roles.pop(writer,None)
            if self.health: self.health.remove_client(writer)
            writer.close()

    def audio_response(self,id,range_header=None):
        from .audio import complete_bytes
        audio,_ = complete_bytes(self.store.audio_bytes(id))
        size=len(audio)
        if not size:return r.json_response(404,{"error":"Audio unavailable"})
        start=0;end=size-1;status=200;headers={"Accept-Ranges":"bytes","Cache-Control":"no-store"}
        if range_header:
            match=re.fullmatch(r"bytes=(\d*)-(\d*)",range_header)
            if match and any(match.groups()):
                start=int(match[1]) if match[1] else max(0,size-int(match[2]))
                end=min(int(match[2]),size-1) if match[1] and match[2] else size-1
                if start>=size or end<start:return r.Response(416,b"","audio/aac",{"Content-Range":f"bytes */{size}","Cache-Control":"no-store"})
                headers["Content-Range"]=f"bytes {start}-{end}/{size}";status=206
        return r.Response(status,audio[start:end+1],"audio/aac",headers)

    def ingest(self,data,principal='owner'):
        with self.store.lock:return self._ingest(data,principal)

    def _ingest(self,data,principal):
        session=data.get("session");frames=data.get("frames");offset=data.get("offset");final=data.get("final",False)
        if not isinstance(session,dict) or not isinstance(frames,list) or len(frames)>128 or not isinstance(final,bool): raise ValueError("Invalid batch")
        session=dict(session);session.setdefault("kind","summary");session.setdefault("parent",None)
        validate_session(session);id=session["id"]
        if session["kind"] not in ("summary","command"):raise ValueError("Invalid session kind")
        if isinstance(offset,bool) or not isinstance(offset,int) or offset<0:raise ValueError("Invalid offset")
        if self.store.is_deleted(id):return r.json_response(200,{"next_offset":0,"deleted":True,"finalized":True})
        existing=self.store.get(id)
        if principal=='collector':
            if existing and existing.get('ingest_principal')!='collector':return r.json_response(403,{'error':'Upload unavailable'})
            if not existing:
                try:valid_id=str(uuid.UUID(id,version=4))==id and uuid.UUID(id).version==4
                except ValueError:valid_id=False
                if not valid_id:return r.json_response(400,{'error':'Collector uploads require a random session UUID'})
        if self.store.is_audio_expired(id):
            return r.json_response(200,{"next_offset":0,"deleted":True,"finalized":True,"audio_expired":True})
        journal=self.vault.journal(id)
        if existing and any(existing.get(k)!=session.get(k) for k in ('started_at','kind','parent','trigger')):
            return r.json_response(409,{'error':'session_conflict'})
        if data.get("discard") is True:
            if final is not True:raise ValueError("Discard must end a session")
            if existing and journal.finalized:return r.json_response(409,{'error':'recording_finalized','owner_delete_required':True,
                'message':'This recording was already saved. Delete its Mac copy from the owner notebook.'})
            if not existing:
                entry=e.new_entry(id,session.get('device'),session['kind'],session.get('trigger'),session['parent'],session['started_at'])
                entry['ingest_principal']=principal;self.store.create(entry)
            self.store.delete(id)
            return r.json_response(200,{"next_offset":0,"deleted":True,"finalized":True})
        total=0;decoded=[]
        for frame in frames:
            if not isinstance(frame,dict) or set(frame)!={"seq","captured_at_ms","data"}:raise ValueError("Invalid frame")
            if isinstance(frame["seq"],bool) or not isinstance(frame["seq"],int) or not 0<=frame["seq"]<=0xffffffff:raise ValueError("Invalid counter")
            if isinstance(frame["captured_at_ms"],bool) or not isinstance(frame["captured_at_ms"],int) or not 0<=frame["captured_at_ms"]<=4102444800000:raise ValueError("Invalid time")
            raw=base64.b64decode(frame["data"],validate=True)
            if not 1<=len(raw)<=8192:raise ValueError("Invalid frame length")
            total+=len(raw);decoded.append(raw)
        if total>65536:raise ValueError("Batch too large")
        if not existing:
            if offset != 0:return r.json_response(409,{"error":"offset_conflict","next_offset":0})
            entry=e.new_entry(id,session.get("device"),session["kind"],session.get("trigger"),session["parent"],session["started_at"])
            # Owner import is a deliberate selection; delayed collector outbox
            # audio must also have started after the remote profile was enabled.
            permission_time = e.now_ms() if principal == 'owner' and session.get('trigger') == 'import' else session['started_at']
            entry['inference_permissions'] = recording_permissions(self.config, permission_time)
            entry['ingest_principal']=principal;self.store.create(entry)
        entry = self.store.get(id)
        wake_final = final and session.get('trigger') == 'wake_word'
        raw_reason = data.get('reason')
        end_reason = raw_reason if isinstance(raw_reason,str) and raw_reason in _WAKE_INTERRUPTED | _WAKE_NORMAL_END else None
        if wake_final and 'ingest_final_reason' in entry and entry['ingest_final_reason'] != end_reason:
            return r.json_response(409,{'error':'session_conflict'})
        if final and not journal.finalized and offset == journal.next_offset:
            # Invalidate any legacy partial work before making the final append.
            # Persist intent first so a crash after the append cannot strand a
            # previously completed partial entry outside the restart queue.
            if not entry.get('ingest_final_pending'):
                self.store.gen[id] = self.store.gen.get(id, 0) + 1
            # update() mutates RAM before saving; a previous failed catalog write
            # can leave this flag set without durable intent. Always save again.
            # Bind content-free completion evidence before the final journal
            # append. Restart can recover it without changing frozen audio/ACKs.
            self.store.update(id, ingest_final_pending=True, status="recording",
                              **({'ingest_final_reason':end_reason} if wake_final else {}))
        try:
            if not frames and not final:
                if offset!=journal.next_offset:raise ValueError("offset_conflict")
                new=False
            else:new=journal.append(offset,frames,final)
        except ValueError:return r.json_response(409,{"error":"offset_conflict","next_offset":journal.next_offset})
        entry = self.store.get(id)
        if final and (entry.get('ingest_final_pending') or entry['status'] == 'recording'):
            self._commit_ingest_final(id, journal)
        else:
            self.store.update(id,durable_offset=journal.next_offset,durable_finalized=journal.finalized)
        if new:
            for frame,raw in zip(frames,decoded):self.engine.audio(id,raw,frame["seq"])
        if final and journal.next_offset and self.store.get(id)['status'] == 'queued':
            self._queue_final(id)
        return r.json_response(200,{"next_offset":offset+total,"deleted":False,"finalized":bool(final and journal.finalized)})

    def import_file(self,path):
        id=str(uuid.uuid4());raw=Path(path).read_bytes();journal=self.vault.journal(id)
        offset=0
        for start in range(0,len(raw),65536):
            chunk=raw[start:start+65536]
            journal.append(offset,[{"seq":0,"captured_at_ms":0,"data":base64.b64encode(chunk).decode()}]);offset+=len(chunk)
        journal.append(offset,[],True)
        entry=e.new_entry(id,None,trigger="import",started_at=e.now_ms());entry["status"]="queued"
        entry['inference_permissions'] = recording_permissions(self.config, entry['started_at'])
        entry.update(durable_offset=len(raw),durable_finalized=True,ingest_principal='owner')
        self.store.create(entry)
        self._queue_final(id)
        return id


async def serve(config, data):
    from .lifecycle import ReceiverLease
    with ReceiverLease(data):
        app = App(config, data)
        servers = []
        try:
            servers.append(await asyncio.start_server(app.connection, "127.0.0.1", config["port"]))
            if config["port"] == 0:
                app.bind_local_port(servers[0].sockets[0].getsockname()[1])
            if app.transport.ingress_port:
                from functools import partial
                servers.append(await asyncio.start_server(partial(app.connection, listener="ingress"), "127.0.0.1", app.transport.ingress_port))
            await app.stop_event.wait()
        finally:
            # Python 3.13 wait_closed waits for accepted transports. Close them
            # before waiting, otherwise a healthy phone keeps the old process alive.
            for server in servers:server.close()
            writers=list(app.connections)
            for writer in writers:writer.close()
            if writers:
                try:await asyncio.wait_for(asyncio.gather(*(writer.wait_closed() for writer in writers),return_exceptions=True),5)
                except asyncio.TimeoutError:
                    for writer in writers:writer.transport.abort()
            try:
                for id in list(app.rec.open_sessions):app.rec.finish(id,"receiver stopped")
            finally:
                # Keep the library lease until every worker has stopped, including
                # when a different owner's final metadata commit fails.
                try:await asyncio.to_thread(app.backups.close)
                finally:
                    try:await asyncio.to_thread(app.close_recall)
                    finally:
                        try:await asyncio.to_thread(app.engine.close)
                        finally:
                            for server in servers:await server.wait_closed()
