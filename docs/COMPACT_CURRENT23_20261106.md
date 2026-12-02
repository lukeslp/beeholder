# Current Beeholder compact pages, November 6, 2026

This candidate integrates the compact scrolling work into the newer Beeholder
23 navigation. It keeps separate Bee and Recordings pages, Settings' return
route, the current collector consent binding, diagnostics, drafts, playback and
review authority. No function is removed. TalkBack stays off.

## Source and artifact

Runtime source is `2a9273bcd109a4d7d90d023847cce85421801120`, based on the complete
workflow's `84b7e0d` / current 23 source `cf18779`. The latter is not descended
from the earlier cover runtime `c45c0e3`; copying the older whole files or
installing its code 22 candidate would discard newer work. The previous cover
record
remains historical evidence on its own artifacts.

The new local APK is `22cf43b9949e1b4a3b02970d862c3f19bb7ada3e80800739fe449c24dfcf9c2c`,
38,892,591 bytes, with the existing development signer
`e1faa235dbdd132ac86856639b60b12ad9f9b658fc921fd8160db84ed8dfa28d`.
It retains code 23 / `0.5.4-beeholder.2` as an unpublished layout candidate.
Version alone cannot identify this artifact. The installed predecessor was
`719aaa842467f28295c68664c2bc9b4815470195a7e777862a05902438b2c4ec`;
the runtime Android manifest is byte-identical. No permissions, application
identity, consent version, firmware, receiver or watch runtime changed.

## Change and checks

After safe and IME insets, windows below 600 dp put the unchanged header, tabs
and notices inside the current page's existing scroll owner. Tall windows pin
the header as before. Each page keeps one composition location across resizing.
The new Bee page follows the same rule; unavailable recording/reviewer pages
also scroll. Recordings' return-focus index and reviewer-source presentation
index account for the optional single header item. Existing authority, lifecycle,
visible-target and post-frame acknowledgement checks remain.

The exact predecessor APK reproduces an actual native reachability failure at
synthetic 200% text with a long status notice: the recording's Play control
cannot be displayed despite scrolling. The case returns to the list's first
item generically; it does not fail merely because the predecessor lacks our
header key.

The candidate passes 374 JVM tests and lint with 0 errors and 17 warnings. All 65 distinct
native cases pass: 53 UI cases, including eight compact cases, plus the remaining
12 codec, playback, compatibility, startup and synthetic protocol cases. The
three protocol cases use fictional loopback-only fixtures. Temporary enrollment
files, reverse, server and generated fixture data were removed; the owned
emulator was stopped after restoring its earlier display overrides. No real
library, provider request, live capture, listening or enrollment was exercised.

The current branch's older transitive Espresso driver failed before entering
any UI on the owned API 36.1 emulator (`InputManager.getInstance` was removed).
The earlier cover lane's test-only Espresso 3.7 pin and resolved locks are reused,
with POM digest/license evidence added. Runtime dependencies are unchanged.
Initial fixture files also needed creation through the app's own context to
retain their SELinux labels; the corrected three protocol cases pass. Those
harness failures are separate from the reproduced UI clipping.

Astra's read-only review found no introduced blocker in composition identity,
header offsets, navigation or source-ACK fencing. Build/native results are parent
measurements, not that reviewer's runtime claim.

## Physical scope

The matching-key candidate is installed in place on the authorized closed
SM-F776U1. Exact pulled APK bytes, UID, HOME and IME continuity verify. Two fresh
inactive gates showed no collector/playback service and no enabled/current-build
startup opt-in before replacement; services remained inactive afterwards. No
uninstall, data clear, downgrade or collector command was used.

Normal Samsung cover App Tray entry opens the candidate. Recordings and Bee are
visible in the upper allocation; scrolling moves the header out of the way and
reaches the lower pairing/wake content. The phone is unconfigured/inactive in
this check, so this is UI evidence, not working hardware-control acceptance.
Current Settings received a fresh synthetic unsaved receiver draft for the
actual fold check. It was not saved. No credential-screen media or field values
are published.

The owner then physically opened the Flip. Android reported OPENED (3), with
the unlocked inner display active and accessibility disabled. Gadget was already
foreground before any input or relaunch, and its draft matched the private cover
snapshot exactly. Beeholder was resumed through its existing Recents task card:
Settings and the unchanged unsaved receiver sample survived, with its field and
Save control reachable on the inner screen. No Save was invoked.

After the owner physically closed and unlocked the Flip again, Android reported
CLOSED (0). Normal Samsung App Tray touch resumed each existing app. Beeholder
retained Settings and the exact unsaved sample; its field was inside the cover
allocation. The unchanged sample was cleared back to its original empty value,
without saving or touching secret fields. The Save control remained reachable
after keyboard dismissal. Android Back returned to Bee, with Record/Mute/Connect
visible and untouched. Gadget's composer was initially outside the lazy viewport;
one Tab did not expose it, while a normal body scroll did. Its draft matched the
same private digest on both transitions, without replacement, clearing or Send.

This closes one quiet cover/inner/cover draft round trip on these exact APKs.
No new runtime defect was found, so no additional code or installation was needed.
It does not test process death, live collection/provider/watch behavior or
screen-reader use. The ordinary UI creates a passive RtbService binding;
`service_enabled` and current-build collector opt-in remained false, and no
PlaybackService was present at handoff. A bound service record alone is not a
running-collector measurement. LocalLauncher Almanac was restored through its
normal Samsung shortcut; HOME and HoneyBoard stayed as found, accessibility was
disabled, and the phone remained closed and unlocked at the final observation.

Gadget 18 retains its separate source/artifact and
check scope; no newer Bee build inherits the old
code 22 draft or cover acceptance. This branch remains a private workflow
candidate, separate from main, public downloads, F-Droid or store publication.

The [artifact and media receipt](verification/compact-current23-20261106/receipt.json)
records the exact candidate, predecessor, source manifest and scope. The
[native result map](verification/compact-current23-20261106/native-results.json)
contains 65 distinct final passing cases. Original physical QA views show
[Recordings](images/compact-current23-20261106/physical-bee-recordings.png),
[Bee](images/compact-current23-20261106/physical-bee-bee.png) and the
[scrolled lower page](images/compact-current23-20261106/physical-bee-scrolled.png).
These are not credential screens, photographs of camera holes or listing claims.

Gadget 18 also opens normally through the cover App Tray. Native Tab focus brings
its lazy composer into view; its current draft is retained without replacement or clearing, and a digest
is retained privately for the fold comparison. An initially absent EditText was
a viewport/focus observation, not proof of draft loss. The exposed field contains the
old test marker plus additional characters; its pre-focus value was not measured.
An exact old synthetic value is not assumed. The fold comparison starts from
the captured current accessibility value, without rewriting or publishing it. No Send, provider,
playback or enrollment action was invoked. The actual unfold and normal
cover-tray resume preserve the captured draft digest. The unchanged draft is
left in place because it is not assumed to be an exact disposable test value.

## Subsequent coordinator integration

The coordinator retained this exact compact source and evidence in combined
26/0.5.6-beeholder.1, alongside the corrected muted-initialization experiment.
Source1bf3807 passes 421 JVM/68 actual emulator/34 focused Python checks and lint 0/17.
No physical 26 installation occurred; the Samsung 23/Gadget 18 observations above
remain specific to those artifacts. The current execution record
owns the new build, recovery and next observed-window gates.
