# Synthetic native collector status fixture

This small Android app compiles the current patched `Ui.kt`, `BatteryView.kt` and
`CollectorStatusCard.kt` directly. Its own manifest has no permissions or background
components. It never loads FreeBee's production Application or Activities. Test
messages are authored synthetic text; the Settings callback only increments a
local counter. There is no collector, BLE, recording, credential, library, model
or network operation. It adds no production dependency.

Prepare the exact patched source, then use its cached Gradle wrapper:

```sh
python3 tools/build_android.py --verify-source
export JAVA_HOME=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
export ANDROID_HOME="$HOME/Library/Android/sdk"
private/worktrees/rtb/android/gradlew -p tools/collector-ui-fixture \
  --offline --no-daemon assembleDebug lintDebug
```

Create/start a dedicated AVD named `FreeBee_Compact_...` using an installed SDK
image and a reserved emulator port. Do not reuse another task's emulator. With
that emulator running, explicitly name its serial and a new evidence directory:

```sh
python3 tools/check_collector_ui.py --serial emulator-5590 \
  --output private/compact-ui-new-run
```

The driver checks the AVD and compiled manifest before installing only
`dev.lukesteuber.freebee.compactfixture`. It rejects physical-device serials,
permissions, Application overrides and background components. A per-run nonce and
compiled adaptation-patch digest reject stale result files/APKs. Existing evidence
directories are preserved. Never use `-d`, automatic serial selection or install
the real collector to run these checks.

The matrix measures/draws framework Views at 320/379/598 dp, fontScale 1/2,
light/dark and seven complete status strings. Android's native text layout detects
ellipsis, lost characters and ink overflow; trailing whitespace is excluded from
the line-width check. Worst-case metadata remains populated to stress the narrow
layout. It checks focusability, action naming and a single synthetic callback,
not keyboard traversal or spoken output. The enclosing Activity only reports
results; captures show the offscreen production component at its natural height.

The generated manifest is intentionally copied from `manifest.template` during
preBuild; ignored XML/build outputs stay out of the source archive. Rendered
components are QA evidence, never physical Flip or listing-readiness proof.


For the additional on-screen short-window journey, use the same build and serial
checks with a new output directory:

```sh
python3 tools/check_collector_ui.py --serial emulator-5590 --short-journey \
  --output private/compact-ui-short-new-run
```

This mode attaches the production status card in Home's actual ScrollView/page
arrangement. It allocates an embedded 320/379 × 240 logical-dp viewport at 160 dpi
with fontScale2; it does not resize the entire emulator display. Its independent
window excludes system bars and hides fixture title chrome. Real touch swipes
must move the ScrollView; real DPAD Up must return action focus and Enter must
increment the synthetic callback exactly once. The action is never programmatically
clicked or focused in this mode. Only the ScrollView receives initial focus.
Screenshots are unedited full emulator frames, and per-stage state plus source/APK
hashes remain in result.json. This is component-container evidence, not production
Home/Settings, physical Flip, camera-clear, fold or TalkBack acceptance.
