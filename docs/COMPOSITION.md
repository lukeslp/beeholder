# Local composition and boundaries

Current architecture reconciled November 7, 2026 against my build ledger.
Beeholder code29 is installed on all three phones; Pixel10 is the active Bee phone.
The versioned evidence below remains tied to its original builds.

```mermaid
flowchart TD
  B[Bee Frontier / stock firmware] -->|Encrypted BLE AAC| P[Beeholder / attributed collector core]
  P --> Q[Keystore-encrypted phone outbox]
  P <-->|Authenticated status and controls| R[The host Mac receiver]
  Q -->|Private HTTPS / explicit USB fallback| R
  P --> A[Encrypted retained audio / native playback]
  R --> V[Keychain-backed encrypted library]
  V --> D[In-memory AAC decode]
  D -->|Thunderbolt SSH| W[The inference Mac Whisper / draft and final transcript]
  W --> I[In-memory search / encrypted snapshot]
  W --> N[The inference Mac summaries / source-linked notes and draft tasks]
  I --> UI[Mac or phone console]
  N --> UI
  V --> O[Separate encrypted episode metadata]
  O --> UI
  UI --> E[Reviewed file downloads]
  UI --> C[Owner-only exact context preview]
  UI --> S[Exact selected excerpts / expiring grant]
  S --> M[Optional scoped read-only MCP]
```

I reuse pinned MIT RTB receiver/session classes and summary schema, plus FreeBee’s
AAC reassembler, streaming PyAV decoder and MLX Whisper wrapper. Their tracked
snapshots stay unchanged. My host adapters live under `src/freebee/`; the owned
[Beeholder app and attributed collector core](../android/README.md) live under
`android/`. The [separate patch](../patches/release-the-bee/README.md) preserves
the earlier RTB adaptation and its reproduction path.
[Third-party provenance](../THIRD_PARTY.md) records exact revisions and licenses.
The [Dick Tracy phone patch](../patches/dick-tracy-watch/README.md) adds deliberate
source selection and owner review around its existing watch-to-phone action. Its
original source kit and Pebble binary stay unchanged.

## Console

I keep capture controls and diagnostics visible in a compact console for my existing
Bee workflow.

| View | Contents |
|---|---|
| Sessions | Search/list, live captions, source playback, transcript edits, summary/tasks, Episodes & context, Grant, Link, Bookmark, Markdown/JSON and Meta |
| Access | Scoped grants, expiry and revocation |
| Storage | Encryption state, phone backlog, retention and deletion preview |

Record, Mute, Connect and Disconnect are direct controls. The status strip separates
BLE, Rx, Queue and ASR; Diag expands the underlying content-free evidence, including
hardware age/generation, delivery, pending command and worker state. Session Meta
holds source metadata and bookmarks. Removing a bookmark keeps an idempotence
tombstone so a delayed original request cannot recreate it.

**Episodes & context** saves manual ranges and owner labels in a separate encrypted
object. Source corrections require range review. The owner can preview exact bounded
transcript/label/selected-context input without a model request or expanded share.
[Episode contracts](EPISODES.md) cover revisions, omissions and the owner-only API.

The keyboard map is `/` search, `j`/`k` next/previous session, `r` Record, `m` Mute,
`c` Connect, `d` Disconnect, `l` Live, `e` Edit, `g` Grant preview and `b` Bookmark
at the playback position. `?` opens key help; Esc closes or cancels the current
interaction. Keyboard support has its own acceptance checks; listing bindings is
not evidence that every input/accessibility path has passed.

## Connection evidence and controls

Both receiver listeners bind loopback. The current phone path uses authenticated
private HTTPS through Tailscale Serve to a separate ingress listener. The local
owner interface retains administrative operations that the private ingress denies.
[Private access](PRIVATE_ACCESS.md) specifies exact origins and credentials.
For the explicit USB fallback, `adb reverse` targets the selected phone:

```sh
uv run --frozen freebee phone target --model Pixel_10
uv run --frozen freebee phone tunnel
```

Selection requires one authorized USB device with that exact ADB model label. The
identifier is stored privately. Each subsequent USB command revalidates the selected
physical phone and targets only it; an absent or ambiguous target fails instead of
choosing another device. Without explicit selection, the default remains USB-only
`adb -d`. No device serial belongs in shareable commands or documentation.

A valid listener-specific Host and authenticated request are required; browser
mutations require the matching Origin. Forwarded headers confer no owner authority.
The collector credential permits ingest and the status/control
socket. It cannot read the owner’s library, mint browser sessions or create shares.

The phone reports a collector identity, BLE connection generation, increasing status
sequence and the age of its last actual hardware observation. Heartbeats keep the
transport visible without refreshing that hardware age. After 15 seconds without
fresh hardware evidence, the console reports unknown. A socket connection never
becomes a microphone confirmation by itself.

Each ordinary Connect, Disconnect, Record or Mute request has an identity and a
matching receipt. The collector contract introduced in v7 and retained by
Beeholder separates the capabilities
`command_confirmation:"settled_write_ack"` and
`command_ack_tracking:"independent_state_write"`, plus
`connection_cancellation:"retired_link_epoch"`. Record, Mute and Connect require a
post-request settled state-write ACK at the latest desired state, with the matching
connection generation and fresh proof. Periodic GET replies and unsolicited events
still update hardware truth, but cannot confirm a command or renew old write proof.
Disconnect confirms collector disconnection, not electrical microphone mute.
The driver retains upstream serialized control ordering and operation-based ACKs;
this adds no per-write transaction identity to the wire protocol.

Code27, retained in code29, also opens the audio session on an ordinary muted
connection: Mute → GetSessionNonce → Mute, with no Record write. First-button
success on fresh Pixel10 links and automatic redial is recorded in the
[cold-button investigation](technical/2026-11-06-cold-button-initialization.md).
The superseded strict experimental setup remains off by default; its two-byte
mute-reply failure is not explained by those successful ordinary-path trials.

With both write-ACK capabilities fresh, Mute can supersede a pending Record. A delayed Record
ACK cannot settle Record once Mute is wanted; only the actual Mute ACK settles Mute.
The superseded terminal result is retained, and an old receipt cannot replace the
new command. A new-ID Record while already streaming is refused as busy rather than
pretend that an old ACK confirms it. The CLI joins an already pending Mute during
cleanup instead of sending a conflicting second request. Native/server/CLI race
tests verify these paths; physical cancellation of a pending Record remains open.

V5 missed an upstream early-audio path: starting the stream could clear the handshake
step before the pending state-write ACK arrived. V6 keeps that write's ticket and
deadline independently. Early audio can be saved, but does not confirm the command;
another state write waits for the outstanding ACK. Reads, events and audio cannot
consume the ticket or renew proof. An uncertain ACK timeout retires the GATT link,
reconnects cold-muted and reports the request failed/unconfirmed. It cancels an
unconfirmed Record intent rather than replaying it; a new explicit Mute can settle
with the actual cold-Mute ACK. Old-link callbacks cannot settle a new ticket.

Through v6, a delayed old-link stop continuation could start a replacement after
Disconnect. V7's `LinkLifecycle` owns active/retiring links and checks the latest
intent when each continuation executes. Fresh `connection_cancellation:"retired_link_epoch"`
permits pending Connect -> Stop (the console's Disconnect action). Handshake Mute
remains unsupported; the extra capability does not authorize other overlaps.

Recorder finalization precedes listener retirement. Deferred link failures recheck
their epoch when executed, so an old queued failure cannot fail a new request. Local
Disconnect succeeds only after owned/retiring links confirm release; failed or
missing release and recorder finalization produce an explicit failure instead of a
successful closure receipt. Tests exercise the production coordinator and actual
Recorder/DurableSink/DiskOutbox coupling, including nested natural stream ends.

Failed end markers remain queued and retry before later uploads. Successful background
retry can finalize and deliver the retained audio, but lifecycle failure stays latched
for that coordinator: it cannot start a replacement or turn failed Stop into success.
Connection control needs native Stop then Start, creating a new service lifecycle
after storage is healthy. No bond, provisioning or firmware change is involved.

Old socket callbacks and stale generations cannot confirm a newer request. A failed
command and a later hardware report are separate facts: a fresh periodic report can
establish the current muted state without proving that a particular command succeeded.

The phone’s foreground service keeps its delivery/control channel after ordinary
Disconnect so Connect can work through the app. Native Stop ends that service and
needs a native Start to resume. Neither a disconnect nor an absent phone proves
that the microphone is electrically muted. I use Bee’s button when confirmation is
unavailable. Details are in the [collector contract](contracts/collector-status.md).

The earlier “network: unreachable” problem had two relevant paths: stale transport
callbacks could overwrite recovery, and restricted collector credentials could be
used for owner-library requests that correctly returned an authorization denial.
The adaptation separates receiver reachability from audio acknowledgements and
suppresses those owner fetches in collector mode. A successful authenticated socket
clears reachability errors even with an empty audio queue. V3’s physical muted
restart included native network-state recovery. The v5 idle restart verified closed
listener/lease and returned to fresh mute, queue zero, connected authenticated delivery
and the settled-write capability, without starting a recording. Its UI guard yielded
no banner observation, so it is a transport/idle-recovery pass, not evidence that the
native banner appeared and cleared. Capture through an outage remains a separate test.
V6 later passed the same idle transport boundary with both write capabilities. V7's
idle restart passed with all three fresh capabilities, known mute, queue zero and
connected delivery after listener/lease closure. Neither check observed the native
banner or started a recording.

## Durable capture and encrypted storage

Android commits audio frames and timing/counter metadata to a bounded encrypted
outbox before delivery. It uses Keystore AES-GCM, atomic replacement and fsync. The
current limit is 512 MiB including encrypted overhead, with room reserved for control
metadata. Full storage stops capture instead of silently discarding older audio.
An interrupted recording keeps its identity and bytes and ends as
`collector_restarted` when recovered.

HTTP delivery uses stable recording IDs, byte offsets and final markers. The Mac
commits an authenticated audio journal before acknowledging a range. Matching retries
are deduplicated; gaps and conflicting bytes are refused. The phone removes queued
bytes from the delivery queue only after the matching acknowledgement. Beeholder
retains encrypted source audio and exact receipts independently for native playback.
Completion/deletion tombstones defeat
late replay, including interrupted cleanup after a final acknowledgement.

Per-session conflict parking and an ordered replay index were implemented in the
v8 follow-up and retained in the owned collector. Parked encrypted source remains
available for explicit resolution while unrelated sessions can progress. This
addresses the earlier blocking and repeated-directory-scan defects in software;
controlled interruption, storage-pressure and sustained replay acceptance remain
separate checks.

On the Mac, authenticated AES-256-GCM objects hold audio, metadata, tasks, grants and
the serialized search snapshot. SQLite runs in memory, including temporary storage
and journaling. AAC decode, WAV playback and speech processing use memory; the
application does not persist plaintext codec derivatives. Root keys live in macOS
Keychain, with no plaintext key fallback. Runtime owner/browser/collector credentials
are sealed in a separate Keychain-backed vault. Missing or locked keys fail closed.

The legacy Mac migration verifies encrypted catalog entries and raw audio before
removing application plaintext. The reference library’s four recordings matched all
four raw-audio hashes, totaling 74,953 bytes. No legacy application plaintext remained
after migration. Research captures and old diagnostics are a separate boundary.
The phone adaptation also encrypts its legacy library cache and AAC archives before
removing verified plaintext originals.

Application encryption does not protect a compromised unlocked process, promise
forensic erasure, or recover data after its Keychain key is lost. Backups need the
encrypted files and an owner-controlled key recovery plan.

## Sharing, retention and other copies

The browser receives a one-use, 60-second login ticket in a URL fragment, clears it,
and exchanges it for an HttpOnly same-site cookie. It does not receive the owner
master token in the URL. Local browser/process instrumentation can still observe
that ticket while it is in use.

Sharing starts empty. I review exact records, fields or transcript lines, choose an
expiry, and create a separate read-only credential. Grants expire or can be revoked;
correction/deletion invalidates their saved excerpts. Audio is never shared by these
grants. MCP requires an explicit private grant file and cannot fall back to owner
authority. Client registration remains manual. Received copies belong to that client
and cannot be erased by later revocation.

Retention limits do not delete data on save. The owner reviews a current preview,
then applies exactly those expired items. Audio-only expiry removes playback while
keeping notes/search; full deletion also removes tasks and sharing snapshots. A
receiver tombstone stops delayed delivery from recreating that source. An offline
phone cannot receive the tombstone until it reconnects. Independent legacy phone
archives, research captures and downloaded exports have separate lifetimes.

The optional host adapter uses only a reviewed grant. Bookmark/handoff receipts are
idempotent and tied to a source revision. Selected Signal Station context retains
source/date/coverage, stays private, and is absent from sharing fields. No discovery,
health retrieval, automatic assistant registration or background context import is
performed. See [storage/sharing](contracts/private-storage.md) and
[integration contracts](contracts/integrations.md).

The Gadget adapter imports a reviewed read-only client file and binds an explicit
quote choice to one ready reply, watch peer, recording, revision and exact segment
start. Model text and returned URL strings cannot create that binding. The unchanged
watch `continue-phone` action enters the existing `Screen.handoff`; a foreground
**Review Bee source** gesture opens the owner browser. Gadget receives no owner
credential and makes no owner API request.

The browser previews the source before **Open**, **Bookmark** or **Cancel**. Both
preview and confirmation revalidate the active grant and frozen source under the
store lock. Merely opening the review URL neither loads the full session nor changes
owner data. Open loads it only after confirmation and reports the visible-client
receipt; Bookmark commits only the reviewed source. A revoked preview fails inside
the dialog with a scope error. The isolated synthetic fixture uses its own cookie
name; its login does not replace the normal owner's session.

## Local inference and source fidelity

The deployed speech and summary profiles use the inference Mac over the restricted Thunderbolt
SSH route: cached Whisper base and loopback Ollama `qwen3:8b`. The host Mac retains the
library. Route failure is visible, with no alternate host/provider fallback.
[Remote inference](REMOTE_INFERENCE.md) records synthetic, outage and nonverbal-capture
evidence; owner-spoken, sustained-load, cable-loss and host-sleep acceptance remain
separate. The standalone defaults still support local MLX/Ollama. Ordinary startup
does not refresh or download Hub models.
[Independent inference profiles](INFERENCE.md) add optional compatible audio/chat
endpoints, encrypted BYOK and explicit per-profile remote permission. New captures
receive permission only after the configured cutoff; changing providers does not
authorize old Mac entries. API speech defaults to final-only and requires source
timestamps. These adapters do not establish cross-platform vault/launcher support. Short
notes preserve source wording. Task proposals require explicit intent and remain
unapproved until review. Ambient transcript text cannot run shell commands, send
messages or write an external calendar.

Decrypted BLE chunks can end halfway through an ADTS frame. I preserve the received
raw bytes and account for partial tails and resynchronization. A complete-frame
view is decoded in memory; it is not labeled lossless.

The tested Frontier’s observed counter increments were **31 per 491-byte payload**,
consistent with `ceil(491 / 16)` cipher blocks. An earlier +1 packet-index assumption
produced invalid loss estimates. The adapter distinguishes observed counter modes
and preserves private per-notification metadata. This is an inference from stride,
not a firmware declaration or radio-level loss guarantee.

## Current acceptance and historical evidence

Code29's recorded build passed 443 JVM tests and lint with 0 errors. Pixel10's first
physical press on its fresh code29 link produced a complete 4.1-second recording
with transcription and summary. Gadget is code18 on Samsung and code17 elsewhere. These
deployment records supersede the older installed-version statements below.
The [November 7 code29 trial](technical/2026-11-07-offline-capture.md) passes one
new offline capture → local playback → same-source sync → retained playback case.
App/process restart, sustained capture and repeated interruption remain open.

Desktop Chrome 200% zoom and tab-scoped reduced-motion checks passed in the
[access record](ACCESS_ACCEPTANCE.md). Android zoom, actual assistive inputs,
live reader/reviewer enrollment and the complete physical watch handoff remain open.
Wake activation and generated recall remain disabled by failed quality gates.
The following paragraphs retain the earlier version-specific evidence.

I confirmed the speech in a 5.440-second clip that transcribed and indexed locally. Real-time replay
produced its first caption in **4.827 s** and final result in **6.177 s**. A fresh
post-reconnect session decoded 33 complete frames / **2.112 s**, with a 44-byte raw
partial tail. A separate Mac-speaker calibration failed to recognize the expected
synthetic words and is not counted as speech confirmation.

Collector v3 later decoded 137 complete frames / 8.768 seconds from 34,861 raw bytes,
with a 143-byte partial tail. Local processing produced two transcript segments in
0.42 seconds without semantic owner confirmation of those new words. V4’s idle muted,
empty-queue connection was observed before its upgrade. These are historical results,
separate from v5’s normal control and muted receiver-restart checks.

The historical November 3 source checkpoint had **416 passing Python tests**. The Android v7
checkpoint passed **150 tests**, completed an in-place build/install and passed lint with
**0 errors / 43 warnings**. Collector source `b56b364` integrates
`785fadb`; the exact-v6 upgrade check passed and existing data/bond were preserved.
The earlier v6 build passed 129 native tests, ordinary controls and an idle receiver
restart; those remain version-specific results. V7 retains its independent write
tickets and cold-muted timeout recovery while adding verified retiring-link ownership.

Physical v7 Mute -> Stop/Disconnect -> Connect -> Mute returned matching ACKs.
A separate Connect was observed requested before Stop superseded it and acknowledged
`collector_stopped`. Twenty-four checks across six seconds stayed stopped with no
active capture. Connect then Mute returned fresh known mute, queue zero and connected
delivery. A v7 idle receiver restart also passed: listener/lease closed, then known
mute, queue zero, delivery and all three capabilities returned. No recording started
and no native banner was observed. These checks do not inject deliberately delayed
radio callbacks or verify Record preemption, speech or audio-outage capture.

Later physical checks used receiver `b400a63`: an owner-confirmed clear 11.328-second
baseline, bounded USB-loss queue/replay, and one 3:14:26.816 mostly screen-off/locked
capture with expected beginning/middle/end playback. The [physical record](HARDWARE_ACCEPTANCE.md)
keeps exact measurements and limits. This does not establish deployment or hardware
acceptance of later source, repeatability, exact ASR quality or process interruption recovery.

At the historical code14 checkpoint, the Gadget phone adapter passed **301 JVM tests**, lint **0 errors / 20 warnings**,
APK assembly and verification of all **242** expected files against the pinned source
kit plus patch. The original watch subtree was unchanged. Code14 was installed only
on Pixel9a; Pixel10 then remained on code13. The actual synthetic Bee App/API/
browser path passed Open and Bookmark at 6.0 seconds, including the visible-open
receipt and scope revocation. Four durability regressions for integration retries
were independently retested; the focused integration set passed 38 tests. These
results do not establish the physical watch/phone path. Manual import/binding of the
prepared synthetic grant and watch handoff remain pending.

The compact console has observed pointer/keyboard search, edit, grant and bookmark
paths, persistent shortcut opt-out, 390/320 px zero horizontal overflow and four visual
color simulations. Header reverse-Tab checks covered 24 targets at desktop and
390 px, all visible with 8 px clearance. Task Approve/Dismiss is disabled during
editing, labels identify the task, and Revoke restores row focus.
Screen-reader/TalkBack, switch/voice and full handset/touch acceptance remain open.
Later desktop zoom and reduced-motion observations are linked above; they do not
close Android acceptance. Exact ASR accuracy, receiver/collector interruption capture,
physical pending-Record cancellation, repeated long/background capture, controlled
battery/thermal and radio-loss measurements, electrical microphone state and the physical
wrist adapter remain separate acceptance in the implementation plan
and [test guide](TESTING.md).

[First-pairing security analysis](PAIRING_SECURITY.md) records an offline inspection
of an allowed initial pairing. It does not establish hostile rebonding, takeover,
account bypass, audio recovery or firmware-management authorization. No firmware
write, reset, unpairing or takeover experiment was performed in that initial
analysis. The later owner-authorized [second-phone attempt](technical/2026-11-07-second-phone.md)
changed Pixel10's phone-side pairing and restored it; no Bee reset or firmware
write followed. It did not establish a bond-replacement policy or token portability.
