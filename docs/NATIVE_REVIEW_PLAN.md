# Native corrections, history, context and watch

November 5, 2026. Implemented and synthetically verified; extends my build ledger. Code18 remains the
verified compatible fallback. The working Pixel, receiver, the inference Mac services, keys,
bond and firmware are outside this source-only implementation pass.

## One explicit review capability

Reuse existing Store corrections/history, Index task decisions, EpisodeStore,
selected Signal context, evidence-preview builder and WatchReview. Add a separate
reviewer enrollment for selected existing recordings and explicit permissions;
the ordinary reader remains unchanged. The frozen HTTP boundary is in
[native-review](contracts/native-review.md). No reviewer audio, device, model,
administrative or grant-creation authority is added.

History is read-only. Copying a historical transcript stages the normal editor
against the current source; Save creates a new current revision. Context retains
its attribution/time/coverage and enters only an explicitly selected preview.
Generated recall and wake stay disabled; no model experiment is part of this work.

Each mutation binds the reviewed source, draft/task/document revision and a new
request UUID. Persist intent before sending. Lost/uncertain responses require
status reconciliation, never automatic resubmission. An authorized source edit
advances only the acting enrollment; other old permissions remain invalid.

## Owners and completion evidence

| Item / owner | Dependencies / observable result | Rollback |
|---|---|---|
| Reviewer HTTP service / backend writer | Contract → strict enrollment, selected-source reads, existing business methods, scope-bound operation receipts. Synthetic source/revocation/fault tests pass | Additive registry/routes; restore wipes review authority; retain code18 |
| Android transport/local store / native writer | Contract → strict separate profile, current-source client, encrypted drafts and request receipts. Late response, restart and uncertain-write tests pass | Separate derived directories; preserve source/outbox/collector credentials |
| Native screens / UI writer | Models → correction/task decisions, history detail/copy, context selection/preview and scoped watch review. Actual synthetic emulator input/layout paths pass | Existing retained audio workflow stays independently usable |
| Coordinator, enrollment UI, listener/recovery wiring / integrator | Backend/client/UI → complete synthetic server-to-Android round trips and independently challenged source/permission races | Source checkpoints and compatible package/signer preserved; no live activation |
| Gadget routing / integrator | Native strict existing source-link parser → prefer explicit Beeholder component when available, preserve browser fallback and watch protocol. Build/protocol tests pass | Retain prior Gadget patch/build; no phone installation |

Independent writers use isolated worktrees from c2d1c7a. The integrator owns
ProductionController, workflow coordinator, server/transport/recovery integration,
the owner enrollment component, this ledger and the final private PR.

## Required verification

Test correction source/history preservation; encrypted transcript and episode
drafts through refresh, navigation and process restart; explicit conflict recovery;
task approval/dismissal
and Undo with source/task epochs; permitted history projection and ordinary-reader
denial; historical text copied into a fresh editor; context selection, stale
previews and deletion purges; unchanged Gadget binding and exact excerpt times;
separate watch preview/confirm/prepared/visibly-presented states; expiration,
revocation, wrong listener/origin, replay and lost/uncertain mutation responses.

The code20 extension stores task text/date/approval drafts in the same encrypted,
source-bound store as transcript and episode drafts. Restoring a task draft waits
for deliberate current-source/task loading. Changed source or task revisions keep
old inputs conflicted until explicit Reset; approval never carries forward by
itself. Save binds the reviewed draft ID/version, and failed persistence blocks
network mutation with an explicit storage retry. Late writes and Reset/removal
share serialized generation fences. No task text is placed in an Android Bundle.
Durable request receipts remain independent and never authorize automatic resend.

Use synthetic data only. Run focused checks while implementing, then full host/
receiver/Android checks, native emulator rendering/input and source/package/release
scans. Keep keyboard/large-font/color checks separate from actual TalkBack,
switch/voice, real watch and physical audio acceptance. Update exact receipts and
the private draft PR; do not install or restart the working Pixel or receiver.

## Reproduce the isolated protocol checks

Use the existing development environment; no owner config or model is loaded:

```sh
.venv/bin/python tools/serve_native_review_fixture.py --output /absolute/new/private/fixture
```

This binds loopback on an ephemeral port and writes seven fictional sources,
six explicitly named synthetic input JSON files and a synthetic browser ticket
under the selected new directory. Read its `port.txt`; use only an explicitly
selected owned emulator and a reverse for that port. Copy the `synthetic-*.json`
inputs to the target app's cache directory. The reader/reviewer/coordinator
instrumentation cases deliberately skip when their explicit inputs are absent;
that skip is not a passing cross-language acceptance result. Use a fresh fixture
for each complete run because correction/source epochs intentionally invalidate
old permissions. The visual test is emulator-only and restores its display
settings in `finally`; screenshots contain only fixture data.

The fixture-free tests never open the microphone, Bluetooth, collector service,
owner library or a model. The actual HTTP cases use only their supplied loopback
origin and injected synthetic encryption keys. The original UID/Keystore probe
is a separate emulator-only compatibility check, never overwritten by a rerun.

## Code20 extension

Encrypted task drafts, reviewed retention and collector startup safety pass the
integrated363 JVM/45 actual emulator suite;1013 host/parser +76 receiver tests and
lint 0 errors/20 warnings. Exact source and per-device rollout are in my build ledger.
The previous task form process-death limitation is superseded. Actual owner
watch/listening/input acceptance remains open.

## Previous code19 source-only tranche

Measured325 JVM and 41 emulator cases;993 Python/parser +76 receiver tests; lint
0 errors/20 warnings. Actual reviewer HTTP authority/listener/worker/fault tests,
strict Android client and complete coordinator protocol flows pass. The real
emulator reproduced task form loss through virtualization and a missing evidence
question; both repairs pass their regressions. Original compatible UID/Keystore
probe remains valid. Browser explicit capability preview/export/revoke and 390px
layout pass. Native screenshot/text cues were inspected, including four browser
vision simulations of captured watch UI. Actual assistive input remains open.

The code19 candidate and Gadget code17 are staged; no physical phone, live
receiver/inference service or firmware was changed. The64-file recovery kit
verifies and installs locally; a fresh independently verified/pinned checkpoint
and the inference Mac receipt readback are in my build ledger. Live setup, actual audio/watch/input
acceptance and the broader coordinated plan remain open.
