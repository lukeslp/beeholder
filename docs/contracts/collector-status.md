# Collector evidence and delivery

The Android adaptation sends `device_status` version 2 on its authenticated
WebSocket. `collector_id` identifies a collector instance, `generation` counts BLE connections,
and `sequence` increases per status. The receiver accepts only the active socket,
its collector identity, and strictly increasing sequence/generation evidence.
A new socket clears prior hardware state; losing it does not reveal an older socket.

`ble` contains `state`, `capture` (`recording`, `muted`, `unknown`) and monotonic
`ack_age_ms`. Only an actual device-state reply/event or acknowledged state write
refreshes the hardware observation. Heartbeats never reset its age. The collector
asks for read-only state at most once per ten seconds when the control link is
settled. After 15 seconds, hardware state is unknown even if heartbeats continue.
No battery percentage is inferred from the Frontier millivolt encoding.

`storage` reports encrypted `ready`, `full` or `error`, queued bytes and sessions.
`delivery` reports the path state and acknowledged bytes. A successful authenticated
WebSocket upgrade proves receiver reachability, even with an empty queue. It does
not acknowledge audio. Only the HTTP ingest acknowledgement can remove a queued
range. A live control socket with failed audio delivery is presented as connected
with audio waiting, rather than unreachable. Old listener callbacks cannot overwrite
recovery, including callbacks after shutdown.

The receiver's `/freebee/api/status` exposes a content-free whitelist through
`health.phone`, `health.bee`, `health.storage`, `health.delivery`,
`health.recording_session` and `health.command`. Stale phone evidence makes storage
unknown and delivery waiting. Addresses, credentials, raw logs and content are not
copied into status.

Owner POST `/freebee/api/phone` with `connect`, `stop`, `record` or `mute` creates
an identified request. The collector persists its receipt and replays terminal
outcomes idempotently. Version 5 Record, Mute and Connect require a settled
state-write acknowledgement newer than the request; a generic state read/event
or merely sending a write does not confirm it. The receiver
rejects mismatched IDs/actions/generations and terminal outcome changes. Pending
commands expire after 22 seconds or fail on transport loss. Their outcome remains
separate from fresh physical state: a failed Mute cannot hide a later physically
confirmed mute. The Python ordinary control client waits for the matching receipt
without invoking ADB. The debug bridge is retained for explicit bench setup only.

## Local wake control

The additive capability `wake_control:"local_gate_v1"` enables owner commands
`arm_wake` and `disarm_wake`, including through the private owner browser. It does
not grant collector or scoped-reader credentials any owner control. Existing
listener and exact-Origin rules also apply. The ordinary CLI exposes the same
commands through `freebee phone arm_wake` and `freebee phone disarm_wake`.

A complete `wake` status object has `version:1`, `mode` (`manual` or `wake_only`),
`state` (`disarmed`, `preparing`, `listening`, `capturing`, `unavailable`), `ready`,
nullable `model_id`, nullable `last_audio_age_ms`, `buffered_ms` (0–3000), `triggers`,
nullable `active_session`, and nullable allowlisted `reason`. Unknown fields are
discarded. Reasons include unavailable/invalid model, decoder or detector failure,
audio stale/gap, overflow, connection/storage loss, unconfirmed hardware, preparing,
disabled and `quality_gate`. This is operational metadata, never recognized text.

Arming requires fresh capability, confirmed hardware mute, ready phone storage,
and no active recording session. Acknowledgement requires the collector's
`wake_ready` receipt; generic hardware acknowledgement cannot stand in for it.
Disarming requires `wake_disarmed`. A receipt never supplies microphone or wake
readiness by itself. The host requires a ready identified model in wake-only mode,
fresh hardware recording evidence, and audio no more than three seconds old before
showing Listening or Saving request. Audio age advances locally even between
heartbeats; socket reachability and successful delivery cannot refresh it.

Mute or Disarm can supersede a pending Arm only with fresh wake capability and
both existing settled-write/independent-ACK capabilities. The old request becomes
terminal/superseded, and late receipts cannot replace the newer request. The UI
keeps cancellation pending until acknowledgement rather than claiming mute early.
Nothing arms automatically on startup or reconnect. A missing or old collector
keeps wake controls unavailable while retaining existing manual controls.

Wake snippets use the existing encrypted `kind:"command", trigger:"wake_word"`
session contract and ordinary private transcription/draft review. Their packets
are complete AAC frames with original originating BLE counters; several frames
may share a counter. Capture diagnostics label `counter_semantics:"aac_frame_origin"`
and omit fixed BLE-stride/loss inference. Decoded sample duration, explicit gaps,
playback, and transcript offsets retain the existing audio clock. The trigger is
immutable across upload retries; omitted and null legacy triggers remain equivalent.
Recognized words authorize no automation, external action, recall dispatch, or
permission change. Synthetic host tests establish these software contracts only;
the model quality gate and physical/assistive-input acceptance remain separate.

For finalized wake snippets, the receiver binds an allowlisted completion reason
in the encrypted catalog before appending the final audio journal record. Failed
decoder/detector/audio, lost connection, storage failure, unconfirmed hardware,
and collector restart retain the valid prefix with `capture.incomplete:true` and
`capture.end_reason`. Ordinary silence, limit, mute and deliberate stop are separate
completion reasons. Unknown legacy reasons are not retained as free-form text and
do not invent an incomplete claim. Final retries cannot replace a bound reason.
Raw journal format, frozen frame digests and acknowledgement offsets are unchanged.

Restart completes a post-journal catalog checkpoint from its saved intent.
Transcription, correction and deliberate reprocessing retain the completion
metadata; transcript history snapshots include it. The owner notebook displays
an incomplete-request notice beside saved text and keeps the exact reason in
session diagnostics. Valid retained audio remains playable on its existing clock.

The encrypted disk queue reserves space for completion/acknowledgement metadata.
Every frame is an atomically replaced, fsynced AES-GCM object with its path bound
as authenticated data. Unacknowledged temporary writes are discarded on startup;
complete-object authentication failures stop operation and preserve evidence.
An interrupted recording is ended as `collector_restarted`, retaining exact bytes,
recording identity, capture times and counter values. No old audio is silently
removed to make space. Completion/deletion tombstones are committed before unlink
so a process crash cannot resurrect a finalized source.

The native Stop button ends BLE and the foreground service. Ordinary Disconnect
ends BLE but retains the encrypted outbox/control channel so Connect can work
without ADB. Disconnect is not a claim of electrical microphone mute; the owner
can use Bee's button when hardware state cannot be confirmed.

Startup also consumes an authenticated `ack.enc` with `finalized:true` as a
completed delivery before looking for another batch. It persists the completion
tombstone and finishes cleanup. This covers interruption after the final receiver
acknowledgement is committed but before the tombstone or file removals occur.

The adapted native app uses collector-only mode for receiver setup. It preserves
its encrypted historical cache but does not fetch owner notebook endpoints with
the restricted credential. An intentional authorization denial must not become
a misleading receiver-unreachable banner. The authenticated browser owns current
recordings, captions, notes, sharing and retention controls.


Legacy phone archive migration and deletion share a process-wide operation lock,
even when startup and the library construct separate archive instances. Deletion
covers the encrypted archive and any still-unmigrated plaintext source while holding
that same lock. It therefore removes the archive if migration wins first, or removes
the source before migration can copy it if deletion wins first. Legacy automatic
plaintext pruning uses that lock too. This is an in-process concurrency guarantee;
it is not a claim of transactional erasure across a device power loss.

Native manual setup is available in Settings: import the legitimate Bee audio key,
allow Bluetooth, enter the private receiver URL and restricted collector credential,
then Save destination and Start. Saving through this ordinary UI sets collector-only
mode too; it is not limited to the bench bridge. The native UI accepts encrypted
phone-only capture, authenticated WSS, or loopback WS through an existing USB tunnel.
Credential delivery, a remote WSS service and the USB tunnel are separate setup
requirements; entering a URL does not provision them. Collector-only mode also
suppresses the native owner's vocabulary fetch/editor so an intentional scope denial
cannot produce a second misleading network-error message in Settings.


## Frozen upload requests

Before the first send, the phone atomically encrypts and fsyncs the exact serialized
request as `flight.enc`. New capture frames and a later session-end marker do not
change that request. A failed/lost response therefore retries the same body, offset,
frame sequence/capture times and final flag, including after process restart. Only
a matching durable local acknowledgement retires the flight. The local `ack.enc`
binds progress to the frozen body SHA-256; startup finishes interrupted retirement
before building the next range. A range acknowledgement without a confirmed final
marker retains the exact final request for retry.

An explicit discard is persisted before replacing an old audio flight. It removes
queued audio, freezes an empty discard request and cannot be downgraded by a later
normal shutdown. Late responses to superseded audio do not advance that discard.
Startup completes interrupted local removal before any send. A server deletion
tombstone removes the local copy without counting its request bytes as delivered.
Delivery telemetry increments newly acknowledged offsets, so retries and duplicate
responses do not inflate `acknowledged_bytes`.

Collector discard is for an unfinished upload. Deleting a completed receiver record
requires the owner's authenticated notebook route; a collector credential cannot
erase arbitrary completed recordings. A discard request is not proof of server
removal until the matching deletion acknowledgement arrives. The v4 flight format
prevents new growing-request conflicts. A v3 queue never saved its original wire
body, so an already-lost acknowledgement from v3 cannot be reconstructed with the
same guarantee. Preserve any ambiguous old queue for owner review; do not erase it
or weaken receiver duplicate verification to conceal that limit.


A finalized-record discard conflict has the explicit response
`409 {"error":"recording_finalized","owner_delete_required":true}`. The collector
parks only encrypted, audio-free discard metadata and reports the optional bounded
`delivery.owner_delete_required` count (default zero). It continues other uploads,
shows a notebook-review warning while any count remains, and retries parked
metadata every 30 seconds or immediately after restart/reconnect. An owner deletion
later yields the matching `deleted:true` acknowledgement and clears the parked
item. The conflict is neither a network outage nor evidence of server erasure.


## Settled write confirmation and Mute preemption

Version `0.4.3-freebee.5` / code 11 advertises the top-level status capability
`command_confirmation:"settled_write_ack"` while keeping the version 2 message
format. This was the version 5 compatibility marker; it is insufficient by itself.
Version 6 and newer require both this marker and the independent-write capability
below before allowing Mute to supersede a pending Record.

The serialized BLE handler keeps the latest desired recording state even during
an outstanding transition. If Record's write ACK arrives after Mute became wanted,
it proceeds through the existing mute transition and emits no settled Record proof.
Only the actual Mute write ACK at the desired resting state emits settled proof.
A periodic GET response or unsolicited state event still updates current hardware
truth, but never advances the settled-write counter. A fresh read cannot renew an
old write proof. Command confirmation checks the post-request settled counter,
connection generation, matching current state and proof age.

Native Mute marks older pending Record requests failed/superseded. Their terminal
receipts persist; replaying the same ID returns its recorded outcome without issuing
a new Record. A new-ID Record while already streaming is refused as busy, since
that existing driver path would issue no new state write. Same-ID terminal replay
remains idempotent. Mute while already muted uses the existing mute write and waits
for its ACK. No extra Record write, concurrent BLE write, pairing or firmware action
is introduced by this confirmation change.

Deterministic native tests exercise delayed Record ACK, later Mute intent, an old
periodic muted response, the actual Mute ACK, and rejection of late Record proof.
They also check opposite intent, stale proof, connection generations, already-muted
confirmation and the capability literal. These are callback/state-machine tests,
not a physical delayed-radio experiment. The existing protocol identifies control
ACKs by operation, not a new per-write transaction ID; this change preserves its
serialized control ordering and does not claim a stronger wire protocol.


## Early audio and independent state-write ACKs

Version `0.4.3-freebee.6` / code 12 adds
`command_ack_tracking:"independent_state_write"` alongside
`command_confirmation:"settled_write_ack"`. A receiver must require both fresh
capabilities before allowing Record-to-Mute preemption. Version 5 separated write
proof from generic observations, but an upstream fast path could start the stream
and clear its handshake step before the Record ACK arrived. That could lose the
ACK or allow another state write too soon.

The pending state-write ticket now survives stream start and retains its reply
deadline. Early AAC can be encrypted/saved without confirming the command. Only
the actual state-write ACK consumes the ticket. A later Mute intent is remembered
while the Record ticket is outstanding; once Record's ACK arrives, the existing
Mute transition runs and only its actual ACK can confirm Mute. Reads, events and
audio cannot consume a ticket. The command checkpoint is synchronized with the
settled-write proof so a main-thread request cannot use an older counter view.

A pending state-write ACK timeout now retires that GATT and reconnects cold-muted,
including for Mute. Timeout emits a failed/unconfirmed outcome and cancels any
unconfirmed Record intent; it never turns audio into a success receipt or silently
reissues that Record on recovery. A newer explicit Mute can still be confirmed by
the actual cold-Mute ACK after recovery. Previously confirmed recording reconnects
outside this pending-write timeout keep their existing behavior. Old GATT callbacks
are filtered and old ticket generations cannot consume a new connection's write.
The same-operation wire protocol still has no per-write transaction IDs; retiring
an uncertain connection avoids reusing it after a timeout, rather than claiming
arbitrary delayed replies can be identified on that same wire.

Deterministic native tests cover early audio then Record ACK, early audio then
Mute intent then late Record ACK and actual Mute ACK, duplicate idle ACKs, retired
connection ACKs, timeout cleanup and cold-muted recovery. These exercise the native
state/evidence components, not an injected delay on the physical device.

Through version 6, pending-Connect cancellation is unsupported: a delayed old-link
stop continuation can unconditionally start a replacement after Disconnect, and
listener epochs do not guard that continuation. The independent-write fix alone
must not authorize that overlap. Version 7's separate cancellation capability below
addresses this service lifecycle problem without changing pairing or firmware.


## Canceled connection ownership

Version `0.4.3-freebee.7` / code 13 advertises
`connection_cancellation:"retired_link_epoch"`. A receiver may permit pending
Connect-to-Disconnect preemption only with this fresh capability. It does not
permit handshake Mute or broaden other command overlap rules.

The production `LinkLifecycle` component owns active and retiring links, the latest
connection-intent generation and desired connection state. Every queued factory
continuation rechecks that generation and ownership before creating a link.
Ordinary Disconnect, native Stop/reload and destruction invalidate older intents
immediately. Each link receives at most one polite Stop and one release attempt.
An old completion cannot clear a newer link or revive an abandoned Connect.

Listener delivery shares the coordinator monitor with retirement. An executing
callback finishes before recorder finalization; each open stream is finalized
once before its listener is retired. Later audio, stream-start, state and write-ACK
callbacks from that epoch are ignored. Natural stream ends clear ownership of that
stream, so disconnect does not append another final marker.

Disconnect acknowledges local closure only after all owned/retiring links report
successful release. `RtbLink.release` reports teardown completion and retains any
failed-close GATT handles for that release check. If polite Stop does not complete
within three seconds, release is attempted directly. A missing/failed release
result becomes an explicit failure after another three seconds, with ownership
retained and replacement refused. A late result cannot turn that terminal failure
into success. Finalization failure likewise fails the operation instead of hiding
uncertain recording finality. This confirms local connection closure, not electrical
microphone mute or erasure of any recording.

Deterministic tests use the actual production coordinator with a fake link/factory
and scheduler. They cover held and queued old continuations, cancellation after a
replacement was created, repeated/native Stop and destroy, reload/start intent
supersession, late callbacks, source finalization order and callback exclusion,
factory/start/Stop/release/finalization errors and missing completions. These are
not physical Bluetooth fault-injection results. On an unconfirmed local release,
service recovery may be required; the collector does not erase data, clear a bond
or claim the hardware is muted. Version 6's independent write tickets and cold-muted
recovery remain in place.


End-marker persistence is part of the closure check. The collector retains failed
end intents separately from active audio routing, retries them before further
uploads, and exposes an explicit finalization result. Both natural stream end and
retirement check that result after Recorder has attempted every nested session end.
A natural end failure is remembered by the coordinator, so a later Stop cannot
silently report success or create a replacement just because Recorder's live list
is now empty. Encrypted audio remains queued; retry can complete each final marker
when storage recovers. If the service exits while storage still rejects the marker,
restart retains the encrypted audio and ends interrupted sessions honestly; the
original failure reason cannot be promised durable when its write failed.

Deferred link-specific failures recheck their epoch when executed on the main
thread. An old failure queued behind Stop/new Connect cannot fail the new request.
Review verification includes real Recorder, DurableSink and DiskOutbox with
synthetic failing end persistence, covering both retirement and natural nested end
before a later Stop. It does not substitute a throwing fake finalizer for this
production coupling.


Finalization/closure failure is latched for that coordinator instance. Background
end-intent retry can persist and deliver the retained data in the same foreground
service, but it does not clear the lifecycle failure, start a replacement, or
retroactively produce a successful Disconnect receipt. Recovery of connection
control requires a new service lifecycle, using native Stop and then Start after
storage is healthy. The coupling tests verify failed lifecycle outcome plus later
data finalization; they do not claim that the same failed coordinator recovers.
