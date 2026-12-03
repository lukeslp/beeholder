# Beeholder Android

Pixel10 runs code35 / `0.7.2-beeholder.1` (December 2). It is the code34 daily review
with neutral "your Mac" host labels; standby Pixel9a and Samsung remain 29.

The compatible daily-review update was code34 / `0.7.1-beeholder.1`.
Code33 introduced the connected review path; code34 puts selected transcript
shortcuts at the top of Recordings, ahead of the retained phone archive.
Recordings now presents source-bound timed transcript rows, deliberate per-segment
playback and a direct correction/speaker-review entry. Labels can be left unknown;
corrections retain timestamps and use encrypted drafts plus explicit revision review.
Audio still requires separate reader authority and a completed matching download.
The per-recording encrypted HOST limit is 1 GiB (total cache 2 GiB), allowing the selected
long source while retaining free-space and source checks. Nothing downloads or plays
merely because text is opened. The watch source-presentation path stays text-only.
[Daily review evidence and deployment status](../docs/technical/2026-11-08-daily-review.md)
separate candidate tests, installation and human listening/correction acceptance.

Pixel10's preceding baseline is code32 / `0.6.2-beeholder.1`; standby Pixel9a and Samsung remain 29.
Its preserving install and [measured controls](../docs/technical/2026-11-08-code32-update.md)
are verified; physical double/hold acceptance remains open. Code32 adds a separate
command-receipt lock to the code31 recovery implementation described below.

That implementation separates
ordered capture storage from UI/BLE work, keeps a durable finality barrier, and
opens historical recordings with authenticated headers before independent full
source verification. Pending old source cannot authorize delivery cleanup or a
complete receipt claim. Exact frozen requests and the existing key/record formats
are preserved. Large final receipt verification has one queue-owned background
lane so new short recordings can deliver independently.

The first full verification of an old recording may still be slow. Long new
recording finalization can still delay subsequent storage work; the implementation
does not claim sustained long-to-next-recording throughput acceptance.
Pixel10's compatible update and acoustic trial are separate physical checks in
the [dated recovery record](../docs/technical/2026-11-08-capture-control-recovery.md).

Code27 / `0.5.7-beeholder.1` makes ordinary muted Connect request Bee's session
nonce once after the first mute, then mute again. Release the Bee, the official app
and beefree also fetch a nonce on every connection. Code26 never did that on a
muted connect, and Bee's physical button stayed dark on a fresh radio link
([cold-button note](../docs/technical/2026-11-06-cold-button-initialization.md)).
On Pixel10 the first physical press works after Connect, after a real reconnect,
after an automatic redial, and on the fresh code29 link. Gadget stays at 18 on
Samsung and 17 elsewhere.

Code28 / `0.5.8-beeholder.1` adds **Settings → Bee audio key → Import Bee audio key
file…** for a fresh install. It fills only an empty key slot, only while the
collector is stopped, accepts only the full seal token, and shows the token's
fingerprint. On Samsung the key imported, but connection establishment failed
before a bond or token validation. A restriction to the existing bonded Pixel10
is inferred, not a verified policy
([second-phone note](../docs/technical/2026-11-07-second-phone.md)).

Code29 / `0.5.9-beeholder.1` settles the import's review edge cases. Settings says
"Checking the stored key…" until the slot is read. A failed write clears the slot.
A stale `service_enabled` flag no longer blocks import. Built from `main` (443 JVM
tests, lint 0 errors), it ran on all three phones on November 7. Pixel10 has since
advanced to 32; the standby installations remain 29.

Code26 / `0.5.6-beeholder.1` combined the corrected muted setup from isolated 25
with the retained compact UI lane.

The [November 6 compact record](../docs/COMPACT_CURRENT23_20261106.md) preserves its
374 JVM/65 native checks and exact Samsung cover/inner/cover draft scope. Isolated
25/7729ef5 separately passed 421 JVM/60 native cases with the protocol correction.
Neither count transfers to 26 without the integrated run. Both sets of sources,
artifacts and evidence are retained; the existing compact runtime is not replaced
by an older whole-file copy. Runtime dependencies stay unchanged; the pinned
Espresso3.7 driver and license/lock evidence apply to Android tests only.

Code24 passed 410 JVM/59 emulator checks but failed its first owner-observed
experimental Connect with `malformed_ack`; the owner saw blinking. The coordinator
exited through Disconnect → ordinary Connect, received fresh mute with no queued
or live recording, and the owner confirmed the light was off. No Record or
experimental retry was sent. A53-journal/62-object independent checkpoint precedes
the compatible23→24 replacement; UID/signer and 446 encrypted raw source hashes
were preserved.

That trial exposed incorrect candidate reply contracts. Pinned Release the Bee
commit `2cf054485c2b59e735cf82bb79ca6b54ee65047a`, `docs/RTB_PROTOCOL.md`, documents
SetDeviceState OK `[state]`. Pinned FreeBee `docs/PROTOCOL.md` and our Frontier
research record describe GetDeviceState `[state, codec]`. Code24 instead required
an empty ACK and a single-byte state read. Code25 and 26 require exact `[0]` mute ACK,
12-byte nonce and exact `[0,1]` muted/AAC state; unsupported shapes, states and
codecs fail without readiness. New regressions use the documented wire shapes.
The failed 24 APK remains immutable. Source qualification for25 is recorded
separately; no physical 25 installation or button repair is implied.

The superseded debug-only **Bee → Device details → Experimental muted Connect** action is
still built into code29, off by default and available only while disconnected.
Code26's physical trial failed; ordinary Connect is the accepted Pixel10 path.
The following describes the retained experiment, not a recommended retry. Selection is
process-local for one new link; ordinary/network Connect, stop, restart and stale
Intent replay cannot inherit it. The experiment confirms both notification
subscriptions, requests MUTE0 → nonce → MUTE0 → fresh state 0/AAC, then waits for
settling. It never requests Record while preparing; queued Record cannot become
deferred activation. Bounded phase/reason/payload-length failure facts remain
inspectable without reviving a live hardware observation or recording permission.

Nonce preparation now has ordinary-path first-button/reconnect evidence on Pixel10;
its other firmware effects remain unverified. Opcode-only MUTE replies cannot
distinguish every same-link duplicate ACK. Fresh final state evidence does not
resolve that ambiguity or establish electrical microphone mute. The failed strict
experiment remains superseded. No firmware,
bond, provisioning or phone storage reset is part of the experiment. Disconnect
followed by ordinary Connect exits it without a forced application downgrade.

Code23 separates **Bee** device controls/diagnostics from **Recordings** audio/review
and passed 374 JVM/57 actual emulator checks. Both application and collector consent
labels agree; code22's stale collector label was corrected before broader rollout.
Code20's363 JVM/45 emulator and code21's374 JVM/50 emulator results below remain
historical checkpoints, not evidence for26. Compatible prior APKs remain retained.

Owned app namespace: `com.lukesteuber.beeholder`. The private compatible upgrade
keeps application ID `io.github.pablocollantes.releasethebee`. Code29 uses Android13 minimum and Android16
compile/target36. Code19, code18 and code17 remain immutable fallbacks.
The application, navigation, native recording library and playback are owned
source. `collector-core` is a narrow, attributed Release the Bee extraction;
its legacy component, preferences, file, request and Keystore identities are
preserved. No inherited product screen or plaintext FileSink is included.

The code20 baseline passed **363 JVM tests and 45 actual emulator cases**, including
real synthetic Python-server/Android reader and reviewer/coordinator workflows,
encrypted draft restart, corrections/history copy/tasks/context/watch preparation
and visible-source acknowledgement. Lint has **0 errors /20 warnings**. The
original predecessor UID/Keystore probe still verifies. Source/authority races,
unsent/uncertain request recovery and task form retention have regression coverage.
Code18's279 JVM/21 emulator checkpoint remains separate historical evidence.
Code20 also preserves encrypted task drafts through restart and adds separately
reviewed phone retention, defaulting to Keep until I delete. Cleanup publishes
retirement fences before disk work and purges outside the source-store monitor.
An update/boot cannot connect an inactive collector without current-build consent.
Physical deployment and acceptance are recorded separately in my build ledger.

## Reproduce

Use JDK17 or21, Android SDK platform36/build-tools35 and Gradle8.14.3. No wrapper
JAR is redistributed. The builder accepts an existing absolute Gradle executable
or finds one unambiguous cached8.14.3 distribution; it never installs tooling.
Verify a newly obtained official distribution using the published checksum in
[TOOLCHAIN.json](TOOLCHAIN.json) before extracting it outside this repository.

```sh
python3 tools/build_beeholder.py --verify-source
python3 tools/build_beeholder.py --gradle /absolute/gradle-8.14.3/bin/gradle
# Add --offline only when all dependencies have already been cached.
```

The default debug signer is a development signer. Compatible signing requires an
explicit existing keystore path and expected certificate digest, with
`BEEHOLDER_STORE_PASSWORD`, `BEEHOLDER_KEY_ALIAS`, `BEEHOLDER_KEY_PASSWORD` supplied
in the local process environment. These values are passed only to Gradle and are
never included in the receipt. Signing does not establish installed UID or
provisioning continuity. There is no installation command in this builder.
Never uninstall or clear a provisioned collector to resolve a mismatch.

```sh
python3 tools/build_beeholder.py --signing-store /private/path/compatible.keystore \
  --expected-signer CERTIFICATE_SHA256
```

The ignored receipt under `private/builds/beeholder/` binds every build input's
SHA-256/size to APK package/version/digest/signer, JVM test reports and lint
reports. Source must remain unchanged during the build. It proves a build,
not phone installation, sound intelligibility, microphone state, outdoor
reliability or accessibility acceptance. Existing `tools/build_android.py`
continues to reproduce the separate historical RTB adaptation.

## Dependency decisions

Pinned build/runtime coordinates and primary POM digests/licenses are in
[DEPENDENCY_METADATA.json](DEPENDENCY_METADATA.json); resolved debug dependencies
are locked per module. AGP8.13.0 supports API36.1, Gradle8.13+ and JDK17.
Kotlin and its Compose compiler plugin both use2.2.21. Compose BOM2025.10.01,
Activity1.11.0, Lifecycle2.9.4 and Media3 1.8.1 keep the API36 toolchain; later
Compose1.12 requires API37/AGP9 and is a separate migration. No snapshot or dynamic
version is declared. AndroidX, AGP, Kotlin and OkHttp direct dependencies use
Apache2.0. JUnit4 is test-only EPL1.0; JSON-java JVM fixtures are public domain.
Sherpa and wake model binaries/assets are absent. Wake activation is fail-closed
because its evaluated model failed the quality gate.

Primary references: [AGP8.13 compatibility](https://developer.android.com/build/releases/agp-8-13-0-release-notes),
[Compose compiler setup](https://developer.android.com/develop/ui/compose/setup-compose-dependencies-and-compiler),
[Kotlin compiler migration](https://kotlinlang.org/docs/compose-compiler-migration-guide.html),
[Media3 release1.8.1](https://developer.android.com/jetpack/androidx/releases/media3#1.8.1).

## Collector startup

Opening/importing the encrypted queue and source index runs on a process IO
executor before BLE construction. The foreground app/notification explicitly
shows storage preparation and keeps Disconnect available. Stop and service
destruction invalidate the startup ticket; late IO completion cannot connect.
One cached queue per canonical app root avoids concurrent constructor state.
A collector ownership lease permits orphan/final-marker recovery only after the
preceding service's links close. Failed final/discard intents remain in the
shared queue until their exact retry succeeds; existing frozen requests and ACK
identity remain unchanged. Ordinary UI reads do not reconcile an active capture.

## Playback contract

`PlaybackRuntime.install(context, store)` runs after the application opens the
encrypted store on IO. `PlaybackBackend` exposes an independent `StateFlow` and
Play/Pause/Seek/Stop/Invalidate/resume-position operations. `PlaybackService`
owns ExoPlayer and MediaSession outside the Activity. A cold system service
restart before runtime initialization stops cleanly and never scans/decrypts the
library on the main thread or starts audio automatically. Opening the app and
pressing Play restores access to the encrypted saved position.

AAC decoding accepts observed AAC-LC/16kHz/mono/one-block ADTS only. Complete
rejected packets add exactly 1024 silent samples and an explicit gap; unframed,
partial bytes have unknown duration and never acquire an invented clock. An
unsupported source format makes the whole preparation unavailable, preserving
its source instead of publishing a compressed clock. All-corrupt source remains
unavailable; bounded encrypted failure diagnostics survive restart. A different platform AAC
decoder can conceal some damaged payloads; synthetic platform tests must pass
on each supported target before claiming damaged-frame parity. The host uses
PyAV/FFmpeg; bit-identical PCM across different decoders is not asserted.

Raw source stays encrypted and unchanged. Derived PCM is encrypted in bounded
30-second windows; an encrypted atomic manifest binds source digest, generation,
algorithm/platform decoder identity, chunk hashes and gap diagnostics. A
custom DataSource exposes a virtual WAV, seeking by source samples while keeping
one plaintext window in memory. No plaintext AAC/WAV temporary file is written.
Every source/page/chunk read and asynchronous publication is generation fenced.
Invalidation stops active playback; source deletion also fences buffered playback
at the next250ms backend check. Resume metadata is encrypted separately.

Deterministic JVM tests cover first/middle/last rejected packets, all-corrupt
source, notification splits, unknown fragments, window bounds, WAV clock,
encrypted cache/restart/tampering and deletion fences. Android instrumentation
creates a synthetic sine in RAM with MediaCodec, tests actual decoder behavior
and cancellation while preparing. It never opens the microphone or owner audio.
Run instrumentation only against an explicitly selected emulator or authorized
test device; the ordinary build helper does not discover or contact devices.

The short-payload structural guard has a deliberately narrow bound: an audio
channel element cannot fit in one byte. FFmpeg's primary AAC implementation
reads a3-bit element type, a4-bit tag and an8-bit global gain before the rest of
the channel syntax. This is an inference from those fields, not a claim that
larger payloads are valid or that MediaCodec reports every corruption. The
emulator concealed a malformed packet before this guard was added. The guard
rejects payloads shorter than 2bytes before the platform decoder and keeps an
explicit1024-sample gap at the source position.

Primary source: [FFmpeg AAC decoder, pinned commit](https://github.com/FFmpeg/FFmpeg/blob/4a13b54376ab329a0d39cc881f574ff88a11f48d/libavcodec/aac/aacdec.c),
functions `decode_frame_ga` and `ff_aac_decode_ics`; source SHA-256
`122c5f81c143be9e4ba02316a88213f542ea86e25a5befca4400493918acfa98`. Inspected November 5, 2026.
No FFmpeg implementation is copied or linked into the Android application.

## Selected the host Mac recordings

The [native reader module](nativehost/README.md) implements separate, revocable
read access to an explicitly selected set of at most100 existing recordings.
The owner chooses title, summary, transcript and whole recording audio
independently, reviews the exact source revisions and expiry, and exports a
one-time JSON enrollment file. Future recordings, history, context, capture,
owner actions and grant creation are outside that reader's authority. Existing
excerpt grants are unchanged. No collector credential or owner-token fallback
is used for reads.

The native reader/reviewer routes were activated in the November 5 receiver
deployment. Beeholder code29 is installed on all three phones. Explicit owner
selection/enrollment and the real phone read/download/review path remain separate
acceptance steps; source tests and installation do not establish those outcomes.

1. In the private owner console, open the intended recording and choose **Send
   to Beeholder**. Select existing recordings, fields, audio and expiry explicitly;
   choices start empty. Prepare the preview, review its full-recording/audio
   disclosure and confirm before exporting the enrollment JSON once.
2. Transfer that private file only to the intended phone. In Beeholder open
   **Settings → Read access to the host Mac → Import Beeholder enrollment file…**
   and select the JSON using Android's Storage Access Framework (SAF). HTTPS
   with an exact origin is required. **USB localhost origin (development only)**
   starts off and applies only to the chosen import; it does not configure a
   tunnel or change collector delivery. Reader tokens are not pasted into a field.
3. Use **Refresh selected host recordings** to recheck the selected catalogue.
   Import also initiates its first catalogue refresh. Opening a host detail loads
   its selected summary and first 100 transcript segments; **Load more transcript**
   requests another page without replacing text already loaded. Listing records
   does not fetch every transcript or download their audio.
4. Choose **Download host audio** deliberately, then **Play** after the encrypted
   copy is complete. Interrupted downloads resume verified chunks against the
   same source/ETag; **Retry** or **Repair** is explicit. **Remove downloaded
   copy…** removes that derivation, leaving the host Mac and independently captured
   phone recordings unchanged.
5. After successful import, the owner removes unneeded transfer-file copies from
   the phone and transfer locations. The enrollment remains sensitive until its
   server expiry or revocation; deleting the transfer file is not revocation.

HOST rows identify a source read from the host Mac and, separately, its downloaded
phone copy. Neither is evidence that this phone captured the source or retains
an exact upload ACK. Host IDs stay separate from capture UUIDs. Catalogue and
text live only in memory. On restart, committed encrypted downloads can be
rediscovered, with title/date unavailable until a successful metadata refresh.

Downloads use authenticated bounded ranges and an atomic encrypted completion
manifest; no plaintext WAV file is created. Defaults allow512MiB per downloaded
copy and 2GiB for the HOST cache, checking a64MiB free-space reserve plus metadata
overhead before fetching and committing chunks. Refusal defers the host download;
capture/outbox data is never evicted to make room.

Expiry, enrollment removal/replacement, known remote revocation and observed
source changes invalidate the applicable HOST reads, late results and player
access. These checks do not stop capture or modify its queue/receipts. Remote
revocation cannot be discovered while the phone is offline, and received copies
elsewhere are outside this app's control. Native corrections/tasks, read-only history/copy, context and watch review now use
a separate reviewer enrollment; existing audio readers remain read-only. The
[setup and source-bound workflow](../docs/OWNED_ANDROID_APP.md#native-review-history-context-and-watch-setup)
describes explicit review, encrypted drafts, uncertain-operation reconciliation
and native presentation. New grant creation and administration remain owner-console
operations. Live enrollment and real watch/assistive-input acceptance remain open.
