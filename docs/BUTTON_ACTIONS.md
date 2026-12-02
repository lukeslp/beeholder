# Beeholder button actions: implementation plan

Date: November 7, 2026. Baseline: `3d28b87`.
**The code30 / `0.6.0-beeholder.1` slice is included in code32 installed on Pixel10.
Standbys remain 29; physical gesture and short-note acceptance remain open.**

## Scope and sequence

1. Preserve stock single-press Record/Mute. Expose existing double/hold assignments
   and bounded note duration through the owned Settings surface.
2. Add explicit on-screen Start/Finish short note through the existing recorder and
   local collector binding. An on-screen note begins from mute; it does not split
   an already-running ordinary recording. Hardware nested-note behavior remains
   attributed and must be disclosed.
3. Preserve existing preferences. Save only while disconnected with no live capture;
   editing or saving must not issue a capture/connection command.
4. Verify recorder/persistence/state gating and actual synthetic Compose interaction,
   including narrow/large-text and keyboard use. Build a distinct code30 candidate.
   Physical installation and Frontier gesture acceptance are separate evidence.

## Ranked opportunities and blind spots

1. Opportunity, Observed: double press and hold are already mapped to SUMMARY,
   COMMAND or NOTHING by the collector. Exposing them removes the need for a second
   action engine. COMMAND is presented as a short note, with no external execution.
2. Opportunity, Inferred: a named on-screen short-note action makes deliberate notes
   useful without timed input. Recorder already has bounded command sessions and
   the retained library/delivery pipeline accepts their kind and trigger.
3. Blind spot, Observed: single press changes firmware state directly, and firmware
   may unmute on hold and mute on release. No app action cannot promise an inactive
   microphone. Triple/arbitrary click counts are unsupported; five presses can
   affect pairing/sealing. Blink feedback interrupts audio and is excluded.
4. Opportunity, Inferred: live bookmarks would reduce review of long captures.
   Existing playback bookmarks are not durable live-source markers. A follow-up
   needs encrypted capture-side marks anchored to received source bytes/samples,
   surviving offline operation and source changes without wall-clock guesses.
5. Opportunity, Inferred: voice-note labels/filtering can make intentional notes
   easier to retrieve using existing kind/trigger metadata. This is a subsequent
   review slice, not evidence of semantic recall or automatic task execution.

## Enhance findings, checked November 7

Reuse now: the MIT-attributed collector Recorder, Settings keys, local Binder,
Keystore-retained recording store and acknowledged delivery. Existing code and
pinned manifests establish compatibility; no new dependency or license is added.
Learn from: Release the Bee's configurable gesture/short-command implementation,
FreeBee's A001/A002/A003 event distinction, and jkmills' protocol work. Their
hardware evidence and current Frontier physical acceptance remain distinct.
Conventional vs niche: Compose radio controls and atomic preference writes are
established app patterns; Bee event ordering and firmware hold effects are device
specific. Keep physical gestures optional by providing named app actions.
Considered and skipped: arbitrary multi-click recognizers, resets, LED blinking,
new intent execution, wake enablement, and immediate live bookmarks. They either
lack event evidence, interrupt capture, expand authority, or require durable timing
work beyond this slice.
Gap: watched Frontier double/hold event order and microphone behavior, current-build
physical acceptance and actual assistive-input checks. Synthetic tests cannot close
those gaps.

Sources:
- https://github.com/pablo-collantes/Release-the-Bee/tree/2cf054485c2b59e735cf82bb79ca6b54ee65047a
- https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/docs/PROTOCOL.md
- https://github.com/jkmills/bee-wearable-ble/blob/2b23f2c500dbaefcd41ecb5e5f146ba36912ea46/PROTOCOL.md

## Acceptance and boundaries

Measured evidence will include pending-start deduplication/cancellation, release,
timeout and reconnect intent; invalid configuration and duration handling; save
refusal while active; settings persistence; zero hardware actions on configuration;
and rendered narrow/large-text controls with non-pointer activation. Preserve
firmware, bond, keys, sources, credentials, sharing and failed generation/wake gates.
Existing nested hardware short notes divert audio from the ordinary parent until
they end; do not present this as an uninterrupted duplicate recording.

Rollback is a source revert or qualified compatible APK replacement preserving
signer, UID, Keystore and recordings. No live phone or receiver update is part of
software verification. Settings can restore their explicit prior assignments while
disconnected. Physical gestures, assistive services and battery impact remain open.

Next experiment: exercise the configured double/hold event sequences and equivalent
app note action against the production recorder and a synthetic rendered Settings
screen before a watched Frontier trial.
Handoff: Compose, with implementation authorized and a bounded scope selected.

## Completed evidence and experience review

Done: owned settings for existing double/hold actions, bounded note duration and
local Start/Finish short-note controls. Existing preferences and valid legacy
limits survive. Saves are disconnected-only, with rollback after failed writes;
uncertain rollback disables Connect until an explicit successful save. Firmware,
remote command schemas and generated-feature gates are unchanged.

Measured: 465 JVM tests, zero failures/errors/skips; lint 0 errors/18 warnings;
application and instrumentation APK assembly; 201 source inputs verified. The
candidate APK is `8526d4b12e5637441b0c50e5a774ab83fb2ec5d5d81b972d4002c8c27a81dfa3`
and its public signer matches installed code29. Thirty-five focused Python
build/provenance tests pass. These are build checks, not phone upgrade evidence.

Measured: 17 distinct emulator cases cover seven new interaction cases, two real
production-controller persistence/admission cases, and eight existing compact-window
cases. The first run had six new test-harness failures because its header-button
navigation incorrectly required a scroll parent. After correcting that helper,
all seven affected-class cases passed; the application APK stayed unchanged.
Initial failures and final results remain private, rather than being rewritten.
The read-only Beeholder AVD ran as emulator-5588; the unrelated running emulator
and physical phones were not used. Private build and interaction receipts are in
`private/button-actions/` on the host Mac.

| Task ID / person and input | Start and transitions | Outcome and evidence |
|---|---|---|
| BA1 / owner, ordinary touch or keyboard | Settings → edit double/hold/limit → explicit Save while disconnected | Measured synthetic preference persistence, zero capture dispatch, selected radio state, refresh-stable draft and keyboard selection/save |
| BA2 / owner, untimed named app action | Muted/ready → Start short note → observed capture → Finish/timeout → muted | Measured recorder/coordinator gates, duplicate-start suppression, APP provenance, timeout and stale-timer protection; physical current-candidate audio remains open |
| BA3 / owner, hardware button | Existing double/hold callback → assigned recording → repeat/release/timeout | Observed source routing; measured synthetic recorder release/remap/cancellation tests. Frontier event ordering and microphone/LED effects remain unverified on code30 |

Observed visual review: a synthetic Settings capture at 320dp width and 2× text
shows named radio states without a hue-only distinction. Every assignment, duration
and Save was independently reached by the interaction test. The captured slice
was inspected in normal vision, full deuteranopia/protanopia/tritanopia simulations
and grayscale, using the existing NumPy/PyAV runtime and Machado2009 matrices.
The inherited header wraps at this large font and consumes substantial height;
scrolling still reaches each tested control. This is a scoped observation, not
whole-app zoom or assistive-technology acceptance. The screenshot/matrix provenance
and source hash are retained in private color-review receipts.

Independent source review found two concrete issues, both repaired and re-reviewed:
UI note admission now matches service admission, and failed SharedPreferences
writes cannot silently leave displayed and effective assignments divergent.
This review does not turn source evidence into hardware evidence.

Manual ledger: three open checks, all owned by the next owner-assisted acceptance
window (unscheduled): BA1 TalkBack/Switch Access/Voice Access names and operation;
BA2 real short-note save/playback/sync; BA3 physical double/hold order, release,
LED/mute and reconnect. No manual assistive-service result is claimed. Confidence
in each physical path changes only with that path's recorded result.

Open: current-candidate phone installation and physical/assistive-input acceptance.
Next: a qualified compatible update, followed by a watched double/hold and app-note
trial on the existing bond. Preserve current recordings, signer/UID, keys and the
accepted code29 rollback artifact. Next feature is a durable live marker, followed
by note-intent labels/filtering; neither is silently included in this candidate.

A further reuse lead is reviewed reminders: Release the Bee already describes
notes and ringing reminders, while this app has reviewed task drafts/exports.
A later reminder slice should bind the reviewed source, time/timezone and explicit
confirmation, then verify alarm delivery and cancellation. No alarm or external
action is implemented by this button candidate.

The final service admission also refuses an ordinary Record while a short-note
start is pending, preserving the first request's provenance and preventing a later
Record request from borrowing that transition. Independent source review accepted
this guard; its delayed-ACK hardware case remains a separate physical check.
