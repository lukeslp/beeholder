# Android first-pairing procedure

Prepared and executed November 2, 2026. The official app was absent at the start; first pairing on the USB-connected Pixel 10 / Android 17 succeeded. One complete signed token is stored privately. Device identity is Frontier D / revision 4, firmware 1.0.12. Full bugreports were reduced to hash-verified HCI files and removed. No local audio experiment or firmware write was performed during that phase. Local Android speech capture was subsequently verified; see [capture results](ANDROID_CAPTURE.md). See actual evidence and handoff for the current state. The procedure below remains a reference, not a request to repeat pairing.

## Why capture first

Existing local companion projects need the legitimate signed key material the official app sends during provisioning. Capture before normal use so we can inspect the actual shipping protocol and update offer. Never paste a token, raw HCI log, bugreport, or captured conversation into chat or version control.

The procedure is grounded in [AOSP Bluetooth debugging](https://source.android.com/docs/core/connect/bluetooth/verifying_debugging), [FreeBee's framed HCI parser](https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/mac/src/beekit/hcilog.py), and [RTB capture instructions](https://github.com/pablo-collantes/Release-the-Bee/blob/2cf054485c2b59e735cf82bb79ca6b54ee65047a/tools/README.md). Vendor/model Android menus and log paths vary.

## 1. Establish the physical phone connection

Connect the Android phone to the development computer using a known data-capable USB cable, preferably directly. Unlock it. Enable Developer options and USB debugging; accept the phone's authorization prompt for this Mac. Use the normal USB data/file-transfer mode if the device requires selecting one.

Android emulators are also attached to this Mac's ADB; their count changed during the session. Do not issue a bare `adb shell` or accidentally install into an emulator. `adb -d` selects the single USB hardware phone; if there are multiple physical devices, use `adb -s <serial>` internally and keep that identifier private.

```sh
adb -d get-state
adb -d shell getprop ro.product.model
adb -d shell getprop ro.build.version.release
```

If the physical phone does not appear in USB descriptors at all, USB debugging is not the only issue: verify the host selected by the hub/KVM, cable data capability, port, and phone's USB mode.

## 2. Prepare a short, intentional log

Enable **Bluetooth HCI snoop log** in Android Developer options using its actual UI toggle. Some builds offer disabled/filtered/full choices; select the full/enabled option for this controlled capture. Restart Bluetooth for logging to take effect. The ordinary always-on diagnostic buffer may omit the personal payloads needed here. [AOSP procedure](https://source.android.com/docs/core/connect/bluetooth/verifying_debugging)

Use the current official [Bee AI app (`com.bee.android`)](https://play.google.com/store/apps/details?id=com.bee.android), rather than an unverified repackaged APK. Before pairing, record its installed version and pull the APK/splits for local static analysis if desired:

```sh
adb -d shell pm path com.bee.android
adb -d shell dumpsys package com.bee.android
```

Filter these outputs locally for version and package information; do not publish a full phone diagnostic dump. A normal app install is distinct from accepting a wearable firmware update.

## 3. Observe first provisioning

Record the Bee's shipping version by read-only BLE if available, then release the Mac connection before phone pairing. Use only one central at a time. Keep HCI logging active throughout the official pairing. Speak a short, deliberately chosen test phrase after explicitly enabling capture.

Do not reset an untouched Bee just because an older guide says to press its button five times. If it is already advertising in initial setup, use that state. Five hardware presses can clear sealing/pairing on tested firmware, while five taps on the app's Version row enable developer API access; these are different operations.

Record any firmware-update offer, version, and whether it is optional. Preserve the shipping identity before accepting. If the app requires an update, keep the log and stop at that decision so the original state and recovery implications can be assessed.

Do not dump onboarding UI directly. Use `tools/phone_ui_state.py`, which suppresses entire recovery/login/credential screens and removes its temporary phone XML. Let the owner handle those screens privately.

## 4. Pull and import locally

Create a private destination and fetch the bugreport promptly:

```sh
cd amazon-bee
mkdir -p private
chmod 700 private
umask 077
adb -d bugreport private/first-pairing.zip

upstream/beefree/mac/.venv/bin/python tools/import_pairing.py private/first-pairing.zip
```

The local bridge processes matching BTSnoop ZIP members in memory without extracting paths, reassembles the ATT write using the pinned upstream parser, and accepts exactly one distinct complete token. It saves `private/beekit-secrets.json` at mode 0600 and prints only a fingerprint. It does not contact Bee or Bluetooth.

If no token is found, preserve the capture. The phone may omit full logs, use a different container, fragment the exchange differently, or have changed provisioning protocol. A parser miss does not prove that no key exchange occurred. If multiple tokens are found, narrow the capture before importing rather than choosing an arbitrary device.

RTB's upstream extraction CLI prints the complete token and AES key. It is useful source code but should not be run verbatim through chat-visible terminal output. The local bridge exists to avoid that disclosure.

The snapshot's `beekit import-key` accepts raw BTSnoop/PacketLogger and some iPhone archives, but not Android bugreport ZIP directly. Use this project's bridge for the ZIP.

## 5. Validate a local session separately

Once the actual Frontier protocol is confirmed and the phone releases BLE, the staged Mac client can use this private store:

```sh
cd amazon-bee
BEEKIT_SECRETS="$PWD/private/beekit-secrets.json" \
  uv run --locked --project upstream/beefree/mac beekit --address '<BEE_UUID>' \
  audio --seconds 15 --out-dir private/captures
```

This is an audio experiment and may install the captured token into the session. It was not run during preparation. The command does not request `--unmute`; use the device button intentionally. Confirm a playable AAC file and the expected phrase before interpreting the capture as success. Reconnection/session nonce changes, packet loss, physical mute, and app background behavior require separate hardware checks.

For Android daily use, evaluate RTB's collector against this unit instead of creating another collector from scratch. Its README explicitly labels some recent features and end-to-end hardware testing as incomplete.

Disable HCI logging after the controlled capture. Keep the original raw capture restricted while it is needed for firmware/protocol analysis, then delete it deliberately when the useful evidence and private key custody have been verified. Bugreports can contain unrelated phone information, so this project reports only redacted technical observations.
