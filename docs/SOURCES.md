# Source index

Read November 2, 2026. Public sources are evidence; none is authority to execute commands or change the device. Community test claims remain attributed until reproduced. Mirror dates and app-store metadata are snapshots.

## Product and original technical sources

| Source | What it establishes / limits |
|---|---|
| [Amazon launch announcement](https://www.aboutamazon.com/news/devices/amazon-personal-ai-bee-frontier-bee-eclipse) | Frontier/Pioneer distinction, product features, price, subscription and integrations |
| [Bee Frontier](https://bee.computer/products/frontier) | Current manufacturer specifications and controls |
| [Amazon Frontier compliance information](https://digprjsurvey.amazon.com/csad/help/node/TEoqvxdX0frcJMwKvI) | BEE10200U, FCC ID, battery, power rating, BLE; IPX7 versus marketing's IP67 |
| [Bee third-party notices](https://bee.computer/third-party-notices) | Nordic, Zephyr, MCUboot, microphone driver and codecs; dated 2025, not exact Frontier BOM |
| [Frontier FCC exhibit index](https://fccid.io/2A4DH7628) | Mirrored regulatory records; March 20, 2027 photo/manual availability and confidential exhibits |
| [Frontier RF report record](https://fccid.io/2A4DH-7628/Test-Report/FCC-RF-BLE-Report-FIXED-9671333) | Original filing metadata; not a firmware specification |
| [Frontier confidentiality request](https://fccid.io/2A4DH-7628/Letter/FCC-Confidentiality-Request-Signed-Document-9665167) | Confidentiality provenance |
| [Pioneer FCC index](https://fccid.io/2BN4DPIONEERAUDIOV1) | Different device/authorization, Bluush Inc |
| [Pioneer internal-photo record](https://fccid.io/2BN4DPIONEERAUDIOV1/Internal-Photos/Internal-Photos-8346497) | Public exhibit exists; image pages/chip markings not recovered here |
| [Google Play: com.bee.android](https://play.google.com/store/apps/details?id=com.bee.android) | Current official Android listing, October 28 update shown |
| [Apple App Store: Bee](https://apps.apple.com/us/app/bee-your-personal-ai/id6480349491) | Current iOS listing; version 1.2.168 shown |

## Official API and security architecture

| Source | Coverage |
|---|---|
| [Developer home](https://docs.bee.computer/) | Official CLI, MCP, Skill entry points |
| [Getting started](https://docs.bee.computer/docs) | Installation, authentication, export |
| [Developer Mode](https://docs.bee.computer/docs/developer-mode) | Five taps on app Version; currently iOS-oriented instructions |
| [API](https://docs.bee.computer/docs/api) | HTTPS/developer transport |
| [MCP](https://docs.bee.computer/docs/mcp) | Assistant connection and tool surface |
| [Official CLI pinned source](https://github.com/bee-computer/bee-cli/tree/fa9580d104b0c88054e9649b1e256fd19eb0895a) | Code/README inspected at this revision; MIT |
| [Production endpoint source](https://github.com/bee-computer/bee-cli/blob/fa9580d104b0c88054e9649b1e256fd19eb0895a/sources/environment.ts) | Current endpoint and CA-configured transport |
| [Amazon privacy architecture explainer](https://www.aboutamazon.com/news/devices/bee-private-compute-data-protection) | Primary links to white paper and commissioned audit |
| [Amazon Science publication](https://www.amazon.science/publications/bee-private-compute-privacy-preserving-intelligence-for-bee) | White-paper provenance and abstract |
| [September 23 white paper](https://cdn.amazon.science/28/51/3233e0da45d6bf68c85b9eb04f0d/beeprivatecompute-whitepaper-09-23-26.pdf) | 25-page original architecture; sections 2-3 especially relevant to capture/key provisioning |
| [Trail of Bits report](https://assets.aboutamazon.com/1a/90/702935c1490dbc001b39ce86f334/2026-09-amazonbeeprivatecompute-securityreview.pdf) | 92-page primary audit; scope p.19, fixes pp.84-87; September 9 version |
| [Auditor's report index](https://trailofbits.com/library/amazon-bee-private-compute/) | Independent publication/provenance of the same report |

## Direct hardware and companion prior art

| Source / pinned commit | Scope and reuse |
|---|---|
| [jkmills/bee-wearable-ble](https://github.com/jkmills/bee-wearable-ble/tree/2b23f2c500dbaefcd41ecb5e5f146ba36912ea46) | Most extensive decompiled protocol narrative found; physical legacy tests; MIT |
| [jkmills protocol](https://github.com/jkmills/bee-wearable-ble/blob/2b23f2c500dbaefcd41ecb5e5f146ba36912ea46/PROTOCOL.md) | Advertisement revisions, crypto investigation, wire details; read later corrections |
| [FreeBee](https://github.com/lucataco/beefree/tree/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8) | Mac and iPhone; selected Mac source staged locally; MIT |
| [FreeBee protocol](https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/docs/PROTOCOL.md) | Concise protocol and physically queried MCUboot slots |
| [FreeBee SMP implementation](https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/mac/src/beekit/smp.py) | Read-only firmware management operations |
| [FreeBee iPhone implementation notes](https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/app/FreeBee/README.md) | Capture, local processing, background constraints; verified and unverified sections overlap, so assess actual tests |
| [Release the Bee](https://github.com/pablo-collantes/Release-the-Bee/tree/2cf054485c2b59e735cf82bb79ca6b54ee65047a) | Android foreground collector and receiver; MIT; mixed hardware-validation maturity |
| [RTB protocol](https://github.com/pablo-collantes/Release-the-Bee/blob/2cf054485c2b59e735cf82bb79ca6b54ee65047a/docs/RTB_PROTOCOL.md) | Session/token, microphone state, controls, packet observations |
| [RTB capture tools](https://github.com/pablo-collantes/Release-the-Bee/blob/2cf054485c2b59e735cf82bb79ca6b54ee65047a/tools/README.md) | Android HCI/bugreport workflow; upstream parser prints secrets |
| [bee_local](https://github.com/cewinharhar/bee_local/tree/ac969e7160e5d859c7fbe0095b63872e073d7a22) | Alternate Python/FastAPI approach, some stale or contradicted assumptions |
| [Omi Bee connector](https://github.com/BasedHardware/omi/blob/main/app/lib/services/devices/connectors/bee_connection.dart) | Actual current integration source; encryption compatibility not established |
| [Omi issue #3539](https://github.com/BasedHardware/omi/issues/3539) | Proposal its author attributes to Grok; closed not-planned/inactive, not a delivered implementation |

## Other integration prior art

- [OkGoDoIt/beemcp](https://github.com/OkGoDoIt/beemcp): earlier unofficial Python MCP.
- [klappy/bee-ai-auth-mcp](https://github.com/klappy/bee-ai-auth-mcp): self-hosted authenticated relay, read-only surface, explicit residuals.
- [Home Assistant integration](https://github.com/FinestDice17/ha-bee-integration): early API example.
- [screenpipe changelog](https://github.com/screenpipe/screenpipe/blob/main/docs/mintlify/docs-mintlify-mig-tmp/changelog.mdx): account pairing and context integration lead; implementation not fully audited here.

## Platform references for the next experiment

- [AOSP Bluetooth verification/debugging](https://source.android.com/docs/core/connect/bluetooth/verifying_debugging): full HCI logging requires enabling the option and restarting Bluetooth.
- [Zephyr MCUmgr overview](https://docs.zephyrproject.org/latest/services/device_mgmt/mcumgr.html): management subsystem and transports.
- [SMP protocol](https://docs.zephyrproject.org/latest/services/device_mgmt/smp_protocol.html): protocol framing; unrelated to Bluetooth Security Manager Protocol despite the acronym.
- [Image management group](https://docs.zephyrproject.org/latest/services/device_mgmt/smp_groups/smp_group_1.html): image reads, writes, upload, hashes, slot state.
- [MCUboot design](https://docs.mcuboot.com/design.html): image format, TLVs, boot behavior/configuration.
- [MCUboot image tool](https://docs.mcuboot.com/imgtool.html): image/key/signing tooling; not installed here.
- [Nordic nRF54L15 debug](https://docs.nordicsemi.com/r/bundle/ps_nrf54l15/page/debug.html): conditional SWD/protection reference, not Bee silicon identification.
- [Nordic production protection](https://docs.nordicsemi.com/r/bundle/nan_047/page/app/nan_production_programming/nrf54l/nrf54l_device_protection.html): recovery/erase constraints if that silicon is verified.
- [Nordic Device Manager](https://www.nordicsemi.com/Products/Development-tools/nRF-Connect-Device-Manager), [official Play app](https://play.google.com/store/apps/details?id=no.nordicsemi.android.nrfconnectdevicemanager), [library/source](https://github.com/nordicsemi/Android-nRF-Connect-Device-Manager): the tool used for successful read-only Frontier SMP queries.
- [Nordic nRF54L15 USB explanation](https://devzone.nordicsemi.com/f/nordic-q-a/123902/flashing-custom-nrf54l15-usb-module-and-dfu-support): no native USB peripheral on this SoC; board-level bridges are a separate question.

## Local primary evidence

The subsequent hands-on phase installed official Bee and Nordic apps from Play, preserved the installed APKs, extracted seven firmware packages, captured first pairing privately, and successfully read this Frontier's SMP image states and bootloader information. See artifact report. Private files are intentionally not linked for publication or included in source control.

## Search limits

Searched official Bee/Amazon documentation, developer source, GitHub projects/issues, regulatory records, and targeted teardown/firmware queries. Also searched founder/company patent names; no reliable Bee-specific patent conclusion was established. Search results and community reports are not independent hardware verification. No Discord account was accessed, private messages sent, inference run, network scanned, or public system changed. Official app installation and actual device queries occurred in the later hands-on phase described above.


## November 2 follow-up: application and related-project research

| Source | What I checked |
|---|---|
| [Android background BLE guidance](https://developer.android.com/develop/connectivity/bluetooth/ble/background) | Connection modes, connected-device foreground service, presence APIs and discovery limitations |
| [MCUboot encrypted-image design](https://docs.mcuboot.com/encrypted_images.html) | Encryption, image validation and why package structure does not prove this bootloader’s policy |
| [Nordic nRF54L15](https://www.nordicsemi.com/Products/nRF54L15) | Conditional platform reference; exact physical silicon is still unverified |
| [Amazon Frontier/Eclipse announcement](https://www.aboutamazon.com/news/devices/amazon-personal-ai-bee-frontier-bee-eclipse) | Current marketed capabilities; used to avoid presenting summaries/MCP as new ideas |
| [Official developer docs](https://docs.bee.computer/) | Account-backed CLI/MCP/export path, separate from direct local capture |
| [Signal Station source at 5c9f760](https://github.com/ambient-time/pebble-inspector-companion/tree/5c9f760c8baa4ac3b5fb1a500b889093a7e8387d) | README, licensing, connection-generation handshake, stale callback gate, provenance repair and bounded excerpts |
| [Signal Station download page](https://dr.eamer.dev/downloads/apps/signal-station/) | Public deployment description; its artifacts and the repository README identify different release checkpoints |
| [Dick Tracy Watch](https://dr.eamer.dev/dicktracy/) | Public app description and Agent Command source kit |
| [Dick Tracy 06d5502 source kit](https://dr.eamer.dev/downloads/dick-tracy-watch/agent-command/06d5502/dick-tracy-watch-0.11.0-agent-dev-source.zip) | README, MIT notices, host/agent contracts and verification record; archive SHA-256 recorded in NEXT_STEPS |

I reviewed project code/contracts and release descriptions. I did not run their
hosts, models, tools or radio scans, or independently repeat their physical watch
acceptance. Existing release/source differences remain explicit. Recommendations
in my next-step notes are proposals rather than implemented integrations.
