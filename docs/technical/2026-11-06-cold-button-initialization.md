# Cold physical-button failure and muted initialization candidate

Date: November 6, 2026. Installed baseline: Beeholder 23 /0.5.4-beeholder.2,
Frontier D/revision 4/firmware1.0.12 as previously identified. Firmware, bond and
provisioning were not changed. The original23 baseline used no coordinator
Connect/Record/Mute. The later24 experiment exit uses ordinary Connect as
recorded below.

## Code27 hardware result — the physical button works on fresh links

**Measured installation (22:14–22:20 UTC).** The fresh mute/drain/idle gate passed
before Disconnect. A new checkpoint, `20261106T221306-be94036e`, verified 53
journals and 62 objects with independent keys and receipt readback, and was pinned
alongside the prior pins. The open UI had bound `RtbService` without starting it,
so the stop check was narrowed to three conditions: Connect enabled, no foreground
collector, and the Bee GATT channel closed. Pixel10 then upgraded 26 → 27 in place.
Package, signer, APK and UID verify, and all 446 retained encrypted frame/meta/end
files are unchanged. Opening the UI did not start collection.

**Trial 1.** The radio link had been closed since 22:14:49. The owner tapped
Connect at 22:21:16 and reported the LED stayed off. Before any press, diagnostics
read: muted, nonce ready **Yes**, Record state writes **0**, state events 0, both
notification subscriptions confirmed, no handshake step. The receiver reported
fresh mute and an empty queue. The owner's first physical press lit Bee and the
second muted it. The host received one 3.456s recording: 29 notifications, no gaps
or missing notifications, 54/54 frames decoded, durably finalized and processed.
Afterwards the link showed 2 accepted state events and still 0 Record writes, so
Bee's own button started the recording and the app only streamed it. The owner
heard that recording play back on the phone.

**Trial 2.** The owner disconnected and the GATT channel closed at 22:50:13. The
owner waited about 15s and connected again; a new link opened at 22:50:37. The first
physical press lit Bee and the second muted it. One 3.968s recording arrived: no
gaps, 62/62 frames decoded, durably finalized and processed. Diagnostics again read
nonce ready, 2 accepted state events and 0 Record writes. The receiver reported
fresh mute and an empty queue.

**Reconnect after link loss.** The owner carried Bee out of range with Pixel10 left
plugged in. The link dropped at 15:25:55 phone time (23:25:55 UTC), and the
collector's automatic redial reconnected at 15:29:13 on return. The owner then
started a 9.5-minute recording from the phone, so that link did not test the button.
An unexplained drop at 16:46:45 was followed by an automatic reconnect at 16:46:57.
The owner reported no deliberate action then. On that rebuilt link, untouched since,
the first physical press lit Bee and the second muted it. One 5.44s recording
arrived with no gaps, 85/85 frames decoded and durable finalization. Diagnostics
read nonce ready, 2 accepted state events and 0 Record writes. The receiver reported
fresh mute and an empty queue. The automatic reconnect path, which unplugged capture
depends on, now leaves the button working. The cause of the 16:46 drop is unknown.

**What this establishes.** On Frontier 1.0.12 the cold-button failure no longer
reproduces with code27, on two consecutive fresh radio links. Under code26 the
same owner/Bee/Pixel10 sequence produced a dark first press on 09:25 and 20:29
UTC fresh links. This supports the session-nonce explanation; it does not prove
the firmware rule. Playback of trial 2 and the phone's per-recording the host Mac
receipt were not separately checked by the owner. Pixel9a and Samsung were later
upgraded 23 → 27 as disconnected standbys; their button tests with Bee remain open.

## Code27 candidate — ordinary Connect fetches the nonce while muted

**Measured, Pixel10 Bluetooth stack history (read-only `dumpsys bluetooth_manager`,
retained privately with the address redacted).** The window starts at a stack restart
at 08:00 UTC on November 6. Times are UTC:

| Link event | Radio link | Nonce on that link | Physical button |
|---|---|---|---|
| 08:02:51 clients left, 08:02:54 back | kept: GATT channel never closed | n/a | not tested |
| 09:02:09 Connect | new | none until phone Record | dark first; worked after phone Record→Mute (owner) |
| 09:22:59 last client left → 09:23:03 drop → 09:23:10 Connect | new | none | dark at 09:25 (owner, 0 state events) |
| 20:24:25 experimental26 → 20:24:31 drop → 20:28:08 ordinary Connect | new | none | dark at 20:29 (owner) |

Android drops the link 4.0–4.2s after the last GATT client leaves, measured at
08:30, 09:23, 18:26, 18:31 and 20:20. A reconnect inside that window keeps the same
radio link. The successful November 5 06:21 reconnect used the network `connect`
action, which retires and redials in the same process. That predates the retained
history, so its link continuity is inferred from the code path, not measured. The
official app (`com.bee.android` 101) is `stopped=true`, has no process and holds
no GATT connection.

**Inference:** on Frontier1.0.12 Bee acts on a single press only on a radio link
that has requested GetSessionNonce. Every dead-button trial in the window is a
fresh link with no nonce. Every working one had a phone Record on that link, or a
reconnect fast enough to keep it. Upstream Release the Bee defaults to recording
on connect (`rtb_recording` true), so it fetched a nonce on every link. FreeBee's
patches force muted connects, which never did. That matches the owner's report that
the button worked before the move. Release the Bee, the official app's
`ConnectionGuard` and beefree's `open_session` all request a nonce on every
connection. This is not a documented Frontier contract. A disconfirming result
would be a dead first press on a fresh link that did fetch a nonce.

**Change (code27 / 0.5.7-beeholder.1).** A muted link still mutes first. After that
mute is acknowledged, `SessionOpening` (pure, JVM-tested) has an unpaused link
request GetSessionNonce once. The reply records only if recording is still wanted,
so a muted connect writes SetDeviceState(0) → GetSessionNonce → SetDeviceState(0)
and nothing else. That is the order the experimental setup chose; the second
mute lands inside the session. A rejected, short or unanswered nonce on a muted
link mutes again and stays connected without a session, instead of reconnecting in
a loop. Muting first means an ignored nonce request never delays the mute.
Paused links keep the old behaviour, with no session and a button that does
nothing. A link that connected while paused opens its session at the first mute
after resuming. A link that pauses after its session opened still has a live
button. If Bee unmutes itself while paused, the idle link mutes it again, because
Pause wins over the button. An independent review of the first draft, which fetched
the nonce before the first mute, caught that delay. It also caught a mute held behind
a nonce on a stream that pause had stripped of its decryptor. A re-review caught the
paused-button exposure and a battery read queued ahead of the nonce. This version
fixes all four.
The ordinary C006 handler ignores ACK payload bytes, so the two-byte mute reply that
stopped code26's experiment does not affect it. The ordinary nonce parse keeps
the first 12 bytes of a reply of 12 bytes or more. That parse has decrypted every
phone recording on this Bee. The opt-in experimental setup is unchanged.

Audio that arrives while the link is not streaming is still counted and dropped,
never stored. A nonce request therefore cannot create a recording, even if
firmware were to unmute on it. Bee's button start with a nonce already in hand
begins the stream directly, the same path every post-Record button recording took.

**Acceptance plan (run and passed on Pixel10; results above).** Owner watching Bee: install code27 compatibly after the usual
idle/drain/checkpoint gates. Disconnect, wait at least ten seconds so the radio link
really drops, then Connect. Confirm the LED stays off, fresh state 0 and `nonce_ready`
true with zero Record writes. Then one physical press: LED on, a few seconds of
speech, press to mute. Verify the same recording plays and is delivered. Repeat the
disconnect/wait/Connect once more to show it is not a carried-over link. Exit is
Disconnect, which leaves Bee muted. A reverting build can replace code27 compatibly.
No firmware, bond or key change is involved.

## Code26 hardware outcome — rejected a two-byte mute reply

**Measured installation:** qualified26 /0.5.6-beeholder.1 replaced24 on Pixel10
after fresh mute/drain/processing-idle and independent pinned checkpoint
20261106T201758-806af544 (53 journals/62 objects). SDK package/signer/APK/UID checks
pass; all 446 raw encrypted frame/meta/end files are unchanged. The disconnected
idle process was closed before replacement; UI open did not start collection.

**Observed:** the owner explicitly selected Experimental muted Connect and reported
blinking. **Measured retained diagnostics:** failure phase `pre_mute`, reason
`malformed_ack`, reply payload length 2, Record-state write requests0 and audio
notifications during setup0. The nonce step was not reached. The strict parser's
one-byte rule agrees with pinned documentation but rejects this observed device
reply. Its contents/semantics were not extracted. `RtbProtocol.parse` strips the tag
and echoed opcode before reporting this length; it is two response-data bytes,
not the echoed command accidentally counted. Ordinary C006 handling ignores
payload bytes and settles its pending target, so ordinary recovery did not prove
the documented one-byte ACK shape. A state/codec interpretation is only a
hypothesis. The result does not establish a malformed device response or refute
nonce-based session initialization.

The owner then used Disconnect→ordinary Connect and reported light off. The
receiver independently confirmed fresh known mute, empty queue and no live
recording. The next owner physical press stayed dark; the host created no new
recording. No coordinator Record/Mute prime or experimental retry occurred.
Code26 remains in ordinary mode. Cold-button acceptance failed; this trial had
no new audio for playback/delivery acceptance.

**Inferred lead, reviewed against local primary sources:** FreeBee's
`upstream/beefree/docs/PROTOCOL.md:61` says mute/recording require an open session,
but explicitly scopes its confirmed behavior to legacy firmware0.6.1. Its session
sequence requests a nonce after the existing encryption token and does not isolate
which operation changes session state. That is limited prior art for Frontier1.0.12.
Beeholder's ordinary muted `afterSealed` path skips nonce retrieval, while the
Record path requests it. An outside review points to the same
lead; it is source interpretation, not another independent hardware observation.
Earlier Nov2 button success without a new nonce and later successful reconnects
limit a universal explanation. Session persistence across links remains unproved.
Do not infer a need to replace/reinstall a key from this hypothesis.

The pinned RTB protocol describes nonce as the first 12 payload bytes; ordinary
`RtbLink` accepts length>=12 and copies12. The candidate requires exactly 12.
That additional compatibility assumption needs review, but26 did not reach it.
Before a successor candidate, resolve the measured two-byte mute contract and
nonce bounds from actual framing/implementation evidence. Do not simply broaden
acceptance based on payload length or claim an unobserved codec/state value.
No retry, firmware write, bond reset or provisioning change is authorized by this
finding. The observed rollback remains Disconnect→ordinary Connect.

## Historical hardware outcome — candidate 24 failed; ordinary mode restored

On the owner's return, Pixel10 still showed23 with fresh mute, nonce not ready,
state events0 and no pending handshake/write/settle. The owner had deliberately
left Record unused. A new pinned checkpoint 20261106T182415-d5c895a6 verifies 53
journals/62 objects with independent keys and mandatory receipt readback. Idle
capture/playback and drained delivery preceded a compatible23→24 replacement.
SDK signer/package/APK/UID checks pass; all 446 retained encrypted raw frame/meta/end
files compare identical. Pixel9a and Samsung remain 23; Gadget 17, receiver,
inference, firmware, bond and provisioning are unchanged.

The owner selected Experimental muted Connect once. It failed with the fixed
classification `malformed_ack`; the owner saw blinking. No failure payload or
nonce value was extracted. The coordinator exited through Disconnect → ordinary
Connect. The receiver then reported fresh known mute (838ms acknowledgement age),
queue0/live0; the owner confirmed the light was off. No coordinator Record and no
experimental retry occurred. Blinking alone does not identify microphone state.

**Measured implementation defect:** candidate 24 requires an empty SetDeviceState
ACK, contrary to pinned Release the Bee commit`2cf0544`,
`docs/RTB_PROTOCOL.md:103–109` (`[state]`; Git blob
`26449318152e967488396c4a582c5cb907c4b81e`). Pinned FreeBee
`upstream/beefree/docs/PROTOCOL.md:47–50` also specifies a one-byte set-state reply
and a two-byte GetDeviceState `[state,codec]`. Candidate24 incorrectly requires
one byte for the latter. Our independent Frontier1.0.12 record in
My firmware-artifact notes document state 0/codec1 from state query/event; it does not
preserve the actual set-state ACK payload length. The failed snapshot did not
retain pre- versus post-MUTE phase or payload length, so those are unavailable.

The rejection exposes unsupported candidate parsing assumptions. It does not
establish malformed firmware, the cause of the blinking, whether a nonce request
occurred before failure, or a repair for the original cold-button problem.
Code24 remains immutable. The later25 offline qualification tested:
exact `[0]` MUTE ACK,12-byte nonce, exact `[0,1]` muted/AAC state, with rejection of
other sizes/states/codecs and retained content-free failure phase/reason/length.
That historical qualification did not include a physical trial; the later26 result is above.

The private UI automation guard also initially read a Compose text child's
enabled flag rather than the actionable button. It stopped before installation.
Inspection confirmed actual Disconnect disabled/Connect enabled; the corrected
ancestor-aware guard passes three synthetic cases before replacement resumes.
This was a tooling error, not a native connection-finality defect.

## Measured and owner-observed outcomes

The owner completed explicit Connect. Independent receiver status showed fresh
known mute, connected delivery, no live session and zero queued bytes/sessions.
The first physical-button attempt did not light/start Bee. The owner then used
phone Record → phone Mute and reported working physical buttons afterwards.
Two new recordings,3.136s and 3.456s, finalized without processing errors; all 49
and 54 complete AAC frames decoded, with no reported notification gaps or skipped
frames. Partial tails80/238 bytes remain unknown-duration framing loss. The owner
heard native playback and saw complete the host Mac receipts. This is successful
capture/playback/delivery evidence after the manual cycle, not reliable cold-start
button acceptance or proof of loss-free audio.

A second controlled check preserved the failing state: the owner explicitly
Disconnected/Connected, waited, and left Bee muted without any recording attempt.
The coordinator read diagnostics before one physical press; the owner then
reported the light stayed dark and left the device alone. Only UI navigation and
read-only status inspection occurred between these measurements.

| Evidence | Before cold physical press | After failed press | Earlier working link after manual cycle/retry |
|---|---|---|---|
| Fresh hardware state | Muted | Muted by fresh receiver reply | Muted |
| Link/control characteristic | Running/present | Running/present | Running/present |
| Handshake | None | None | None |
| State write pending | No | No | No |
| Settle time remaining |0ms |0ms |0ms |
| Parsed state-event count |0 |0 |4 |
| Hold/double-press count |0 |0 |0 |
| Last state-event gate | No state event yet | No state event yet | Accepted |
| Audio nonce/decryptor ready | No | No | Yes |
| New host recording in controlled failed trial | None | None | Separate successful recordings |

The working-link counters belong to an earlier link instance and are not a
continuous before/after counter series across reconnect. Its four events are not
individually attributed to software versus hardware solely from their count.
The UI's hardware-observation age stays Unknown because that diagnostic field is
not supplied; the receiver's separate actual reply age established freshness.

**Measured conclusion:** no expected state event reached the app's parsed
state-event handler in this controlled failed trial. Its handshake/write/settle
gate did not suppress a counted event. This does not prove that Bee emitted no
notification, identify the loss point, or establish a firmware defect. Fresh
GET_STATE replies refresh observations but do not prove button-event delivery.

## Bounded source findings

The installed collector Kotlin path is unchanged from the earlier capture core.
`RtbService.makeLink` chooses muted/cold startup. `RtbLink.afterSealed` sends MUTE
without requesting a nonce; cold `nonce_ready=false` is therefore expected.
The ordinary Record path obtains a nonce, configures decryption and sends RECORD.
The subsequent Mute retains the decryptor. An accepted later physical start can
therefore bypass nonce acquisition. That difference is a hypothesis lead, not
proof that nonce initialization repairs the button.

Software Record/Mute does not resubscribe the notification characteristics.
Control/audio subscriptions are queued before secure-ID requests, but existing
CCCD failure/refusal handling logs and continues. Control replies use the same
control-notification callback. A claim that the first Record simply enables the
Android subscription is not supported by the inspected source.

Through code26 the ordinary nonce reply path unconditionally sent RECORD, so it
could not serve as a muted-only probe. Code27 makes that continuation conditional
on wanted recording (section above). The existing raw debug
nonce request would not initialize the client decryptor either.

Cached owner-pulled official APK101 evidence adds limited prior art: its
`ConnectionGuard` requests a session nonce on the sealed-key path, configures
`PacketDecryptor`, then enters READY/calls its ready callback. That guard sequence
does not itself establish external ready-callback behavior or device-side mute
guarantees. No proprietary implementation, nonce/key values or runtime account
content is copied into this note, and no vendor endpoint was called.

## Isolated candidate and acceptance boundary

Candidate24 is software-qualified on `experiment/bee-muted-initialization` in a
separate checkout. At that qualification point the three phones remained23;
the later Pixel10 trial is recorded above. Ordinary and network Connect remain
the default; the experiment requires a distinct local debug-only Connect action
while disconnected, with no persisted experimental authority or automatic Record.

The proposed muted transaction is initial MUTE0 acknowledgement → distinct muted
nonce request/reply → MUTE0 acknowledgement → fresh state 0 read → settle expiry
→ muted-ready. It stages/clears nonce material in memory, requires current GATT
and subscription evidence, and prohibits recording-state writes, session starts
and audio delivery while preparing. Rejection, malformed replies, timeout,
cancellation, old callbacks, unexpected audio or state 1 must prevent readiness.
Unconfirmed hardware state stays unconfirmed even after disconnection.

Replies echo opcodes rather than unique request IDs. A duplicate first-MUTE ACK
can resemble a later MUTE ACK on the same GATT. The final state 0 read provides
additional state evidence; it cannot manufacture unique ACK correlation.

Required candidate evidence: zero Record/state 1 requests during initialization;
no session/audio output; explicit Record cannot become deferred activation;
rejections/CCCD failure/timeouts/stale GATT/timers/cancellation cannot commit a
nonce or publish ready; readiness waits beyond the settle interval. Hardware
verification separately checks LED remains off, actual state 0, no new audio or
session, then a first physical start/mute and retained playable recording.
Device-side effects of nonce retrieval remain unverified until that window.

Rollback for an eventual experiment uses Disconnect followed by ordinary Connect;
no firmware write, rebond, key replacement, uninstall, storage clear or forced
version downgrade is required. A pinned checkpoint verifies 53 journals/62
objects, independent the inference Mac keys and mandatory receipt readback, including the
two successful recordings. Exact source/device/backup receipts and content-free
diagnostic snapshots remain under ignored `private/deployment-code19/`.

## Measured candidate 24 qualification

Clean source `ec94ce734106f3a37d0a1f91d4b098b6e6bf55bf` binds 186 Android build
inputs. The integrated suite passes 410 JVM tests,59 actual emulator cases with
zero skips,34 focused Python build/source/release checks and lint 0 errors/17
warnings. Packaged collector/application consent labels agree. The original
predecessor UID/Keystore probe verifies; the installed emulator APK digest matches
the retained artifact. Synthetic imports, exact reverse, fixture and owned emulator
are cleaned; the original emulator disk/probe remains intact.

The signed debug APK is 39,138,337bytes, SHA256
`b8d0769f20b0ee2850cd621fc4765d0fb773655eb82a61fddf66a959804c2e8a`;
artifact manifest SHA256
`cd1fe7e2c5ad480798ad7642c54b3b65a24b12bf7d13e1165f34f7782d2c5451`.
Artifacts/receipts remain ignored and private. No physical phone was updated
during software qualification; the subsequent hardware trial is recorded above.

Independent source review identified experimental mode surviving an ordinary
service reconnect in the provisional adapter. The final adapter replaces it with
a process-local, one-link consent ticket. Ordinary/network Connect, Stop, restart,
reload, failure and stale Intent replay cannot reuse experimental authority;
current-link diagnostics retain the actual connection mode. Ten regressions and
the targeted independent re-review cover that boundary; the reviewer reported no
remaining actionable finding. UI checks require a distinct action inside Bee's
expanded Device details and reject it while a connection is active.

**Planned hardware window:** first confirm mute, idle playback, drained delivery
and a current verified checkpoint; retain exact installed identity and encrypted
source hashes before a compatible replacement. With the owner watching Bee,
select Experimental muted Connect once. Check both subscription confirmations,
ready phase, actual fresh state 0, nonce-ready, zero Record-write attempts, zero
initialization audio/session output, and the owner's LED observation separately.
Only then ask for the first physical start/mute and verify audible retained audio
and the same recording's delivery. A passed software suite does not close any of
these physical rows. Unexpected LED/audio/state or failure stops the experiment;
Disconnect and ordinary Connect are the source-level exit path. No firmware
write, reset, key replacement or automatic recording is authorized by this note.

## Measured candidate 25 qualification; physical retry remains open

Clean Android source`7729ef57231a346c03bec98f822e6123002f92f2` binds 187 inputs.
The correction passes 421 JVM tests,60 actual emulator cases with fresh synthetic
reader/reviewer/workflow fixtures,34 focused Python checks and lint 0 errors/17
warnings. The pinned wire fixture first fails against unchanged24, then succeeds
with exact `[0]` ACK,12-byte nonce and `[0,1]` muted/AAC state. Empty/trailing,
nonmute and unsupported-codec cases reject readiness. First failure retains only
fixed phase/reason/payload length through cancellation/teardown, clearing on a new
connection. The UI displays those fenced facts without publishing fresh hardware
or enabling Record. Independent review's two omitted fixed failure labels were
corrected and re-reviewed with no remaining actionable finding.

The initial full60 emulator run had two failures, retained in private logs. One
resume-write assertion sampled an existing file100ms after an asynchronous save;
it now waits for the current paused position to be durably committed, then rejects
rewrites of that unchanged position. The other Back test ran without window focus;
an actual emulator screenshot shows a System UI not-responding dialog holding
focus. The owned emulator restarted without a snapshot load or data wipe. Back
now requires the fixture's focused window, sends each actual key once and waits
for visible destination state. No UI-Back fallback or repeated key masks failure.
Focused2 checks and a fresh complete60 then pass. No application playback or
navigation behavior changed during these harness repairs.

The application APK is identical before/after the test-only changes: SHA256
`9c53c1adb5110b318bb7b3b93d53e63622f708118ccf93f7b24b07b52e075c71`,
38,941,739bytes. The final source/evidence artifact manifest SHA256 is
`3e2e7ba7cee5433ffefa07f994c08863aab630d5fc3406dfd34a17d599dd366b`.
The installed emulator digest matches; the original UID/Keystore probe verifies,
including after the preserved-data restart. Six synthetic imports, exact reverse,
fixture and owned emulator are cleaned; the original disk/probe remains intact.
Earlier25 source/manifests and the failed 24 artifact are retained separately.

**Current deployment:** Pixel10 remains 24 after the ordinary-mode exit; the owner
last confirmed LEDoff and the receiver measured fresh mute. Standbys remain 23.
No25 physical install or further experimental connection occurred. Next hardware
acceptance needs fresh idle/drain/checkpoint gates and owner-observed initialization,
then first physical start/mute and same-source audible playback/delivery. Original
cold-button cause, actual current ACK shape and nonce firmware effects remain
unproven; the documented reply-layout correction is not a button-repair claim.

## Integrated26 preserves the concurrent compact lane

A non-fast-forward documentation push exposed already-published peer7013cc8,
including compact runtime2a9273b and exact Samsung 23/22cf43b9 plus Gadget 18/f39aa235
quiet cover/inner/cover evidence. The coordinator fetched it, rebased only its
unpublished documentation, resolved the two documentation conflicts retaining
both records, and merged source into distinct26. No force push or older whole-UI
file replacement occurred. Code25 remains an isolated parser artifact and is not
the wider successor to the compact Samsung variant.

Combined clean1bf3807 binds 188 inputs and passes 421 JVM,68 actual emulator cases,
34 focused Python and lint 0/17. All eight compact cases run on the explicitly
owned Review emulator; the guard accepts only its two named fixture AVDs and
emulator hardware, rejecting physical devices. Independent comparison confirms
the compact page scroll owners/header offsets/source-ACK positions and corrected
muted setup/authority fences coexist without an actionable finding. Original
UID/Keystore probe and installed APK digest verify. Raw owner data is not part of
these fixtures. Six imports, exact reverse, fixture and emulator are cleaned;
original AVD data/probe remain intact.

Code26/0.5.6-beeholder.1 signed APK SHA256 is
`16f85e2c36a88544ebb19a8d974ad1dd1b3f5605d135b6b78925fff16652ad37`,
38,941,739bytes; SDK manifest SHA256
`30ea1724ef591fe8d8980501e7eeecf85684b480a849e8f20238b09d6ef9e872`.
Post-qualification pinned checkpoint 20261106T194758-b90e7b36 verifies 53 journals/
62 objects with independent keys/mandatory receipts and preserved prior pins,
without commanding capture. No physical 26 install or experiment occurred. The
last Pixel10 mute/LEDoff result is the ordinary24 exit above; peer Samsung/Gadget
scope stays separate. Hardware behavior and the original button cause remain
open for a newly observed window after actual identity/safe-idle/recovery checks.
