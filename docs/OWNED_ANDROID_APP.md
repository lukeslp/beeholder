# Owned Android app: capture, confirmation and audio review

Updated November 7, 2026. **Beeholder code29 is installed on all three phones.**
Capture/playback, selected host audio, corrections/tasks, history, context and
watch review are implemented. Pixel10 has physical button/capture evidence;
selected live enrollment, offline restart/repeatability, watch and assistive-input
acceptance remain open. My build ledger owns versioned evidence.

## Product direction

Beeholder is the owned Android application: source project, navigation,
recording library, player, review surfaces and product identity. The earlier
Release the Bee application was the interim collector. Beeholder retains its
attributed collector components and excludes its native screens. Keep tested BLE, cryptography, delivery and media
components with their actual attribution; owning the product does not change
those components' provenance.

The owner reports working mute/unmute outdoors on Pixel10, without USB. He wants
to confirm and listen to audio that was saved/received, even when generated text
is absent. Firmware changes remain a desired product workstream as specific
requirements are identified. Preserve the working device while developing the app.

**Name: Beeholder**, confirmed by the owner. The repository and host executable
remain `freebee`; the first compatible app retains its existing application ID.
See [naming history](NAMING.md).

This extends my build ledger; its data, timing, history, authority,
private transport, watch, backup and recovery contracts remain in scope.

## Implementation evidence

The owned [Android project](../android/README.md) now contains a Compose app and
an attributed collector-core library. The retained encrypted store commits raw
notifications and exact host receipts before ACK cleanup. Constructor recovery
imports existing outbox and frozen-request bytes before pruning; already retired
legacy prefixes remain explicitly missing. Legacy ACK offsets never become
invented exact receipts. Explicit owner deletion and host audio expiry are distinct.

Native playback uses bounded encrypted30-second PCM chunks and an atomically
published manifest, source digest and generation fences. Media3 supplies a real
background session and seekable virtual WAV. Complete rejected packets preserve
their source duration as silence; unknown framing loss stays unknown. Unsupported
formats and all-corrupt input remain unavailable with encrypted diagnostics.
Android can conceal some damaged payloads; gap detection and bit-identical PCM
are not equivalent to the host's FFmpeg decoder. No native model is enabled.

**Measured first milestone:** code17 / `0.5.0-beeholder.1` passed 225 JVM tests
and 14 Android emulator checks, including actual final outbox ACK followed by offline Media3 Play,
seek, Pause/resume and source deletion. The input tests cover keyboard focus,
receipt-update stability, return focus, explicit delete and 320dp/2× font layout.
That checkpoint remains an immutable fallback. The second candidate is
code18 / `0.5.1-beeholder.1`; its signed build passes **279 JVM tests and 21
emulator checks**, with lint **0 errors /18 warnings**. The latter include a
real synthetic Python receiver → Android catalogue/transcript/ranged download,
encrypted restart, HOST Media3 seeking/resume/revocation and local playback after
HOST revocation. The original predecessor UID/Keystore probe still verifies. Implementation is not a full quality, physical or accessibility pass.
No physical phone, microphone, deployed receiver, owner recording or inference
was used by these synthetic tests. Exact-source build receipts, hashes, signer,
dependency locks and current checks are recorded by `tools/build_beeholder.py`.

**Previous verified milestone:** code19 / `0.5.2-beeholder.1` passes 325 JVM and 41
actual emulator cases, lint 0 errors/20 warnings. Full Python-to-Android client and
application-coordinator round trips cover corrections, history/copy, tasks,
selected context, inert evidence and explicit watch presentation. The original
UID/Keystore probe still verifies. The real emulator pass reproduced and fixed
a task draft loss across virtualized rows/tabs; coordinator checks also caught
and repaired a missing evidence-question projection. Host source passes 993
Python/parser and 76 receiver checks. These are synthetic implementation results;
physical installation, live enrollment, listening and actual watch/input remain open.

The second native slice adds separately enrolled read access, lazy host detail
and explicit encrypted audio downloads. Its scope, setup and limits are below.
No real owner grant was created in the source-only pass. The receiver now serves
these routes and Pixel10 has the compatible code29 update; a deliberate selected
owner enrollment and live round trip remain separate physical-window steps.

**Installed:** code29 on Pixel10, Pixel9a and Samsung; see my build ledger for exact
package/UID/source-hash evidence and version-specific physical limits. Code23's
app/collector consent alignment is retained. Code27's ordinary muted session
opening fixes the cold first press on tested Pixel10 links; code29 adds the
reviewed fresh-install full-token import. Its first physical press produced a
complete4.1-second recording with transcription and summary. Standby installations
do not establish capture acceptance on the other phones.
On the earlier20 baseline, the owner completed Connect, button/light operation and audible retained
phone playback. A new 17.472-second recording finalized while Pixel10 was absent
from USB: physical-button start followed by app Mute. The owner later confirmed
audible internet-off playback. These historical results are distinct from the
new [code29 offline capture/playback/sync trial](technical/2026-11-07-offline-capture.md),
which passed with owner-confirmed complete receipt and post-sync playback.
**Open:** app/process restart, interruption/repeatability and live native-reader/reviewer acceptance;
new-ID/public migration;
owner-selected raw-audio lifetime and physical accessibility/power/thermal acceptance.
The Pixel10 now has the compatible owned application. The earlier confirmed
52-minute host recording is received and has text outputs; old phone bytes already
ACK-pruned by that collector are not restored by installing this candidate.

## Initial baseline evidence

These observations describe the interim collector before the owned app's
retained-store/read-access implementation; they are not the current owned code's
storage or authorization contract.

- **Observed, owner report:** outdoor, off-USB mute/unmute works. This is not a
  controlled radio-outage, battery, playback-intelligibility or assistive-input test.
- **Measured:** a fresh phone connection reported confirmed mute, zero queued
  sessions/bytes and connected delivery. Two recent recordings were durably
  finalized with matching received offsets/audio sizes. Their detail records
  contain transcripts and summaries without processing errors; one used the
  private model summary path. No text or audio content was copied into this plan.
- **Measured:** owner-authorized range requests for both source-aligned WAVs
  returned206, audio/wav, valid RIFF/WAVE headers and bounded44-byte responses.
  This proves the playback route/header, not intelligibility of the recordings.
- **Observed, source:** RtbService.buildSinks creates only DurableSink. There is
  no retained local recording archive for new captures. DiskOutbox.acknowledge
  removes acknowledged frame ranges, and final ACK cleanup removes the session.
- **Observed, source:** PhoneArchive migrates older plaintext copies; it does
  not provide a new-recording player. Do not restore the plaintext FileSink.
- **Observed, source:** native library/audio requests use the collector credential;
  collector-only mode correctly avoids owner-library reads. The native RTB
  player therefore cannot become our owner/offline player merely by unhiding it.

Primary source anchors: current pinned Android source's service/RtbService.kt,
sink/DiskOutbox.kt, sink/PhoneArchive.kt, ui/EntryActivity.kt, data/Library.kt;
[collector contract](contracts/collector-status.md),
[host playback](../src/freebee/playback.py),
[web source](../src/freebee/web.js), and
[provenance](ORIGINAL_WORK.md). Pinned Android source stays under ignored private/;
the owned app source is now tracked separately under android/.

USB is not a processing requirement. With the private phone→the host Mac connection
available and the inference Mac reachable, transcription/summaries can run away from USB.
Without that connection, encrypted phone capture/delivery waits. The current
app's inability to show a result must not be presented as proof it did not arrive.

## Task tuples and state graph

| ID / person and input | Start → outcome → success evidence |
|---|---|
| O1 / owner, one-handed touch outdoors | Paired phone → confirm and hear latest retained recording → a recording row shows phone save, exact host receipt and Play separately; expected sound is audible |
| O2 / owner, TalkBack | App opened without sight → same outcome → concise save/receipt/gap announcements, uniquely named Play/Pause and recovery actions, stable focus |
| O3 / owner, keyboard | App opened → capture/review/correct → reachable controls, visible focus, Enter/Space, preserved edit and playback position |
| O4 / owner, Voice Access | App opened → same outcome → unique visible action names; dictation cannot trigger capture shortcuts |
| O5 / owner, Switch Access | App opened → same outcome → stable scanning order, no mandatory swipe/drag/long press; selectable seek alternatives |
| O6 / owner, large text or grayscale/color-vision difference | App opened → distinguish state and act → text/icons preserve every status; no clipped controls or color-only distinction |

Capture path:

`Record/button → command pending → fresh confirmed capture → durable phone prefix → Mute/button → pending mute → confirmed mute + durable finalization → recording available locally → listen/review`

Delivery branches independently:

`retained recording → offline waiting → sending identical frozen ranges → partial durable ACK → final durable ACK → persistent per-recording receipt`

Text processing branches after suitable host receipt. Neither ASR nor summary
completion determines whether saved audio appears or can play. Network loss
returns to waiting without deleting audio; a restart recovers an explicitly
interrupted recording; decode failure retains raw source with diagnostics.
Leaving review preserves playback position and does not change capture state.

## Evidence the app must show

| Independent axis | Required visible meaning |
|---|---|
| Hardware | Recording / Muted / Unconfirmed, with observation freshness. Sending a command is not its acknowledgement |
| Phone storage | Saving on phone / Saved on phone, retained duration and interrupted-prefix warning where applicable |
| Host receipt for phone capture | Waiting / Sending / Partly received / the host Mac received all saved audio. Final wording requires the exact ranges and final marker ACK, durably retained on phone |
| HOST download | On the host Mac / Downloading / Downloaded host copy / Retry or Repair. This is a derived copy, never a phone-capture or upload receipt |
| Playback | Available offline / Preparing / Playable with gaps / No decodable audio / On the host Mac, connection required |
| Transcription | Not loaded / Not requested / Waiting / Running / Ready / Failed / No speech recognized |
| Summary | Not loaded / Not requested / Waiting / Running / Ready / Failed / Stale; identify extractive text separately from a model-generated summary |

A complete host receipt covers what the phone retained; it does not establish
that the conversation contained no missing audio. Known gaps and unknown-duration
loss remain distinct. All states use text plus optional icons/color. Never equate
empty transcript, failed summarization, receipt, playability and microphone state.

## Native surfaces

**Owner decision, November 5:** device operation has a separate **Bee** section.
Default **Recordings** keeps saved audio, direct Play, chronological records,
per-recording receipts and review. A compact read-only capture/delivery summary
links to Bee; no connection or microphone command lives in the library.
**Bee** owns Connect/Disconnect, Record/Mute, existing-pairing/provisioning status,
wake status and curated device diagnostics. The app currently uses an existing
bond/provisioning; reorganizing navigation does not implement a new pairing
protocol. Moving between sections must dispatch no hardware command, reconnect,
pause playback or replace authority. The main microphone confirmation continues
to require fresh evidence; Unknown must stay distinct from Muted.

The intended paths are Recordings → saved source → audible playback + exact
receipt, and Bee → deliberate device action → pending state → fresh confirmation.
Separating the sections adds one navigation step before a device action from the
library. Keep that route visible, retain the library scroll/opener and preserve
the actual Settings return location. Synthetic navigation/action and 320dp/2× font
checks verify implementation; actual TalkBack/switch/voice acceptance remains open.

Recording detail starts with native audio, received/offline/gap evidence, seek
and resume. Locally captured audio has its own bookmark/pin controls. HOST rows
show explicit Download/Retry/Repair progress and downloaded-copy removal;
unsupported host pin/bookmark actions stay disabled. Host transcript and summary
follow audio, with explicit transcript paging. **Settings** includes receiver
setup, separate read import/refresh/removal and storage/retention.
**Review**, **History**, **Context** and **Watch** use a separately imported
reviewer enrollment. Ordinary audio read access grants no review permissions.
Owner administration and new excerpt-grant creation remain in the console. Native
processing remains open. Code20 adds separately reviewed phone retention rules
and cleanup; no automatic deletion or retention lifetime is selected.
Generated recall and wake remain disabled under their failed quality gates.

## Selected native read access and downloaded HOST audio

The owner console grants a separate, read-only capability for up to 100 explicitly
selected existing recordings, selected title/summary/transcript fields and
optional whole recording audio. Nothing is selected by default and future
recordings are excluded. Its exact preview binds source revisions, fields, audio
availability and expiry to a short-lived review nonce. Creation requires the
current reviewed preview. Only the initial successful response supplies the
enrollment JSON credential; replay returns public reader status, not another
credential. Existing MCP/Gadget excerpt grants remain separate.

The setup path is owner console **recording → Send to Beeholder → select →
preview → review → export**, then the intended phone **Settings → Import
Beeholder enrollment file… → Refresh selected host recordings → detail →
Download host audio → Play**. Import uses SAF to choose JSON, not a pasted token.
HTTPS and the exact enrolled origin are required. The default-off **USB localhost
origin (development only)** choice permits an explicit localhost import only;
it creates no tunnel and changes no collector destination. Import initiates an
initial catalogue refresh; the Refresh action rechecks it deliberately. After
import, the owner removes unnecessary private transfer-file copies. File cleanup
does not revoke the server reader.

Catalogue listing does not retrieve all transcripts. Opening a host detail loads
the selected summary and first 100 transcript segments; each Load more action
adds another page while preserving prior text. Catalogue/text are held in memory,
without a new phone text cache. After process restart, committed encrypted HOST
downloads can be rediscovered, but their title/date remain unavailable until
metadata is refreshed.

Audio download is explicit and resumable: complete authenticated chunks remain
encrypted, source/ETag checks bind every range, and an atomic manifest publishes
only a complete WAV. Defaults cap a copy at 512MiB and the HOST cache at 2GiB, with
a64MiB free-space reserve plus metadata overhead checked during admission and
chunk progress. Capacity refusal affects the HOST download; phone capture and
outbox data are not pruned. Retry, repair and removal are deliberate actions on
that derivation. A downloaded HOST copy does not restore historical phone bytes
or manufacture a phone-capture/final-ACK receipt.

Read expiry, local enrollment removal/replacement, observed server revocation
and known source changes invalidate the corresponding cached HOST reads, late
results and player access. Independently captured phone audio and queued delivery
remain separate. The phone cannot learn remote revocation while offline; copies
already received elsewhere cannot be erased by this grant. No live owner
enrollment or new receiver deployment occurred during this implementation.

Before: owner touch → collector Home → separate browser → owner login/session →
select recording → player → hear audio.

After (implemented candidate; physical acceptance open): owner touch → owned app's
latest retained recording → Play → hear audio.

Preserved: direct controls, discovery, keyboard access, recovery, correction,
privacy and source evidence. Changed: fewer context switches are expected;
local library/player lifecycle and retention become app responsibilities.
Elapsed time and actual interaction counts are not yet measured.

## Native review, history, context and watch setup

Code19 adds these native ports under a separate `beeholder-native-reviewer`
enrollment. Code18 remains a compatible immutable audio/read fallback. No existing
reader gains review rights. The owner selects up to 100 existing recordings and an
explicit subset of Corrections, Tasks, History, Context and Watch; all permissions
start unchecked. Current title/summary/transcript are readable for those sources,
with no audio, future recordings, device controls, administrative or model rights.

1. In the private owner console, open **Access → Set up native review…**. Select
   recordings, permissions, a phone label and expiry. Prepare the exact preview,
   review it and export the one-time JSON enrollment file. After the receiver
   is deliberately upgraded, import that file through Beeholder **Settings**.
   Reviewer and audio-reader imports/removal remain independent. Default-off
   localhost development permission changes neither capture nor its destination.
2. In **Review**, select a source deliberately. Loading its task page does not
   fetch every transcript. **Edit** loads the bounded full transcript and keeps
   source timestamps. Edits persist in encrypted drafts; Save requires the current
   reviewed source and editor version. Review task text/date/approval or dismiss,
   with a revision-bound Undo. A changed source requires explicit reload/review.
3. In **History**, load a page and open an immutable version. History never
   replaces current authority. **Copy to current editor** stages a new draft
   against the current source; a separate Save creates its next revision.
4. In **Context**, edit episode labels, ranges and attributed assertions. Import
   a supplied SignalRecord JSON through SAF, select observations explicitly and
   inspect their preview before saving. Health/private excluded namespaces remain
   excluded by the server. Delete requires the current context/source binding.
   **Evidence preview** displays selected evidence and omissions without inference;
   generated recall remains disabled.
5. In **Watch**, inspect an existing Gadget Open/Bookmark handoff or deliberately
   import its binding JSON. The native client validates destination, grant,
   source revision, excerpt bounds and request identity. Preview and confirm are
   separate actions. Open first prepares a receipt, then **Present source** opens
   the native text view at the retained-audio position without autoplay. Only a
   resumed, visibly laid-out source view can report that phone presentation. This
   is client evidence, not proof the physical watch displayed anything. Bookmark
   uses the unchanged existing watch binding and explicit review.

Each mutation records its request intent durably before sending. An uncertain or
interrupted request is never automatically resent. **Inspect request status**
retrieves receipt metadata; it does not replay content or revive an old source.
Explicit refresh/review is required after reconciliation. Removing/replacing or
expiring reviewer authority hides its old text, previews and drafts. Drafts are
bound to scope/source and do not migrate into a replacement enrollment. Saves,
discard/reload and enrollment changes are serialized and generation-fenced.
Capture and encrypted delivery keep their independent authority and lifecycle.

Reviewer-only source presentation does not require a host-audio library row.
An observed own correction invalidates a stale downloaded HOST derivative with
that recording identity while preserving raw phone recordings and queued bytes.
The API and recovery boundaries are in [native-review](contracts/native-review.md);
restoration clears reviewer credentials and operation authority.

## Phone retention and upgrade safety

Code20 starts with **Keep until I delete**. In **Settings → Phone audio retention**,
choose an age only if desired, then review and save that rule. Saving never removes
audio. **Preview eligible phone copies…** is a separate action showing the exact
count, bytes, dates, recording IDs and complete receipt dates before confirmation.
No automatic cleanup runs on launch, loading Settings or saving a rule.

Only complete, fully received and unpinned phone recordings can qualify. Pending
delivery, interrupted or incomplete sources, missing prefixes and recovery issues
stay protected; downloaded HOST copies remain separate. The one-minute preview
binds the rule and source revisions. Changes require fresh review, and new copies
are never added silently. A failed cleanup may be partial and is never retried
automatically. Keep a verified backup; a prior host receipt does not prove the host Mac
still retains playable audio. Actual owner retention selection remains open.

A compatible APK update never automatically connects Bee. Boot/process recovery
requires explicit capture consent for the current owned build plus its existing
running setting and permissions. Opening the app, importing review/read access,
using retention or receiving a watch link grants no capture consent. Explicit
**Connect** or **Record** establishes that consent. Package, signer, UID, keys,
provisioning and retained encrypted data remain the first migration boundary.
Update the active collector only during the approved mute/drain rollout; other
phones must not take over Bee from the active Pixel.

## Accountable recommendations and metric vector

No aggregate UX score. Physical completion of the new native task, actual hit
counts, Fitts geometry, task delay and recovery time remain **Unavailable**.
Source review **Observed** cognitive/surface costs from inherited navigation and
browser switching. Broader native assistive-input acceptance and final second-phase
rendering checks remain **Planned**; first-milestone checks have the limits above.
Integrity requirements preserve the measured delivery/authority boundaries.

| ID / tuples / owner | Causal evidence and remediation | Confidence, cost, trade-off and verification |
|---|---|---|
| R1 / O1–O6 / native storage+delivery | Interim ACK cleanup removed sole phone bytes → owned encrypted retained audio/index and durable receipts now commit independently of upload cursors | First-milestone synthetic evidence; physical completion/recovery remains open. Storage cost and migration races remain relevant. Verify intermediate/final ACK never removes the only retained audio; restart/lost ACK preserves IDs and one receipt |
| R2 / O1–O6 / native playback | Interim player required host/collector read authority → owned local archive decoding/player implemented; second candidate adds separately enrolled downloaded HOST WAV playback | Platform decoder limits remain explicit; second-phase synthetic verification passes; physical/input outcomes remain open. Verify local play/seek/resume with host absent, after ACK, process restart, corrupt/partial inputs and deletion; preserve source clock and warnings |
| R3 / O1–O6 / native UI+accessibility owner | Summary-centric navigation and browser switching → owned Recordings/detail surfaces now show independent evidence axes; native reviewer ports now implemented | First-milestone focus/large-text synthetic checks; efficiency gains remain Assumed. Verify all six task tuples separately, including voice/switch/TalkBack and perception modes; source or desktop checks do not establish native accessibility acceptance |
| R4 / O1–O6 / host/auth owner | Observed collector credentials have no library-read authority → use separately enrolled, revocable selected-recording read access. Implemented in the second candidate; native history/mutations use separate reviewer authority | High confidence in boundary; second-phase synthetic verification passes; live enrollment remains open. Targets integrity/completion/recovery; enrollment adds a setup step. Test collection without reader access, read revocation without stopping capture, exact source ranges and no owner/admin fallback |

Retain local audio after upload according to an explicit policy, with Pin and
visible expiry. Do not infer phone retention from backup bucket counts. A planner
suggested seven days, but that is not an owner decision and is not adopted here.
Unacknowledged audio is never evicted to create room. Storage failure must be
visible and must not claim a successful save. Prefer one encrypted source store
with separate upload and playback retention references over two independent copies.

Android's [background playback guidance](https://developer.android.com/media/media3/session/background-playback)
places the player/session lifecycle outside the screen. Use that ownership model
with the app's encrypted source reader; a media library does not solve timeline
or damaged-frame semantics automatically. Follow Android's
[accessibility guidance](https://developer.android.com/guide/topics/ui/accessibility/apps)
for unique action names and at least48dp touch targets. Actual alternate-input
success remains a manual check.

## Implementation sequence and identity

1. **Own project and interfaces — implemented candidate:** tracked owned Android app module,
   Kotlin/Compose UI, and a narrow attributed collector-core library. App-owned
   capture controller, recording repository, receipt and player interfaces replace
   inherited screens/global product navigation. The pinned toolchain and resolved
   dependency locks are tracked in the Android project.
2. **Durable phone library — first candidate implemented:** versioned encrypted recording metadata and
   source retention must commit before intermediate/final ACK pruning. Preserve
   full session IDs, frozen requests, offsets, final markers, epochs and tombstones.
   Recover interrupted migration without exposing an uncommitted catalog.
3. **Owned local slice — physical acceptance open:** capture → mute → see Saved on phone → Play
   with host unreachable; later show an exact host receipt without losing local
   playback. Keep ASR/summary optional and independent. Provide useful native
   errors and retry without ADB or terminal instructions in ordinary use.
4. **Host read enrollment — implemented candidate:** selected existing recordings,
   current transcripts/summaries and deliberate audio downloads use separately
   enrolled, revocable read authority. Code19 separately enrolls explicit reviewer
   permissions for history/copy, corrections/tasks, context and existing watch
   actions, with current source/revision checks. A reader cannot perform them.
   New share/grant creation and administration remain owner-console operations;
   live reviewer enrollment and physical acceptance remain open. Watch handoffs keep their scoped
   protocol. Historical phone audio already retired by ACK can only return through
   an explicit authorized host download, re-encrypted locally.
5. **Private compatible delivery:** signed APK with exact source/digest receipt,
   monotonic version, owner-visible private download/update path and compatible
   installation during a deliberate capture window. No public store submission
   or new key rotation is inferred from this plan.

**Recommended first migration:** retain current applicationId, verified signer,
UID, Keystore aliases and legacy component/storage identities while replacing
application/UI source. The visible name and source namespace can be ours.
This is a private compatibility decision, not a claim to the upstream project.
Preserve its notices and keep old UI outside the new product build.

A new applicationId is a separate sandbox. Same signer or copied encrypted files
are not a key-migration method; Android Keystore keys are non-exportable under
its [documented model](https://developer.android.com/privacy-and-security/keystore).
A future canonical package/public distribution needs its own reviewed identity
and an old-app-decrypt → authenticated transfer → new-app-re-encrypt migration,
or a drained boundary with old archives retained in the old app. Never uninstall,
clear data, reset or rebond to make a move appear successful. Exact signer/UID
continuity is required for the first compatible same-ID shell. A future new-ID
migration verifies each app's distinct expected identity and preserves provisioning,
raw hashes, session IDs and pending delivery contracts through explicit re-encryption;
it does not claim the two installations have the same UID or portable OS keys.

## Firmware is an active parallel track

| Candidate requirement | Investigation/build work | Evidence before experiment |
|---|---|---|
| Lower-power capture/wake behavior | Characterize firmware modes/VAD and phone retention costs; specify desired wake/power contract | Actual board compute/RAM/storage and power observations; current phone detector failures are not a device firmware fix |
| Deterministic button/mic/indicator behavior | Define on-device state/indicator contract and distinguish existing phone/control bugs from firmware defects | Reproduced firmware-specific mismatch; current working mute/unmute is not evidence of a remaining firmware defect |
| Clean stream starts/codec behavior | Trace startup framing and clock/gap handling; propose a firmware change only if the source is on-device | Captured boundary evidence and exact implementation/target constraints |
| Phone-free buffering/recording | Identify actual storage and feasible firmware data path | Verified capacity/layout/power, preservation and recovery; no standalone-recording promise from a chip-family label |

Obtain exact installed1.0.12 and fallback1.0.11 images, board/partition/trust
information, provisioning/calibration preservation and a demonstrated restore route.
Read-only characterization, exact-artifact acquisition and firmware build/design
work continue before writes. Vendor requests, purchases and destructive debug
operations are separate actions; none occurred in this discussion. A separate
owned test board/spare can be proposed when its match and recovery value are known.
The official updater attempts secondary erase before upload, so OTA capture does
not preserve the existing fallback. Feasibility evidence
and [flashing prerequisites](FLASHING.md) remain authoritative. MCUboot's
[design mechanisms](https://docs.mcuboot.com/design.html#downgrade-prevention)
do not establish this unit's configured trust/rollback policy.

## Acceptance, limits and handoff

Automated implementation cases: intermediate/final/lost/duplicate ACK; concurrent
append and retained playback; restart/migration interruption; key/storage failure;
byte/source-clock equality and damaged/partial/all-corrupt audio; scoped-reader
revocation; deletion/expiry races; source/revision change; package/signer/UID and
provisioning compatibility. Reuse current fixtures and tests, adding new behavior
coverage rather than duplicating implementation details.

Manual-check count: **6**, one for each O1–O6 tuple. Owner: integrator+Luke.
Environment: actual owned-app Pixel10 build and configured input service;
candidate version **0.5.3-beeholder.1/code20**; per-device installation is in my build ledger.
Actual capture/playback/input acceptance on the owned app remains **Unavailable**.
Physical status for all six: **Planned**. Due: before first owned-app acceptance; calendar date
**Unavailable** until the owner window is scheduled. Native accessibility finding
count is **Unavailable**, not zero; this plan does not issue a conformance or
release-readiness verdict. Documentation review: source/authority wording checked
by planner, scout and coordinator. Name is confirmed; no automatic phone expiry
has been chosen or enabled.

First decisive acceptance: away from USB and with host unreachable, capture/mute
once, find the recording and hear expected audio; then restore connectivity,
receive one exact durable receipt and keep listening after queue drain. Repeat
with summaries unavailable, interrupted source, storage pressure and the named
input/perception modes. A successful host range response cannot close this task.

Separate host-reader acceptance uses the upgraded receiver and needs a deliberate
owner enrollment: review selected metadata/text, download and play the completed
HOST copy offline, then observe expiry/removal/source-change and connected
revocation behavior while preserving phone capture and delivery. Offline remote
revocation remains unknowable; no test can turn it into an instantaneous guarantee.

**Done:** owned Android source/UI, encrypted retained audio/exact receipts,
native playback, separately selected host reads/downloads and their native setup
and review surfaces. Code20 adds encrypted task drafts, separately reviewed retention
and startup/playback safety;363 JVM and 45 emulator checks pass. Prior compatible
code19/code18/code17 checkpoints remain immutable fallbacks. Code29 is now
installed; see my build ledger for per-device outcomes and version-specific checks.
**Evidence:** exact build receipts, synthetic JVM/emulator checks, bounded host
metadata and owner confirmation; each is separate from physical acceptance.
**Open:** chosen capture expiry policy, live native-reader/reviewer acceptance,
offline restart/repeatability, interruption/input acceptance and
firmware prerequisites.
**Next:** follow the [daily-use roadmap](ROADMAP.md) on the installed app. Complete
offline restart/repeatability and selected review setup before widening features.
Installing an idle device does not close listening, microphone, watch or
assistive-input acceptance.
