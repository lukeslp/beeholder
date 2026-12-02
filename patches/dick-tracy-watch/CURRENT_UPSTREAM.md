# Current Gadget upgrade lineage — November 4, 2026

The currently identified Gadget build is `0.11.1-agent-dev` / code 15, package
`com.lukesteuber.gadgetwatch`. Its clean development repository is
`lukeslp/gadget-watch`, commit `9b936daf9214cd2470bdb84b85102aacf6203397`.
The corresponding local APK and the coordinator's independently pulled installed
APK have the same SHA-256:
`39b369ce4a60f4c787ccaaba2d7964506fca18403ac9baf2c9587ab135799041`.
Both signature checks report certificate SHA-256
`e1faa235dbdd132ac86856639b60b12ad9f9b658fc921fd8160db84ed8dfa28d`.
No app data was read to establish that package identity.

The current source and APK contain no Bee adapter. The older Bee code-15 artifact
would replace the newer product version and omit its app category; it is superseded.
The retained prior adaptation built `0.11.1-bee.1` / code **16**. The November 5
native-preference candidate advances it to `0.11.1-bee.2` / code **17**; it has not
been installed by this build lane.

## Reproducible source composition

1. Retain the published `06d5502` source ZIP unchanged, SHA-256
   `42e0c48658f5d172a12a8a9034b59b26d561b4369fefcdc035833da859a62c71`.
2. Apply [current-upstream.patch](current-upstream.patch), SHA-256
   `24a8f0f1ef7d658311645019003ad9492b0886587f514218aa242b28c3888cc6`.
   This is the exact two-file Android version/category delta from `06d5502` to
   `9b936da`: version 15 / `0.11.1-agent-dev` and
   `android:appCategory="productivity"`. The builder refuses a changed overlay.
3. Apply [bee-owner-review.patch](bee-owner-review.patch), advancing to code 17
   while preserving that category and adding the reviewed Bee source adapter.

Comparing those two upstream commits shows no differences in application Kotlin,
tests, native watch or host runtime code. A byte comparison of the pinned ZIP's
**158 Android/watch/host runtime and build files**, excluding the two declared
overlay paths and Windows wrapper, also matches the current clean repository.
Other upstream changes are README/release
verification/publication copy and Windows `gradlew.bat` line-ending normalization.
They are not represented as new runtime behavior in this composition. The macOS
builder uses the unchanged `gradlew`. This is an explicitly composed source tree,
not a claim that its complete documentation is a checkout of `9b936da`.

The prior code16 composition verified **242** source files before and after build;
code17 verifies **245**, adding two small launch helpers and their policy tests.
Unlisted files or changed runtime/watch sources cause refusal and are preserved
for review. Patch refresh compares against the same pinned upstream overlay.
The original kit and current Gadget repository are unmodified.

## Build evidence

The isolated November 4 build passed **304 JVM tests**, with zero failures,
errors or skips. Lint reported **0 errors / 20 warnings**; assembly succeeded.
The SDK's decoded APK manifest independently confirmed package
`com.lukesteuber.gadgetwatch`, version `0.11.1-bee.1`, code **16** and productivity
category (encoded Android value 7). Signature verification succeeded with the
same certificate listed above.

APK SHA-256: `288310c7aafa2780cd0281e4c896da5043947432a793ef924c55062d48de9187`.
Size: **73,396,766 bytes**. The artifact and full build evidence remain ignored.
Additional synthetic Python tests check rejection of changed overlays, extra or
modified runtime/watch files, old APK versions, wrong package and lost category.
The binding policy requires the literal JSON boolean `timing_available: true`;
false, absent, string, numeric, null or object markers cannot become timestamped
watch bindings. The added native regression rejects the string `"true"` that
the former coercing boolean parser accepted.

## Upgrade boundary

Package, `conversations.enc`, AtomicFile writes, Keystore alias/AAD
`gadget-watch-v1`, original application runtime, watch binary and wire protocol
are preserved. Bee adds a default-empty serialized field and its separately
namespaced encrypted grant keys. The unadapted app may already have dropped
unknown Bee binding fields during an ordinary save; package identity cannot
establish their survival.

No install, app launch, uninstall, data clear, service change or device operation
was performed by this build. An in-place upgrade still requires the existing
protected-state checkpoint and actual file-picker, Keystore and watch-to-browser
acceptance. Do not uninstall to resolve an installation issue: an encrypted blob
alone cannot replace an erased Keystore key. Do not downgrade to the superseded
Bee code-15 artifact. The current phone APK is retained privately for recovery;
its existence is separate from proven restoration of app data.

## November 5 — explicit native review preference, code17

This candidate reconstructs a new private source tree from the same untouched
published ZIP and pinned upstream overlay. The retained code16 tree, APK and
evidence remain unchanged. The adapter patch SHA-256 is
`1def8fb872267818404bdfa3e3f09169f03ec7368ff0012e054da51fcc7f59c3`.
All **245** source files match that exact composition before and after build.
The entire watch subtree and its binary/protocol inputs are unchanged.

The foreground **Review Bee source** gesture checks the exact owned Beeholder
component and prefers its explicit `ACTION_VIEW` launch. The narrow package query
is present in the assembled APK; the existing `com.google.android.aicore`
dependency query is unchanged from the retained code16 APK. No
`QUERY_ALL_PACKAGES` permission is added. Disabled, unexported or mismatched
components and the interim collector's missing owned activity use the existing
browser handler. A known rejected launch also falls back; uncertainty does not
automatically resend. The URL and watch payload remain unchanged, without intent
extras or credentials. Station consumes only a still-current successful foreground
handoff and emits no new watch ACK or opened receipt for launching.

The offline Gradle9.6.1/JDK21/API37 build passed **314 JVM tests**, zero
failures/errors/skips; lint **0 errors / 9 warnings**; APK assembly and signature
verification passed. This includes10 launch-policy tests and the strengthened
production Station lifecycle regression. **15 Python builder/manifest tests**
pass, covering code16 rejection, narrow query preservation and refusal to bootstrap
missing Gradle. The separate compiled published watch lifecycle accepts the same
prepared handoff, ignores stale identity, preserves a receipt against late
failure, and replays the same request identity.

The assembled manifest reports `com.lukesteuber.gadgetwatch`,
`0.11.1-bee.2`, code **17**, productivity category. APK SHA-256:
`291cc898a73126895eabe141f159a24b9a4e0e3d2c456076363df0bbef79fe08`.
Size: **73,396,810 bytes**. Public signer certificate SHA-256:
`e1faa235dbdd132ac86856639b60b12ad9f9b658fc921fd8160db84ed8dfa28d`,
matching the retained prior artifact. Full evidence/artifacts stay ignored under
the isolated worktree's `private/watch-adapter/`.

No device PackageManager, phone, watch, network, model or service was invoked.
Launch policy and production Station tests use synthetic destinations/watch
transport. Android resolution, actual app/browser presentation, reviewer import
and physical watch acceptance remain separate owner-reviewed checks. Stored data,
package identity, Keystore format, original provider/host behavior and the prior
candidate are preserved; this is a software build candidate, not a rollout.
