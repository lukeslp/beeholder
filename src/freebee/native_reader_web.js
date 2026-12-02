/* Owner-console full-recording reader enrollment. No credential is persisted by this module.
 * Hook: BeeholderNativeReaders.mount({root, api, getRecordings, hasDraft, notice,
 *   downloadFile?, idPrefix?}) -> {open({origin?}), refresh(), sourcesChanged(changedIds?), destroy()}.
 * api uses the console's authenticated owner session. Opening selects nothing implicitly.
 */
(function (global) {
  "use strict";
  const FIELDS = ["title", "summary", "transcript"];
  const CAPABILITIES = new Map([
    ["corrections", "Correct current transcripts"],
    ["tasks", "Edit, approve and dismiss tasks"],
    ["history", "Read previous versions of selected recordings"],
    ["context", "Edit episode labels, ranges and selected context"],
    ["watch", "Review existing Gadget Open/Bookmark handoffs"],
  ]);
  const HEX = /^[0-9a-f]{64}$/;
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
  const COPY_LIMIT = "Revocation and expiry stop future server reads. Offline copies already imported to a phone may remain until deleted on that phone.";
  let instances = 0;

  function mount(options) {
    if (!options?.root || typeof options.api !== "function" || typeof options.getRecordings !== "function")
      throw new TypeError("Native readers require a root, owner API and existing recordings provider");
    if (options.mode != null && !["reader", "reviewer"].includes(options.mode)) throw new TypeError("Unknown native access profile");
    const reviewer = options.mode === "reviewer";
    const API = reviewer ? "/freebee/api/native-reviewers" : "/freebee/api/native-readers";
    const kind = reviewer ? "beeholder-native-reviewer" : "beeholder-native-reader";
    const createLabel = reviewer ? "Create review access & export file" : "Create reader & export file";
    const fileName = kind + ".json";
    const doc = options.root.ownerDocument || global.document;
    const prefix = options.idPrefix || "native-reader-" + (++instances);
    if (!/^[a-zA-Z][a-zA-Z0-9_-]*$/.test(prefix)) throw new TypeError("Invalid component identifier");
    const now = () => global.performance.now();
    const sourceMap = () => new Map((options.getRecordings() || []).filter(record =>
      record && typeof record.id === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(record.id) && !["deleted", "recording"].includes(record.status)
    ).map(record => [record.id, record]));
    const hasDraft = () => Boolean(options.hasDraft?.());
    let destroyed = false, serial = 0, listSerial = 0, revision = 0, timer = null;
    let busy = null, preview = null, pending = null, origin = null, readers = [];
    let selected = new Set();
    const controls = [];
    const fieldControls = new Map();
    const capabilityControls = new Map();
    const sameCapabilities = (value, expected) => reviewer
      ? sameSet(value?.capabilities, expected?.capabilities || [])
      : !Object.prototype.hasOwnProperty.call(value || {}, "capabilities");
    const el = (tag, text, className) => {
      const node = doc.createElement(tag);
      if (text != null) node.textContent = text;
      if (className) node.className = className;
      return node;
    };
    const button = (label, action) => {
      const node = el("button", label);
      node.type = "button";
      node.addEventListener("click", action);
      return node;
    };
    const identified = (node, suffix) => { node.id = prefix + "-" + suffix; return node; };
    const status = (node) => { node.setAttribute("role", "status"); node.setAttribute("aria-live", "polite"); return node; };
    const announce = (message) => {
      if (dialog.open) dialogStatus.textContent = message;
      else { listStatus.textContent = message; options.notice?.(message); }
    };
    const error = (message) => { dialogError.hidden = false; dialogError.textContent = message; dialogError.focus(); };
    const clearError = () => { dialogError.hidden = true; dialogError.textContent = ""; };
    const date = (seconds) => Number.isFinite(Number(seconds))
      ? new Date(Number(seconds) * 1000).toLocaleString() : "Expiry unavailable";
    const fieldsLabel = (fields) => fields.length ? fields.join(", ") : "No text fields";
    const sameSet = (a, b) => Array.isArray(a) && a.length === b.length && new Set(a).size === a.length && [...a].sort().join("\n") === [...b].sort().join("\n");
    const validOrigin = (value) => {
      try {
        const url = new global.URL(value);
        return !url.username && !url.password && !url.search && !url.hash && url.origin === value &&
          (url.protocol === "https:" && !url.port || url.protocol === "http:" &&
            ["127.0.0.1", "localhost"].includes(url.hostname) && Number(url.port) >= 1024);
      } catch (_) { return false; }
    };

    const section = el("section", null, "native-readers");
    const sectionTitle = identified(el("h3", reviewer ? "Beeholder native review access" : "Beeholder read access"), "list-title");
    sectionTitle.tabIndex = -1;
    const listStatus = status(identified(el("p", "Readers have not been loaded.", "meta"), "list-status"));
    const refreshButton = identified(button("Refresh Beeholder readers", () => refresh()), "refresh");
    const list = identified(el("div"), "list");
    section.setAttribute("aria-labelledby", sectionTitle.id);
    section.append(sectionTitle, el("p", reviewer ? "Separate permissions for native corrections, tasks, previous versions, context and watch review. Existing audio readers gain no permissions." : "Separate, read-only access to selected whole recordings. Excerpt-sharing grants are unchanged.", "help"),
      el("p", COPY_LIMIT, "help"), refreshButton, listStatus, list);
    if (reviewer) section.append(button("Set up native review...", () => open({origin:doc.activeElement})));
    options.root.append(section);

    const dialog = identified(el("dialog", null, "native-reader-dialog"), "dialog");
    const form = identified(el("form"), "form");
    const title = identified(el("h2", reviewer ? "Set up Beeholder native review" : "Send to Beeholder"), "title");
    title.tabIndex = -1;
    const description = identified(el("p", reviewer ? "Choose existing recordings and explicit review permissions. Their current title, summary and transcript are readable. No future recordings, audio, device controls, administration or model requests are included." : "Choose existing recordings and exactly what this phone may read. No future recordings are included."), "description");
    dialog.setAttribute("aria-labelledby", title.id);
    dialog.setAttribute("aria-describedby", description.id);
    const dialogError = status(identified(el("p", null, "dialog-error error"), "error"));
    dialogError.tabIndex = -1;
    dialogError.hidden = true;
    const dialogStatus = status(identified(el("p", "Nothing selected; no reader created.", "meta"), "status"));
    const sources = identified(el("fieldset"), "sources");
    sources.append(el("legend", "Existing recordings"));
    const sourceChoices = identified(el("div", null, "native-reader-source-choices"), "source-choices");
    sources.append(sourceChoices);
    const fields = el("fieldset");
    fields.hidden = reviewer;
    fields.append(el("legend", "Text fields · whole selected recordings"));
    for (const field of FIELDS) {
      const input = identified(el("input"), "field-" + field);
      input.type = "checkbox";
      input.value = field;
      const label = el("label", null, "check-label");
      label.append(input, el("span", field[0].toUpperCase() + field.slice(1)));
      fields.append(label);
      input.addEventListener("change", draftChanged);
      controls.push(input); fieldControls.set(field, input);
    }
    const audio = identified(el("input"), "audio");
    audio.type = "checkbox";
    const audioLabel = el("label", null, "check-label");
    audioLabel.hidden = reviewer;
    audioLabel.append(audio, el("span", "Include whole recording audio"));
    const audioNote = identified(el("p", "Audio access includes the full selected recordings, including speech outside any selected excerpt.", "help"), "audio-note");
    if (reviewer) audioNote.textContent = "Current text of selected recordings is included. Audio needs separate read access. Reading history does not restore old authority; copying historical text into the editor creates a new current revision.";
    audio.setAttribute("aria-describedby", audioNote.id);
    audio.addEventListener("change", draftChanged); controls.push(audio);
    const capabilities = identified(el("fieldset"), "capabilities");
    capabilities.hidden = !reviewer;
    capabilities.append(el("legend", "Native review permissions · select explicitly"));
    for (const [key, text] of CAPABILITIES) {
      const input = identified(el("input"), "capability-" + key); input.type = "checkbox";
      const choice = el("label", null, "check-label"); choice.append(input, el("span", text)); capabilities.append(choice);
      input.addEventListener("change", draftChanged); controls.push(input); capabilityControls.set(key, input);
    }
    const label = identified(el("input"), "label");
    label.type = "text"; label.maxLength = 100; label.autocomplete = "off";
    const nameLabel = el("label", "Reader name (for this phone)");
    nameLabel.htmlFor = label.id;
    const expiry = identified(el("select"), "expiry");
    for (const [value, text] of [["", "Choose an expiry"], [3600, "1 hour"], [86400, "24 hours"], [604800, "7 days"], [2592000, "30 days"]]) {
      const option = el("option", text); option.value = String(value); expiry.append(option);
    }
    const expiryLabel = el("label", "Access duration · exact expiry fixed in preview");
    expiryLabel.htmlFor = expiry.id;
    label.addEventListener("input", draftChanged); expiry.addEventListener("change", draftChanged);
    controls.push(label, expiry);
    const settings = el("div", null, "native-reader-settings");
    settings.append(nameLabel, label, expiryLabel, expiry);
    const prepare = identified(button("Prepare exact preview", () => preparePreview()), "prepare");
    const previewBox = identified(el("section", null, "native-reader-preview"), "preview");
    previewBox.hidden = true;
    const previewTitle = identified(el("h3", "Review full recording access"), "preview-title");
    previewTitle.tabIndex = -1;
    const previewContent = identified(el("div"), "preview-content");
    const reviewed = identified(el("input"), "reviewed");
    reviewed.type = "checkbox"; reviewed.disabled = true;
    const reviewedLabel = el("label", null, "check-label");
    reviewedLabel.append(reviewed, el("span", reviewer ? "I reviewed these recordings, current text, selected review permissions and expiry." : "I reviewed these recordings, fields, whole-audio access and expiry."));
    reviewed.addEventListener("change", syncGate);
    previewBox.append(previewTitle, previewContent, reviewedLabel);
    const create = identified(el("button", createLabel), "create");
    create.type = "submit"; create.disabled = true;
    const cancel = identified(button("Cancel", () => dialog.close()), "cancel");
    const actions = el("div", null, "dialog-actions"); actions.append(create, cancel);
    form.append(title, description, dialogError, dialogStatus, sources, fields, audioLabel, audioNote, capabilities, settings,
      el("p", COPY_LIMIT, "help"), prepare, previewBox, actions);
    form.addEventListener("submit", createReader);
    dialog.append(form);
    doc.body.append(dialog);
    dialog.addEventListener("cancel", event => {
      if (busy === "create") { event.preventDefault(); announce("Reader request is in progress; wait for its result."); }
    });
    dialog.addEventListener("close", () => {
      if (timer != null) global.clearInterval(timer);
      timer = null; serial++;
      if (!pending) { preview = null; reviewed.checked = false; }
      if (pending) options.notice?.("Reader request outcome is unconfirmed. Reopen Send to Beeholder to retry the same request.");
      if (origin?.isConnected) origin.focus();
    });

    function requestDraft() {
      return { recording_ids: [...selected].sort(), fields: reviewer ? [...FIELDS] : FIELDS.filter(field => fieldControls.get(field).checked),
        audio: reviewer ? false : audio.checked, expires_in_seconds: Number(expiry.value), label: label.value.trim(),
        ...(reviewer ? {capabilities: [...CAPABILITIES.keys()].filter(key => capabilityControls.get(key).checked)} : {}) };
    }
    function sourceSignature() {
      const available = sourceMap();
      return JSON.stringify([...selected].sort().map(id => {
        const record = available.get(id);
        return [id, record?.revision ?? null, record?.source_revision ?? null, record?.audio_expired ?? null, record?.status ?? null, Boolean(record)];
      }));
    }
    function signature() { return JSON.stringify([requestDraft(), sourceSignature(), revision]); }
    function setBusy(value) {
      busy = value;
      const frozen = Boolean(value) || Boolean(pending);
      controls.forEach(control => { control.disabled = frozen; });
      for (const choice of sourceChoices.children) if (choice.firstChild) choice.firstChild.disabled = frozen;
      prepare.disabled = frozen;
      cancel.disabled = value === "create";
      cancel.textContent = pending ? "Close" : "Cancel";
      syncGate();
    }
    function invalidate(message) {
      preview = null; reviewed.checked = false; reviewed.disabled = true; create.disabled = true;
      if (!previewBox.hidden) previewTitle.textContent = "Previous preview · no longer current";
      if (message && dialog.open) announce(message);
    }
    function draftChanged() { if (!pending && !busy) invalidate("Selection changed. Prepare and review a fresh preview."); }
    function renderSources() {
      const available = sourceMap();
      const focused = doc.activeElement;
      const focusedId = sourceChoices.contains(focused) ? focused.value : null;
      let replacement = null;
      sourceChoices.replaceChildren();
      const ids = [...new Set([...available.keys(), ...selected])];
      ids.forEach((id, index) => {
        const record = available.get(id);
        const input = identified(el("input"), "recording-" + index);
        input.type = "checkbox"; input.value = id; input.checked = selected.has(id);
        input.disabled = Boolean(busy || pending);
        if (id === focusedId) replacement = input;
        const choice = el("label", null, "check-label");
        const text = record ? (record.title || "Recording") + " · " + id : "Unavailable selected recording · " + id;
        choice.append(input, el("span", text));
        input.addEventListener("change", () => { if (input.checked) selected.add(id); else selected.delete(id); draftChanged(); });
        sourceChoices.append(choice);
      });
      if (!ids.length) sourceChoices.append(el("p", "No existing recordings are available. Nothing can be selected.", "help"));
      if (focusedId && replacement && !replacement.disabled) replacement.focus();
    }
    function syncGate() {
      if (pending) {
        reviewed.disabled = true; create.disabled = busy === "create";
        create.textContent = "Retry same reader request";
        return;
      }
      create.textContent = createLabel;
      if (preview && (now() >= preview.deadline || preview.signature !== signature() || hasDraft()))
        invalidate("This preview expired or its source changed. Prepare and review a fresh preview.");
      reviewed.disabled = !preview || Boolean(busy);
      create.disabled = !preview || !reviewed.checked || Boolean(busy);
    }
    function validDraft(draft) {
      if (!draft.recording_ids.length) return "Select at least one existing recording.";
      if (draft.recording_ids.length > 100) return "Choose at most 100 existing recordings for one reader.";
      if (draft.recording_ids.some(id => !sourceMap().has(id))) return "A selected source is no longer available. Remove it or refresh the source selection.";
      if (!draft.fields.length && !draft.audio) return "Choose at least one text field or whole recording audio.";
      if (reviewer && !draft.capabilities.length) return "Select at least one native review permission. Existing audio access is separate.";
      if (!draft.label || draft.label.length > 100 || /[\u0000-\u001f]/.test(draft.label)) return "Name this reader using 1 to 100 characters without control characters.";
      if (!Number.isInteger(draft.expires_in_seconds) || draft.expires_in_seconds < 60 || draft.expires_in_seconds > 2592000)
        return "Choose an expiry before preparing the preview.";
      if (hasDraft()) return "Save or cancel source edits before preparing native read access.";
      return null;
    }
    function acceptPreview(value, draft) {
      return value && HEX.test(value.preview_id) && HEX.test(value.preview_digest) &&
        typeof value.base_url === "string" && value.base_url.length <= 2048 && validOrigin(value.base_url) &&
        sameSet(value.fields, draft.fields) && sameCapabilities(value, draft) && value.audio === draft.audio && value.label === draft.label &&
        value.expires_in_seconds === draft.expires_in_seconds && Number.isFinite(value.expires_at) && value.expires_at > 0 && Number.isFinite(value.preview_expires_in_seconds) &&
        value.preview_expires_in_seconds > 0 && value.preview_expires_in_seconds <= 60 &&
        Array.isArray(value.recordings) && sameSet(value.recordings.map(record => record.id), draft.recording_ids) &&
        value.recordings.every(record => HEX.test(record.revision) && HEX.test(record.source_revision) && typeof record.audio_available === "boolean");
    }
    function renderPreview(value) {
      previewTitle.textContent = "Review full recording access";
      previewContent.replaceChildren();
      previewContent.append(el("p", "Destination: " + value.base_url), el("p", "Reader: " + value.label),
        el("p", "Text fields: " + fieldsLabel(value.fields)),
        el("p", value.audio ? "Whole recording audio INCLUDED, including speech outside selected excerpts." : "Audio EXCLUDED."),
        el("p", "Expires: " + date(value.expires_at) + " · " + new Date(value.expires_at * 1000).toISOString()),
        el("p", reviewer ? "Only selected native review permissions · these existing recordings only · no capture, administration or model authority." : "Read-only · these existing recordings only · no capture or write authority."));
      if (reviewer) for (const capability of value.capabilities) previewContent.append(el("p", "Permission: " + CAPABILITIES.get(capability)));
      for (const record of value.recordings) {
        const row = el("section", null, "native-reader-preview-source");
        row.append(el("h4", record.title || record.id), el("p", "Recording ID: " + record.id),
          el("p", "Whole recording · " + (Number.isFinite(record.duration_s) ? record.duration_s + " seconds" : "duration unavailable") +
            " · audio currently " + (record.audio_available ? "available" : "unavailable")),
          el("p", "Record revision: " + record.revision, "mono"), el("p", "Source revision: " + record.source_revision, "mono"));
        previewContent.append(row);
      }
      previewContent.append(el("p", COPY_LIMIT, "help"));
      previewBox.hidden = false;
    }
    async function preparePreview() {
      if (busy || pending || destroyed) return;
      clearError(); invalidate();
      const draft = requestDraft(), issue = validDraft(draft);
      if (issue) { error(issue); return; }
      const token = ++serial, expected = signature();
      setBusy("preview"); announce("Preparing exact access preview; no reader has been created.");
      try {
        const value = await options.api(API + "/preview", "POST", draft);
        if (destroyed || !dialog.open || token !== serial) return;
        if (expected !== signature() || hasDraft()) { invalidate("Source changed while preparing the preview. Review a fresh preview."); return; }
        if (!acceptPreview(value, draft)) throw new Error("Invalid preview");
        // Leave a conservative margin for transit time; the server is the final expiry authority.
        preview = { value, signature: expected, deadline: now() + Math.max(0, value.preview_expires_in_seconds * 1000 - 5000) };
        renderPreview(value); reviewed.checked = false;
        announce("Preview ready. Review the full scope, then explicitly confirm before creating a reader.");
        previewTitle.focus();
      } catch (_) {
        if (!destroyed && dialog.open && token === serial) error("Preview could not be prepared. Your choices are retained. Check the owner session and connection, then try again.");
      } finally { if (token === serial) setBusy(null); }
    }
    function readerProjection(value) {
      if (!value || !UUID.test(value.id) || !UUID.test(value.epoch) || !Array.isArray(value.fields) ||
          !value.fields.every(field => FIELDS.includes(field)) || new Set(value.fields).size !== value.fields.length ||
          typeof value.audio !== "boolean" || !Array.isArray(value.recording_ids) || value.recording_ids.length > 100 ||
          !value.recording_ids.every(id => typeof id === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(id)) ||
          new Set(value.recording_ids).size !== value.recording_ids.length || !Number.isFinite(value.expires_at) ||
          value.expires_at < 0 || !validOrigin(value.base_url)) throw new Error("Invalid reader response");
      if (reviewer ? (!sameSet(value.fields, FIELDS) || value.audio || !Array.isArray(value.capabilities) || !value.capabilities.length ||
          value.capabilities.length > CAPABILITIES.size || new Set(value.capabilities).size !== value.capabilities.length || !value.capabilities.every(key => CAPABILITIES.has(key))) :
          Object.prototype.hasOwnProperty.call(value, "capabilities")) throw new Error("Unexpected native review permissions");
      return { id: value.id, epoch: value.epoch, base_url: value.base_url, request_id: HEX.test(value.request_id) ? value.request_id : null,
        label: String(value.label || "Beeholder reader"), fields: value.fields.filter(field => FIELDS.includes(field)),
        audio: value.audio === true, recording_ids: value.recording_ids.filter(id => typeof id === "string"),
        expires_at: value.expires_at, revoked: value.revoked === true, active: value.active === true,
        ...(reviewer ? {capabilities: [...value.capabilities]} : {}) };
    }
    function validCredential(value, reader, scope) {
      return value && value.version === 1 && value.kind === kind && value.id === reader.id &&
        UUID.test(value.epoch) && value.epoch === reader.epoch && typeof value.token === "string" && value.token.length > 0 && value.token.length <= 4096 &&
        value.base_url === scope.base_url && value.expires_at === reader.expires_at && value.expires_at === scope.expires_at &&
        sameSet(value.fields, scope.fields) && sameCapabilities(value, scope) && sameCapabilities(reader, scope) && value.audio === scope.audio;
    }
    function downloadCredential(credential) {
      const data = JSON.stringify({ version: credential.version, kind: credential.kind, id: credential.id, epoch: credential.epoch,
        token: credential.token, base_url: credential.base_url, expires_at: credential.expires_at, fields: credential.fields, audio: credential.audio,
        ...(reviewer ? {capabilities: [...credential.capabilities]} : {}) }, null, 2);
      if (options.downloadFile) return options.downloadFile(fileName, data, "application/json");
      const url = global.URL.createObjectURL(new global.Blob([data], { type: "application/json" }));
      const link = el("a"); link.href = url; link.download = fileName;
      try { doc.body.append(link); link.click(); } finally { link.remove(); global.setTimeout(() => global.URL.revokeObjectURL(url), 30000); }
    }
    async function createReader(event) {
      event.preventDefault(); syncGate();
      if (destroyed || busy || (!pending && create.disabled)) return;
      clearError();
      const retrying = Boolean(pending);
      const attempt = pending || { body: { preview_id: preview.value.preview_id, preview_digest: preview.value.preview_digest, reviewed: true },
        scope: preview.value, signature: preview.signature, revision };
      pending = attempt; setBusy("create"); announce("Creating the reviewed reader. The enrollment credential will be exported once.");
      let result;
      try {
        result = await options.api(API, "POST", { ...attempt.body });
      } catch (failure) {
        if ([400, 401, 403, 404, 409, 410, 422].includes(failure?.status)) {
          pending = null; invalidate(); setBusy(null);
          if (!destroyed && dialog.open) error(retrying
            ? "The earlier reader request is still unconfirmed. Refresh Beeholder read access and revoke any matching reader before a new deliberate review. Your choices are retained."
            : "Reader creation was rejected or its preview is no longer current. Choices are retained; prepare and review a fresh preview.");
          refresh();
        } else {
          setBusy(null);
          if (!destroyed && dialog.open) error("The reader request outcome is unconfirmed. Retry this same request to reconcile it; no new preview will be submitted.");
          refresh();
        }
        return;
      }
      try {
        const reader = readerProjection(result.reader);
        supersedeRefresh();
        readers = readers.filter(old => old.id !== reader.id).concat(reader); renderReaders();
        pending = null; invalidate(); setBusy(null);
        if (destroyed || !dialog.open || attempt.revision !== revision || attempt.signature !== signature() || hasDraft()) {
          announce("A reader may have been created, but its source or view changed. No enrollment file was exported. Review and revoke it before a new enrollment.");
          return;
        }
        if (!result.credential) {
          error("This reader already exists, but its one-time enrollment file is unavailable. Revoke it in Beeholder read access before preparing a new enrollment.");
          return;
        }
        if (reader.base_url !== attempt.scope.base_url || !sameSet(reader.fields, attempt.scope.fields) || !sameCapabilities(reader, attempt.scope) || reader.audio !== attempt.scope.audio ||
            !sameSet(reader.recording_ids, attempt.scope.recordings.map(record => record.id)) || reader.label !== attempt.scope.label)
          throw new Error("Reader scope differs from review");
        if (!validCredential(result.credential, reader, attempt.scope)) throw new Error("Invalid credential envelope");
        await downloadCredential(result.credential);
        dialog.close(); announce("Beeholder enrollment file exported once. Import it on the intended phone; delete the transfer file when finished.");
      } catch (_) {
        pending = null; invalidate(); setBusy(null);
        if (!destroyed && dialog.open) error("The reader response could not be exported safely. Refresh Beeholder read access and revoke this reader before creating another.");
      } finally {
        // Credentials never enter component state, DOM, URLs, browser storage or diagnostics.
        if (result) result.credential = null;
      }
    }
    function renderReaders() {
      const focused = doc.activeElement;
      const previous = [...list.children].find(row => row.contains(focused));
      const focusedId = previous?.dataset.nativeReader;
      const wasRevoke = focused?.dataset.nativeRevoke === "true";
      const rows = [], focusTargets = new Map();
      for (const reader of readers) {
        const row = el("section", null, "share-row native-reader-row"); row.dataset.nativeReader = reader.id;
        const heading = el("h4", reader.label); heading.tabIndex = -1;
        row.append(heading, el("p", reader.revoked ? "Revoked" : reader.active ? "Active · expires " + date(reader.expires_at) : "Expired or unavailable"),
          el("p", reader.recording_ids.length + " existing recording(s) · " + fieldsLabel(reader.fields) + " · " + (reader.audio ? "whole audio included" : "no audio")),
          el("p", "Destination: " + reader.base_url));
        if (reviewer) row.append(el("p", "Review permissions: " + reader.capabilities.map(key => CAPABILITIES.get(key)).join("; ")));
        let revoke;
        if (!reader.revoked) {
          revoke = button("Revoke " + reader.label, () => revokeReader(reader, revoke, heading));
          revoke.dataset.nativeRevoke = "true"; revoke.dataset.readerId = reader.id; row.append(revoke);
        }
        focusTargets.set(reader.id, wasRevoke && revoke ? revoke : heading); rows.push(row);
      }
      list.replaceChildren(...rows);
      if (!rows.length) list.append(el("p", "No Beeholder readers.", "empty"));
      if (focusedId && previous?.contains(focused)) (focusTargets.get(focusedId) || sectionTitle).focus();
      return focusTargets;
    }
    async function refresh() {
      if (destroyed) return;
      const token = ++listSerial; refreshButton.disabled = true; listStatus.textContent = "Loading Beeholder readers…";
      try {
        // Build one bounded snapshot. Incomplete or stale pages never replace the displayed rows.
        const snapshot = [], ids = new Set(), cursors = new Set();
        let cursor = null, pages = 0;
        while (true) {
          if (++pages > 11) throw new Error("Reader pagination exceeds its bound");
          const result = await options.api(API + "?limit=25" + (cursor === null ? "" : "&cursor=" + encodeURIComponent(cursor)));
          if (destroyed || token !== listSerial) return;
          if (!result || !Array.isArray(result.readers) || result.readers.length > 25 ||
              Object.keys(result).some(key => !["readers", "next_cursor"].includes(key))) throw new Error("Invalid owner reader page");
          for (const value of result.readers) {
            const reader = readerProjection(value);
            if (ids.has(reader.id) || snapshot.length >= 256) throw new Error("Reader page repeats or expands the snapshot");
            ids.add(reader.id); snapshot.push(reader);
          }
          const next = result.next_cursor;
          if (next == null) break; // Older test adapters may omit the terminal cursor.
          if (typeof next !== "string" || !next.length || next.length > 1024 || cursors.has(next) || !result.readers.length)
            throw new Error("Invalid reader pagination cursor");
          cursors.add(next); cursor = next;
        }
        if (destroyed || token !== listSerial) return;
        readers = snapshot; renderReaders(); listStatus.textContent = "Beeholder reader status refreshed.";
        if (pending && busy !== "create" && readers.some(reader => reader.request_id === pending.body.preview_id)) {
          pending = null; invalidate(); setBusy(null);
          const message = "The earlier reader was created, but its one-time enrollment file is unavailable. Revoke it in Beeholder read access before a new enrollment.";
          if (dialog.open) error(message); else announce(message);
        }
      } catch (failure) {
        if (!destroyed && token === listSerial) listStatus.textContent = failure?.status === 409
          ? "The reader list changed while loading. Previous rows are retained; refresh the complete list again."
          : "Reader status could not be refreshed. Existing rows are retained; check the owner session and retry.";
      } finally { if (token === listSerial) refreshButton.disabled = false; }
    }
    function supersedeRefresh() {
      listSerial++; refreshButton.disabled = false;
      listStatus.textContent = "Reader list updated after this action. Refresh to recheck other readers.";
    }
    async function revokeReader(reader, control) {
      if (control.disabled || destroyed) return;
      const restoreFocus = doc.activeElement === control;
      control.disabled = true;
      try {
        await options.api(API + "/" + encodeURIComponent(reader.id), "DELETE");
        if (destroyed) return;
        supersedeRefresh();
        readers = readers.map(old => old.id === reader.id ? { ...old, revoked: true, active: false } : old);
        const targets = renderReaders();
        if (restoreFocus && (doc.activeElement === control || doc.activeElement === doc.body)) targets.get(reader.id)?.focus();
        announce("Reader revoked. " + COPY_LIMIT);
      } catch (_) {
        if (!destroyed) {
          control.disabled = false; listStatus.textContent = "Revocation was not confirmed. Retry Revoke; offline copies are unaffected.";
          if (restoreFocus && (doc.activeElement === control || doc.activeElement === doc.body)) control.focus();
        }
      }
    }
    function sourcesChanged(changedIds) {
      const watched = new Set([...selected, ...(preview?.value.recordings || []).map(record => record.id),
        ...(pending?.scope.recordings || []).map(record => record.id)]);
      const knownChanges = Array.isArray(changedIds) && changedIds.every(id => typeof id === "string");
      if (knownChanges && !changedIds.some(id => watched.has(id))) {
        if (dialog.open && !busy) renderSources();
        return;
      }
      revision++;
      if (!pending) invalidate("Source changed. Your choices are retained; prepare and review a fresh preview.");
      if (dialog.open && !busy) renderSources();
    }
    function open(args = {}) {
      if (destroyed) return false;
      if (dialog.open) return true;
      if (hasDraft() && !pending) { options.notice?.("Save or cancel source edits before preparing Beeholder read access."); return false; }
      origin = args.origin || doc.activeElement;
      clearError();
      if (!pending) {
        selected = new Set(); fieldControls.forEach(control => { control.checked = reviewer; }); audio.checked = false;
        capabilityControls.forEach(control => {control.checked = false;});
        label.value = ""; expiry.value = ""; preview = null; previewBox.hidden = true; reviewed.checked = false;
        dialogStatus.textContent = "Nothing selected; no reader created.";
      } else dialogStatus.textContent = "An earlier reader request is unconfirmed. Retry the same request before starting a new review.";
      renderSources(); setBusy(null); dialog.showModal(); title.focus();
      timer = global.setInterval(syncGate, 500);
      return true;
    }
    function destroy() {
      destroyed = true; serial++; listSerial++;
      if (timer != null) global.clearInterval(timer);
      if (dialog.open) dialog.close();
      dialog.remove(); section.remove();
    }
    return Object.freeze({ open, refresh, sourcesChanged, destroy });
  }
  global.BeeholderNativeReaders = Object.freeze({ mount });
})(window);
