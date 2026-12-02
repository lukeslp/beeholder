"use strict";
const $ = (id) => document.getElementById(id);
const consoleHeader = document.querySelector(".console-head");
function updateScrollInset() {
  const height =
    getComputedStyle(consoleHeader).position === "sticky"
      ? consoleHeader.getBoundingClientRect().height
      : 0;
  document.documentElement.style.setProperty("--console-height", height + "px");
}
updateScrollInset();
if (typeof ResizeObserver !== "undefined")
  new ResizeObserver(updateScrollInset).observe(consoleHeader);
window.addEventListener("resize", updateScrollInset);
const demo = new URLSearchParams(location.search).has("demo");
const state = {
  page: "notebook",
  cursor: 0,
  instance: null,
  updatesPaused: false,
  listRequest: 0,
  listMode: "sessions",
  reviewTasks: [],
  reviewReturn: null,
  taskRequest: 0,
  historyRequest: 0,
  historyVersionRequest: 0,
  taskMutationRequest: 0,
  editorGeneration: 0,
  transcriptEditVersion: 0,
  correctionRequest: 0,
  selected: null,
  sourceTime: 0,
  bookmarkRequest: 0,
  entry: null,
  entries: [],
  tasks: [],
  editing: false,
  dirty: false,
  selecting: false,
  selection: new Set(),
  query: "",
  live: [],
  liveId: null,
  health: null,
  status: null,
  noteRequest: 0,
  taskEditing: null,
  taskDirty: false,
  episodeDocument: null,
  episodeContexts: [],
  episodeEditing: null,
  episodeDirty: false,
  episodeRequest: 0,
  episodePreviewRequest: 0,
  recallPreview: null,
  recallDrafts: {},
  recallInputRecord: null,
  recallJobs: [],
  recallJobsRequest: 0,
  recallAnswerRequest: 0,
  recallRequestBusy: new Set(),
  recallRequests: null,
  recallExpiryTimer: null,
  wantLive: false,
  workerError: false,
  preferencePending: false,
  commandNoticeId: null,
  retention: null,
  liveSessions: new Map(),
  preview: null,
  previewRequest: null,
  expiry: null,
  watchPreview: null,
  watchReviewSerial: 0,
  watchBusy: false,
  watchDisposition: null,
  watchOrigin: null,
  pollStarted: false,
  deliverySignature: null,
};
const synthetic = {
  id: "garden-note",
  title: "Plan a garden visit",
  status: "done",
  started_at: 1793466000000,
  duration_s: 12,
  revision: "synthetic-r1",
  summary:
    "A visit to the community garden on Saturday, with seed packets to bring.",
  transcript: {
    segments: [
      {
        start: 0,
        end: 6,
        text: "Let us visit the community garden on Saturday.",
      },
      { start: 6, end: 12, text: "Remind me to bring the seed packets." },
    ],
  },
};
if (demo && new URLSearchParams(location.search).get("fixture") === "long") {
  synthetic.title = "Long synthetic session";
  synthetic.duration_s = 600;
  const lines = synthetic.transcript.segments.map((segment) => segment.text);
  synthetic.transcript.segments = Array.from({ length: 100 }, (_, index) => ({
    start: index * 6,
    end: (index + 1) * 6,
    text: `Line ${index + 1}. ${lines[index % lines.length]}`,
  }));
}
let demoCaptionTiming = 4,
  demoCommand = null,
  demoRetention = { days: null, audio_days: null },
  demoState = "muted",
  demoBookmarks = [],
  demoShares = [],
  demoTasks = [
    {
      id: "garden-task",
      entry_id: "garden-note",
      text: "Bring the seed packets",
      source_start: 6,
      source_revision: synthetic.revision,
      current_source_revision: synthetic.revision,
      approved: 0,
      due: null,
    },
  ],
  demoCounter = 0;
let demoEpisodes = {
  recording_id: synthetic.id,
  source_revision: synthetic.revision,
  stored_source_revision: synthetic.revision,
  revision: "synthetic-episodes-1",
  trip_label: "Garden planning",
  stale: false,
  episodes: [{ id: "synthetic-garden-range", start_s: 0, end_s: 12, label: "Garden visit", purpose: "Plan Saturday", companions: "" }],
};
const time = (n) =>
  `${Math.floor(Math.max(0, n) / 60)}:${String(Math.floor(Math.max(0, n) % 60)).padStart(2, "0")}`;
const epoch = (n) =>
  typeof n === "string" ? Date.parse(n) : n < 1e12 ? n * 1000 : n;
const date = (n) =>
  new Date(epoch(n)).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
const bytes = (value) => {
  if (value == null) return "?";
  let n = value,
    i = 0;
  const units = ["B", "KiB", "MiB", "GiB"];
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i++;
  }
  return `${i ? n.toFixed(1) : n} ${units[i]}`;
};
const listDate = (value) =>
  new Date(epoch(value)).toLocaleString(undefined, {
    month: "2-digit",
    day: "2-digit",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
const text = (id, value) => {
  if ($(id).textContent !== value) $(id).textContent = value;
};
function element(tag, content, className) {
  const e = document.createElement(tag);
  if (content != null) e.textContent = content;
  if (className) e.className = className;
  return e;
}
function button(label, action, className) {
  const e = element("button", label, className);
  e.type = "button";
  e.onclick = action;
  return e;
}
function notice(message) {
  text("notice", message);
}
function failure(error) {
  const message =
    error?.message ||
    "This action could not finish. Check the connection and try again.";
  const dialog = document.querySelector("dialog[open]");
  if (dialog) {
    let alert = dialog.querySelector(".dialog-error");
    if (!alert) {
      alert = element("p", null, "dialog-error error");
      alert.setAttribute("role", "alert");
      alert.tabIndex = -1;
      dialog.prepend(alert);
    }
    alert.textContent = message;
    alert.focus();
  } else {
    text("errorMessage", message);
    $("error").hidden = false;
  }
}
function clearError() {
  $("error").hidden = true;
  for (const e of document.querySelectorAll(".dialog-error")) e.remove();
}
const hasDraft = () => state.editing || state.taskEditing !== null || Boolean(state.episodeEditing);
const hasUnsaved = () => state.dirty || state.taskDirty || state.episodeDirty;
function announce(message) {
  if ($("announcer").textContent !== message)
    $("announcer").textContent = message;
}
// A running predecessor can still serve newer static files while its routes stay old.
// Missing optional setup code must never prevent ordinary capture/review controls.
function mountNativeAccess(options) {
  if (typeof window.BeeholderNativeReaders?.mount === "function")
    return window.BeeholderNativeReaders.mount(options);
  const message = "Native phone access setup is unavailable. Reload to try again.";
  if (options.root) options.root.textContent = message;
  return Object.freeze({
    refresh: async () => {},
    sourcesChanged: () => {},
    open: () => { options.notice?.(message); return false; },
  });
}
const nativeReaders = mountNativeAccess({
  root: $("nativeReaders"), api,
  getRecordings: () => state.entries,
  hasDraft, notice, downloadFile,
  idPrefix: "beeholder-reader",
});
const nativeReviewers = mountNativeAccess({
  root: $("nativeReviewers"), api, mode: "reviewer",
  getRecordings: () => state.entries,
  hasDraft, notice, downloadFile,
  idPrefix: "beeholder-reviewer",
});
async function api(path, method = "GET", body) {
  if (demo) return demoApi(path, method, body);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
      signal: controller.signal,
    });
    let payload;
    try {
      payload = await response.json();
    } catch (error) {
      if (error.name === "AbortError") throw error;
      throw new Error(
        "The receiver returned an incomplete response. Try again.",
      );
    }
    if (!response.ok) {
      const error = new Error(
        response.status === 401
          ? "Open the private dashboard again with freebee open."
          : payload.error || "This action could not finish. Try again.",
      );
      error.status = response.status;
      throw error;
    }
    return payload;
  } catch (error) {
    if (error.name === "AbortError")
      throw new Error(
        "The receiver did not reply in time. Check the connection and try again.",
      );
    throw error;
  } finally {
    clearTimeout(timer);
  }
}
function demoHealth() {
  const unknown = demoState === "unknown",
    pending = ["waiting", "record-pending"].includes(demoState),
    bad = demoState === "unconfirmed",
    recording = ["recording", "offline"].includes(demoState);
  return {
    caption_chunk_seconds: demoCaptionTiming,
    model_ready: true,
    phone_connections: unknown ? 0 : 1,
    recording_sessions: recording ? ["live-garden"] : [],
    health: {
      phone: {
        connected: !unknown,
        fresh: !unknown,
        command_confirmation: unknown ? null : "settled_write_ack",
        command_ack_tracking: unknown ? null : "independent_state_write",
      },
      bee: {
        state: unknown ? "unknown" : "connected",
        reported_state: recording ? "STREAMING" : "MUTED",
        capture:
          unknown || pending || bad
            ? "unknown"
            : recording
              ? "recording"
              : "muted",
        known: !unknown && !pending && !bad,
        ack_age_ms: unknown ? 125000 : 1200,
        generation: 1,
      },
      storage: {
        state: unknown ? "unknown" : "ready",
        encrypted: true,
        queued_bytes: demoState === "offline" ? 19384 : 0,
        queued_sessions: demoState === "offline" ? 1 : 0,
      },
      delivery: {
        state: demoState === "offline" ? "waiting" : "connected",
        acknowledged_bytes: 28000,
      },
      command:
        demoCommand ||
        (pending
          ? {
              id: "pending",
              action: demoState === "record-pending" ? "record" : "mute",
              state: "requested",
            }
          : bad
            ? { id: "failed", action: "mute", state: "failed" }
            : null),
    },
  };
}
async function demoApi(path, method, body) {
  if (path.startsWith("/freebee/api/episodes/")) {
    if (path.endsWith("/answers")) {
      if (method !== "GET") throw new Error("Generated answers are disabled in the synthetic preview.");
      return { jobs: [] };
    }
    if (path.endsWith("/preview")) {
      const ranges = demoEpisodes.episodes.filter(row => body.episode_ids.includes(row.id));
      const transcript = synthetic.transcript.segments.flatMap((row, index) =>
        !ranges.length || ranges.some(range => range.start_s <= row.start && row.end <= range.end_s)
          ? [{id:"S"+index, text:row.text, start_s:row.start, end_s:row.end}] : []);
      const labels = body.include_labels ? [
        ...(demoEpisodes.trip_label ? [{id:"L:trip",trip_label:demoEpisodes.trip_label,origin:"user-assertion"}] : []),
        ...ranges.map(row => ({...row,id:"L:"+row.id,origin:"user-assertion"})),
      ] : [];
      const evidence = {question:body.question,recording:{id:synthetic.id,timing_available:true},transcript,labels,observations:[]};
      return {messages:[{role:"system",content:"Synthetic preview only; no inference."},{role:"user",content:JSON.stringify(evidence)}],
        manifest:{recording_id:synthetic.id,source_revision:synthetic.revision,segments:transcript.map(row=>({id:row.id})),labels,contexts:[]},
        coverage:{scope:ranges.length ? "selected-ranges" : "whole-session",included_segments:transcript.length,eligible_segments:transcript.length,contexts:[]},
        omissions:{},profile:{model:"Synthetic preview",remote:false},question:body.question,
        generated_answers_enabled:false,quality_gate:{enabled:false,reason:"quote-first-quality-gate-disabled"}};
    }
    if (method === "PUT") {
      if (body.expected_revision !== demoEpisodes.revision || body.source_revision !== synthetic.revision)
        throw new Error("Ranges or source changed. Reload before saving.");
      demoEpisodes = { ...demoEpisodes, trip_label: body.trip_label, episodes: structuredClone(body.episodes), revision: "synthetic-episodes-" + ++demoCounter, source_revision: synthetic.revision, stored_source_revision: synthetic.revision, stale: false };
    }
    return structuredClone({ ...demoEpisodes, source_revision: synthetic.revision, stale: demoEpisodes.stored_source_revision !== synthetic.revision });
  }
  if (path.startsWith("/freebee/api/integrations/context?")) return { contexts: [] };
  if (path.endsWith("/watch/preview")) {
    const segment = synthetic.transcript.segments.find(
      (s) => s.start === body.start,
    );
    if (
      !segment ||
      body.recording_id !== synthetic.id ||
      body.revision !== synthetic.revision
    )
      throw new Error("Source unavailable");
    return {
      ...body,
      title: synthetic.title,
      text: segment.text,
      end: segment.end,
      grant_name: "Synthetic grant",
      preview_digest: "synthetic-watch-review",
      expires_in_seconds: 60,
    };
  }
  if (path.endsWith("/watch/confirm")) {
    const source = state.watchPreview;
    return {
      action: body.action,
      receipt: {
        id: "synthetic-watch-receipt",
        state: body.action === "open" ? "prepared" : "saved",
        recording_id: source.recording_id,
        revision: source.revision,
        start: source.start,
        source_url: `${location.origin}/freebee/#recording=${synthetic.id}&at=${source.start}&handoff=synthetic-watch-receipt`,
      },
    };
  }
  if (path.endsWith("/status")) return demoHealth();
  if (path.includes("/integrations/bookmarks")) {
    if (method === "POST") {
      const item = {
        ...body,
        id: "synthetic-bookmark-" + ++demoCounter,
        state: "saved",
      };
      demoBookmarks.push(item);
      return item;
    }
    if (method === "DELETE") {
      demoBookmarks = demoBookmarks.filter((b) => !path.endsWith(b.id));
      return { deleted: true };
    }
    return { bookmarks: demoBookmarks };
  }
  if (path.endsWith("/preferences")) {
    if (method === "PUT") demoCaptionTiming = body.caption_chunk_seconds;
    return { caption_chunk_seconds: demoCaptionTiming };
  }
  if (path.includes("/events")) return { events: [], cursor: 0 };
  if (path === "/api/entries") return { entries: [synthetic] };
  if (path.startsWith("/api/entries/"))
    return method === "DELETE" ? { deleted: true } : structuredClone(synthetic);
  if (path.includes("/api/search"))
    return {
      results: [
        {
          id: synthetic.id,
          title: synthetic.title,
          excerpt: "Remind me to bring the seed packets.",
        },
      ],
    };
  if (path.includes("/api/phone")) {
    demoState = "waiting";
    demoCommand = {
      id: `command-${++demoCounter}`,
      action: body.action,
      state: "requested",
      generation: 1,
    };
    setTimeout(() => {
      demoState =
        body.action === "record"
          ? "recording"
          : body.action === "stop"
            ? "unknown"
            : "muted";
      demoCommand = { ...demoCommand, state: "acknowledged" };
      renderStatus(demoHealth());
      if (body.action === "record") {
        state.liveId = "live-garden";
        state.live = [
          {
            start: 0,
            end: 6,
            text: "Let us visit the community garden on Saturday.",
          },
          { start: 6, end: 12, text: "Remind me to bring the seed packets." },
        ];
        if (state.wantLive) {
          state.wantLive = false;
          showLive();
        }
        renderCaptions();
      }
    }, 650);
    return demoCommand;
  }
  if (path.endsWith("/correct")) {
    synthetic.transcript.segments = structuredClone(body.segments);
    synthetic.revision = `synthetic-r${++demoCounter + 1}`;
    synthetic.summary_stale = true;
    return { ok: true };
  }
  if (path.endsWith("/summarize")) {
    synthetic.summary_stale = false;
    return { ok: true };
  }
  if (path.includes("/api/tasks")) {
    if (method === "PATCH") {
      const t = demoTasks.find((t) => path.endsWith(t.id));
      Object.assign(t, body);
      return { ok: true };
    }
    return { tasks: demoTasks.filter((t) => !t.dismissed) };
  }
  if (path.endsWith("/privacy"))
    return {
      vault: { state: "unlocked", encrypted: true, records: 1 },
      retention: demoRetention,
      sharing: { active: demoShares.filter((s) => !s.revoked).length },
      boundaries: {
        phone_copies: "separate",
        research_artifacts: "separate",
        exports: "outside_vault",
      },
      legacy_files: 0,
    };
  if (path.endsWith("/retention/preview"))
    return {
      records: 0,
      audio_recordings: 0,
      preview_digest: "synthetic-retention",
    };
  if (path.includes("/privacy/retention")) {
    if (method === "PUT") demoRetention = { ...body };
    return { ok: true, deleted: 0 };
  }
  if (path.endsWith("/shares/preview")) {
    const indices = body.segment_indexes?.[synthetic.id];
    const record = {
      id: synthetic.id,
      revision: synthetic.revision,
      title: synthetic.title,
      transcript: {
        segments: synthetic.transcript.segments.filter(
          (s, i) => !indices || indices.includes(i),
        ),
      },
    };
    return {
      records: [record],
      characters:
        record.title.length +
        record.transcript.segments.reduce((count, segment) => count + segment.text.length, 0),
      preview_digest: "synthetic-preview",
    };
  }
  if (path.includes("/shares/")) {
    const s = demoShares.find((s) => path.endsWith(s.id));
    if (s) s.revoked = true;
    return { ok: true };
  }
  if (path.endsWith("/shares")) {
    if (method === "POST") {
      const share = {
        ...body,
        id: `synthetic-share-${++demoCounter}`,
        expires_at: Date.now() + body.expires_in_seconds * 1000,
        revoked: false,
      };
      demoShares.push(share);
      return {
        share,
        credential: {
          id: share.id,
          token: "synthetic-example-not-a-credential",
        },
      };
    }
    return { shares: demoShares };
  }
  return { ok: true };
}
function page(name) {
  state.page = name;
  for (const e of document.querySelectorAll(".page"))
    e.hidden = e.id !== `page-${name}`;
  for (const e of document.querySelectorAll("[data-page]")) {
    if (e.dataset.page === name) e.setAttribute("aria-current", "page");
    else e.removeAttribute("aria-current");
  }
  if (name === "sharing") {
    loadShares().catch(failure);
    nativeReaders.refresh().catch(failure);
    nativeReviewers.refresh().catch(failure);
  }
  if (name === "storage") loadPrivacy().catch(failure);
}
function renderDelivery(health) {
  const delivery=health.delivery || {}, retry=health.delivery_retry;
  const fresh=health.phone?.fresh && health.phone?.delivery_conflicts === "durable_session_parking";
  const signature=JSON.stringify([delivery.conflicts,delivery.parked_sessions,fresh,retry]);
  if (signature === state.deliverySignature) return;
  state.deliverySignature=signature;
  const count=delivery.parked_sessions || 0;
  $("deliveryDetails").hidden = !count && !retry;
  text("deliverySummary", `${count} ${count===1 ? "parked recording" : "parked recordings"}`);
  const box=$("deliveryConflicts"), focused=document.activeElement?.dataset.conflict;
  box.replaceChildren();
  for (const conflict of delivery.conflicts || []) {
    const row=element("div",null,"delivery-conflict");
    row.append(element("p", `${conflict.reason === "offset_conflict" ? "Offset conflict" : "Session conflict"} · ${conflict.session_id}`,"meta"));
    const retryButton=button("Retry retained upload",async()=>{
      retryButton.disabled=true;
      try {
        await api("/freebee/api/delivery/retry","POST",{session_id:conflict.session_id,conflict_id:conflict.conflict_id});
        text("deliveryRetryState","Retry requested; waiting for the collector.");
      } catch(e) { failure(e); }
    });
    retryButton.dataset.conflict=conflict.conflict_id;
    retryButton.disabled=!fresh || retry?.state === "requested";
    retryButton.setAttribute("aria-label",`Retry retained upload for ${conflict.session_id}`);
    row.append(retryButton,button("Open source",()=>openSourceLink(new URLSearchParams({recording:conflict.session_id})).catch(failure)));
    box.append(row);
    if (focused === conflict.conflict_id && document.activeElement === document.body) retryButton.focus({preventScroll:true});
  }
  if (delivery.conflicts_truncated) box.append(element("p","Additional parked recordings will appear as these are resolved.","meta"));
  text("deliveryRetryState", retry?.state === "acknowledged" ? "Retry scheduled. Delivery is not yet confirmed." :
    retry?.state === "requested" ? "Waiting for the collector." : retry?.state === "failed" ? "Retry was not confirmed. Refresh the collector status before trying again." :
    !fresh && count ? "Waiting for fresh collector status." : "Encrypted audio is retained. Review the source before using its existing Delete action.");
}
function renderBackup(backup) {
  const stamp = typeof backup?.last_verified_at === "string" ? Date.parse(backup.last_verified_at) : NaN;
  text("backupVerified", Number.isFinite(stamp) ? "Last verified recovery point: " + date(stamp) : "No verified recovery point");
  const results = {not_started:"Not started",queued:"Queued",running:"Snapshot running",verified:"Snapshot verified",
    deferred:"Deferred · the next scheduled attempt will retry",interrupted:"Interrupted · no new recovery point confirmed"};
  text("backupState", backup?.running ? "Snapshot running" : results[backup?.last_result] || "Backup status unavailable");
  const warning = backup?.metadata_persisted === false ? "Backup status could not be saved. Check recovery storage on your Mac." :
    backup?.warning === true ? "No verified recovery point in the last 24 hours. Check recovery storage on your Mac." : "";
  text("backupWarning", warning); $("backupWarning").hidden = !warning;
}
function wakeView(h) {
  const p = h.phone || {}, w = h.wake || {}, cmd = h.command || {},
    phone = Boolean(p.connected && p.fresh),
    capable = phone && p.wake_control === "local_gate_v1" && w.supported && w.fresh,
    pending = cmd.state === "requested",
    cancelling = capable && pending && ["mute", "disarm_wake", "stop"].includes(cmd.action),
    canCancelArm = cmd.action === "arm_wake" && capable &&
      p.command_confirmation === "settled_write_ack" && p.command_ack_tracking === "independent_state_write",
    listening = !cancelling && capable && w.state === "listening" && w.ready && w.audio_fresh,
    capturing = !cancelling && capable && w.state === "capturing" && w.ready && w.audio_fresh;
  const reasons = {model_unavailable:"Wake model unavailable",model_invalid:"Wake model needs verification",
    decoder_unavailable:"Audio decoder unavailable",detector_failed:"Wake detector unavailable",
    audio_stale:"Fresh audio is unavailable",audio_gap:"Audio interrupted",buffer_overflow:"Audio processing fell behind",
    not_connected:"Bee disconnected",storage_unavailable:"Phone storage unavailable",
    hardware_unconfirmed:"Microphone state unconfirmed",status_stale:"Collector status is stale",disabled:"Wake listening is off",
    quality_gate:"Wake model has not passed quality checks"};
  const label = !phone ? "Wake listening unavailable: collector offline" : !capable ? "Wake listening requires an updated collector" :
    cancelling ? "Disarming wake listening; microphone acknowledgement pending" :
    listening ? "Listening—audio discarded until wake phrase" : capturing ? "Saving request" :
    w.state === "preparing" ? "Preparing wake listening" : w.state === "disarmed" ? "Wake listening is off" :
    reasons[w.reason] || "Wake listening unavailable";
  return {label, listening, capturing, cancelling, canCancelArm,
    armEnabled:Boolean(capable && !pending && h.bee?.capture === "muted" && h.storage?.state === "ready" && !h.recording_session),
    disarmEnabled:Boolean(capable && (!pending || canCancelArm))};
}
function renderStatus(s) {
  state.status = s;
  renderBackup(s.backup);
  const remoteAdministration = s.interface === "ingress";
  $("captionTiming").disabled = remoteAdministration || state.preferencePending;
  $("captionTiming").title = remoteAdministration ? "Change the capture window on your Mac" : "";
  $("localStorageAdmin").hidden = !remoteAdministration;
  for (const control of $("retentionForm").querySelectorAll("input,select,button")) control.disabled = remoteAdministration;
  if (!state.preferencePending && document.activeElement !== $("captionTiming"))
    $("captionTiming").value = String(s.caption_chunk_seconds || 4);
  if (demo) $("demoState").value = demoState;
  const h = (state.health = s.health || {}),
    b = h.bee || {},
    p = h.phone || {},
    storage = h.storage || {},
    delivery = h.delivery || {},
    cmd = h.command;
  renderDelivery(h);
  const age = b.ack_age_ms == null ? null : Math.max(0, b.ack_age_ms / 1000);
  const known = Boolean(b.known),
    capture = known ? b.capture : "unknown";
  const wake = wakeView(h), micLabel = wake.cancelling ? "Mute pending" : wake.listening ? "Listening" : wake.capturing ? "Saving request" : capture;
  text("wakeState", wake.label);
  $("armWake").disabled = !wake.armEnabled;
  $("disarmWake").disabled = !wake.disarmEnabled;
  $("armWake").title = wake.armEnabled ? "Listen locally; save only a request after hey geepers" : wake.label;
  $("disarmWake").title = "Stop wake detection and request microphone mute";
  const prior = $("micTitle").textContent;
  text("micTitle", micLabel);
  text(
    "micDetail",
    age == null
      ? "no report"
      : `${age.toFixed(1)}s${age > 15 || !p.fresh ? " stale" : ""}`,
  );
  $("micShape").className = "mic-shape " + capture;
  if (prior !== micLabel) announce(`Mic ${micLabel}`);
  const actionName =
    { record: "record", mute: "mute", connect: "connect", stop: "disconnect", arm_wake:"wake listening", disarm_wake:"disarm wake" }[
      cmd?.action
    ] || "command";
  text(
    "commandState",
    cmd?.state === "requested"
      ? `${actionName} pending`
      : cmd?.state === "failed"
        ? `${actionName}: ${cmd.reason || "unconfirmed"}`
        : "",
  );
  if (
    state.commandNoticeId &&
    cmd?.id === state.commandNoticeId &&
    cmd.state !== "requested"
  ) {
    notice(
      `${actionName}: ${cmd.state === "acknowledged" ? "ack" : cmd.reason || "failed"}`,
    );
    state.commandNoticeId = null;
  } else if (
    state.commandNoticeId &&
    h.superseded_command?.id === state.commandNoticeId
  ) {
    notice(`${h.superseded_command.action}: superseded`);
    state.commandNoticeId = null;
  } else if (state.commandNoticeId && !cmd && p.fresh) {
    notice("request state lost");
    state.commandNoticeId = null;
  }
  const phone = Boolean(p.connected && p.fresh);
  $("record").disabled = !(
    capture === "muted" &&
    phone &&
    storage.state === "ready" &&
    cmd?.state !== "requested"
  );
  const pending = cmd?.state === "requested";
  const canCancel =
    cmd?.action === "record" &&
    p.command_confirmation === "settled_write_ack" &&
    p.command_ack_tracking === "independent_state_write";
  $("mute").disabled = !phone || (pending && !canCancel && !wake.canCancelArm);
  $("mute").title =
    pending && cmd.action === "record" && !canCancel
      ? "Collector update required to cancel Record; use Bee’s button."
      : "";
  $("connect").disabled = !phone || cmd?.state === "requested";
  const canCancelConnect =
    cmd?.action === "connect" &&
    p.connection_cancellation === "retired_link_epoch";
  $("stop").disabled = !phone || (pending && !canCancelConnect);
  text(
    "recordReason",
    !phone
      ? "Collector offline"
      : storage.state !== "ready"
        ? "Phone storage unavailable"
        : capture === "recording"
          ? wake.listening ? "Disarm wake listening before manual recording" : wake.capturing ? "Saving request" : "Recording"
          : cmd?.state === "requested"
            ? "Command pending"
            : capture !== "muted"
              ? "A fresh muted report is required"
              : "",
  );
  text("beeLink", b.state || "unknown");
  text("phoneLink", phone ? "up" : "down");
  text(
    "phoneSaved",
    storage.state === "ready"
      ? `${bytes(storage.queued_bytes)}${storage.encrypted ? " enc" : ""}`
      : storage.state || "unknown",
  );
  text(
    "workerState",
    s.model_ready
      ? s.worker_state === "configured"
        ? "configured"
        : "ready"
      : s.worker_state === "error" || state.workerError
        ? "error"
        : "loading",
  );
  text(
    "backlog",
    phone && storage.queued_bytes != null
      ? `${bytes(storage.queued_bytes)} / ${storage.queued_sessions ?? "?"} sessions`
      : "unknown",
  );
  text("lastPhoneReport", phone ? "fresh" : "stale");
  const review = delivery.owner_delete_required || 0;
  $("ownerDeleteNotice").hidden = !review;
  if (review)
    text(
      "ownerDeleteNotice",
      `Phone awaiting delete acknowledgement: ${review}. Manage Mac copies in Sessions.`,
    );
  const nav = document.querySelector('[data-page="storage"]'),
    label = review ? `Storage (${review})` : "Storage";
  if (nav.textContent !== label) nav.textContent = label;
  text(
    "diagnostics",
    JSON.stringify(
      {
        phone: h.phone,
        bee: h.bee,
        storage: h.storage,
        delivery: h.delivery,
        command: h.command,
        superseded_command: h.superseded_command,
        worker: {
          state: s.worker_state || (s.model_ready ? "ready" : "loading"),
          speech: s.speech_model,
          notes: s.summary_model,
        },
        caption_window: s.caption_chunk_seconds,
      },
      null,
      2,
    ),
  );
  $("showLive").hidden =
    !(s.recording_sessions || []).length && capture !== "recording";
  if (
    h.recording_session &&
    state.liveSessions.has(h.recording_session) &&
    state.liveId !== h.recording_session
  ) {
    state.liveId = h.recording_session;
    const live = state.liveSessions.get(state.liveId);
    state.live = live.segments;
    renderCaptions(live.final);
  }
}
async function command(action) {
  clearError();
  if (action === "record") state.wantLive = true;
  try {
    const result = await api("/freebee/api/phone", "POST", { action });
    state.commandNoticeId = result.id || result.command_id;
    notice(`requested: ${action}`);
    if (state.health) {
      state.health.command = result;
      renderStatus({ ...state.status, health: state.health });
    }
  } catch (e) {
    failure(e);
  }
}
function showLive() {
  if (hasDraft()) {
    notice("Save or cancel edits first.");
    return;
  }
  state.selected = null;
  state.entry = null;
  for (const item of document.querySelectorAll("#recordings button"))
    item.setAttribute("aria-pressed", "false");
  page("notebook");
  $("savedNote").hidden = true;
  $("emptyNote").hidden = true;
  $("liveNote").hidden = false;
  document.querySelector(".notebook-layout").classList.add("note-open");
}
function renderCaptions(final = false) {
  const box = $("captions");
  const oldTop = box.scrollTop;
  const following = box.scrollHeight - box.scrollTop - box.clientHeight < 70;
  box.replaceChildren();
  for (const seg of state.live) {
    const row = element("div", null, "caption-line");
    row.append(
      element("span", time(seg.start), "caption-time"),
      element("p", seg.text, "caption-words"),
    );
    box.append(row);
  }
  if (!state.live.length)
    box.append(element("p", final ? "No speech" : "Waiting", "help"));
  text("captionState", final ? "final" : "draft");
  if (following) box.scrollTop = box.scrollHeight;
  else {
    box.scrollTop = oldTop;
    $("jumpNewest").hidden = false;
  }
}
async function listing() {
  if (state.listMode === "review") return reviewListing();
  const requestId = ++state.listRequest,
    query = state.query;
  const focused =
    document.activeElement?.closest("#recordings button")?.dataset.recording;
  const result = query
    ? await api("/freebee/api/search?q=" + encodeURIComponent(query))
    : await api("/api/entries");
  if (requestId !== state.listRequest || query !== state.query) return;
  const previous = new Map(state.entries.map(row => [row.id, row.revision]));
  state.entries = result.results || result.entries || [];
  // A search filter changing is not a source mutation. Actual changed revisions
  // and entry_changed notifications invalidate only the affected native preview.
  nativeReaders.sourcesChanged(state.entries.filter(row => previous.has(row.id) && previous.get(row.id) !== row.revision).map(row => row.id));
  nativeReviewers.sourcesChanged(state.entries.filter(row => previous.has(row.id) && previous.get(row.id) !== row.revision).map(row => row.id));
  const list = $("recordings");
  list.replaceChildren();
  text("listHint", String(state.entries.length));
  for (const entry of state.entries) {
    const e = button(
      entry.title || "Recording",
      () => loadNote(entry.id, true).catch(failure),
      "recording-item",
    );
    e.setAttribute("aria-pressed", String(state.selected === entry.id));
    e.dataset.recording = entry.id;
    const details =
      entry.excerpt ||
      `${entry.started_at ? listDate(entry.started_at) : ""} ${entry.duration_s != null ? Number(entry.duration_s).toFixed(1) + "s" : ""} ${entry.status || ""}`;
    e.append(element("span", details));
    list.append(e);
    if (focused === entry.id && document.activeElement === document.body)
      e.focus({ preventScroll: true });
  }
  if (!state.entries.length)
    list.append(
      element("p", state.query ? "No matches" : "No sessions", "empty"),
    );
}
async function reviewListing() {
  const requestId = ++state.listRequest, query = state.query;
  const focused = document.activeElement?.closest("[data-review-task]")?.dataset.reviewTask;
  // The session list is lightweight metadata. No transcript fan-out is needed.
  const [taskResult, entryResult] = await Promise.all([
    api("/freebee/api/tasks"), api("/api/entries"),
  ]);
  if (requestId !== state.listRequest || state.listMode !== "review" || query !== state.query) return;
  const entries = new Map((entryResult.entries || []).map(entry => [entry.id, entry]));
  const terms = query.toLocaleLowerCase().split(/\s+/).filter(Boolean);
  state.reviewTasks = (taskResult.tasks || []).filter(task =>
    (!task.approved || task.source_changed) && entries.has(task.entry_id) &&
    terms.every(term => (task.text + " " + (entries.get(task.entry_id)?.title || "")).toLocaleLowerCase().includes(term))
  ).sort((a,b) => (Number(entries.get(b.entry_id)?.started_at || 0) - Number(entries.get(a.entry_id)?.started_at || 0)) ||
    a.entry_id.localeCompare(b.entry_id) || a.id.localeCompare(b.id));
  const list = $("recordings"), oldTop = list.scrollTop;
  list.replaceChildren();
  text("listHint", String(state.reviewTasks.length));
  for (const task of state.reviewTasks) {
    const entry = entries.get(task.entry_id);
    const timed = !task.source_changed && Number.isFinite(task.source_start) && task.source_start >= 0 &&
      (task.source_timing_available === true || (typeof demo !== "undefined" && demo));
    const row = button(task.text, async () => {
      if (hasDraft()) { notice("Save or cancel edits first."); return; }
      state.reviewReturn = {id:task.id, scroll:list.scrollTop, windowScroll:window.scrollY};
      try {
        const fragment = new URLSearchParams({recording:task.entry_id});
        if (timed) fragment.set("at", String(task.source_start));
        await openSourceLink(fragment);
        if (state.selected === task.entry_id) $("task-" + task.id)?.focus({preventScroll:true});
      } catch(e) { failure(e); }
    }, "recording-item");
    row.dataset.reviewTask = task.id;
    row.id = "review-" + task.id;
    row.append(element("span", `${entry.started_at ? listDate(entry.started_at) + " · " : ""}${entry.title || "Recording"} · ${timed ? time(task.source_start) : "Source timing unavailable"}`));
    if (task.source_changed) row.append(element("span", "Source changed", "attention"));
    row.setAttribute("aria-label", `Review ${task.text}, ${entry.title || "Recording"}${task.source_changed ? ", source changed" : ""}`);
    list.append(row);
  }
  if (!state.reviewTasks.length) list.append(element("p", query ? "No matches" : "Nothing needs review", "empty"));
  list.scrollTop = oldTop;
  if (focused && document.activeElement === document.body) $("review-"+focused)?.focus({preventScroll:true});
}
function listMode(mode) {
  state.listMode = mode;
  text("listTitle", mode === "review" ? "Needs review" : "Sessions");
  text("allRecordings", mode === "review" ? "Needs review" : "Sessions");
  $("sessionsMode").setAttribute("aria-pressed", String(mode === "sessions"));
  $("reviewMode").setAttribute("aria-pressed", String(mode === "review"));
  $("search").setAttribute("aria-label", mode === "review" ? "Search tasks needing review" : "Search sessions");
  listing().catch(failure);
}
async function loadHistory() {
  const id=state.selected, request=++state.historyRequest;
  state.historyVersionRequest++;
  $("historyPayload").hidden=true;
  $("historyList").replaceChildren();
  if (!id || !$("historyDetails").open) return;
  text("historyStatus","Loading history…");
  try {
    const result=demo ? {versions:[],baseline_note:"Synthetic preview has no saved history."} : await api("/freebee/api/entries/"+encodeURIComponent(id)+"/history");
    if (request!==state.historyRequest || id!==state.selected) return;
    text("historyStatus",`${result.versions.length} versions. ${result.baseline_note || ""}`);
    for (const version of result.versions) {
      const row=button(`${version.kind} · ${date(version.created_at)} · ${version.reason}`,async()=>{
        const detailRequest=++state.historyVersionRequest;
        try {
          const detail=await api("/freebee/api/entries/"+encodeURIComponent(id)+"/history/"+encodeURIComponent(version.version_id));
          if (request!==state.historyRequest || detailRequest!==state.historyVersionRequest || id!==state.selected) return;
          text("historyPayload",JSON.stringify(detail,null,2));
          $("historyPayload").hidden=false;$("historyPayload").focus();
        } catch(e) { if (id===state.selected && detailRequest===state.historyVersionRequest) failure(e); }
      });
      $("historyList").append(row);
    }
  } catch(e) { if (request===state.historyRequest && id===state.selected) {text("historyStatus","History unavailable");failure(e);} }
}
function sourceTimingReady(entry=state.entry) {
  return demo || entry?.transcript?.audio_timeline === "retained-framed-audio";
}
function rememberRecallDraft() {
  if (!state.selected || state.recallInputRecord !== state.selected) return;
  state.recallDrafts[state.selected] = {
    question: $("episodeQuestion").value,
    whole: $("episodeWholeSession").checked,
    labels: $("episodeIncludeLabels").checked,
    ranges: Array.from($("episodeChoices").querySelectorAll("input:checked"), input => input.value),
    contexts: Array.from($("episodeContexts").querySelectorAll("input:checked"), input => input.value),
  };
}
function restoreRecallDraft(id) {
  const draft = state.recallDrafts[id];
  if (!draft) return;
  $("episodeQuestion").value = draft.question;
  $("episodeWholeSession").checked = draft.whole;
  $("episodeSelectedRanges").checked = !draft.whole;
  $("episodeIncludeLabels").checked = draft.labels;
  $("episodeChoices").hidden = draft.whole;
  for (const input of $("episodeChoices").querySelectorAll("input")) input.checked = draft.ranges.includes(input.value);
  for (const input of $("episodeContexts").querySelectorAll("input")) input.checked = draft.contexts.includes(input.value);
}
function recallRequests() {
  if (state.recallRequests !== null) return state.recallRequests;
  state.recallRequests = {};
  try {
    const saved = JSON.parse(sessionStorage.getItem("bee.recallRequests") || "{}");
    for (const [id, request] of Object.entries(saved).slice(0, 20)) {
      const data = request?.body;
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(id) || !data ||
          !/^[0-9a-f-]{36}$/.test(data.request_id) || typeof data.preview_id !== "string" ||
          data.preview_id.length > 128 || typeof data.preview_digest !== "string" || data.preview_digest.length > 128 ||
          data.reviewed !== true || typeof data.authorize_remote_context !== "boolean") continue;
      state.recallRequests[id] = {body:{request_id:data.request_id,preview_id:data.preview_id,
        preview_digest:data.preview_digest,reviewed:true,authorize_remote_context:data.authorize_remote_context}};
    }
  } catch {}
  return state.recallRequests;
}
function persistRecallRequests() {
  // Only opaque request bindings and consent choices survive a tab reload;
  // questions, evidence, answers and owner credentials are never stored here.
  try { sessionStorage.setItem("bee.recallRequests", JSON.stringify(recallRequests())); return true; }
  catch { return false; }
}
function renderRecallPending() {
  const id = state.selected, pending = id && recallRequests()[id];
  $("recallUncertain").hidden = !pending;
  $("recallCheckSubmission").disabled = !pending || state.recallRequestBusy.has(id);
  text("recallUncertainStatus", state.recallRequestBusy.has(id) ? "Checking the durable request…" :
    "A submission has no confirmed receipt. Check it using the same request identity before submitting another answer.");
}
function recallRemoteRequired(preview) {
  return Boolean(preview?.profile?.remote &&
    (preview.manifest?.labels?.length || preview.manifest?.contexts?.length));
}
function updateRecallSubmit() {
  const current = state.recallPreview;
  const valid = current && current.recordingId === state.selected && current.revision === state.entry?.revision;
  const pending = state.selected && recallRequests()[state.selected];
  const expired = current && Date.now() >= current.expiresAt;
  const allowed = valid && current.preview.generated_answers_enabled === true && current.preview.quality_gate?.enabled === true;
  $("recallSubmit").disabled = !allowed || expired || Boolean(pending) || hasDraft() ||
    !$("recallReviewed").checked || (recallRemoteRequired(current?.preview) && !$("recallRemoteConsent").checked);
  if (expired) text("recallSubmitStatus", "This review expired. Prepare a fresh preview before submitting.");
  renderRecallPending();
}
function recallSourceButton(recordingId, evidenceId, timing, start, revision) {
  const seek = timing === true && Number.isFinite(start) && start >= 0;
  const control = button(seek ? "Play source at " + time(start) : "View source text", () => {
    if (state.selected !== recordingId || state.entry?.revision !== revision) {
      notice("Source changed. Reopen the recording before using this evidence."); return;
    }
    const match = /^S(\d+)$/.exec(evidenceId || "");
    const target = match ? $("segment-" + match[1]) : $("noteTitle");
    target?.focus(); target?.scrollIntoView({block:"nearest"});
    if (seek) playFrom(start);
  }, "text-action source");
  if (seek && state.entry?.audio_expired) {
    control.disabled = true; control.textContent = "Source audio expired · " + time(start);
  }
  return control;
}
function renderRecallEvidence(preview) {
  const box = $("recallEvidence"); box.replaceChildren();
  let evidence;
  try { evidence = JSON.parse(preview.messages.find(message => message.role === "user").content); }
  catch { box.append(element("p", "Readable excerpts are unavailable; inspect the exact input below.", "meta")); return; }
  const id = state.selected, revision = state.entry?.revision;
  for (const [kind, rows] of [["Transcript statement",evidence.transcript], ["Owner assertion",evidence.labels], ["Selected observation",evidence.observations]]) {
    for (const row of rows || []) {
      const item = element("article"); item.append(element("p", kind + " · " + row.id, "meta"));
      if (kind === "Transcript statement") item.append(element("blockquote", row.text));
      else if (kind === "Owner assertion") {
        for (const [key, label] of [["trip_label","Trip"],["label","Label"],["purpose","Purpose"],["companions","Companions"]])
          if (row[key]) item.append(element("p", label + ": " + row[key]));
      } else {
        const value = typeof row.value === "string" ? row.value : JSON.stringify(row.value);
        item.append(element("blockquote", (row.key || "Observation") + ": " + value));
        item.append(element("p", "Source: " + (row.source || "unspecified") + " · status: " + (row.status || "unknown"), "meta"));
        if (row.measured_at != null) item.append(element("p", "Measured: " + date(row.measured_at), "meta"));
        if (row.accuracy != null) item.append(element("p", "Reported accuracy: " + JSON.stringify(row.accuracy), "meta"));
        if (row.coverage != null) item.append(element("p", "Coverage: " + JSON.stringify(row.coverage), "meta"));
        if (row.alignment) item.append(element("p", "Alignment: " + row.alignment.replaceAll("-", " "), "meta"));
      }
      item.append(recallSourceButton(id, row.id, kind === "Transcript statement" && evidence.recording?.timing_available === true,
        row.start_s, revision));
      box.append(item);
    }
  }
  if (!box.children.length) box.append(element("p", "No evidence fits this selection. Change the question or scope and preview again.", "meta"));
  if (evidence.recording?.timing_available !== true)
    box.append(element("p", "Text remains usable; verified audio timestamps are unavailable.", "meta"));
}
function acceptRecallPreview(preview, id) {
  renderRecallEvidence(preview);
  text("recallDestination", "Destination: " + (preview.profile?.remote ? "remote · " : "local · ") +
    (preview.profile?.model || "configured model") + (preview.profile?.base_url ? " · " + preview.profile.base_url : ""));
  const enabled = preview.generated_answers_enabled === true && preview.quality_gate?.enabled === true;
  text("recallQuality", enabled ? "This profile passed its recorded quality checks. Review the evidence before generating an answer." :
    "Generated answers are disabled: this profile has no qualifying quality result. Use the verbatim evidence above.");
  $("recallRemoteChoice").hidden = !recallRemoteRequired(preview);
  $("recallReviewed").checked = false; $("recallRemoteConsent").checked = false;
  if (typeof preview.preview_id === "string" && typeof preview.preview_digest === "string") {
    const seconds = Number(preview.expires_in_seconds);
    state.recallPreview = {recordingId:id,revision:state.entry?.revision,preview,
      expiresAt:Date.now() + (Number.isFinite(seconds) ? Math.min(120,Math.max(0,seconds)) : 0)*1000};
    const current = state.recallPreview;
    state.recallExpiryTimer = setTimeout(() => { if (state.recallPreview === current) updateRecallSubmit(); }, Math.max(0,current.expiresAt-Date.now()));
  }
  updateRecallSubmit();
}
async function sendRecallRequest(id, pending) {
  if (state.recallRequestBusy.has(id)) return;
  state.recallRequestBusy.add(id);
  if (state.selected === id) updateRecallSubmit();
  try {
    const job = await api("/freebee/api/episodes/" + encodeURIComponent(id) + "/answers", "POST", pending.body);
    if (!job || typeof job.id !== "string" || job.recording_id !== id ||
        !["queued","running","completed","failed","interrupted","invalidated"].includes(job.state))
      throw new Error("The receiver did not return a confirmed job receipt.");
    if (recallRequests()[id] === pending) { delete recallRequests()[id]; persistRecallRequests(); }
    if (state.selected !== id) return;
    // A late receipt may update its job list, never the current question/editor.
    if (state.recallPreview?.preview.preview_id === pending.body.preview_id) {
      text("recallSubmitStatus", "Request recorded · " + job.state + ". Follow its saved job below.");
      state.recallPreview = null; $("recallReviewed").checked = false;
    }
    await loadRecallJobs(id);
  } catch (error) {
    if ([400,404,409].includes(error.status)) {
      if (recallRequests()[id] === pending) { delete recallRequests()[id]; persistRecallRequests(); }
      if (state.selected === id && state.recallPreview?.preview.preview_id === pending.body.preview_id) {
        state.recallPreview = null;
        text("recallSubmitStatus", error.message + " Prepare and review a fresh preview.");
      }
      if (state.selected === id) text("recallJobsStatus", error.message + " Prepare and review a fresh preview.");
    } else if (state.selected === id && state.recallPreview?.preview.preview_id === pending.body.preview_id) {
      text("recallSubmitStatus", "The submission outcome is unknown. Check the existing request below; do not create a replacement.");
    }
  } finally {
    state.recallRequestBusy.delete(id);
    if (state.selected === id) updateRecallSubmit();
  }
}
async function submitRecall(event) {
  event.preventDefault(); updateRecallSubmit();
  if ($("recallSubmit").disabled) return;
  const current = state.recallPreview, id = state.selected;
  if (Object.keys(recallRequests()).length >= 20) { text("recallSubmitStatus", "Resolve existing pending requests before submitting another."); return; }
  const pending = {body:{request_id:crypto.randomUUID(),preview_id:current.preview.preview_id,
    preview_digest:current.preview.preview_digest,reviewed:true,authorize_remote_context:$("recallRemoteConsent").checked}};
  recallRequests()[id] = pending;
  if (!persistRecallRequests()) {
    delete recallRequests()[id];
    text("recallSubmitStatus", "Session storage is unavailable. Enable it before submitting so an uncertain request can be recovered safely."); return;
  }
  await sendRecallRequest(id,pending);
}
async function loadRecallJobs(id = state.selected) {
  if (!id) return;
  const request = ++state.recallJobsRequest;
  try {
    const result = await api("/freebee/api/episodes/" + encodeURIComponent(id) + "/answers");
    if (request !== state.recallJobsRequest || state.selected !== id) return;
    state.recallJobs = result.jobs || [];
    const box = $("recallJobs"), focus = document.activeElement?.id; box.replaceChildren();
    text("recallJobsStatus", state.recallJobs.length ? state.recallJobs.length + " saved jobs" : "No recall jobs for this recording.");
    for (const job of state.recallJobs) {
      const row = element("article",null,"recall-job");
      row.append(element("p",job.question || "Earlier request"),element("p",job.state + (job.error ? " · " + job.error : ""),"meta"));
      const action = job.state === "completed" ? button("Review answer",()=>loadRecallAnswer(id,job.id)) :
        ["failed","interrupted","invalidated"].includes(job.state) ? button("Prepare a fresh review",()=>{
          if (state.selected !== id) return;
          clearEpisodePreview(); $("episodeQuestion").focus();
          text("episodeStatus","Review the question and scope, then prepare a new preview. Nothing was resubmitted.");
        }) : null;
      if (action) { action.id="recall-job-"+job.id; row.append(action); }
      box.append(row);
    }
    if (focus && document.activeElement === document.body) $(focus)?.focus({preventScroll:true});
    renderRecallPending();
  } catch (error) {
    if (request === state.recallJobsRequest && state.selected === id) text("recallJobsStatus","Jobs unavailable. Use Refresh jobs to retry.");
  }
}
async function loadRecallAnswer(id, jobId) {
  const request = ++state.recallAnswerRequest, revision = state.entry?.revision;
  $("recallAnswer").hidden = true;
  try {
    const job = await api("/freebee/api/episodes/" + encodeURIComponent(id) + "/answers/" + encodeURIComponent(jobId));
    if (request !== state.recallAnswerRequest || state.selected !== id || state.entry?.revision !== revision) return;
    if (job.state !== "completed" || !job.answer || job.answer.authority_revision !== revision) {
      text("recallJobsStatus","This answer is no longer current. Prepare a fresh review."); await loadRecallJobs(id); return;
    }
    const answer = job.answer, box = $("recallClaims"); box.replaceChildren();
    text("recallAnswerQuestion",answer.question || job.question || "");
    text("recallAnswerStatus",answer.status === "insufficient_evidence" ? "The selected evidence does not establish an answer." :
      answer.status === "conflicting_evidence" ? "The selected evidence conflicts. Review each source." : "Generated answer · compare every claim with its source.");
    for (const claim of answer.claims || []) {
      const item = element("article"); item.append(element("p",claim.text));
      for (const support of claim.support || []) {
        const details = element("details"); details.append(element("summary","Supporting evidence · "+support.evidence_id));
        const excerpt = support.excerpt || {};
        details.append(element("blockquote", typeof excerpt.text === "string" ? excerpt.text : JSON.stringify(excerpt,null,2)));
        details.append(recallSourceButton(id,support.evidence_id,support.timing_available,support.start_s,revision));
        item.append(details);
      }
      box.append(item);
    }
    $("recallAnswer").hidden = false;
    // Read-only background responses never move focus out of an open editor.
    if (!hasDraft() && !document.activeElement?.closest("input,textarea,select")) $("recallAnswerTitle").focus();
  } catch (error) {
    if (request === state.recallAnswerRequest && state.selected === id) text("recallJobsStatus","Answer unavailable or changed. Refresh jobs before retrying.");
  }
}
function clearEpisodePreview() {
  rememberRecallDraft();
  state.recallPreview = null;
  clearTimeout(state.recallExpiryTimer);
  state.recallAnswerRequest++;
  $("recallAnswer").hidden = true;
  $("recallEvidence").replaceChildren();
  $("recallReviewed").checked = false;
  $("recallRemoteConsent").checked = false;
  $("recallSubmit").disabled = true;
  text("recallSubmitStatus", "");
  const visible = !$("episodePreview").hidden;
  state.episodePreviewRequest++;
  $("episodePreview").hidden = true;
  text("episodeMessages", "");
  text("episodeManifest", "");
  text("episodePreviewStatus", "");
  text("episodeCoverage", "");
  text("episodeOmissions", "");
  if (visible) text("episodeStatus", "Preview cleared");
}
async function loadEpisodes(id) {
  const request = ++state.episodeRequest;
  clearEpisodePreview();
  state.episodeDocument = null;
  state.episodeContexts = [];
  $("episodeForm").hidden = true;
  $("episodePreviewForm").hidden = false;
  $("episodeConflict").hidden = true;
  $("editEpisodes").disabled = true;
  $("previewEpisodes").disabled = true;
  $("episodePreviewForm").reset();
  state.recallInputRecord = id;
  $("episodeChoices").hidden = true;
  text("episodeStatus", "Loading ranges…");
  text("episodeTrip", "");
  $("episodeList").replaceChildren();
  $("episodeChoices").replaceChildren();
  $("episodeContexts").replaceChildren();
  try {
    const [doc, context] = await Promise.all([
      api("/freebee/api/episodes/" + encodeURIComponent(id)),
      api("/freebee/api/integrations/context?recording_id=" + encodeURIComponent(id)),
    ]);
    if (request !== state.episodeRequest || state.selected !== id || state.episodeEditing) return;
    state.episodeDocument = doc;
    state.episodeContexts = context.contexts || [];
    renderEpisodes();
    restoreRecallDraft(id);
  } catch (error) {
    if (request !== state.episodeRequest || state.selected !== id) return;
    text("episodeStatus", "Ranges unavailable. Reopen the session to retry.");
    // An older running receiver may serve the new assets before its next safe
    // restart. Keep this optional surface closed without blocking source review.
  }
}
function renderEpisodes() {
  const doc = state.episodeDocument;
  if (!doc || doc.recording_id !== state.selected) return;
  text("episodeTrip", doc.trip_label || "No trip label");
  const ready = state.entry?.status === "done" && Boolean(state.entry?.transcript?.segments?.length);
  text("episodeStatus", doc.stale
    ? "Source changed. Review and save ranges before previewing."
    : !ready ? "Finish transcription before editing ranges or previewing."
    : "Owner labels · private" + (state.entry?.audio_expired ? " · audio expired" : ""));
  $("editEpisodes").disabled = !ready;
  $("previewEpisodes").disabled = doc.stale || !ready || Boolean(state.episodeEditing);
  const list = $("episodeList"), choices = $("episodeChoices");
  list.replaceChildren();
  choices.replaceChildren();
  for (const episode of doc.episodes) {
    const row = element("p");
    const name = episode.label || "Unnamed range";
    const range = `${time(episode.start_s)}–${time(episode.end_s)}`;
    const verified = sourceTimingReady(state.entry);
    const play = button(range, () => playFrom(episode.start_s), "text-action source");
    play.setAttribute("aria-label", `${state.entry?.audio_expired || !verified ? "Audio seek unavailable for range" : "Play range at"} ${time(episode.start_s)}: ${name}`);
    play.disabled = Boolean(doc.stale || state.entry?.audio_expired || !verified);
    row.append(play, ` ${name}`);
    if (episode.purpose) row.append(` · ${episode.purpose}`);
    if (episode.companions) row.append(` · With: ${episode.companions}`);
    list.append(row);
    const label = element("label", null, "check-label"), input = element("input");
    input.type = "checkbox";
    input.value = episode.id;
    input.dataset.episodeScope = "true";
    input.onchange = clearEpisodePreview;
    label.append(input, ` ${range} ${name}`);
    choices.append(label);
  }
  if (!doc.episodes.length) {
    list.append(element("p", "No ranges", "meta"));
    choices.append(element("p", "Add and save a range first.", "meta"));
  }
  const contexts = $("episodeContexts");
  contexts.replaceChildren();
  for (const item of state.episodeContexts) {
    const label = element("label", null, "check-label"), input = element("input");
    input.type = "checkbox";
    input.value = item.id;
    input.dataset.episodeContext = "true";
    input.onchange = clearEpisodePreview;
    const snapshot = item.context || {};
    const keys = (snapshot.source_keys || []).join(", ");
    const count = snapshot.observations?.length || 0;
    label.append(input, ` ${keys || "Context snapshot"} (${count} ${count === 1 ? "observation" : "observations"})`);
    contexts.append(label);
  }
  if (!state.episodeContexts.length) contexts.append(element("p", "No imported context", "meta"));
}
function addEpisodeRow(value = {}) {
  const form = $("episodeRows");
  if (form.children.length >= 64) return;
  const row = element("fieldset", null, "episode-row");
  row.dataset.episodeId = value.id || crypto.randomUUID();
  const legend = element("legend", "Range " + (form.children.length + 1));
  row.append(legend);
  const defaults = { start_s: Math.min(state.sourceTime || 0, Math.max(0, (state.entry.duration_s || 0) - 1)), end_s: state.entry.duration_s || 0 };
  for (const [key, name, max] of [["start_s", "Start (seconds)"], ["end_s", "End (seconds)"], ["label", "Label", 160], ["purpose", "Purpose", 500], ["companions", "Companions", 240]]) {
    const label = element("label", name, max ? "episode-wide" : "");
    const input = element("input");
    input.dataset.episodeField = key;
    input.value = value[key] ?? defaults[key] ?? "";
    if (max) { input.maxLength = max; input.autocomplete = "off"; }
    else {
      input.type = "number";
      input.min = "0";
      input.max = String(state.entry.duration_s || 0);
      input.step = "any";
      input.required = true;
    }
    input.oninput = () => { state.episodeDirty = true; clearEpisodePreview(); };
    label.append(input);
    row.append(label);
  }
  const remove = button("Remove range", () => {
    row.remove();
    renumberEpisodeRows();
    state.episodeDirty = true;
    $("addEpisode").disabled = false;
    clearEpisodePreview();
    $("addEpisode").focus();
  });
  remove.setAttribute("aria-label", "Remove range " + (form.children.length + 1));
  row.append(remove);
  form.append(row);
  $("addEpisode").disabled = form.children.length >= 64;
  return row;
}
function renumberEpisodeRows() {
  Array.from($("episodeRows").children).forEach((row, index) => {
    row.querySelector("legend").textContent = "Range " + (index + 1);
    row.querySelector("button").setAttribute("aria-label", "Remove range " + (index + 1));
  });
}
function editEpisodes() {
  if (hasDraft()) { notice("Save or cancel edits first."); return; }
  const doc = state.episodeDocument;
  if (!doc || doc.recording_id !== state.selected) return;
  state.editorGeneration++;
  clearEpisodePreview();
  state.episodeEditing = { recordingId: state.selected, document: doc };
  state.episodeDirty = false;
  $("episodeRows").replaceChildren();
  $("tripLabel").value = doc.trip_label || "";
  for (const episode of doc.episodes) addEpisodeRow(episode);
  $("addEpisode").disabled = doc.episodes.length >= 64;
  $("saveEpisodes").textContent = doc.stale ? "Save reviewed ranges" : "Save";
  $("episodeForm").hidden = false;
  $("editEpisodes").disabled = true;
  $("episodePreviewForm").hidden = true;
  $("episodeConflict").hidden = true;
  $("tripLabel").focus();
}
function cancelEpisodeEdit() {
  state.episodeEditing = null;
  state.episodeDirty = false;
  $("episodeForm").hidden = true;
  $("episodePreviewForm").hidden = false;
  $("episodeConflict").hidden = true;
  clearEpisodePreview();
  renderEpisodes();
  $("editEpisodes").focus();
}
async function saveEpisodes(event) {
  event.preventDefault();
  const edit = state.episodeEditing, form = $("episodeForm");
  if (!edit || form.getAttribute("aria-busy") === "true") return;
  const episodes = Array.from($("episodeRows").children, row => {
    const value = { id: row.dataset.episodeId };
    for (const input of row.querySelectorAll("[data-episode-field]")) {
      const key = input.dataset.episodeField;
      value[key] = key.endsWith("_s") ? Number(input.value) : input.value.trim();
    }
    return value;
  });
  if (episodes.some(e => !Number.isFinite(e.start_s) || !Number.isFinite(e.end_s) || e.start_s < 0 || e.start_s >= e.end_s || e.end_s > state.entry.duration_s)) {
    text("episodeStatus", "Use finite ranges with start < end, within the session duration.");
    return;
  }
  form.setAttribute("aria-busy", "true");
  for (const control of form.querySelectorAll("input,button")) control.disabled = true;
  try {
    const doc = await api("/freebee/api/episodes/" + encodeURIComponent(edit.recordingId), "PUT", {
      source_revision: edit.document.source_revision,
      expected_revision: edit.document.revision,
      reviewed_source: Boolean(edit.document.stale),
      trip_label: $("tripLabel").value.trim(),
      episodes,
    });
    if (state.episodeEditing !== edit || state.selected !== edit.recordingId) return;
    state.episodeDocument = doc;
    cancelEpisodeEdit();
    text("episodeStatus", "Saved · owner labels · private");
  } catch (error) {
    if (state.episodeEditing !== edit || state.selected !== edit.recordingId) return;
    text("episodeStatus", error.message + " Draft retained.");
    $("episodeConflict").hidden = false;
  } finally {
    if (state.episodeEditing === edit || !state.episodeEditing) {
      form.removeAttribute("aria-busy");
      for (const control of form.querySelectorAll("input,button")) control.disabled = false;
      $("addEpisode").disabled = $("episodeRows").children.length >= 64;
    }
  }
}
async function previewEpisodes(event) {
  event.preventDefault();
  if (hasDraft()) { notice("Save or cancel edits first."); return; }
  const doc = state.episodeDocument, id = state.selected;
  if (!doc || doc.stale || doc.recording_id !== id) return;
  clearEpisodePreview();
  const request = state.episodePreviewRequest;
  const episodeIds = $("episodeWholeSession").checked ? [] : Array.from($("episodeChoices").querySelectorAll("input:checked"), input => input.value);
  if (!$("episodeWholeSession").checked && !episodeIds.length) {
    text("episodeStatus", "Select at least one saved range, or choose Whole session.");
    return;
  }
  const question = $("episodeQuestion").value.trim();
  if (!question) { $("episodeQuestion").focus(); return; }
  $("previewEpisodes").disabled = true;
  text("episodeStatus", "Preparing preview…");
  try {
    const preview = await api("/freebee/api/episodes/" + encodeURIComponent(id) + "/preview", "POST", {
      source_revision: doc.source_revision,
      revision: doc.revision,
      question,
      episode_ids: episodeIds,
      include_labels: $("episodeIncludeLabels").checked,
      context_ids: Array.from($("episodeContexts").querySelectorAll("input:checked"), input => input.value),
    });
    if (request !== state.episodePreviewRequest || state.selected !== id || state.episodeDocument !== doc || hasDraft()) return;
    text("episodeMessages", JSON.stringify(preview.messages, null, 2));
    text("episodeManifest", JSON.stringify({ manifest: preview.manifest, profile: preview.profile, coverage: preview.coverage, omissions: preview.omissions, preview_digest: preview.preview_digest }, null, 2));
    const coverage = preview.coverage || {};
    const observationCount = (coverage.contexts || []).reduce((count, context) => count + context.included_observations, 0);
    const labelCount = preview.manifest?.labels?.length || 0;
    text("episodeCoverage", `${coverage.scope === "selected-ranges" ? "Selected ranges" : "Whole session"} · ${coverage.included_segments ?? 0}/${coverage.eligible_segments ?? 0} scoped segments · ${labelCount} ${labelCount === 1 ? "label" : "labels"} · ${observationCount} ${observationCount === 1 ? "observation" : "observations"}`);
    const omitted = Object.entries(preview.omissions || {}).filter(([, count]) => Number(count) > 0).map(([key, count]) => `${count} ${key.replaceAll("_", " ")}`);
    text("episodeOmissions", omitted.length ? "Omitted: " + omitted.join("; ") : "No omissions reported.");
    $("episodeExactInput").open = false;
    text("episodePreviewStatus", "Preview only · " + (preview.profile?.model || "configured model") + " · no model request");
    acceptRecallPreview(preview, id);
    text("episodeStatus", "Preview ready");
    $("episodePreview").hidden = false;
    $("episodePreviewTitle").focus();
  } catch (error) {
    if (request !== state.episodePreviewRequest || state.selected !== id) return;
    text("episodeStatus", error.message + " Preview cleared; reload if the source changed.");
  } finally {
    if (state.selected === id && state.episodeDocument === doc)
      $("previewEpisodes").disabled = Boolean(state.episodeEditing) || doc.stale;
  }
}
function captureWarning(entry) {
  if (entry.capture?.incomplete !== true) return "";
  const reasons = {audio_gap:"audio was interrupted",audio_stale:"fresh audio stopped",
    buffer_overflow:"audio processing fell behind",decoder_unavailable:"the audio decoder stopped",
    detector_failed:"the wake detector stopped",not_connected:"the Bee connection was lost",
    storage_unavailable:"phone storage became unavailable",hardware_unconfirmed:"microphone state became unconfirmed",
    collector_restarted:"the collector restarted"};
  return `Incomplete request: ${reasons[entry.capture.end_reason] || "capture was interrupted"}. The saved audio and text cover only the retained beginning; the rest may be missing.`;
}
async function loadNote(id, focus = false) {
  if (hasDraft()) {
    notice("Save or cancel edits first.");
    return false;
  }
  const requestId = ++state.noteRequest;
  const entry = await api("/api/entries/" + encodeURIComponent(id));
  if (requestId !== state.noteRequest || hasDraft()) return false;
  const focused =
    !focus && state.selected === id ? document.activeElement : null;
  const focusedId = focused?.id;
  state.selected = id;
  state.entry = entry;
  state.editing = false;
  state.dirty = false;
  state.selection.clear();
  state.selecting = false;
  if (focus) page("notebook");
  $("savedNote").hidden = false;
  $("emptyNote").hidden = true;
  $("liveNote").hidden = true;
  document.querySelector(".notebook-layout").classList.add("note-open");
  if (focus) state.wantLive = false;
  text("noteTitle", entry.title || "Recording");
  text(
    "noteMeta",
    `${entry.started_at ? date(entry.started_at) + " | " : ""}${Number(entry.duration_s || 0).toFixed(2)}s | ${entry.status}`,
  );
  text("summary", entry.summary || "");
  const captureNotice = captureWarning(entry);
  text("captureWarning", captureNotice);
  $("captureWarning").hidden = !captureNotice;
  $("summarySection").hidden = !entry.summary && !entry.summary_stale;
  $("summaryStale").hidden = !entry.summary_stale;
  $("audio").pause();
  $("audio").removeAttribute("src");
  $("audio").load();
  state.sourceTime = 0;
  const hasText = Boolean(entry.transcript?.segments?.length);
  $("editTranscript").disabled = !hasText || entry.status === "recording";
  $("chooseShare").disabled = !hasText;
  $("grantCurrent").disabled = !hasText;
  text(
    "entryMeta",
    JSON.stringify(
      {
        id: entry.id,
        revision: entry.revision,
        status: entry.status,
        kind: entry.kind,
        parent: entry.parent,
        started_at: entry.started_at,
        duration_s: entry.duration_s,
        audio: entry.audio,
        audio_expired: entry.audio_expired,
        capture: entry.capture,
        timings: entry.timings,
        error: entry.error,
      },
      null,
      2,
    ),
  );
  loadBookmarks(id).catch(failure);
  loadEpisodes(id).catch(failure);
  loadHistory().catch(failure);
  state.recallJobs = [];
  $("recallJobs").replaceChildren();
  $("recallAnswer").hidden = true;
  state.recallAnswerRequest++;
  renderRecallPending();
  loadRecallJobs(id);
  $("legacyTiming").hidden = !hasText || sourceTimingReady(entry) || Boolean(entry.audio_expired);
  $("reprocessNote").disabled = Boolean(entry.audio_expired) || !['done','error'].includes(entry.status);
  $("audio").hidden = demo || Boolean(entry.audio_expired);
  text("audioUnavailable", "Audio expired.");
  $("audioUnavailable").hidden = !entry.audio_expired;
  if (!demo && !entry.audio_expired)
    $("audio").src = "/api/entries/" + encodeURIComponent(id) + "/playback.wav";
  $("noteDownload").href =
    "/freebee/api/entries/" + encodeURIComponent(id) + "/note.md";
  $("conflict").hidden = true;
  text("editStatus", "");
  renderSegments();
  await loadTasks();
  await listing();
  if (requestId !== state.noteRequest || state.selected !== id) return false;
  if (
    focusedId &&
    !focused.isConnected &&
    document.activeElement === document.body
  )
    $(focusedId)?.focus({ preventScroll: true });
  if (focus) {
    const hit = findHit(entry);
    const target = hit == null ? $("noteTitle") : $("segment-" + hit);
    target.focus();
    target.scrollIntoView({ block: "nearest" });
  }
}
function findHit(entry) {
  if (!state.query) return null;
  const terms = state.query.toLocaleLowerCase().match(/[\p{L}\p{N}_]+/gu) || [];
  const i = (entry.transcript?.segments || []).findIndex((s) =>
    terms.some((t) => s.text.toLocaleLowerCase().includes(t)),
  );
  return i < 0 ? null : i;
}
function playFrom(seconds) {
  if (!sourceTimingReady()) {notice("Reprocess this recording before using transcript times for playback.");return;}
  state.sourceTime = seconds;
  if (state.entry?.audio_expired) {
    notice("Audio expired");
    return;
  }
  if (demo) {
    notice(`Preview playback from ${time(seconds)}.`);
    return;
  }
  $("audio").currentTime = seconds;
  $("audio")
    .play()
    .catch(() => notice("Use the audio player to start playback."));
}
function renderSegments() {
  const box = $("segments");
  box.replaceChildren();
  const segments = state.entry?.transcript?.segments || [];
  const hit = findHit(state.entry || {});
  segments.forEach((seg, i) => {
    const row = element("div", null, "transcript-line");
    row.id = "segment-" + i;
    row.tabIndex = -1;
    if (state.selection.has(i)) row.classList.add("selected");
    if (hit === i) row.classList.add("search-hit");
    const t = button(time(seg.start), () => playFrom(seg.start), "time-button");
    t.id = "play-line-" + i;
    t.disabled = Boolean(state.entry?.audio_expired);
    t.setAttribute("aria-label", "Play from " + time(seg.start));
    row.append(t);
    if (state.editing) {
      const wrap = element("div");
      const label = element(
        "label",
        "Words at " + time(seg.start),
        "edit-line-label",
      );
      label.htmlFor = "edit-line-" + i;
      const field = element("textarea");
      field.id = label.htmlFor;
      field.rows = 2;
      field.value = seg.text;
      field.dataset.index = i;
      field.oninput = () => {
        state.dirty = true;
        state.transcriptEditVersion++;
        text("editStatus", "unsaved");
      };
      wrap.append(label, field);
      row.append(wrap);
    } else if (state.selecting) {
      const label = element("label", null, "line-select");
      const check = element("input");
      check.type = "checkbox";
      check.checked = state.selection.has(i);
      check.setAttribute("aria-label", "Select line at " + time(seg.start));
      check.onchange = () => {
        check.checked ? state.selection.add(i) : state.selection.delete(i);
        row.classList.toggle("selected", check.checked);
        updateSelection();
      };
      label.append(check, element("span", seg.text, "transcript-words"));
      row.append(label);
    } else row.append(element("p", seg.text, "transcript-words"));
    box.append(row);
  });
  if (!segments.length) box.append(element("p", "No text", "empty"));
  $("editActions").hidden = !state.editing;
  $("selectionTools").hidden = !state.selecting;
  updateSelection();
}
function updateSelection() {
  text("selectionCount", `${state.selection.size} ${state.selection.size === 1 ? "line" : "lines"}`);
  $("reviewShare").disabled = !state.selection.size;
}
async function loadTasks() {
  if (hasDraft()) return;
  const selected = state.selected,
    editorGeneration = state.editorGeneration,
    requestId = ++state.taskRequest;
  const result = await api(
    "/freebee/api/tasks?entry=" + encodeURIComponent(selected),
  );
  if (
    state.selected !== selected ||
    requestId !== state.taskRequest ||
    editorGeneration !== state.editorGeneration ||
    hasDraft()
  )
    return;
  state.tasks = result.tasks || [];
  const box = $("tasks");
  box.replaceChildren();
  for (const task of state.tasks) {
    const row = element("div", null, "task-row");
    row.id = "task-" + task.id;
    row.tabIndex = -1;
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", task.text);
    row.append(element("p", task.text, "spoken"));
    const timed = !task.source_changed && Number.isFinite(task.source_start) && task.source_start >= 0 &&
      (task.source_timing_available === true || (typeof demo !== "undefined" && demo));
    const source = button(
      timed ? time(task.source_start) : "Source timing unavailable",
      () => {
        const segments = state.entry.transcript?.segments || [];
        const at = task.source_start || 0;
        let i = segments.findIndex((s) => s.start <= at && at < s.end);
        if (i < 0)
          i = segments.reduce(
            (prior, s, index) => (s.start <= at ? index : prior),
            0,
          );
        const e = $("segment-" + Math.max(0, i));
        e?.focus();
        e?.scrollIntoView({ block: "nearest" });
        playFrom(task.source_start || 0);
      },
      "text-action source",
    );
    source.setAttribute(
      "aria-label",
      timed ? `Play task source at ${time(task.source_start)}: ${task.text}` : `Source timing unavailable: ${task.text}`,
    );
    source.disabled = !timed || Boolean(state.entry?.audio_expired);
    row.append(source);
    const controls = element("div", null, "task-controls");
    if (task.approved && !task.source_changed)
      controls.append(element("span", "Approved", "task-approved"));
    else {
      if (task.source_changed)
        row.append(element("p", "Source changed", "attention"));
      const approve = button("Approve", async () => {
        try {
          if (await saveTask(task, { approved: true })) notice("Approved");
        } catch (e) {
          failure(e);
        }
      });
      approve.setAttribute("aria-label", "Approve: " + task.text);
      approve.dataset.taskMutation = "true";
      controls.append(approve);
    }
    const edit = button("Edit", () => editTask(task, row));
    edit.setAttribute("aria-label", "Edit task: " + task.text);
    const dismiss = button("Dismiss", async () => {
      try {
        if (!(await saveTask(task, { dismissed: true }))) return;
        notice("Dismissed");
        const undo = button("Undo", async () => {
          try {
            if (await saveTask(task, { dismissed: false })) notice("Restored");
          } catch (e) {
            failure(e);
          }
        });
        $("notice").append(" ", undo);
        undo.focus();
      } catch (e) {
        failure(e);
      }
    });
    dismiss.setAttribute("aria-label", "Dismiss: " + task.text);
    edit.dataset.taskMutation = dismiss.dataset.taskMutation = "true";
    controls.append(edit, dismiss);
    row.append(controls);
    box.append(row);
  }
  if (!state.tasks.length) box.append(element("p", "No tasks", "empty"));
}
async function saveTask(task, changes) {
  const sourceRevision = state.entry?.revision;
  if (
    !("dismissed" in changes) &&
    (state.selected !== task.entry_id ||
      state.entry?.id !== task.entry_id ||
      typeof sourceRevision !== "string" ||
      !sourceRevision ||
      sourceRevision !== task.current_source_revision)
  ) {
    $("conflict").hidden = false;
    throw new Error("The source changed. Reload before reviewing this task.");
  }
  const request = state.taskMutationRequest = (state.taskMutationRequest || 0) + 1;
  const selected = state.selected, editorGeneration = state.editorGeneration,
    transcriptEditor = state.editing, episodeEditor = state.episodeEditing;
  let taskEditor = state.taskEditing;
  const unrelatedEditor = transcriptEditor || episodeEditor ||
    (taskEditor !== null && (taskEditor !== task.id || "dismissed" in changes));
  const current = () => request === state.taskMutationRequest &&
    selected === state.selected && editorGeneration === state.editorGeneration &&
    taskEditor === state.taskEditing && transcriptEditor === state.editing &&
    episodeEditor === state.episodeEditing;
  await api("/freebee/api/tasks/" + encodeURIComponent(task.id), "PATCH", {
    text: task.text,
    approved: Boolean(task.approved),
    due: task.due || null,
    ...changes,
    source_revision: sourceRevision,
  });
  // A completed mutation can outlive its editor or run from Undo while another
  // draft is open. Only its original view may refresh, clear or regain focus.
  if (!current() || unrelatedEditor) return false;
  state.taskEditing = null;
  taskEditor = null;
  state.taskDirty = false;
  await loadTasks();
  if (state.listMode === "review") await listing();
  if (!current()) return false;
  $("task-" + task.id)?.focus();
  return true;
}
function editTask(task, row) {
  if (hasDraft()) {
    notice("Save or cancel edits first.");
    return;
  }
  state.editorGeneration++;
  state.taskEditing = task.id;
  state.taskDirty = false;
  for (const control of document.querySelectorAll("[data-task-mutation]"))
    control.disabled = true;
  const form = element("form", null, "task-edit");
  const textLabel = element("label", "Task");
  const input = element("textarea");
  input.value = task.text;
  input.id = "task-text-" + task.id;
  textLabel.htmlFor = input.id;
  const dueLabel = element("label", "Due");
  const due = element("input");
  due.type = "datetime-local";
  due.id = "task-due-" + task.id;
  dueLabel.htmlFor = due.id;
  if (task.due) {
    const d = new Date(task.due);
    due.value = new Date(d.getTime() - d.getTimezoneOffset() * 60000)
      .toISOString()
      .slice(0, 16);
  }
  const save = element("button", "Save");
  save.type = "submit";
  const cancel = button("Cancel", () => {
    state.taskEditing = null;
    state.taskDirty = false;
    for (const control of document.querySelectorAll("[data-task-mutation]"))
      control.disabled = false;
    form.remove();
    row.focus();
  });
  input.oninput = due.oninput = () => {
    state.taskDirty = true;
  };
  form.append(textLabel, input, dueLabel, due, save, cancel);
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (form.getAttribute("aria-busy") === "true") return;
    form.setAttribute("aria-busy", "true");
    for (const control of [input, due, save, cancel]) control.disabled = true;
    try {
      if (await saveTask(task, {
        text: input.value,
        due: due.value ? new Date(due.value).toISOString() : null,
      })) notice("Saved");
    } catch (error) {
      failure(error);
    } finally {
      form.removeAttribute("aria-busy");
      for (const control of [input, due, save, cancel])
        control.disabled = false;
    }
  };
  row.append(form);
  input.focus();
}
async function saveCorrections() {
  clearError();
  const selected=state.selected, entry=state.entry, generation=state.editorGeneration,
    draftVersion=state.transcriptEditVersion, request=++state.correctionRequest;
  const current=()=>request===state.correctionRequest && selected===state.selected && entry===state.entry &&
    generation===state.editorGeneration && state.editing;
  try {
    const segments = entry.transcript.segments.map((s) => ({ ...s }));
    for (const field of $("segments").querySelectorAll("textarea"))
      segments[Number(field.dataset.index)].text = field.value;
    await api("/freebee/api/entries/"+encodeURIComponent(selected)+"/correct","POST",{segments,revision:entry.revision});
    if (!current()) return;
    if (draftVersion!==state.transcriptEditVersion) {
      $("conflict").hidden=false;
      text("editStatus","Earlier edit saved; newer draft retained. Review the current source before saving again.");
      return;
    }
    state.dirty=false;state.editing=false;
    await loadNote(selected);
    if (selected!==state.selected || hasDraft() || generation!==state.editorGeneration) return;
    notice("Saved");$("editTranscript").focus();
  } catch(e) { if(current()) failure(e); }
}
function chooseLines() {
  if (hasDraft()) {
    notice("Save or cancel edits first.");
    return;
  }
  state.selecting = true;
  state.selection.clear();
  renderSegments();
  $("segments").querySelector("input")?.focus();
  notice("Select lines");
}
function grantCurrent() {
  if (!state.entry || hasDraft()) {
    notice(hasDraft() ? "Save or cancel edits first." : "Select a session");
    return;
  }
  if (!state.selection.size)
    (state.entry.transcript?.segments || []).forEach((_, i) =>
      state.selection.add(i),
    );
  if (!state.selection.size) return;
  reviewSharing();
}
async function loadBookmarks(id) {
  const request = ++state.bookmarkRequest;
  const result = await api(
    "/freebee/api/integrations/bookmarks?recording_id=" +
      encodeURIComponent(id),
  );
  if (request !== state.bookmarkRequest || state.selected !== id) return;
  const box = $("bookmarks");
  box.replaceChildren();
  if (!result.bookmarks?.length) return;
  box.append(element("h3", "Bookmarks"));
  for (const mark of result.bookmarks) {
    const row = element("div", null, "inline-tools bookmark-row");
    const play = button(
      time(mark.start),
      () => playFrom(mark.start),
      "time-button",
    );
    play.disabled = Boolean(state.entry?.audio_expired);
    play.setAttribute("aria-label", "Play bookmark at " + time(mark.start));
    const remove = button("Remove", async () => {
      try {
        await api(
          "/freebee/api/integrations/bookmarks/" + encodeURIComponent(mark.id),
          "DELETE",
        );
        await loadBookmarks(id);
        notice("Bookmark removed");
        if (state.selected === id) $("bookmarkSource").focus();
      } catch (e) {
        failure(e);
      }
    });
    remove.setAttribute("aria-label", "Remove bookmark at " + time(mark.start));
    row.append(play, element("span", mark.label || "Bookmark"), remove);
    box.append(row);
  }
}
async function addBookmark() {
  clearError();
  if (!state.entry || hasDraft()) return;
  const id = state.selected;
  const seconds =
    demo || state.entry.audio_expired
      ? state.sourceTime
      : $("audio").currentTime;
  try {
    await api("/freebee/api/integrations/bookmarks", "POST", {
      request_id: crypto.randomUUID(),
      recording_id: id,
      revision: state.entry.revision,
      start: Math.max(0, Math.min(seconds, state.entry.duration_s || 0)),
      origin: "dashboard",
    });
    await loadBookmarks(id);
    if (state.selected === id) $("bookmarks").closest("details").open = true;
    notice("Bookmark saved");
  } catch (e) {
    failure(e);
  }
}
async function copySource() {
  if (!state.selected) return;
  const seconds =
    demo || state.entry?.audio_expired
      ? state.sourceTime
      : $("audio").currentTime;
  const url = new URL(location.pathname, location.origin);
  if (demo) url.search = "?demo=1";
  url.hash = new URLSearchParams({
    recording: state.selected,
    at: String(Math.round(seconds * 100) / 100),
  }).toString();
  try {
    await navigator.clipboard.writeText(url.href);
    notice("Link copied");
  } catch {
    notice(url.href);
  }
}
function selectedRequest() {
  return {
    recording_ids: [state.selected],
    fields: ["title", "transcript"],
    segment_indexes: {
      [state.selected]: [...state.selection].sort((a, b) => a - b),
    },
    max_characters: 16000,
  };
}
function previewText(preview) {
  return (preview.records || [])
    .map((record) =>
      [
        record.title || "Recording",
        ...(record.transcript?.segments || []).map(
          (s) => `${time(s.start)}  ${s.text}`,
        ),
        record.summary || "",
      ]
        .filter(Boolean)
        .join("\n"),
    )
    .join("\n\n");
}
async function reviewSharing() {
  clearError();
  state.shareOrigin = document.activeElement;
  try {
    const id = state.selected,
      revision = state.entry?.revision;
    state.previewRequest = selectedRequest();
    const preview = await api(
      "/freebee/api/shares/preview",
      "POST",
      state.previewRequest,
    );
    if (
      state.selected !== id ||
      state.entry?.revision !== revision ||
      hasDraft()
    )
      return;
    state.preview = preview;
    text("sharePreview", previewText(state.preview));
    const included = state.preview.records.reduce(
      (n, r) => n + (r.transcript?.segments || []).length,
      0,
    );
    text(
      "shareDescription",
      `${included}/${state.selection.size} ${state.selection.size === 1 ? "line" : "lines"} / ${state.preview.characters} chars / read-only / no audio`,
    );
    $("shareReviewed").checked = false;
    $("shareName").value = "";
    $("shareDialog").showModal();
    $("sharePreview").focus();
  } catch (e) {
    failure(e);
  }
}
function downloadFile(name, data, type = "application/json") {
  const url = URL.createObjectURL(new Blob([data], { type }));
  const a = element("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
async function createShare(event) {
  event.preventDefault();
  clearError();
  if (!$("shareReviewed").checked) return;
  try {
    const result = await api("/freebee/api/shares", "POST", {
      ...state.previewRequest,
      name: $("shareName").value,
      expires_in_seconds: Number($("shareExpiry").value),
      reviewed: true,
      preview_digest: state.preview.preview_digest,
    });
    downloadFile(
      "bee-client.json",
      JSON.stringify(
        {
          base_url: location.origin,
          id: result.share.id,
          token: result.credential.token,
        },
        null,
        2,
      ),
    );
    $("shareDialog").close();
    state.preview = null;
    state.previewRequest = null;
    page("sharing");
    notice(`Grant exported: ${result.share.name}`);
  } catch (e) {
    failure(e);
  }
}
async function loadShares() {
  const result = await api("/freebee/api/shares");
  const box = $("shares");
  const focused = document.activeElement;
  const focusedShare = box.contains(focused)
    ? focused.closest(".share-row")?.dataset.share
    : null;
  const wasRevoke = focused?.dataset.action === "revoke";
  box.replaceChildren();
  const shares = result.shares || [];
  for (const share of shares) {
    const row = element("section", null, "share-row");
    row.dataset.share = share.id;
    const heading = element("h3", share.name || "Grant");
    heading.id = "share-title-" + share.id;
    heading.tabIndex = -1;
    row.append(heading);
    const expired = epoch(share.expires_at) < Date.now();
    row.append(
      element(
        "p",
        share.revoked
          ? "revoked"
          : expired
            ? "expired"
            : date(share.expires_at),
      ),
    );
    row.append(
      element(
        "p",
        `${share.recording_ids?.length ?? 0} sessions / ${(share.fields || []).join(", ")}`,
        "help",
      ),
    );
    if (!share.revoked && !expired) {
      const revoke = button("Revoke", async () => {
        try {
          await api(
            "/freebee/api/shares/" + encodeURIComponent(share.id),
            "DELETE",
          );
          await loadShares();
          notice("Revoked");
        } catch (e) {
          failure(e);
        }
      });
      revoke.id = "revoke-" + share.id;
      revoke.dataset.action = "revoke";
      revoke.setAttribute("aria-label", "Revoke: " + (share.name || "Grant"));
      row.append(revoke);
    }
    box.append(row);
  }
  if (!shares.length) box.append(element("p", "No grants", "empty"));
  if (
    focusedShare &&
    state.page === "sharing" &&
    document.activeElement === document.body
  )
    (
      (wasRevoke && $("revoke-" + focusedShare)) ||
      $("share-title-" + focusedShare) ||
      $("sharingTitle")
    ).focus();
}
async function loadPrivacy() {
  const p = await api("/freebee/api/privacy");
  const vault = p.vault || {};
  text(
    "vaultState",
    vault.encrypted && vault.state === "unlocked"
      ? `AES-GCM / unlocked / ${vault.key_provider || (demo ? "synthetic key" : "Keychain")}`
      : vault.state === "locked"
        ? "locked"
        : "unconfirmed",
  );
  text(
    "vaultRecords",
    vault.records == null ? "Unknown" : String(vault.records),
  );
  $("storageWarning").hidden = !p.legacy_files;
  if (p.legacy_files)
    text("storageWarning", "Legacy application data needs migration.");
  state.retention = {
    days: p.retention?.days ?? null,
    audio_days: p.retention?.audio_days ?? null,
  };
  setRetentionChoice("keepNotes", state.retention.days);
  setRetentionChoice("keepAudio", state.retention.audio_days);
}
function setRetentionChoice(id, days) {
  const value = days == null ? "" : String(days);
  const select = $(id);
  if (![...select.options].some((o) => o.value === value)) {
    const option = element("option", `${days}d (current)`);
    option.value = value;
    select.append(option);
  }
  select.value = value;
}
function retentionValues() {
  return {
    days: $("keepNotes").value ? Number($("keepNotes").value) : null,
    audio_days: $("keepAudio").value ? Number($("keepAudio").value) : null,
  };
}
async function saveRetention(event) {
  event.preventDefault();
  clearError();
  try {
    const values = retentionValues();
    await api("/freebee/api/privacy/retention", "PUT", values);
    state.retention = values;
    notice("Retention saved");
  } catch (e) {
    failure(e);
  }
}
async function reviewExpiry() {
  clearError();
  try {
    const values = retentionValues();
    if (
      !state.retention ||
      values.days !== state.retention.days ||
      values.audio_days !== state.retention.audio_days
    ) {
      notice("Save retention first");
      return;
    }
    state.expiry = await api(
      "/freebee/api/privacy/retention/preview",
      "POST",
      retentionValues(),
    );
    text(
      "expiryDescription",
      `${state.expiry.records ?? 0} sessions / ${state.expiry.audio_recordings ?? 0} audio-only`,
    );
    text(
      "expiryPreview",
      JSON.stringify(
        {
          sessions: state.expiry.recording_ids || [],
          audio_only: state.expiry.audio_ids || [],
        },
        null,
        2,
      ),
    );
    $("expiryDialog").showModal();
    $("cancelExpiry").focus();
  } catch (e) {
    failure(e);
  }
}
function acceptLiveEvent(event) {
  if (!event.id) return;
  let live = state.liveSessions.get(event.id);
  if (!live) {
    live = { segments: [], final: false };
    state.liveSessions.set(event.id, live);
  }
  if (event.type === "recording") {
    state.liveId = event.id;
    live.segments = [];
    live.final = false;
    if (state.wantLive && !hasDraft()) {
      state.wantLive = false;
      showLive();
    }
  } else if (event.type === "caption" && !live.final) {
    live.segments.push(...(event.segments || []));
  } else if (event.type === "transcript_final") {
    live.segments = event.segments || [];
    live.final = true;
  }
  if (event.id !== state.liveId) return;
  state.live = live.segments;
  renderCaptions(live.final);
  if (event.type === "caption" && $("readCaptions").checked)
    announce((event.segments || []).map((s) => s.text).join(" "));
  if (live.final) text("captionHint", "");
  while (state.liveSessions.size > 10) {
    const oldest = state.liveSessions.keys().next().value;
    if (oldest === state.liveId) break;
    state.liveSessions.delete(oldest);
  }
}
async function poll() {
  let statusReceived = false;
  try {
    const s = await api("/freebee/api/status");
    renderStatus(s);
    statusReceived = true;
    const result = await api(
      "/freebee/api/events?after=" +
        state.cursor +
        "&instance=" +
        encodeURIComponent(state.instance || ""),
    );
    if (
      state.instance &&
      result.instance_id &&
      state.instance !== result.instance_id
    ) {
      state.liveSessions.clear();
      state.live = [];
      state.liveId = null;
      await listing();
      if (state.selected) {
        if (hasDraft()) notice("Reconnected; draft retained");
        else await loadNote(state.selected);
      }
    }
    state.instance = result.instance_id || state.instance;
    if (state.updatesPaused) {
      notice("Updates resumed");
      state.updatesPaused = false;
    }
    state.cursor = result.cursor ?? state.cursor;
    for (const event of result.events || []) {
      if (event.type === "model_error") state.workerError = true;
      if (event.type === "model_ready") state.workerError = false;
      if (event.type === "caption_error" && event.id === state.liveId)
        text("captionHint", "caption error; audio retained");
      if (event.type === "decode_warning" && event.id === state.liveId)
        text("captionHint", "decode error; source retained");
      if (["recording", "caption", "transcript_final"].includes(event.type))
        acceptLiveEvent(event);
      if (event.type === "caption_backlog" && event.id === state.liveId)
        text("captionHint", "backlog");
      if (event.type === "entry_changed") {
        nativeReaders.sourcesChanged([event.id]);
        nativeReviewers.sourcesChanged([event.id]);
        if (event.id === state.selected) clearEpisodePreview();
        await listing();
        if (event.id === state.selected) {
          if (hasDraft()) {
            if (state.episodeEditing) $("episodeConflict").hidden = false;
            else $("conflict").hidden = false;
          } else if (event.status === "deleted") {
            state.selected = null;
            state.entry = null;
            $("savedNote").hidden = true;
            $("emptyNote").hidden = false;
            notice("Deleted");
          } else await loadNote(state.selected);
        }
        if (event.status === "deleted") {
          delete state.recallDrafts[event.id];
          delete recallRequests()[event.id]; persistRecallRequests();
          state.liveSessions.delete(event.id);
          if (event.id === state.liveId) {
            state.live = [];
            renderCaptions(true);
          }
        }
      }
    }
    if (state.selected && state.recallJobs.some(job => ["queued","running"].includes(job.state)))
      await loadRecallJobs(state.selected);
  } catch (e) {
    if (statusReceived) {
      state.updatesPaused = true;
      notice("Event stream paused");
    } else {
      renderStatus({
        model_ready: false,
        health: {
          phone: { connected: false, fresh: false },
          bee: { known: false, state: "unknown" },
          storage: { state: "unknown" },
          delivery: { state: "unknown" },
        },
      });
      text("micDetail", "no receiver report");
      text("workerState", "unavailable");
    }
  }
  setTimeout(poll, 1500);
}
document.querySelector(".wordmark").onclick = (e) => {
  e.preventDefault();
  page("notebook");
};
for (const control of document.querySelectorAll("[data-page]"))
  control.onclick = () => {
    state.wantLive = false;
    page(control.dataset.page);
  };
$("audio").onwaiting = () => { if (!state.entry?.audio_expired) { text("audioUnavailable","Preparing source-aligned playback…"); $("audioUnavailable").hidden=false; } };
$("audio").oncanplay = () => { $("audioUnavailable").hidden=true; };
$("audio").onerror = () => { if ($( "audio").getAttribute("src")) { text("audioUnavailable","Source-aligned playback is unavailable. Raw audio is retained; check session diagnostics."); $("audioUnavailable").hidden=false; } };
$("record").onclick = () => command("record");
$("dismissError").onclick = clearError;
$("mute").onclick = () => command("mute");
$("armWake").onclick = () => command("arm_wake");
$("disarmWake").onclick = () => command("disarm_wake");
$("connect").onclick = () => command("connect");
$("stop").onclick = () => command("stop");
$("showLive").onclick = showLive;
$("searchForm").onsubmit = (e) => {
  e.preventDefault();
  state.query = $("search").value.trim();
  listing().catch(failure);
};
$("sessionsMode").onclick = () => listMode("sessions");
$("reviewMode").onclick = () => listMode("review");
$("allRecordings").onclick = (e) => {
  e.preventDefault();
  if (hasDraft()) {
    notice("Save or cancel edits before leaving.");
    return;
  }
  document.querySelector(".notebook-layout").classList.remove("note-open");
  if (state.listMode === "review" && state.reviewReturn) {
    const saved = state.reviewReturn;
    $("recordings").scrollTop = saved.scroll;
    window.scrollTo(0, saved.windowScroll);
    const target = $("review-" + saved.id) || $("recordings").querySelector("button") || $("reviewMode");
    target.focus({preventScroll:true});
  } else $("search").focus();
};
$("historyDetails").ontoggle = () => loadHistory().catch(failure);
$("reprocessNote").onclick = async () => {
  if (hasDraft()) {notice("Save or cancel edits first.");return;}
  const id=state.selected, revision=state.entry?.revision;
  if (!id || !revision) return;
  $("reprocessNote").disabled=true;
  try {
    await api("/api/entries/"+encodeURIComponent(id)+"/reprocess","POST",{revision});
    notice("Selected recording queued. Earlier outputs remain in History.");
    if (state.selected===id) await loadNote(id);
  } catch(e) {failure(e);if (state.selected===id) $("reprocessNote").disabled=false;}
};
$("editTranscript").onclick = () => {
  if (hasDraft()) {
    notice("Save or cancel edits first.");
    return;
  }
  state.editorGeneration++;
  if (state.selecting) {
    state.selecting = false;
    state.selection.clear();
  }
  state.editing = true;
  renderSegments();
  $("segments").querySelector("textarea")?.focus();
};
$("saveTranscript").onclick = saveCorrections;
$("editEpisodes").onclick = editEpisodes;
$("episodeForm").onsubmit = saveEpisodes;
$("cancelEpisodes").onclick = cancelEpisodeEdit;
$("addEpisode").onclick = () => {
  if (!state.episodeEditing) return;
  const row = addEpisodeRow();
  if (row) {
    state.episodeDirty = true;
    clearEpisodePreview();
    row.querySelector("input")?.focus();
  }
};
$("tripLabel").oninput = () => { state.episodeDirty = true; clearEpisodePreview(); };
$("reloadEpisodes").onclick = () => {
  state.episodeEditing = null;
  state.episodeDirty = false;
  loadNote(state.selected).then(() => $("editEpisodes").focus()).catch(failure);
};
$("episodePreviewForm").onsubmit = previewEpisodes;
$("recallSubmitForm").onsubmit = submitRecall;
$("recallReviewed").onchange = updateRecallSubmit;
$("recallRemoteConsent").onchange = updateRecallSubmit;
$("recallRefresh").onclick = () => loadRecallJobs();
$("recallCheckSubmission").onclick = () => {
  const id = state.selected, pending = id && recallRequests()[id];
  if (pending) sendRecallRequest(id, pending);
};
$("episodeQuestion").oninput = clearEpisodePreview;
$("episodeIncludeLabels").onchange = clearEpisodePreview;
$("episodeWholeSession").onchange = $("episodeSelectedRanges").onchange = () => {
  clearEpisodePreview();
  $("episodeChoices").hidden = $("episodeWholeSession").checked;
};
$("cancelEdit").onclick = () => {
  state.editing = false;
  state.dirty = false;
  renderSegments();
  text("editStatus", "");
  $("editTranscript").focus();
};
$("loadLatest").onclick = () => {
  state.dirty = false;
  state.editing = false;
  state.taskEditing = null;
  state.taskDirty = false;
  state.episodeEditing = null;
  state.episodeDirty = false;
  clearEpisodePreview();
  loadNote(state.selected).catch(failure);
};
$("keepEditing").onclick = () => {
  $("conflict").hidden = true;
  $("segments").querySelector("textarea")?.focus();
};
$("summarySource").onclick = () => {
  $("segment-0")?.focus();
  $("segment-0")?.scrollIntoView({ block: "nearest" });
};
$("rewriteSummary").onclick = async () => {
  try {
    await api(
      "/freebee/api/entries/" + state.selected + "/summarize",
      "POST",
      {},
    );
    notice("Refresh queued");
  } catch (e) {
    failure(e);
  }
};
$("chooseShare").onclick = chooseLines;
$("selectAll").onclick = () => {
  state.entry.transcript.segments.forEach((s, i) => state.selection.add(i));
  renderSegments();
};
$("clearSelection").onclick = () => {
  state.selection.clear();
  renderSegments();
};
$("reviewShare").onclick = reviewSharing;
$("grantCurrent").onclick = grantCurrent;
$("sendNativeReader").onclick = () => nativeReaders.open({ origin: $("sendNativeReader") });
$("bookmarkSource").onclick = addBookmark;
$("copySource").onclick = copySource;
$("entryJson").onclick = () => {
  if (state.entry)
    downloadFile("bee-session.json", JSON.stringify(state.entry, null, 2));
};
$("cancelSelection").onclick = () => {
  state.selecting = false;
  state.selection.clear();
  renderSegments();
  $("chooseShare").focus();
};
$("shareForm").onsubmit = createShare;
$("cancelShare").onclick = () => {
  $("shareDialog").close();
};
$("shareDialog").addEventListener("close", () => {
  const origin =
    state.page === "sharing" ? $("sharingTitle") : state.shareOrigin;
  if (origin?.isConnected && origin.getClientRects().length) origin.focus();
});
$("chooseRecording").onclick = () => {
  if (state.entry) grantCurrent();
  else {
    page("notebook");
    $("search").focus();
    notice("Select a session");
  }
};
$("deleteNote").onclick = () => {
  if (hasDraft()) { notice("Save or cancel edits first."); return; }
  $("deleteDialog").showModal();
  $("cancelDelete").focus();
};
$("cancelDelete").onclick = () => {
  $("deleteDialog").close();
  $("deleteNote").focus();
};
$("confirmDelete").onclick = async () => {
  try {
    await api("/api/entries/" + encodeURIComponent(state.selected), "DELETE");
    state.selected = null;
    state.entry = null;
    state.dirty = false;
    state.episodeEditing = null;
    state.episodeDirty = false;
    state.episodeDocument = null;
    clearEpisodePreview();
    $("deleteDialog").close();
    $("savedNote").hidden = true;
    $("emptyNote").hidden = false;
    state.live = [];
    renderCaptions(true);
    await listing();
    notice("Deleted");
    $("search").focus();
  } catch (e) {
    failure(e);
  }
};
$("retentionForm").onsubmit = saveRetention;
$("reviewExpiry").onclick = reviewExpiry;
$("cancelExpiry").onclick = () => {
  $("expiryDialog").close();
  $("reviewExpiry").focus();
};
$("applyExpiry").onclick = async () => {
  try {
    await api("/freebee/api/privacy/retention/apply", "POST", {
      ...retentionValues(),
      preview_digest: state.expiry.preview_digest,
      reviewed: true,
    });
    $("expiryDialog").close();
    await loadPrivacy();
    await listing();
    notice("Expired");
  } catch (e) {
    failure(e);
  }
};
$("downloadTasks").onclick = () => {
  if (demo) {
    notice("Synthetic data");
    return;
  }
  location.href = "/freebee/export/tasks." + $("exportFormat").value;
};
$("captionTiming").onchange = async () => {
  state.preferencePending = true;
  $("captionTiming").disabled = true;
  try {
    const p = await api("/freebee/api/preferences", "PUT", {
      caption_chunk_seconds: Number($("captionTiming").value),
    });
    if (state.status)
      state.status.caption_chunk_seconds = p.caption_chunk_seconds;
    notice("Window saved");
  } catch (e) {
    $("captionTiming").value = String(state.status?.caption_chunk_seconds || 4);
    failure(e);
  } finally {
    state.preferencePending = false;
    $("captionTiming").disabled = false;
  }
};
$("captionSize").onchange = () =>
  document.documentElement.style.setProperty(
    "--caption-size",
    $("captionSize").value + "rem",
  );
$("jumpNewest").onclick = () => {
  $("captions").scrollTop = $("captions").scrollHeight;
  $("jumpNewest").hidden = true;
};
$("captions").onscroll = () => {
  $("jumpNewest").hidden =
    $("captions").scrollHeight -
      $("captions").scrollTop -
      $("captions").clientHeight <
    70;
};
$("demoState").onchange = () => {
  demoCommand = null;
  demoState = $("demoState").value;
  renderStatus(demoHealth());
  if (["recording", "offline"].includes(demoState)) {
    state.live = [...synthetic.transcript.segments];
    showLive();
    renderCaptions();
  }
};
$("helpButton").onclick = () => {
  $("helpDialog").showModal();
  $("closeHelp").focus();
};
$("closeHelp").onclick = () => $("helpDialog").close();
$("helpDialog").addEventListener("close", () => $("helpButton").focus());
try {
  $("enableKeys").checked = localStorage.getItem("bee.singleKeys") !== "off";
} catch {}
$("enableKeys").onchange = () => {
  try {
    localStorage.setItem(
      "bee.singleKeys",
      $("enableKeys").checked ? "on" : "off",
    );
  } catch {}
};
document.addEventListener("keydown", (event) => {
  if (
    event.defaultPrevented ||
    event.isComposing ||
    event.repeat ||
    event.metaKey ||
    event.ctrlKey ||
    event.altKey
  )
    return;
  if (document.querySelector("dialog[open]")) return;
  if (
    event.target.closest('input,textarea,select,[contenteditable="true"],audio')
  )
    return;
  if (event.key === "Escape") {
    if (hasDraft()) {
      notice("Draft retained");
      (state.editing
        ? $("saveTranscript")
        : state.episodeEditing
          ? $("saveEpisodes")
          : document.querySelector('.task-edit button[type="submit"]')
      )?.focus();
    } else if (state.selecting) $("cancelSelection").click();
    else
      for (const details of document.querySelectorAll(
        ".console-head details[open]",
      ))
        details.open = false;
    return;
  }
  if (!$("enableKeys").checked) return;
  const key = event.key.toLowerCase();
  const sessionKeys = {
    e: "editTranscript",
    g: "grantCurrent",
    b: "bookmarkSource",
  };
  const controls = {
    r: "record",
    m: "mute",
    c: "connect",
    d: "stop",
    l: "showLive",
    "?": "helpButton",
  };
  if (key === "/") {
    event.preventDefault();
    page("notebook");
    $("search").focus();
  } else if (key === "j" || key === "k") {
    if (state.page !== "notebook" || state.listMode !== "sessions" || !state.entries.length) return;
    event.preventDefault();
    const index = state.entries.findIndex((e) => e.id === state.selected);
    const next =
      index < 0
        ? 0
        : Math.max(
            0,
            Math.min(state.entries.length - 1, index + (key === "j" ? 1 : -1)),
          );
    loadNote(state.entries[next].id, true).catch(failure);
  } else {
    const id =
      controls[key] ||
      (state.page === "notebook" && state.selected && sessionKeys[key]);
    const control = id && $(id);
    if (control && !control.disabled && !control.hidden) {
      event.preventDefault();
      control.click();
    }
  }
});
window.addEventListener("beforeunload", (e) => {
  if (hasUnsaved()) {
    e.preventDefault();
    e.returnValue = "";
  }
});
async function openSourceLink(
  fragment = new URLSearchParams(location.hash.slice(1)),
) {
  if (fragment.has("watch_review")) return reviewWatchLink(fragment);
  const id = fragment.get("recording");
  if (!id) return;
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(id))
    throw new Error("The recording link is invalid.");
  const seconds = Number(fragment.get("at") || 0);
  if (!Number.isFinite(seconds) || seconds < 0)
    throw new Error("The recording time is invalid.");
  const opened = await loadNote(id, true);
  if (opened === false) return;
  state.sourceTime = seconds;
  const segments = state.entry?.transcript?.segments || [];
  let index = segments.findIndex((s) => s.start <= seconds && seconds < s.end);
  if (index < 0)
    index = segments.reduce(
      (prior, s, i) => (s.start <= seconds ? i : prior),
      0,
    );
  const line = $("segment-" + index);
  line?.focus();
  line?.scrollIntoView({ block: "nearest" });
  if (!demo && !state.entry?.audio_expired && sourceTimingReady()) $("audio").currentTime = seconds;
  const receipt = fragment.get("handoff");
  if (receipt && !demo) {
    if (!/^[A-Za-z0-9_-]{1,128}$/.test(receipt))
      throw new Error("The handoff link is invalid.");
    const sourceRevision = state.entry.revision;
    const report = async () => {
      if (state.selected !== id || state.entry?.revision !== sourceRevision)
        return;
      await api(
        "/freebee/api/integrations/handoffs/" +
          encodeURIComponent(receipt) +
          "/opened",
        "POST",
        { revision: sourceRevision },
      );
      notice("Handoff opened");
    };
    if (document.visibilityState === "visible") await report();
    else
      document.addEventListener("visibilitychange", function visible() {
        if (document.visibilityState === "visible") {
          document.removeEventListener("visibilitychange", visible);
          if (state.selected === id) report().catch(failure);
        }
      });
  }
}
async function reviewWatchLink(fragment) {
  if (state.watchBusy) throw new Error("Watch action pending");
  if (hasDraft()) throw new Error("Save or cancel edits first.");
  const openDialog = document.querySelector("dialog[open]");
  if (openDialog && openDialog.id !== "watchDialog")
    throw new Error("Close the current dialog first.");
  const keys = [
    "watch_review",
    "recording",
    "at",
    "grant",
    "revision",
    "request",
    "watch_request",
  ];
  const supplied = [...fragment.keys()];
  if (
    fragment.get("watch_review") !== "1" ||
    supplied.length !== keys.length ||
    keys.some((key) => !fragment.has(key))
  )
    throw new Error("Invalid watch source link");
  const rawTime = fragment.get("at"),
    rawWatch = fragment.get("watch_request");
  if (
    !/^(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(rawTime) ||
    !/^[1-9]\d{0,9}$/.test(rawWatch)
  )
    throw new Error("Invalid watch source time or identity");
  const start = Number(rawTime),
    watch = Number(rawWatch);
  if (!Number.isFinite(start) || watch >= 2 ** 31)
    throw new Error("Invalid watch source time or identity");
  const binding = {
    recording_id: fragment.get("recording"),
    revision: fragment.get("revision"),
    start,
    grant_id: fragment.get("grant"),
    request_id: fragment.get("request"),
    watch_request_id: watch,
  };
  const serial = ++state.watchReviewSerial,
    hash = location.hash,
    selected = state.selected,
    currentPage = state.page;
  clearError();
  const preview = await api(
    "/freebee/api/integrations/watch/preview",
    "POST",
    binding,
  );
  if (
    serial !== state.watchReviewSerial ||
    hash !== location.hash ||
    selected !== state.selected ||
    currentPage !== state.page ||
    hasDraft()
  )
    return;
  state.watchPreview = preview;
  state.watchOrigin = document.activeElement;
  state.watchDisposition = null;
  state.wantLive = false;
  text(
    "watchMeta",
    `${preview.title} / ${time(preview.start)} / ${preview.grant_name}`,
  );
  text("watchQuote", preview.text);
  text("watchStatus", "");
  $("watchDialog").showModal();
  $("watchQuote").focus();
}
async function confirmWatch(action) {
  if (state.watchBusy || !state.watchPreview) return;
  if (hasDraft()) {
    failure(new Error("Save or cancel edits first."));
    return;
  }
  const preview = state.watchPreview;
  state.watchBusy = true;
  clearError();
  for (const id of ["watchOpen", "watchBookmark", "watchCancel"])
    $(id).disabled = true;
  text("watchStatus", action === "open" ? "opening" : "saving");
  try {
    const result = await api(
      "/freebee/api/integrations/watch/confirm",
      "POST",
      { preview_digest: preview.preview_digest, action, reviewed: true },
    );
    if (action === "open") {
      const url = new URL(result.receipt.source_url);
      state.watchDisposition = "opened";
      $("watchDialog").close();
      history.replaceState(
        null,
        "",
        location.pathname + location.search + url.hash,
      );
      await openSourceLink(new URLSearchParams(url.hash.slice(1)));
      if (demo) notice("Preview source");
    } else {
      state.watchDisposition = "bookmarked";
      $("watchDialog").close();
      if (state.selected === preview.recording_id)
        await loadBookmarks(state.selected);
      notice("Bookmark saved");
    }
  } catch (error) {
    text("watchStatus", "");
    failure(error);
  } finally {
    state.watchBusy = false;
    for (const id of ["watchOpen", "watchBookmark", "watchCancel"])
      $(id).disabled = false;
  }
}
$("watchOpen").onclick = () => confirmWatch("open");
$("watchBookmark").onclick = () => confirmWatch("bookmark");
$("watchCancel").onclick = () => $("watchDialog").close();
$("watchDialog").addEventListener("cancel", (event) => {
  if (state.watchBusy) event.preventDefault();
});
$("watchDialog").addEventListener("close", () => {
  state.watchReviewSerial++;
  state.watchPreview = null;
  if (state.watchDisposition === "opened") return;
  if (new URLSearchParams(location.hash.slice(1)).has("watch_review"))
    history.replaceState(null, "", location.pathname + location.search);
  const origin = state.watchOrigin;
  if (
    origin?.isConnected &&
    origin !== document.body &&
    origin.getClientRects().length
  )
    origin.focus();
  else (state.selected ? $("noteTitle") : $("search")).focus();
});
async function consumeBrowserTicket(fragment) {
  if (fragment.has("ticket")) {
    const tickets = fragment.getAll("ticket");
    fragment.delete("ticket");
    history.replaceState(
      null,
      "",
      location.pathname +
        location.search +
        (fragment.size ? "#" + fragment.toString() : ""),
    );
    if (tickets.length !== 1 || !tickets[0])
      throw new Error("Invalid access link. Use freebee open.");
    if (!demo) await api("/freebee/login", "POST", { ticket: tickets[0] });
  }
  return fragment;
}
function ensurePolling() {
  if (!state.pollStarted) {
    state.pollStarted = true;
    poll();
  }
}
async function navigateSource(refresh = false) {
  const fragment = new URLSearchParams(location.hash.slice(1)),
    hadTicket = fragment.has("ticket");
  await consumeBrowserTicket(fragment);
  if (hadTicket) clearError();
  ensurePolling();
  if (refresh || hadTicket) await listing();
  await openSourceLink(fragment);
}
window.addEventListener("hashchange", () =>
  navigateSource().catch(failure).finally(ensurePolling),
);
$("demoBanner").hidden = !demo;
navigateSource(true).catch(failure).finally(ensurePolling);

$("demoVision").onchange = () => {
  const v = $("demoVision").value;
  const filter =
    v === "none"
      ? "none"
      : v === "grayscale"
        ? "grayscale(1)"
        : `url(#cvd-${v})`;
  $("appRoot").style.filter = filter;
  for (const dialog of document.querySelectorAll("dialog"))
    dialog.style.filter = filter;
};
