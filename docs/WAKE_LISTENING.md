# Wake-only listening and capture diagnostics

Updated November 7, 2026. This extends the coordinated workflow; it does not replace the
physical acceptance record. Software preparation and tests are separate from
installation and use on the reference Frontier D / revision 4 / firmware 1.0.12.

**Current result:** both evaluated phases failed. The original detector found 20/30
held-out positives and produced repeated false activations. The newer
[phoneme phase](benchmarks/WAKE_PHONEME_2026_11_05.md) found 24/36 nominal phrase
windows with zero false activations in 7,771 seconds of distinct negative speech,
but insufficient independent positive coverage. Neither result permits activation.
No model assets/runtime AAR are bundled in the owned app; activation remains disabled.
Listen reports unavailable rather than starting the microphone. The collector's
manual controls and diagnostic preparation are independent of this model result.
Full measurements and corpus limitations are in the benchmark below. The behavior
described here is implemented preparation, not accepted daily-use wake detection.

## Intended behavior

The selected phrase is **hey geepers**. In wake-only mode the phone listens for
that phrase locally, captures one short request, then returns to listening. The
ordinary recording mode remains available. A wake phrase is an activation cue,
not speaker authentication or permission to execute external actions.

The wearable supplies its normal AAC stream over the existing bond. Android
decodes it in memory, runs the local keyword detector, and keeps at most three
seconds of source-aligned pre-roll. Untriggered audio is not a recording: it must
never reach recorder session creation, the encrypted outbox, playback caches,
logs, exports, transcription, or another machine.

On a trigger, the recorder starts one `command` session with `wake_word` origin,
retains the bounded pre-roll, and commits subsequent audio through the existing
encrypted delivery path. The request ends after two seconds of silence following
speech, or thirty seconds after activation. No speech within five seconds cancels
the request. After a one-second cooldown the detector can accept another request.
The timestamp and playback clock refer to retained audio, including pre-roll;
decoder gaps must not compress that clock.

The phone supplies wake detection even when the host Mac is unavailable. Completed
requests wait in the encrypted outbox for private-host transcription and review.
There is no automatic cloud or phone-microphone fallback and no automatic external
action. Generated recall still requires its separate quality gate.

## Microphone activity, saving, and delivery

These are different observations. The interface must distinguish:

| State | Meaning |
|---|---|
| Disarmed | The local wake gate is closed and volatile audio has been cleared. Device mute confirmation is reported separately. |
| Preparing | The link, audio decoder, and keyword detector are being prepared; listening is not confirmed. |
| Listening | Fresh decoded Bee audio is reaching the ready local detector. Only bounded RAM pre-roll is retained. |
| Capturing request | A triggered request is being saved through encrypted storage. |
| Unavailable | Listening cannot be established or maintained; the reason is shown without substituting another source/provider. |

Mute closes the wake gate immediately, invalidates delayed callbacks, clears
untriggered audio and finalizes a request already being saved. **Cancel request
and mute** discards the active request through the existing owner deletion path,
revokes queued detector work, and requires explicit Listen to resume. Previously committed requests retain their
normal retention policy. A failed or missing device acknowledgement cannot become
a claim of electrical microphone mute.

Disconnect, stale audio, a missing nonce, decoder/detector failure or buffer
overflow clears volatile detection state. Reconnection and process restart do
not silently arm listening. A saved wake-only preference survives with its gate
closed, so a later device notification cannot turn it into continuous manual
capture. Selecting a mode and actively arming it are separate.
Explicit manual recording remains a separate choice.

## Warm mute is a separate capability

Release the Bee's original setting **Keep the mic on while muted** selects
firmware software-VAD sleep, state 4. Its author's limited observation was no
transmitted audio during twenty seconds in a quiet room, with less startup click
when recording resumed. It is not a demonstrated wake-word engine or a guarantee
about microphone power, noise-trigger behavior, or the reference unit.

The owned collector uses cold mute on ordinary muted connections. Code27 and 29
also fetch the session nonce after the first mute, then mute again. That fixes the
observed cold-button behavior; it does not make a muted device supply wake audio.
Enabling the old warm-mute preference alone would not implement wake-only capture.
The initial wake path therefore uses ordinary streaming and gates retention on the phone.
It may keep the recording LED on and use more power; those are physical checks.
Do not use recording-state flips as feedback, because they interrupt audio.

Sources: [community protocol observations](https://github.com/pablo-collantes/Release-the-Bee/blob/2cf054485c2b59e735cf82bb79ca6b54ee65047a/docs/RTB_PROTOCOL.md),
[official button/indicator and silence shutoff description](https://www.aboutamazon.com/news/devices/amazon-personal-ai-bee-frontier-bee-eclipse).
The official CLI/MCP documentation reviewed here does not expose a warm-mute
control. Its account-data capabilities are documented in RESEARCH; no vendor
connector or account access is part of this preparation.

## Historical dark-button symptom and diagnostic method

The November 4 symptom below is historical. Code27's Mute → nonce → Mute sequence
passed fresh-link and automatic-redial first-button trials on Pixel10; code29's
first press also worked. See the [cold-button record](technical/2026-11-06-cold-button-initialization.md).
Those results do not enable wake listening or explain every firmware side effect.

**Owner report:** the device has no visible light, a single button press does not
unmute it, it still appears/pairs, and Start made no difference. The supplied
screen reports muted and receiver network unreachable. This is not evidence of
an outsider takeover, a reset, or a particular firmware state.

**Observed source behavior:** Start creates a link only when one is absent; it is
not Record or Reconnect. Clearing a saved pause preference does not necessarily
change an existing link's effective pause. Single-press behavior arrives through
device-state events, whereas hold and double-press have separate notifications.
Handshake, pending state writes, pause and a short settle interval influence how
those events are handled. The installed build must be identified before assigning
any of these source behaviors as the cause.

The assisted diagnostic sequence records build identity and bounded metadata
before changing state. Inspect link/service generation, effective pause, desired
versus observed capture, state-write result/age, button-event counts, audio-frame
age, decoder readiness and encrypted queue totals. Distinguish:

1. No fresh connection or control notifications.
2. Notifications arrive but an application transition ignores or reverses them.
3. A state command fails or remains unconfirmed.
4. The device reports recording but no usable audio arrives.
5. Capture works while receiver delivery is unavailable.

Receiver failure alone does not establish BLE failure. The existing delivery
heartbeat already updates status during network failure. Never export raw BLE
payloads, addresses, provisioning material, UI secret screens or speech to obtain
these diagnostics. The paired-device label is not proof of a live link.

## Verification and enablement

Model/runtime identities and synthetic evaluation belong in
[the wake benchmark](benchmarks/WAKE_WORD.md). The software gate requires at least
thirty held-out positive samples, two hours of distinct negative/near-match speech,
at least 90% detection and no more than one false activation per hour. Synthetic
voices are explicitly not evidence of the owner's pronunciation or everyday use.
Repeated passages are separate stress evidence and cannot satisfy distinct
coverage. Silence and non-speech controls cannot dilute the speech false-trigger rate.

Regressions must establish no untriggered sessions/files, bounded memory, exact
trigger boundaries, source-aligned framing, cancellation and stale-callback
behavior, crash recovery, encrypted replay and honest old-collector compatibility.
The assisted window separately checks the real button/LED, microphone/audio
behavior, background operation, host outage, false activations, latency, battery,
heat, and the owner's actual input methods.

Wake remains opt-in. Missing or unverified assets and a failed quality gate leave
it unavailable with a reason. Rollback disarms it and uses manual capture while
preserving the existing encrypted recordings, provisioning and bond.
