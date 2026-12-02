# November 8: Pixel10 capture-control recovery

The later [known-duration reference](2026-11-08-timed-reference.md) now has
capture/clock/delivery evidence. Phone listening is pending, and the overlapping
stop receipt has a separately qualified, uninstalled code32 follow-up.

The requested two-minute acoustic timing test encountered a control failure before
its reference played. Installed Beeholder remains code29; code30 is not installed.

## Observations

- Identity-verified USB Pixel10 initially reported a fresh recording, one live
  session and a small, changing delivery queue. The owner reported that Bee's
  physical button toggled its light, but the native UI still offered Mute and
  Disconnect and appeared to stream.
- An authenticated Mute request failed without an acknowledgment. A subsequent
  native Mute tap did not stop the reported stream.
- Curated native diagnostics showed Streaming, desired recording Yes, nonce ready,
  no handshake or pending state write, zero Record writes, nine state events and
  roughly 42 million milliseconds since the last state/gesture event. Incoming
  audio is not independent evidence that state notifications or commands work.
- Native Disconnect made host telemetry stale without confirming local closure.
  Android then displayed Beeholder's not-responding dialog. A content-free system
  check confirmed an input-dispatch timeout attributed to Beeholder. The cause of
  the hang and earlier control mismatch is not established.

## Preservation and recovery

Before closing the hung process, encrypted retained recordings and the pending
encrypted outbox were copied into ignored owner-only storage. The retained-source
archive contains 20 recording metadata files, 196,427 encrypted audio frames and
63,972 encrypted receipt files; its size is 432,799,232 bytes. Archive completion
and SHA-256 were checked. This is a live-file preservation snapshot, not an atomic
application checkpoint or independent proof of every source's integrity.

The hung process was force-stopped and the owned activity reopened. No app data,
Keystore key, pairing, firmware slot or installed APK was replaced or cleared.
The reopened UI initially disabled Connect while loading storage. Inspection of
`EncryptedRecordingStore` shows startup walks the retained tree, decrypts all
frames and receipts, and verifies recording metadata before exposing the store.
This is a concrete scaling concern; it does not by itself establish the ANR's cause.

Startup remained incomplete several minutes after reopening. Two private process
I/O samples roughly 57 seconds apart showed the read-character counter increasing
from 9,638,487 to 11,584,357 bytes. This indicates ongoing reads, not a completed
recovery or a reliable completion estimate. No source was deleted to accelerate it.

Private artifacts and the continuation are under
`private/two-minute-20261108/` on the host Mac. No recording content, transcript,
credential or raw phone log belongs in the shareable record.

## Timing test status

Not yet run. A synthetic 120-second, 16 kHz reference changes tone every ten seconds
with a quiet interval from seconds 40 through 60. No reference sound has played.
Known-muted reconnection, recovery delivery and a new recording-ID baseline must
precede the owner-assisted test. Playback, receipt, complete-frame decoding and
acoustic marker intervals must be evaluated separately. Do not infer an audio
timing result from this unsuccessful preparation window.

Before adding gestures, prioritize bounded, responsive control/finalization and
retained-library startup that scales beyond short clips. Preserve authentication
and exact receipt/source binding; a fast path must not simply omit integrity checks.
Use a synthetic large-library reproduction to qualify any fix before another
compatible phone update, then repeat the physical timing trial.

## Code31 implementation and offline qualification

Code31 / `0.6.1-beeholder.1` keeps UI/BLE callbacks separate from ordered, bounded
capture storage. Accepted audio drains in source order; overflow stops admission
and records a storage failure. An enqueued end is not finality. Link retirement
waits for actual release and the durable finalization barrier before reporting
closure or starting a replacement link. Main-thread telemetry reads cached queue
state and includes accepted storage work still pending.

Command-file I/O runs separately. Fresh safety Mute does not wait on a bulk store
lock; a known command ID first undergoes the ordinary authenticated replay/action
check. Record, Connect and wake admission require a durable request receipt and
recheck queue ownership, generation, cancellation ticket and expiry after both
asynchronous admission steps. Mute, Pause and Disconnect cancel delayed activation.
Service-owned command writes drain before queue/control ownership is released.

Android startup authenticates metadata/end/pin headers, showing old source as
verification pending. It does not scan every old packet for list rendering,
failure presentation or resume-position display. Full verification coalesces per
recording outside the shared monitor. Pending source cannot yield a playback
permit, complete receipt claim or cleanup eligibility. An old delivery ID remains
parked until its exact source, frozen request and receipt boundary verify; new IDs
can capture and deliver independently. A queue-owned, single slow receipt lane
also handles large final flights, including offset-only replies that do not yet
confirm the final marker. No plaintext cache, source rewrite or key migration is
introduced.

The candidate passes 498 JVM tests, 48 focused Python checks, lint with zero errors
and 18 warnings, and 23 isolated emulator checks on the final APK. Tests include
a 2,000-frame legacy startup read-count fixture, blocked old verification alongside
new capture/receipt, real Android Keystore header loading, main-Looper responsiveness,
offline Media3 playback, tamper/deletion races, frozen retry identity and delayed
command cancellation. Independent review found and corrected an automatic resume
scan, replayed-command side effects, delayed Connect/Pause cancellation and the
offset-only final-ACK path. The retained APK is `c202450429e5…`; all 211 build inputs
match its receipt. These checks do not establish physical button behavior, acoustic
timing, actual assistive inputs or sustained long-capture throughput.

First legacy verification remains expensive and may continue in the background.
Finalizing a new long recording still performs full source authentication on the
ordered storage path and can delay subsequent storage work; responsive controls
do not close that throughput limitation. Preserve those checks rather than replace
them with an unchecked running hash. The Android fixes follow the platform's
[main-thread responsiveness guidance](https://developer.android.com/topic/performance/anrs/keep-your-app-responsive)
and [Keystore threading guidance](https://developer.android.com/privacy-and-security/keystore).
The exact cause of the earlier live ANR remains unproven.

## Pixel10 compatible update and control checks

The reviewed code31 artifact was installed in place on the identity-verified USB
Pixel10, preserving package signer and UID. All 260,458 retained encrypted files
matched the earlier preservation archive before update and matched again after
update, with zero missing, changed or extra files. Verification streamed encrypted
files to the Mac for hashing (161.023s before,145.121s after); initial phone-side
hash attempts hit Android argument limits/timeouts and were not accepted as proof.
No source, key, bond, firmware or data reset was used.

The activity launch reported617ms; enabled Connect was first observed24.589s after
launch, an upper bound including UI inspection. Ordinary Connect reached fresh
known mute in 3.108s. Authenticated Mute acknowledged in 0.367s. Native Disconnect
returned enabled Connect/disabled Disconnect within4.999s, followed by a ten-second
fresh-link interval. Reconnection returned fresh mute, nonce ready, no pending
state write/handshake and zero Record writes. The older source remains independently
queued for verification; global idle/delivery acceptance is not claimed.

Android retained an old foreground ServiceRecord whose referenced process no
longer existed. This explained the generic helper's misleading foreground flag;
actual current process/state evidence and native controls were checked separately.
Source and deployment receipts are under ignored `private/control-recovery/`.
The source repair is committed as `84ae06d`.

The owner-assisted120-second reference is still pending. A two-second synthetic
preview played; the host Mac's previously muted sound output was restored immediately.
The owner was asked to confirm audibility and physical light-on before the full
reference. Capture timing and local playback are not yet accepted for this build.
