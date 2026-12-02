# Frontier local-audio experiment

November 2, 2026. Controlled local speech capture is verified using stock firmware
on Frontier D / revision 4, previously identified as firmware 1.0.12. The shorter
sample was confirmed by the owner. This is not a daily-use or custom-firmware release.

This page preserves the initial, unmodified-collector experiment. The later
[composition](COMPOSITION.md) adds a separate debug bridge patch, local ASR/search,
captions and reviewed exports; see [the current test guide](TESTING.md).

## Build and provenance

Reused [Release the Bee](https://github.com/pablo-collantes/Release-the-Bee) at
`2cf054485c2b59e735cf82bb79ca6b54ee65047a`, unmodified, in an ignored local worktree.
This repository retains the project's MIT license and attribution.

```sh
git clone --filter=blob:none --no-checkout https://github.com/pablo-collantes/Release-the-Bee.git private/worktrees/rtb
git -C private/worktrees/rtb checkout --detach 2cf054485c2b59e735cf82bb79ca6b54ee65047a
cd private/worktrees/rtb/android
# Set JAVA_HOME to an existing JDK 17–21 and ANDROID_HOME to your SDK.
./gradlew --no-daemon testDebugUnitTest assembleDebug
```

Observed build: JDK 21, compile/target SDK 35, minimum SDK 33, Gradle 8.11.1,
Android Gradle Plugin 8.7.3, Kotlin 2.1.0. **87 unit tests passed**, zero failures,
errors or skips. Built and installed debug package
`io.github.pablocollantes.releasethebee`, version **0.4.3 / code 7**, on the existing
USB-authorized Pixel 10 / Android 17. Successful installation is not an audio test.

The local debug APK is 4,146,612 bytes, SHA-256
`ab23d1a5ef6f8561a3314f679f1bbd79551b3680001d05106f2943de0da1bc8f`.
This is the observed artifact, not a byte-reproducibility promise: debug signing
keys and build environments differ. The APK is not distributed by this repository.

## Deliberate test profile

Source inspection found two defaults that need attention before first connection:
`rtbRecording` defaults true, and `warmMute` defaults true. Warm mute uses software-VAD
sleep to keep the microphone running while software-muted. The app offers an option
to disable it. This experiment explicitly selects:

| Setting | Test value | Purpose |
|---|---|---|
| `rtb_recording` | false | Connect muted; recording requires a deliberate action |
| `warm_mute` | false | Use state 0 for mute rather than software-VAD sleep |
| `record_on_phone` | true | Save the AAC session on this phone |
| `sink_kind` | NONE | No WebSocket/TCP receiver configured |
| `service_enabled` | false before setup | No background start during preparation |
| `double_press`, `hold` | NOTHING | Keep the first experiment to simple recording/mute |
| `feedback_blink` | false | Avoid state changes for LED feedback |

These values were configured on the fresh debug installation while it was stopped.
Any existing preferences should be preserved before changing a previously used
installation. The UI's Start action sets `service_enabled=true`; starting the
unexported service through the debug app's own UID does not itself set that flag.
Stop explicitly and verify the flag after the test so reconnect-on-reboot stays off.

The official Bee app is force-stopped to release its GATT connection, without
removing the existing phone bond. No factory reset or new Mac bond is needed.

The unmodified collector's repeated scan did not find the device in this session.
Reused the peer address from the first-pairing connection event, tied to the token's
connection and cross-checked against the visible suffix of the phone's existing
Bee bond. The peer uses a static random address. It was stored only in private app
preferences; no address is published here. A direct connection then succeeded and
reported **“RTB muted; its button starts recording.”** Zero AAC files/bytes existed
before the deliberate sample.

The discovery failure's exact cause remains unproven. Target advertisements in the
original first-pairing capture included manufacturer **0xBEEF**, 16-bit service
**0xD5C4**, and a name in some reports. Do not claim that a missing name alone caused
the later scan failure. No upstream source change was needed for the direct bond
connection.

## Key handling and permissions

The captured full token is imported at runtime through **Settings → RTB key →
Import file…**, using a temporary local file. The owner handles this screen. No
token is pasted into a command line, log, source file, screenshot or public issue.
Remove the temporary phone import file after successful import. Preserve the
original private capture/store until reconnect compatibility is established.

Runtime import completed: the encrypted token entry was verified without printing
it, then both the temporary phone import file and its derived Mac copy were removed.
The original private store/capture remains intact.

The app stores the token using AES-256-GCM under an Android Keystore key and declares
`allowBackup=false`. This was confirmed from source and the built manifest; it is
not a separate security audit.

| Declared capability | Use and test scope |
|---|---|
| Bluetooth scan/connect | Find and connect to the owner's Bee; granted for this test |
| Internet | Optional receiver/playback transport; no destination configured in this profile |
| Foreground service / connected-device service | Maintain the explicit BLE session |
| Wake lock | Keep an active recording session working |
| Notifications | Connection controls; optional in upstream permission logic |
| Boot completed | Optional restart of an enabled service; stop after the experiment |
| Ignore battery optimizations | Optional daily-use setting; not granted for this short test |
| Vibration | Command feedback |
| Exact alarm | Upstream reminders; not used in this test |

The app does not request the phone microphone or location permission. The debug
build contains an ADB control receiver guarded by Android's DUMP permission; it is
not an unrestricted public app interface. No firmware upload implementation is used.

## Acceptance checks

1. Confirm the imported key is stored without displaying it. Remove the temporary
   phone import file.
2. Connect with the muted-start profile. Confirm no recording file grows while muted.
3. Record a short, deliberately chosen sample and stop it. Keep the audio private.
4. Pull only that session into ignored `private/captures/`. Inspect ADTS framing,
   sample rate/channel count and duration, then decode with an actual AAC decoder.
   A header sync alone does not prove correct decryption.
5. Have the owner verify the expected speech. Test physical mute and reconnects
   separately before claiming daily-use compatibility.
6. Stop the companion, verify service restart is disabled, and leave Bee muted.

On macOS, the existing `afconvert` utility can decode AAC to WAV for validation
without installing an ASR model or starting inference. The pinned FreeBee
`AdtsReassembler(skip_frames=0)` can independently inspect complete AAC frames.
Publish technical metrics and results, never the audio or its transcript.

```sh
uv run --locked --project upstream/beefree/mac python tools/inspect_aac.py private/captures/test.aac
afconvert -f WAVE -d LEI16 private/captures/test.aac private/captures/test.wav
```

The inspection tool deliberately reports `codec_decode_verified=false` and
`speech_verified=false`: structure alone cannot establish either. Native decoder
success and owner listening are separate evidence, recorded below.

## Actual sample results

After the owner used Bee's physical button to record and mute, two new AAC sessions
were present on the phone. Pulled only those sessions into the ignored private
workspace. No audio, transcript or per-device identifiers are committed.

| Check | Session 1 | Session 2 |
|---|---:|---:|
| Raw AAC bytes | 243,536 | 22,095 |
| Complete ADTS frames | 991 | 85 |
| Format | AAC-LC, 16 kHz, mono | AAC-LC, 16 kHz, mono |
| Duration of complete frames | 63.424 s | 5.440 s |
| Discarded bytes during resync | 0 | 0 |
| Partial final frame | 44 of 62 bytes | 170 of 252 bytes |
| macOS native AAC decode | succeeded | succeeded |
| Decoded PCM frames | 1,014,784 | 87,040 |
| Owner listening | not separately reviewed | expected test speech confirmed |

Both WAV outputs are 16-bit mono at 16 kHz. The raw files are decodable but are not
complete ADTS streams: each stops partway through its final frame. The native
decoder produced the complete-frame durations above. The collector writes decrypted
notification chunks directly; packet boundaries can split AAC frames. This explains
how a stop can leave a fragment, but the exact stop/queue timing was not traced.
No claim of lossless capture or measured packet loss is made.

This verifies the captured legitimate audio key/session path on the tested Frontier,
using the same bonded Pixel and stock firmware. The official Bee app was stopped,
the collector had no network destination, and no ASR or LLM service ran.

## Mute, reconnect and final state

With the owner reporting Bee muted again, both file sizes stayed unchanged across
a five-second observation. The remembered recording state was false and warm mute
was false. This confirms file capture stopped; microphone electrical power was not
measured.

Stopped the collector gracefully, terminated its process and restarted it using
the saved existing bond and encrypted key. It connected and reported muted again;
sample sizes did not change. This verifies **muted reconnection**, not a second
audio recording with a fresh connection nonce.

Ended the controlled test with a graceful Stop. Final preferences:
`rtb_recording=false`, `warm_mute=false`, `service_enabled=false`. The collector is
installed/configured but stopped. Full HCI logging remains disabled. No firmware
upload, erase, reset or factory reset occurred.
