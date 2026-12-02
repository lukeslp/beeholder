# Native collector compact status, November 5, 2026

The Home status card no longer hides the capture state beside its time and battery.
I reproduced clipped text in 70 of 84 native component fixtures. At 320 dp and
2× configured text, the complete “Capture state unconfirmed” label disappeared;
“Receiver connected; audio waiting” was truncated. The fixed component passes
all 84 cases and keeps both messages readable.

| Before, 320 dp / 2× text | After, same native fixture |
| --- | --- |
| ![Synthetic old card with capture state missing and receiver text truncated](images/compact-collector-20261105/before-320-2x.png) | ![Synthetic fixed card with complete capture and receiver state and separate metadata](images/compact-collector-20261105/after-320-2x.png) |

These are native Android component renders, not physical Flip screenshots or
store media. The 2× card is taller than a short cover window; Home's existing
ScrollView retains access to its full contents. The additional isolated short-window/key journey below verifies the component
inside Home’s ScrollView arrangement. Full production-Activity scrolling/focus,
host launch and camera clearance remain unverified.

## Source and behavior

Canonical FreeBee HTTPS main was verified at `ea6926a459e382991ed4ed38818a2d8f90708095`.
The Android collector remains pinned to Release the Bee
`2cf054485c2b59e735cf82bb79ca6b54ee65047a`; its tracked upstream snapshot is unchanged.
The [adaptation patch](../patches/release-the-bee/freebee-debug-bridge.patch) remains
the source of truth. `tools/build_android.py --verify-source` verifies complete
patched files. The v7 patch is archived and recognized for safe exact-source
upgrades; unknown local changes are still refused.

The new source candidate is **0.4.3-freebee.8 (14)**, package
`io.github.pablocollantes.releasethebee`. It was built locally, never installed
on a phone or published. Its debug signer has not been compared to any installed
collector. No in-place-upgrade acceptance follows from this build.

Only three full patched files differ from v7: the Android build version,
`HomeTab.kt`, and the extracted `CollectorStatusCard.kt`. The card retains the
same capture/receiver state mapping and Settings action. Capture and receiver
labels wrap; elapsed time and battery have separate lines. Its focusable Settings
action has a current accessible name containing the visible state, without adding
live announcements. Metadata/status updates refresh that name.

Start, Pause/Resume, Stop, permissions, consent, credentials, BLE, capture,
receiver delivery, archives, notes, summaries and to-do behavior are untouched.
Every existing Home destination remains. No dependency or permission was added,
and no alternate compact product replaces the existing app. The Python web
console is a different surface and contributes no native-layout acceptance.

## Evidence and reproducibility

The machine-readable receipt retains
exact patch/APK hashes, per-case measurements and original render hashes.

- Native component matrix: 320, 379 and 598 dp widths × configured font scales
  1 and 2 × light/dark × seven capture/receiver message pairs: **84 passed**.
  All five text fields are checked for ellipsis, missing characters and line
  overflow. Named/focusable action and one synthetic callback are checked.
- The fixture compiles the production Ui, BatteryView and CollectorStatusCard
  files directly into an independent permission-free package. It contains no
  production Application, Activity, service, receiver, provider or transport.
- Dedicated `FreeBee_Compact_20261105`, API 36 emulator; all commands targeted
  `emulator-5590`. No physical-device command or global navigation change.
- Collector: **150 JVM tests passed**, debug assembly passed, lint **0 errors /
  43 warnings**. Fixture assembly/lint passed, **0 errors / 32 warnings**.
- **46 targeted Python tests passed**, including all seven prior patch-upgrade
  cases and refusal of fixture permissions/background components.
- Native state messages retain independent text alongside existing colored dots.
  Palette values did not change. No new CVD simulation, TalkBack, switch, voice,
  real keyboard traversal or accessibility-conformance result is claimed.

The fixture is deliberately limited to the status component and synthetic text;
it does not instantiate the real app to trigger library fetches or migration.
See [fixture instructions](../tools/collector-ui-fixture/README.md). The driver
rejects physical serials, other AVDs, stale reports, mismatched patch builds and
APKs with production/background privileges. Production source-provenance checks
and prior source digests remain distinct from the fixture's rendering results.

## Gadget / Dick Tracy boundary

The fresh source intake confirms three distinct records:

| Source | Identity and relation | Disposition |
| --- | --- | --- |
| FreeBee main `ea6926a` | Native collector above, plus separate Python console and an older Gadget adapter recipe. | This change updates only the collector's status projection. |
| Gadget canonical main `9b936daf9214cd2470bdb84b85102aacf6203397` | `com.lukesteuber.gadgetwatch`, 0.11.1-agent-dev (15). | HTTPS default main verified; no source changed here. |
| Local FreeBee adapter branch `734f6a0685988349acd95d9aedfdbf6899c247d7` | Same Gadget package, 0.11.1-bee.1 (16); not an ancestor of FreeBee main. | Separate candidate, not a co-installable app or selected baseline. The exact branch name was absent from the remote query; no publication inferred. |

The current adapter builder explicitly overlays Gadget `9b936da` onto its pinned
`06d5502` source kit, then applies the Bee changes. Its recorded upstream-overlay
SHA-256 matches the local patch. A direct Gadget comparison confirms that Android
runtime Kotlin and watch sources are unchanged between those revisions; the
Android build version and manifest category changed. The main FreeBee recipe
still names the older kit/version, so substituting a branch by product name is
not safe provenance.

Luke still needs to choose whether the next Gadget product baseline is canonical
Gadget or the Bee-adapted variant. Preserve the full Agent Command, answer,
listening, storage and watch flows in either case; compare retained features and
shared-package upgrade behavior before integration. This work makes no selection,
merge, watch change, provider call, model invocation or publication.

## Remaining phone checks

When the owner makes hardware available, first recheck the exact source/artifact,
installed package and signer. Review native status/navigation at actual allocated
bounds, short-window scrolling and larger text; verify Settings and cancellation
without activating capture, granting permissions or changing the default Home.
Check ordinary inner-screen layout and fold/resume separately. Collector operation,
Bluetooth/recording interruption, physical microphone state and watch handoff remain
separate explicit acceptance tracks. TalkBack remains canceled for this workstream.

## F-Droid source intake (November 5)

This is preparation, not an eligibility verdict, submission or acceptance. The
receipt now inventories the exact collector and canonical Gadget source,
production-manifest components and permissions, resource hashes, resolved
runtime coordinates, cached POM license declarations and native/asset members
of cached AARs. POM metadata is evidence to audit, not a complete license grant.
No feature, provider, dependency, flavor, identity, signature or visibility was
changed for this intake. Discuss any such change with Luke first.

**FreeBee collector:** the pinned upstream and adaptation are MIT. Its release
runtime graph resolves offline to OkHttp 4.12.0, Okio 3.6.0, Kotlin 2.1.0 plus
compatibility libraries and annotations; inspected POMs declare Apache-2.0.
The exact local debug APK has no `lib/` or `assets/` entries. That is not a
release APK audit. Check required embedded copyright/license notices: the ZIP
filename search finds only OkHttp's public-suffix NOTICE. The toolchain is
Gradle 8.11.1 / AGP 8.7.3 / Kotlin 2.1.0, compile/target 35 and minimum 33.
The source builder fetches pinned upstream and applies the tracked full patch;
private local worktrees and debug setup files are not distributable source kits.

Two official-catalog gates precede packaging: establish anonymous access to the
exact adaptation and build recipe (authenticated reads do not prove public
availability), and resolve fork identity with the owner. The current package
`io.github.pablocollantes.releasethebee` and “Release the Bee” label retain
upstream identity. Current [Inclusion Policy](https://f-droid.org/docs/Inclusion_Policy/)
requires forks to use distinct identity/name/icon treatment, publicly available
source and a FLOSS build chain. No automatic rename or reduced flavor is authorized.

**Gadget:** canonical code 15 and the local Bee-adapted code 16 remain distinct
same-package candidates. The inspected release graph includes
`com.google.mlkit:genai-prompt:1.0.0-beta4` and Google Play services libraries.
Its actual POM declares [ML Kit Terms](https://developers.google.com/ml-kit/terms)
(last updated May 14, 2025), which restrict reverse engineering/source extraction.
This is an embedded executable/source-license gate for official inclusion;
marking external AICore as a non-free runtime dependency does not resolve it.
The terms also describe SDK metrics; exact behavior/disclosure needs an audit,
not a claim that no traffic occurs merely because inference is local.

LiteRT-LM 0.17.0 separately declares Apache-2.0 in its cached POM and
[upstream license](https://github.com/google-ai-edge/LiteRT-LM/blob/main/LICENSE).
Its native binaries and their corresponding-source/build provenance still need
review. The pinned, separately downloaded Gemma model is neither bundled artwork
nor evidence of SDK freedom; verify its exact model revision/license and consent
flow separately. No weights were fetched and no inference was run. The initial
November 5 offline intake reported unresolved `kotlin-logging-android:8.0.4`
and `kermit-android:2.0.4`; the archived intake records that cache snapshot, not a
current build failure. Gadget's later compact candidate receipt
records a passing debug build and JVM suite. Neither establishes a complete
release-graph or transitive eligibility audit. `docs/provenance.md` omits these newer local-model dependencies and needs
the release owner's follow-up. Current original procedural radio artwork is
explicitly MIT in that document; do not call it non-free artwork simply because
of the theme. Brand/trademark review is a separate concern.

[Anti-Features](https://f-droid.org/en/docs/Anti-Features/) can disclose proprietary
network services, external non-free runtime apps and redistributable non-free
nonfunctional assets. They do not waive embedded proprietary executable code or
missing redistribution rights. Preserve optional providers and functionality
while identifying each category accurately. The collector's configurable receiver
is not automatically a tethered service. Gadget's optional cloud, Pebble companion,
AICore and separately installed host tools need distinct runtime/dependency entries;
none is a reason to silently remove a feature.

Next prepare a pinned [build-metadata recipe](https://f-droid.org/docs/Build_Metadata_Reference/),
complete source/dependency/merged-APK scans and a clean FLOSS Linux rebuild after
the source/identity/baseline decisions. Existing local builds do not establish
[F-Droid reproducibility](https://f-droid.org/docs/Reproducible_Builds/) or an
upstream-signature match. Signing choices remain with the release owner.

The existing owned repository is a separate channel. The release owner's local
`keyboard/docs/fdroid-portfolio-2026-11-05.md` and batch manifest record hosted
Gadget **0.11.1-agent-dev (15)**, debug-signed, SHA-256
`39b369ce4a60f4c787ccaaba2d7964506fca18403ac9baf2c9587ab135799041`.
That receipt is not fresh live verification here and does not cover FreeBee
collector 14 or the Bee adapter 16. The reviewed batch contains no collector
package. Own hosting neither grants missing rights nor proves official-catalog
acceptance; this work submits and publishes nothing.


## Additional on-screen short-window fixture

A separate fixture-only change attaches the same production status card to Home's
actual `ScrollView` → vertical page arrangement, including page padding and
`clipToPadding=false`. It does not construct HomeTab, the production Application,
Settings, services or collector state. Test-only window insets keep its small
viewport below Android chrome. Initial fixture title-bar occlusion was corrected
before collecting the passing evidence; it was not a production defect.

On dedicated emulator 5590, both **320 × 240** and **379 × 240 logical dp**, with
**2× text**, passed real input dispatch. These are on-screen embedded viewports at
160 dpi, not resized emulator displays. Their content heights were 430 and 371 px.
A real touch swipe moved the viewport by 130 and 131 px respectively; DPAD Up
returned scroll to zero and focus to the status action. Enter invoked its
synthetic Settings callback exactly once. The driver does not call `performClick`
or request focus on the action. The production Settings destination remains
untested. The final fixture also reran the text matrix: **84/84 passed**.

Unedited screen evidence: [320 dp scrolled](images/compact-collector-20261105/journey-scrolled-320.png),
[320 dp focused](images/compact-collector-20261105/journey-focused-320.png),
[379 dp scrolled](images/compact-collector-20261105/journey-scrolled-379.png), and
[379 dp focused](images/compact-collector-20261105/journey-focused-379.png).
The receipt retains each input-stage snapshot and artifact/image hashes.
Fixture assembly and lint pass: **0 errors / 37 warnings** (five added warnings
are authored synthetic text). The eight manifest guards still pass. The dedicated
emulator was stopped after these checks. Production patch and collector APK are
unchanged; no phone, recording, permission or audio operation occurred.
