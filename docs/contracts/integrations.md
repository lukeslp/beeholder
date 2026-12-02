# Selected notes, watch handoff and context

I keep these integrations explicit: one reviewed share for retrieval, one deliberate
bookmark or recording handoff, and individual observations selected from a supplied
Signal Station export. None of these adapters discovers sources, registers a client,
starts a model, sends a message or changes a device by itself.

## Retrieval and the optional host profile

`freebee.memory.find_quotes` searches only the records its caller supplies. Results
contain the exact permitted text, recording identity, source revision, start/end
times and an authenticated owner source link. It returns whole permitted lines within a budget;
it does not invent an answer or citation. A grant may already contain a reviewed
truncated line, so this is a quote of that permitted snapshot. Empty evidence stays
empty. The response reports omitted matches and partial coverage after 5,000 scanned
lines or one million characters. Ranking uses matched word prefixes, not semantic
inference.

The optional `freebee.integration_mcp` launcher requires a private grant file and
exposes exactly `search_notes`, `get_recording` and `find_quotes`. These are read-only
tools. They cannot access audio, import context, create bookmarks or execute actions.
The owner credential is never a fallback. Revocation, expiry, source correction and
deletion remove access through the existing sharing contract.

`host_profile_bundle(grant_file, python=..., workspace=...)` returns an Agent Command
connection/profile proposal. It does not install it. Its arguments contain the path
to the chosen private grant file, never its token. The profile has write/network
permissions disabled, a 300-second active budget, 32,768 input bytes and only the
three selected tools. The host's own approval gate still applies. The owner configures
the connection, discovers tools and reviews the profile so the host can bind actual
tool revisions before use.

The generated source links require an authenticated owner browser. A scoped client
does not gain full-recording or audio access by following one.

## HTTP integration

The application owns authentication and its local-origin restriction. The shared
quote route authenticates only a current share credential. All other routes below
require owner authority. Timestamps in recording ranges are seconds. Receipt times
are Unix seconds; selected Signal Station source times preserve Unix milliseconds.

| Method and path | Request or result |
|---|---|
| GET `/freebee/share/quotes?q=...` | Verbatim evidence from the authenticated frozen share only, with top-level `scope:GRANT_ID` |
| GET `/freebee/api/integrations/quotes?q=...` | Owner evidence from the current library |
| POST `/freebee/api/integrations/bookmarks` | `{request_id,recording_id,revision,start,label?,origin?}`; returns a saved bookmark |
| GET `/freebee/api/integrations/bookmarks?recording_id=...` | Current bookmarks for that recording |
| DELETE `/freebee/api/integrations/bookmarks/{id}` | Removes the bookmark; retains a minimal tombstone so an old request cannot recreate it |
| POST `/freebee/api/integrations/handoffs` | `{request_id,recording_id,revision,start?,watch_request_id?}`; returns a prepared receipt and owner source URL |
| GET `/freebee/api/integrations/handoffs/{id}` | Current receipt, after checking its source revision |
| POST `/freebee/api/integrations/handoffs/{id}/opened` | `{revision}`; records the owner client's report that it opened the recording |
| POST `/freebee/api/integrations/context/preview` | `{recording_id,revision,source_record,selected_observations}`; exact selected preview and a 60-second digest |
| POST `/freebee/api/integrations/context` | `{preview_digest,reviewed:true}`; imports only that unchanged reviewed context |
| GET `/freebee/api/integrations/context?recording_id=...` | Selected private context attached to the current source revision |
| DELETE `/freebee/api/integrations/context/{id}` | Removes the saved context and its retained review copy; old import retries fail |
| POST `/freebee/api/integrations/watch/preview` | Exact typed grant/source/reply binding below; returns the permitted quote and a transient preview handle, without an owner mutation |
| POST `/freebee/api/integrations/watch/confirm` | `{preview_digest,action:"open"\|"bookmark",reviewed:true}`; rechecks scope/source, then returns `{action,receipt}` |

The shared quote response retains `quotes`, `query`, `characters`, `omitted_matches`,
`method:"verbatim"` and coverage when scanning occurs. Every response also has
`scope`, including an empty result. Each quote carries `recording_id`, `revision`,
`title`, `start`, `end`, `text`, `line_index_in_permitted_excerpt` and `source_url`.
The index is within the permitted snapshot, not the original whole recording. A
native client must match `scope` to its explicitly imported grant before accepting
results; a returned URL or model answer cannot establish a source binding.

Bookmarks and handoffs use stable request identities. Repeating identical arguments
returns the same receipt. Reusing an identity with different arguments fails.
The source must still exist at the reviewed revision. Correction/deletion invalidates
receipts and removes saved labels, URLs, context and pending previews. The integration
record is encrypted in the application vault. An invalidation retains only receipt
and recording identities plus its invalidated state.

Duplicate create, opened-receipt and context-import requests retry the vault commit
before returning a saved result, even if a previous failed write left the result in
memory. Repeated deletion also commits the tombstone/absence. Bookmark deletion
removes label, source time and other content, keeps only the operation tombstone and
refuses its original request replay; other bookmarks and later-revision requests
remain independent. These durability rules do not turn a failed write into a success.

The owner source link is `/freebee/#recording=ID&at=SECONDS&handoff=RECEIPT`.
Preparing that link is not evidence that a phone opened it. Only the owner client
reports `opened`; that receipt records `evidence:reported-by-owner-client` rather than
claiming independent visual confirmation.

Application wiring has four hooks:

1. Construct `Integrations(app.vault, app.store, base_url=LOCAL_RECEIVER_URL)` after
   loading the store and sharing service.
2. Call `app.integrations.source_changed(id)` from the source-change callback.
3. Call `route_integrations(app, method, target, headers, body)` before the existing
   generic `/freebee/share/*` handler. A `None` result means the route is unrelated.
   This router enforces its own separate owner/share authorities.
4. In the source-change callback, also invalidate `app.watch_review` previews if the
   lazy review service exists. Integrations, sharing and watch review use the same
   reentrant `store.lock` for source checks and mutation.

## Watch contract

The published Dick Tracy Gadget watch protocol has a handoff command keyed to the
current answer identity. When `watch_request_id` is supplied, a prepared Bee handoff
includes `{id,command:"handoff",status:"Full recording is prepared on your phone."}`.
The ID is the existing answer identity, not a newly generated watch operation.
The status deliberately describes preparation. The watch can display it while
leaving the received answer intact.

The [MIT phone adapter](../../patches/dick-tracy-watch/README.md) now provides the
Bee-specific path without changing the published watch binary or menu. In a ready
reply from the selected watch, the owner imports a scoped client file, searches its
permitted quotes and explicitly selects one. The saved binding includes that reply,
watch peer, recording, source revision and exact segment start. Model output, Markdown
and returned `source_url` text cannot create it. Switching peer/grant or removing the
reply invalidates the binding. Deliberate rebinding creates a new UUID; replay of the
same binding retains its UUID.

The existing watch `continue-phone` action enters `Screen.handoff`. Gadget's
foreground **Review Bee source** opens the browser; it does not acquire a new
background activity-launch privilege. Gadget stores only the scoped read credential
through its existing encrypted ProtectedStore, never an owner key. Native requests
are scoped GETs; owner operations happen only after separate browser authentication
and review. Physical file-picker/watch/phone acceptance remains pending.

### Owner review URL and fields

```text
<grant.base_url>/freebee/#recording=ID&at=SECONDS&watch_review=1&grant=GRANT_ID&revision=REVISION&request=UUID&watch_request=ANSWER_ID
```

The fragment contains exactly these seven fields, without duplicates. `at` is a
nonnegative finite source time in seconds. `watch_request` is the existing positive
signed-32-bit answer ID, not a new UUID or the whole wire message. Grant and request
identities are canonical lowercase UUIDv4 strings. The revision is the exact returned
source identity, currently a 64-character SHA-256. The URL contains no credential,
quote text or hardware identifier. Its base comes from the imported grant; Gadget
does not trust a URL found in model output.

The browser maps that intent to an owner-only preview body with exactly these fields:

| Field | Validation |
|---|---|
| `grant_id` | Canonical UUIDv4; must identify an existing, active grant |
| `recording_id` | 1–64 ASCII letters, digits, `_` or `-`; must be included in that grant |
| `revision` | Exact frozen/current source revision; nonempty string, at most 128 characters |
| `start` | Finite nonnegative JSON number, excluding booleans; exactly equals a nonempty permitted transcript segment's start |
| `request_id` | Canonical UUIDv4 retained by the saved native binding |
| `watch_request_id` | Integer from 1 through 2,147,483,647, excluding booleans |

Matching the recording or a time somewhere within its duration is insufficient. The
selected timestamp must be one offered by the frozen permitted excerpt. Under
`store.lock`, preview resolves the grant, checks expiry/revocation/current source and
finds that exact segment. It returns the six binding fields plus `title`, `text`,
`end`, `grant_name`, `grant_expires_at`, `preview_digest` and `expires_in_seconds`.
The displayed quote comes from the permitted snapshot, not an owner-wide lookup.

`preview_digest` is an opaque random 64-hex handle, not owner authority. The cache
holds only the binding, a content digest and expiry; it retains neither quote text
nor credential. It is process-local, holds at most 100 pending previews, and expires
at the earlier of 60 seconds or grant expiry. A restart requires a new preview.
Preview creates no bookmark or handoff and does not load the full owner session.

### Explicit confirmation and idempotence

`POST /freebee/api/integrations/watch/confirm` accepts exactly `preview_digest`,
`action` and `reviewed`. `reviewed` must be JSON `true`; `action` is `open` or
`bookmark`. Cancel closes the dialog locally without a confirmation request.
Neither endpoint accepts the share or collector credential as owner authority.
Both require the existing owner authentication and local Host/Origin restriction.

Confirmation takes `store.lock`, checks preview lifetime, resolves the active grant
and exact source again, and compares the current preview content digest. Revocation,
expiry, correction, deletion or a changed permitted excerpt therefore blocks the
operation even after a successful preview. Source changes clear cached previews.
Permission failures return **403** with `code:"watch_source_unavailable"`; malformed
review fields/actions return **400** with `code:"invalid_watch_review"`. Missing owner
authentication returns **401**. The dialog keeps the scope error in context rather
than describing it as USB unreachability.

Both successful actions return **200** with `{action,receipt}`. Open creates a
prepared handoff with request identity `UUID-handoff` and the existing answer ID;
Bookmark creates a saved bookmark with `UUID-bookmark` and `origin:"watch-review"`.
Their actor namespace is `watch-review:GRANT_ID`, separate from ordinary owner
operations and other grants. Identical repeats return the same durable receipt;
reusing an identity with different arguments fails. A valid preview can be retried
or used for either explicitly chosen action during its lifetime; it is not consumed
as a one-use authorization. Reopening after expiry still uses the saved binding's
stable operation identities.

Only confirmed Open loads the full source in the owner client, selects its time
without autoplay, then reports `/handoffs/{id}/opened` after visible presentation.
Confirmation itself returns `state:"prepared"`, not an opened receipt. Bookmark
commits only the reviewed source and returns no unshared owner recording to Gadget.
Opening the URL alone never creates either operation or automatically loads the full
recording for that intent. The watch's generic prepared status remains distinct from
the owner client's opened report and from a saved bookmark.

## Selected Signal Station context

The import accepts one supplied `SignalRecord` export of at most 256 KiB, with at
most 2,048 observations. The owner selects up to 50 distinct indices; the retained
result is limited to 64 KiB. It keeps source identity, observation key/source, value,
unit, collected and measured times, unknown state, selected count and original
coverage. Missing measurement time remains unknown. Question/answer text, history
and unselected observations are omitted. Context is private and absent from every
existing sharing field; attaching it never broadens a grant.

Only radio, presence, weather, device, environment, home and signal key namespaces
are accepted. Health sources are outside this adapter's scope. No Signal Station
service is contacted, and a radio observation is not promoted into a person's
identity or exact location. Source deletion/correction removes attached context.
No Signal Station implementation code was copied.

Every context preview has a fresh review UUID in its digest. Repeating an import
within that reviewed preview is idempotent; deleting it removes both context and
retained preview. Reviewing identical observations again creates a fresh identity
without reviving an old import request. Import/delete retries must persist their
result before reporting success.

## Evidence and reproduction

The external source kit is the published `06d5502` archive, SHA-256
`42e0c48658f5d172a12a8a9034b59b26d561b4369fefcdc035833da859a62c71`.
It is supplied privately and never added to Git. These checks use synthetic data:

```sh
uv run --frozen pytest -q tests/test_integrations.py tests/test_integration_durability.py tests/test_watch_review.py
uv run --frozen python tools/check_watch_contract.py --source-kit /path/to/source-kit.zip
uv run --frozen python tools/check_host_integration.py --host-python /path/to/host/.venv/bin/python --source-kit /path/to/source-kit.zip
uv run --frozen python tools/build_watch_adapter.py --source-kit /path/to/source-kit.zip --verify-source
uv run --frozen python tools/build_watch_adapter.py --source-kit /path/to/source-kit.zip
```

The watch check verifies that archive, compiles its unmodified production C headers
and lifecycle tests, then feeds a generated Bee receipt to the same protocol. It
checks matching/stale identities and a delayed transport failure after success.
It does not run on a physical watch or open a phone.

The host check verifies installed host source files against the archive and uses
the actual Agent Command 0.1.1 broker with MCP client 2.3.0 against this project's
MCP server. It verifies discovery, denial before dispatch, selected evidence,
refusal of an unselected recording and refusal after grant revocation. It uses no
model turn or live host configuration. These are contract tests, not proof of the
complete wrist-to-phone workflow.

The Gadget builder verifies all **242** expected kit-plus-patch files and leaves the
original watch subtree unchanged. Its **301 JVM tests**, lint **0 errors / 20 warnings**
and APK assembly passed; those tests use synthetic sources/fake transport, not a
physical watch or Android file-picker/Keystore instrumentation. Gadget
**0.11.0-bee.1 / code 14** was installed in place only on Pixel 9a after signer/store
checks. The Pixel 10 remains on code 13. Manual synthetic grant import/binding and
the actual watch -> foreground Gadget -> owner browser path remain pending.

The actual synthetic App/API/browser owner half passed Bookmark and Open at **6.0 s**,
including the visible-client receipt, no automatic full-source load before Open,
and revocation during preview. Four durability regressions were independently
retested; the focused integration set passed **38 tests**. The whole v6/integration
Python checkpoint passed **174 tests**; the following integrated checkpoint passed **177**,
including lifecycle capability gates and the exact-v6 source upgrade check. The
installed Bee collector **0.4.3-freebee.7 / code 13** passed **150 native tests**,
lint **0 errors / 43 warnings**, ordinary muted controls, pending Connect cancellation
and an idle receiver restart. Later receiver `b400a63` passed the baseline, USB-loss
replay and one mostly screen-off long capture; physical pending-Record cancellation
and process/radio-loss acceptance remain open. Gadget's physical watch path is still
pending. Current application source checks pass **416 Python tests**.
These counts do not verify the physical adapter or final-build daily use.

[Access checks](../ACCESSIBILITY.md) records focus/draft preservation, one-use browser
login recovery and owner-review dialog observations. Touch, spoken screen readers,
switch/voice and Android zoom remain open. Later desktop 200% zoom and reduced-motion
observations are recorded separately in [access acceptance](../ACCESS_ACCEPTANCE.md);
they do not establish the physical watch or native assistive-input path.

Sources: [Dick Tracy project and source kit](https://dr.eamer.dev/dicktracy/),
Signal Station and selected watch source path,
[private storage and sharing](private-storage.md).
