# Collector v9: explicit capture and local wake gate

Version `0.4.3-freebee.9` / Android code 15 uses pinned upstream
`2cf054485c2b59e735cf82bb79ca6b54ee65047a`. The exact v8 adaptation remains
`freebee-debug-bridge-v8.patch` (SHA-256
`182fa1b621e448d55ccf454c5871565cf8dee3706821bb5c1b290e57ddecec1b`).

## Activation and evidence

**Measured:** the held-out synthetic keyword benchmark failed. The prepared build
contains its verified, hash-bound receipt and `activation_approved:false`.
Listen reports `unavailable` / `quality_gate` before loading the model or asking
Bee to record. Manual Record, Mute, Connect, Reconnect and diagnostics work
independently of wake admission and receiver reachability. This is a development
build with wake listening disabled, not a successful wake-word delivery.

The runtime additionally requires a matching model/profile/evaluation digest,
held-out coverage of at least 30 positive examples, 90% positive recognition,
two hours of distinct negative speech and at most one false activation per hour
of that distinct speech. The builder recomputes receipt measurements against the
pinned catalog. No runtime network download or provider substitution exists.
[The benchmark record](../../docs/benchmarks/WAKE_WORD.md) records the failed gate
and the limits of synthetic evaluation. Phone codec behavior, BLE timing, real
speech, power and assistive-input acceptance remain **Unavailable** until tested.

## Controls and diagnosis

Connect now reconciles an existing link's pause state as well as the persisted
preference. It never means Record. The native screen provides explicit Listen,
Record manually, Disarm and mute, Mute, Cancel request and mute, and Reconnect.
Listen and Record require a muted/paused source; a visible instruction explains
that the current stream must be muted first. This avoids an unsafe handoff from
an already-streaming wake source whose normal Recorder was intentionally gated.

The dark-light/button symptom remains **Unresolved**: source inspection establishes
possible pause/handshake/write/settle gates, not the installed device's cause.
The bounded diagnostic snapshot reports build, connection generation, connected
and paused flags, wanted recording, handshake stage, pending write, nonce-ready
boolean, event counts, last-event age and gate, settled capture evidence, wake
state and queue totals. Copy diagnostic metadata copies that snapshot alone;
it contains no addresses, credential material, raw protocol payloads or audio.
Raw protocol replies/events are removed from the native log path. No diagnostic
command changes firmware, provisioning or bond.

## Audio and lifecycle contract

The wake gate precedes **both** Recorder stream creation and every persistence
call. Untriggered bytes never enter the encrypted outbox, phone archive, receiver
or processing queue. Incremental ADTS framing keeps complete AAC-LC/16 kHz/mono
frames across notifications. The replay ring retains at most 48,000 samples
(three seconds, rounded down to complete 1024-sample frames) and 128 KiB AAC.
The decode/inference worker and codec queues are independently bounded. Buffers
are cleared on disarm, cancellation, interruption, error and rejected work.

The first retained frame anchors the recording. Later timestamps follow its
sample clock, not callback arrival time. Complete frames retain the counter of
the notification where they began; several frames may share that counter.
`trigger:wake_word` and `kind:command` identify this framing contract; host metadata
uses `counter_semantics:aac_frame_origin` and must not apply notification-stride
loss inference to these derivative records. Incoming notification continuity is
checked against the observed Frontier AES-block stride, modulo 32 bits. This is
not a claim of compatibility with unmeasured firmware counter schemes.

Android MediaCodec output must be one 1024-sample PCM frame at 16 kHz mono, with
presentation time equal to its pending compressed input. Missing, reordered or
unexpected output fails closed. Framing loss, codec failure or detector failure
ends an existing request with an explicit incomplete reason and the durable
prefix's existing byte offset; no missing duration is guessed or silently
spliced into a shorter timeline. The manual journal path is unchanged.

Once a trigger is accepted, retained pre-roll and subsequent complete AAC frames
commit incrementally to the existing encrypted DurableSink. The outbox owns a
serialized copy before the gate wipes its working buffer. Each request has a
unique ID and `wake_word` trigger. Phone haptics mark start/end; wake feedback
never flips firmware capture state to blink an LED.

The endpoint uses a conservative energy threshold, **not semantic speech VAD**:
request completion follows two seconds of quiet after post-trigger energy,
a 30-second post-trigger cap, or discard after five seconds with no post-trigger
energy. Environmental noise can keep it open until the cap. Normal silence/limit
completion returns to listening with a one-second cooldown. **Mute finalizes;
Cancel request and mute discards, revokes queued inference and requires explicit
Listen to rearm.** Owner deletion uses the same discard gate.

Physical mute closes the gate even during an older Record settle window. Link
loss is separately labeled `not_connected`, preserving incomplete-prefix evidence.
A persisted wake-only preference survives service/process restart with its gate
closed; physical button/state/stream events cannot select manual recording.
Explicit Record selects manual mode. Reconnect is cold/disarmed. None of these
states establish microphone electrical-off or LED behavior on actual hardware.

## Additive control interface

Status advertises `wake_control:local_gate_v1` and a complete `wake` object:
`version:1`, `mode`, `state`, `ready`, nullable `model_id`, nullable
`last_audio_age_ms`, `buffered_ms`, `triggers`, nullable `active_session` and
nullable allowlisted `reason`. Heartbeats remain two seconds, including offline
receiver states; native diagnostic refresh is one second.

`arm_wake` receipt `wake_ready` requires current-generation fresh audio,
detector readiness and a settled hardware Record acknowledgement. `disarm_wake`
receipt `wake_disarmed` requires a closed gate and settled hardware Mute
acknowledgement. Mute/disarm supersede pending arm. A disarm/mute timeout reports
`hardware_unconfirmed`, never a successful microphone-mute claim. Existing
frozen requests, ACKs, encryption, recording identities, delivery states and
per-recording conflict parking are unchanged.

## Reproducible isolated build

Prepare the public model/runtime bundle using `tools/prepare_wake_model.py`, then:

```sh
python3 tools/build_android.py \
  --source /absolute/isolated/rtb \
  --wake-bundle /absolute/prepared/wake-v9 \
  --expected-signer <existing-certificate-sha256>
```

The bundle contains `model/` and `runtime/`. `--wake-assets` can name its `model/`
directory instead. `--wake-aar` supplies the exact pinned runtime for a build
without model assets, which reports `model_unavailable`. Public weights/runtime
stay external to source and under ignored private/build storage. Source contents
are verified before and after compilation; the resulting APK's actual model
assets, runtime input, manifest and signing certificate are checked. Build
evidence is written under `private/android-build-evidence/freebee-build.json`.
`--verify-source` needs no model runtime and accepts the same isolated source path.
No build command installs unless `--install` is explicitly supplied.

Tests cover persistence-before-trigger exclusion, source clock/counter carry,
bounded pre-roll, cancellation and epoch revocation, restart preference,
source discontinuities, timeout/silence/cap semantics, receipt tampering and
failed/distinct-coverage admission. These synthetic checks do not close physical
or accessibility acceptance. Android version-code policy may refuse an in-place
v9/code15 to v8/code14 downgrade; the retained v8 APK is a source/signer reference,
not proof that `install -r` can downgrade. If downgrade is unavailable, prepare
a verified compatible forward-version manual build. Any chosen rollback must
first prove it can read and replay existing v9 frozen requests unchanged and
preserve keys, encrypted queue, provisioning and bond. Never uninstall or clear
app data to force rollback; no device rollback test is claimed.

**Measured on 2026-11-04:** 187 Android JVM tests passed; debug assembly passed;
Android lint reported zero errors and 43 warnings. The 44 focused Python build,
manifest and source-provenance checks passed. A disposable checkout of the exact
real v8 adaptation upgraded to the exact v9 source. The built APK's certificate
matches the retained v8 APK; this establishes signing compatibility, not measured
on-phone upgrade/recovery behavior. The release scan covered all six changed
collector/build-contract files. No device installation or live recording was used.
