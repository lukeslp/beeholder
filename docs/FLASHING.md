# Firmware and flashing investigation

November 2, 2026. No firmware write has been performed. The current objective is to establish the transport, exact target, image format, trust policy, and recovery path.

**Hands-on result:** standard BLE SMP reads work on the tested **Frontier D / revision 4**. Nordic Device Manager 3.5.0-alpha01, on the same bonded Pixel as the official Bee app, reports MCUboot, **Swap Without Scratch (3)**, buffers **4 × 2,475 bytes**, active/confirmed slot 0 at **1.0.12**, and bootable inactive slot 1 at **1.0.11**. Both hashes were retained privately. These are image-state records, not firmware backups. Seven signed app-bundled images were recovered, but neither installed version is bundled. See artifact report.

## What is established

- Bee's notices list Nordic components, Zephyr, and MCUboot. Their 2025 date means they are family-level evidence. [Official notices](https://bee.computer/third-party-notices)
- FreeBee's author reports a physical legacy Bee running 0.6.1 with MCUboot, slot 0 active/confirmed at 0.6.1, and a bootable slot 1 containing 0.5.0. Its read-only management queries work on that unit. **These are not this device's slot contents.** [Pinned protocol](https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/docs/PROTOCOL.md)
- The observed management UUIDs match MCUmgr/SMP. Standard SMP uses an eight-byte header plus CBOR. Image-state read is group 1 / command 0 with operation 0. Upload and changing image state use write operation 2. [Zephyr SMP](https://docs.zephyrproject.org/latest/services/device_mgmt/smp_protocol.html), [image-management specification](https://docs.zephyrproject.org/latest/services/device_mgmt/smp_groups/smp_group_1.html)

The hands-on SMP response and installed app's updater establish **phone -> BLE MCUmgr -> MCUboot-managed application image** as the update architecture on this Frontier. No upload was performed. Signature enforcement, downgrade policy, and recovery remain unverified.

## Four different meanings of "flash"

| Route | Required evidence | Current state |
|---|---|---|
| Official app OTA | Exact hardware, offered version, downloaded image, transfer trace | App bytecode and bundled images inspected; updater erases secondary slot and uses TEST_AND_CONFIRM; no update started |
| Mac/Linux BLE OTA | Verified SMP transport, compatible image, permitted trust/signature policy | Standard SMP verified from Android; Mac discovery has not found this unit; custom image acceptance unknown |
| USB bootloader | Enumerated USB interface, documented entry sequence, target image format | No Bee USB interface observed; standard USB-C charging alone is insufficient |
| SWD/debug programming | Actual MCU, pads/pinout, voltage, debug protection status, restore image | No verified Frontier pinout or debug access |

An exposed updater is not an unsigned-code loader. Upload completion, boot acceptance, and successful application operation are three separate results. Nor is a second reported slot a copy of the bootloader, provisioning, calibration, or every configuration region.

The bundled Frontier images target nRF54L15. Nordic explicitly states that this chip has **no USB peripheral interface**; USB DFU requires an additional bridge/debugger or another board-specific arrangement. This strengthens the BLE route without proving Bee's connector wiring. No bespoke Bee data cable was found. [Nordic engineering answer](https://devzone.nordicsemi.com/f/nordic-q-a/123902/flashing-custom-nrf54l15-usb-module-and-dfu-support)

## First: identify and read, before pairing with the phone

Record the regulatory model on the box/device, and the physical state. Do not factory-reset just to make discovery easy; five button presses may clear sealing on some firmware.

When a narrowly targeted Bee discovery is appropriate, the existing toolkit can identify manufacturer data and the Mac's CoreBluetooth UUID. Do not use a neighboring Bee by name alone. A first connection can create a Bluetooth bond and affect which phone/Mac can reconnect, even though the application commands below only query information.

```sh
cd amazon-bee

# Historical preparation command; subsequent Mac discovery did not find this Bee.
uv run --locked --project upstream/beefree/mac beekit scan --seconds 8

# Replace with the observed CoreBluetooth UUID. Does not upload/test/confirm/reset an image.
uv run --locked --project upstream/beefree/mac beekit --address '<BEE_UUID>' fw --json
```

Save responses privately. Query firmware version, GATT service UUIDs/properties, SMP image states/hashes, bootloader info, buffer sizes, and error results. `fw` queries firmware, image state, bootloader, management parameters, and app info. It does not dump firmware contents. Some unsupported queries may return an error while others succeed.

The successful hands-on alternative was official [nRF Connect Device Manager](https://www.nordicsemi.com/Products/Development-tools/nRF-Connect-Device-Manager) on Android, using **Saved → Bee → Image → Advanced → Images → Read**. Force-stop Bee's app first to release its GATT connection. The Image screen also exposes Test, Confirm, Erase, Upload, and Reset controls; none was invoked. The connection became encrypted using the existing bond, without a factory reset or a new Mac bond. Merely opening a saved device showed DISCONNECTED until a read triggered connection.

The staged `smp.py` contains only SMP read operation 0; it has no upload, erase, test, confirm, or reset implementation. The broader toolkit **does** have `set` and `audio` commands that change application state. `info` also misdecodes Frontier battery data as legacy percentage; avoid relying on it until that decoder is adapted.

## Second: recover the exact official update artifact

Prepare Android Bluetooth logging **before the first pairing**. Keep logs running through any offered update flow, but do not accept a required update merely to get past onboarding before recording the shipping version and assessing preservation. If the app blocks all further work until updating, preserve the prompt and its context first.

Inspect the official APK obtained from the owner-installed app, preserving its package version and SHA-256. Pull all APK paths returned by `pm path com.bee.android`; Android may use split APKs. Look for updater classes, Nordic MCUmgr packages, image selection rules, board identifiers, asset images, download endpoints, manifests, signature checks, and version/rollback comparisons. jkmills' analysis used `com.bee.android` v1.0.3 / versionCode 79; it is a lead, not proof that today's app matches.

Search terms for static inspection: `mcumgr`, `smp`, `mcuboot`, `FirmwareUpgrade`, `firmware`, `image`, `dfu`, `frontier`, `hardwareRevision`, and the SMP UUIDs. Match returned code to actual traffic before acting on inferred control flow.

If the updater uses standard SMP upload, the signed image bytes can potentially be reconstructed from captured upload requests by their `off` and `data` fields. Reassemble HCI ACL and L2CAP fragments first; attribute handles must be mapped to the SMP characteristic from service discovery. Verify length, offsets, duplicate chunks, and the upload checksum. This is an investigation method, not an extraction already completed.

An HCI snoop capture is on the phone side of controller/link encryption. That makes it useful for seeing ATT payloads, but application-encrypted update payloads can still remain encrypted. HTTPS packet capture without app cooperation may also be insufficient because of certificate pinning or attestation. Prefer actual app assets/download results and the host-side BLE trace; do not disable unrelated transport checks.

## Third: inspect the image offline

MCUboot images commonly start with little-endian magic `0x96f3b83d`, a header with image size/version/flags, and protected/unprotected TLV records. TLVs can carry hashes, signing information, encryption information, dependencies, and security counters. A package may wrap or concatenate images, so absence of magic at file offset zero does not disprove MCUboot. [MCUboot image format](https://docs.mcuboot.com/design.html#image-format)

Record file SHA-256, size, full version/build, board/revision references, partition assumptions, key hashes/signature type, encryption flags, and any counter/dependency fields. The SMP image hash can differ from the SHA-256 of the whole package because it may cover only the image header/body. [Zephyr image-state fields](https://docs.zephyrproject.org/latest/services/device_mgmt/smp_groups/smp_group_1.html)

Signature presence proves that the artifact is signed; it does not alone prove that the deployed bootloader enforces signatures. Conversely, an accessible upload service does not prove that enforcement is absent. Establish the bootloader policy with source/build artifacts, a readable bootloader/configuration, or a carefully controlled recovery-backed experiment on the exact hardware.

Do not infer bootloader signing from the audio token's 80-byte trailer. These are separate trust paths.

## Fourth: determine recovery before any write

Needed: exact original image(s), whether the bootloader is recoverable independently, which partitions include keys/calibration, whether a trial image can revert, and how to recover a non-advertising device. Test/confirm/revert behavior varies with MCUboot configuration; the generic two-slot flow is not a guarantee about Bee.

If actual silicon is nRF54L15, Nordic documents SWD plus APPROTECT, SECUREAPPROTECT, and ERASEPROTECT. Debug recovery can erase nonvolatile contents and may be blocked by erase protection. This is a conditional platform concern, **not a protection status observed on Bee**. Do not run `recover`, `eraseall`, or automatic debugger unlock routines while trying to preserve a factory image. [Nordic debug documentation](https://docs.nordicsemi.com/r/bundle/ps_nrf54l15/page/debug.html), [device protection](https://docs.nordicsemi.com/r/bundle/nan_047/page/app/nan_production_programming/nrf54l/nrf54l_device_protection.html)

Factory firmware alone may not restore device-specific provisioning after a full erase. A paired token is not a complete backup. Opening the unit and locating SWD is a later hardware project; no pinout or probe purchase is justified from the current evidence alone.

## Decision rule

Use the existing firmware if it exposes enough capture, VAD, button, bitrate, and power behavior for the chosen application. Pursue custom firmware after a concrete missing feature justifies it and the exact board, trust policy, build configuration, and recovery route are known. No public Frontier custom-firmware binary or validated end-to-end flash recipe was located in this pass.
