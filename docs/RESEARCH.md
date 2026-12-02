# Bee research dossier

I checked these sources on November 2, 2026. I’ve preserved the initial public-source assessment below and marked later hardware evidence separately. The current next-step plan incorporates the local prototype and related projects.

**Later hands-on evidence supersedes the relevant unknowns below:** first pairing of the tested unit reports firmware **1.0.12**, hardware revision **4 / Frontier D**. Read-only SMP succeeds: **MCUboot / Swap Without Scratch**, slot 0 active/confirmed **1.0.12**, slot 1 bootable/inactive **1.0.11**. A signed audio token was captured privately. Seven official bundled firmware packages were extracted from the installed Android app; nRF54L15 packages are signed/encrypted. Neither installed version is among them. Android's hidden Developer menu was also verified. **Local speech capture now works with the pinned Android collector:** two AAC sessions decoded natively and the owner confirmed the shorter sample. Muted reconnect also succeeded. See [capture results](ANDROID_CAPTURE.md) and device and artifact report for direct evidence and remaining limits. The rest of this document preserves the initial public-source assessment.

## Findings that change the approach

1. **There is existing code worth reusing.** FreeBee supplies a Mac client, iPhone app, protocol notes, and read-only firmware queries. Release the Bee supplies an Android collector and local receiver. jkmills supplies substantial BLE reverse engineering. Their strongest physical evidence is predominantly legacy/Pioneer hardware; a reference to Frontier in code is not a Frontier compatibility test.
2. **Firmware replacement is not a prerequisite for local audio.** Community projects report that a captured legitimate provisioning token permits local AAC capture with the stock firmware. Whether the tested Frontier firmware still permits exactly that flow remains open.
3. **The most promising firmware path is BLE MCUmgr/SMP to MCUboot.** FreeBee reports querying it on a physical legacy unit. Bee's own software notices independently list MCUboot, Zephyr, and Nordic components. Neither source establishes unsigned firmware acceptance on Frontier.
4. **First pairing is valuable evidence.** The app was not installed at the start. Set up logging before provisioning, and preserve the shipping firmware identity before considering an update.
5. **The official API is already useful.** It offers transcripts, search, exports, events, and MCP. It extends the vendor service; it does not replace the BLE receiver or make the original pipeline local.

Sources: [FreeBee protocol](https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/docs/PROTOCOL.md), [Release the Bee](https://github.com/pablo-collantes/Release-the-Bee/tree/2cf054485c2b59e735cf82bb79ca6b54ee65047a), [jkmills](https://github.com/jkmills/bee-wearable-ble/tree/2b23f2c500dbaefcd41ecb5e5f146ba36912ea46), [official notices](https://bee.computer/third-party-notices), [developer documentation](https://docs.bee.computer/).

## Product identity: Frontier matters

Amazon describes Frontier as the next generation after Pioneer, and Eclipse as a separate magnetic phone accessory. Frontier is sold for $74.99; it has two microphones, a button, an indicator, USB-C charging, a wristband/clip format, and an advertised seven-day battery. These are manufacturer specifications, not measurements here. [Amazon announcement](https://www.aboutamazon.com/news/devices/amazon-personal-ai-bee-frontier-bee-eclipse)

The Frontier product page advertises IP67, 40-plus languages, configurable silence timeout, single-press capture toggle, long-press voice note, and double-press bookmark. Its FAQ's 160-hour figure is approximate; it is not a continuous-streaming test result. [Frontier product page](https://bee.computer/products/frontier)

Amazon's compliance page identifies **BEE10200U**, **FCC ID 2A4DH-7628**, BLE connectivity, 5 V / 100 mA input, and a 3.85 V LIR1054 cell. That page says **IPX7**, whereas marketing says IP67; retain the discrepancy rather than silently resolving it. [Amazon compliance information](https://digprjsurvey.amazon.com/csad/help/node/TEoqvxdX0frcJMwKvI)

Pioneer's filing is **2BN4DPIONEERAUDIOV1**, applicant Bluush Inc. Do not use its board photographs, firmware image, or wiring as if they describe Frontier. [Pioneer filing](https://fccid.io/2BN4DPIONEERAUDIOV1)

The Frontier filing index lists internal/external photos and its manual for availability on **March 20, 2027**. Its schematic, BOM, block diagram, and operational description are marked confidential/metadata-only. This explains a major public evidence gap as of this investigation. The Pioneer internal-photo exhibit is already indexed, but the actual photo pages were not recovered in this pass; no chip marking or SWD pinout was read from them. These are mirrored FCC records, not a live FCC database verification. [Frontier exhibits](https://fccid.io/2A4DH7628), [Pioneer internal-photo record](https://fccid.io/2BN4DPIONEERAUDIOV1/Internal-Photos/Internal-Photos-8346497)

### Hardware confidence table

| Item | Evidence | Assessment for the tested unit |
|---|---|---|
| BLE audio/control peripheral | Official specification and several independent implementations | Strong product-level evidence; actual services not read yet |
| Nordic MCU family | Bee notices list Nordic SDK, SoftDevice Controller, MPSL, nRF HAL | Strong stack evidence; exact silicon unverified |
| nRF54L15 | Release the Bee's protocol document calls its hardware this | Community claim; not independently tied to the tested Frontier |
| Zephyr / MCUboot | Official third-party notices; MCUboot also returned by FreeBee's legacy device | Strong family-level evidence; Frontier build/configuration unknown |
| T5838 microphone | Official notices include a custom T5838 DMIC driver; RTB describes testing one | Strong lead; not a verified Frontier BOM |
| AAC / Opus | Both codecs appear in official notices and decoded protocol enums | Community captures establish AAC on tested units |
| USB data or USB bootloader | USB-C charging is documented | Unknown; connector shape proves neither data nor DFU |
| Offline audio storage | No verified Frontier storage interface or offline replay behavior found | Unknown; do not promise phone-free recording |
| Debug pads and protection | No Frontier board/pinout/protection read | Unknown |

The notices are dated September 2, 2025, so they establish the product family's stack rather than an exact 2026 Frontier build. [Bee notices](https://bee.computer/third-party-notices)

## How the system works

```mermaid
flowchart LR
    M[Microphones and button] --> F[Bee firmware: capture, encode, stream]
    F -->|BLE control and audio| P[Phone companion]
    P -->|Official path| C[Bee attested cloud processing]
    C --> D[Transcripts, summaries, tasks, memory]
    D --> A[Official CLI / API / MCP]
    F -.->|Alternate path reported on legacy Bee| L[Custom phone or Mac companion]
    L --> R[Local audio files and chosen transcription]
    R --> T[Search, notes, actions]
```

The official architecture uses phone-managed keys and attestation-gated AWS confidential VMs. Speech recognition and generative processing appear inside the remote processing boundary in the white paper. Product wording about on-device processing does not establish that the wearable itself performs full transcription or runs an LLM. The paper also describes provisioned device public keys and signed audio session material; it explicitly separates wearable signing keys from user-content keys. This is not evidence of the firmware-signing policy. [Bee Private Compute white paper, sections 2-3](https://cdn.amazon.science/28/51/3233e0da45d6bf68c85b9eb04f0d/beeprivatecompute-whitepaper-09-23-26.pdf)

For the tested community path, the phone is an audio transport and policy/UI controller. A custom companion can store the AAC stream, select transcription, interpret button events, and expose data to other tools. Firmware work becomes necessary only for behavior the existing firmware does not expose or cannot support.

## BLE protocol map

These values come from actual implementation and protocol notes, not an official device SDK. Frontier compatibility remains conditional. [Pinned jkmills protocol](https://github.com/jkmills/bee-wearable-ble/blob/2b23f2c500dbaefcd41ecb5e5f146ba36912ea46/PROTOCOL.md), [pinned FreeBee protocol](https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/docs/PROTOCOL.md)

| Purpose | UUID / format |
|---|---|
| Advertisement service | `0000d5c4-0000-1000-8000-00805f9b34fb` |
| Connected control service | `03d5d5c4-a86c-11ee-9d89-8f2089a49e7e` |
| Control characteristic | `05e1f93c-d8d0-5ed8-dd88-379e4c1a3e3e` |
| Audio characteristic | `b189a505-a86c-11ee-a5fb-8f2089a49e7e` |
| MCUmgr SMP service | `8d53dc1d-1db7-4cd3-868b-8a527460aa84` |
| MCUmgr SMP characteristic | `da2e7828-fbce-4e01-ae9e-261174997c48` |

The app analysis distinguishes manufacturer data `0xBEEE` (legacy) from `0xBEEF` (Frontier). Frontier's format contains an eight-byte device identifier plus a format byte, hardware revision, and bonded flag. Hardware revisions 3 and 4 are named Frontier C and D in the decompiled app. Those are software observations; they have not been read from the tested device.

Control messages begin with a **little-endian 16-bit opcode**. Commands are generally `0xC0nn`. Successful responses use `0x8000` plus the echoed request opcode; errors include `0x8001` through `0x8003`. Unsolicited events use `0xA0nn`.

| Query or action | Opcode | Initial investigation use |
|---|---|---|
| Firmware version | `0xC005` | Query shipping version; bytes are patch/minor/major, with optional extra fields |
| Device state / codec | `0xC00A` | Query |
| Device identifier | `0xC00E` | Query privately |
| Battery/charging | `0xC00F` | Preserve raw payload; Frontier differs from legacy |
| Secure identifier/sealed flag | `0xC01B` | Query privately |
| Set device state | `0xC006` | Changes capture/power state; exclude from initial inventory |
| Signed key/token installation | `0xC018` | Capture the official exchange before replay experiments |
| Session nonce | `0xC019` | Needed for audio, not a firmware-signing key |

The reported state enum is mute=0, recording=1, hardware-VAD sleep=2, power-off=3, software-VAD sleep=4. State changes and mute behavior depend on session setup on tested firmware. Do not equate a successful ACK with observed microphone behavior.

Legacy battery reports contain percentage and charge state. Decompiled Frontier handling uses millivolts and a third state byte. The staged Mac `info` command still uses the legacy decoder: a plausible-looking percentage there could be wrong.

### Audio provisioning and framing

Community implementations describe a 108-byte token: `SKV1` magic, device ID (8 bytes), AES key (16), and an opaque/signed trailer (80). A captured legitimate token opens the session; a 12-byte connection nonce and the packet sequence form the AES-CTR IV. Audio notifications begin with a four-byte big-endian sequence followed by ciphertext. Decrypted data is a continuous ADTS AAC stream, with AAC frames crossing BLE packet boundaries. Tested audio is 16 kHz mono. [FreeBee protocol](https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/docs/PROTOCOL.md)

FreeBee reports 45 seconds of Mac capture on legacy firmware 0.6.1: 366 notifications, 698 AAC frames, no lost packets, roughly 32 kbps. Its iPhone README reports a separate successful end-to-end capture and on-phone processing test. Those are authors' test reports, not reproduced here. [FreeBee iPhone README](https://github.com/lucataco/beefree/blob/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8/app/FreeBee/README.md)

Release the Bee reports 495-byte notifications and requests MTU 517. FreeBee reports actual macOS MTU 498. Treat packet sizes as observations, not universal constants. At 8 kbps, compressed audio is about 3.6 MB/hour; at 32 kbps, about 14.4 MB/hour, before container/storage overhead. These storage figures are calculations.

Key behavior has changed across accounts of the product. Legacy community work reports persistent captured tokens; the September white paper describes client-generated session material and backend signing. Therefore **one capture may be enough on tested old firmware, but perpetual compatibility on Frontier is not established**. There is no evidence here that the audio token is a bootloader signing key. Do not attempt to generate arbitrary replacement tokens based on the legacy shortcut claims.

## Prior art worth examining

| Project | What is reusable | Evidence and limits |
|---|---|---|
| [jkmills/bee-wearable-ble](https://github.com/jkmills/bee-wearable-ble/tree/2b23f2c500dbaefcd41ecb5e5f146ba36912ea46) | Python BLE controls, web UI, AES-CTR/AAC work, local speech processing | Detailed static analysis plus evolving physical tests on legacy hardware. Notes preserve superseded hypotheses; read the final resolutions. MIT. |
| [lucataco/beefree](https://github.com/lucataco/beefree/tree/c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8) | Mac client, iPhone companion, HCI parser, protocol tests, read-only SMP | Best starting point on this Mac. Legacy 0.6.1 physical evidence; Frontier decoding gaps. MIT. |
| [pablo-collantes/Release-the-Bee](https://github.com/pablo-collantes/Release-the-Bee/tree/2cf054485c2b59e735cf82bb79ca6b54ee65047a) | Kotlin Android foreground collector, token capture tools, local receiver and action pipeline | Strongest Android starting point found. README distinguishes working pieces from new/unverified end-to-end pieces. Hardware variant needs identification. MIT. |
| [cewinharhar/bee_local](https://github.com/cewinharhar/bee_local/tree/ac969e7160e5d859c7fbe0095b63872e073d7a22) | Alternate protocol docs, Python clients, FastAPI service | Useful cross-check; its blanket macOS-notification limitation conflicts with later successful captures. Its app-delisting statement is not current universal availability. MIT per README. |
| [BasedHardware/omi Bee connector](https://github.com/BasedHardware/omi/blob/main/app/lib/services/devices/connectors/bee_connection.dart) | Existing Bee integration, version query, battery-format handling, alternate ecosystem | Inspected current source. It strips two audio bytes and looks for AAC; this file contains no `C018` token setup or AES-CTR decryption. It is not proof that current sealed Frontier audio works in Omi. Inherited connection code may add behavior; full end-to-end compatibility remains unverified. |
| [bee-computer/bee-cli](https://github.com/bee-computer/bee-cli/tree/fa9580d104b0c88054e9649b1e256fd19eb0895a) | Supported CLI, JSON, local exports, streaming, Node wrapper, MCP | Official service extension; not a device firmware SDK. MIT. |
| [OkGoDoIt/beemcp](https://github.com/OkGoDoIt/beemcp) | Earlier unofficial Python MCP bridge | Useful API history; older API-key portal/setup may be stale. Prefer the current official client first. |
| [klappy/bee-ai-auth-mcp](https://github.com/klappy/bee-ai-auth-mcp) | Self-hosted authenticated remote MCP design | Documents a working read surface and residual risks; substantially more infrastructure than a local CLI. Not deployed here. |
| [FinestDice17/ha-bee-integration](https://github.com/FinestDice17/ha-bee-integration) | Home Assistant integration example | Small early API integration, not BLE/firmware work. |
| [screenpipe Bee integration changelog](https://github.com/screenpipe/screenpipe/blob/main/docs/mintlify/docs-mintlify-mig-tmp/changelog.mdx) | Joining Bee context to a desktop activity timeline; native account pairing | Changelog-level lead only; not evidence of direct hardware support or local audio processing. |

The three most relevant hardware projects are very recent: jkmills was created October 16, 2026; FreeBee and Release the Bee on October 27, with RTB changes through October 29. Their small age and shared protocol lineage limit how much independent validation can be inferred from having several repositories.

### A misleading lead to avoid

[Omi issue #3539](https://github.com/BasedHardware/omi/issues/3539) begins by attributing its long proposal to Grok. It asserts AES-CCM, different UUIDs, LTK extraction, and firmware versions without a verified capture. It was closed `not_planned` on February 19, 2026 after inactivity, not delivered as a fix. The inspected code and later protocol captures support a different AES-CTR/token design. Treat its contents as unverified suggestions, not a flashing recipe.

Other contradictions worth retaining: the official CLI README mentions a 14-day hardware battery while Frontier's page says seven days; app version numbers and wearable firmware numbers are separate; five taps on **app Version** enables developer access while five **hardware button** presses can reset pairing/sealing. [Official CLI](https://github.com/bee-computer/bee-cli), [developer mode](https://docs.bee.computer/docs/developer-mode), [RTB protocol](https://github.com/pablo-collantes/Release-the-Bee/blob/2cf054485c2b59e735cf82bb79ca6b54ee65047a/docs/RTB_PROTOCOL.md)

## Official software extension route

The supported client exports conversations, facts, tasks, daily summaries, and insights. It supports JSON, real-time events, a local proxy, and MCP. Developer Mode is enabled through five taps on app Version, followed by account pairing/login. The developer documentation still describes iOS prerequisites; Android parity for that account flow should be verified in the installed build rather than assumed. [Getting started](https://docs.bee.computer/docs), [Developer Mode](https://docs.bee.computer/docs/developer-mode), [API](https://docs.bee.computer/docs/api), [MCP](https://docs.bee.computer/docs/mcp)

The inspected CLI source uses `https://app-api-developer.ce.bee.amazon.dev/` for production and carries its own CA material. Use the official client/transport rather than disabling certificate verification to make a generic request work. [Pinned environment source](https://github.com/bee-computer/bee-cli/blob/fa9580d104b0c88054e9649b1e256fd19eb0895a/sources/environment.ts)

Useful commands include `bee now --json`, `bee conversations transcript <id> --json`, `bee stream --types new-utterance --json`, and `bee sync --only conversations,todos`. The inspected README says incremental sync does **not** reconcile server deletions into existing local files; a local backup needs its own retention/deletion policy. [Official CLI README](https://github.com/bee-computer/bee-cli/blob/fa9580d104b0c88054e9649b1e256fd19eb0895a/README.md)

The current Play listing exists and was updated October 28, 2026. The iOS listing showed version 1.2.168 when read. Those are app listings, not shipping firmware identifications. [Google Play](https://play.google.com/store/apps/details?id=com.bee.android), [App Store](https://apps.apple.com/us/app/bee-your-personal-ai/id6480349491)

At launch, Amazon described free summaries/recaps with 14-day memory and Bee Pro at $11.99/month for expanded history/features, integrations, tasks, chat, templates, and desktop use. Confirm the exact entitlement for a desired API operation with the actual account; this pass did not purchase or activate a subscription. [Amazon announcement](https://www.aboutamazon.com/news/devices/amazon-personal-ai-bee-frontier-bee-eclipse)

## What the security review does and does not establish

Trail of Bits' September 9, 2026 report reviewed the apps, servers, and AMI builder. Its limitations explicitly exclude wearable firmware, physical tampering, and Bluetooth link-layer security beyond server key derivation. Appendix C marks 17 findings resolved, two partly resolved, and two unresolved; all seven high-severity findings are resolved. The BLE key-ownership issue is marked resolved; unscoped developer tokens remain unresolved by design. This is historical review evidence, not a check of today's deployment or an audit of the tested unit. [Primary report, pages 19 and 84-87](https://assets.aboutamazon.com/1a/90/702935c1490dbc001b39ce86f334/2026-09-amazonbeeprivatecompute-securityreview.pdf)

A replacement companion changes the data boundary: it can retain raw audio, unlike the official deletion-oriented product. It should make capture state clear, keep keys out of logs, and expose explicit retention and deletion controls. These are design requirements for our implementation, not claims about a tested app here.

## Making it more useful: proposed order

These are proposals, not changes made to the Bee.

1. **Prove local capture with stock firmware.** Reuse RTB on Android or FreeBee on Mac. Save a short intentional test recording, verify decoded speech, then test reconnects and mute. Success means a playable file with expected speech and known packet loss, without an ongoing vendor audio relay.
2. **Make the button express intent.** Keep single press as a dependable capture toggle. Use hold for a short note and double press for a bookmark or action mode. Confirm the actual device's built-in button transitions before assigning new behavior.
3. **Produce evidence-backed tasks.** Every task should include the quote, speaker, time, and source recording. Deduplicate, allow batch dismissal, and keep suggested actions separate from user-approved work. No automatic sending or purchases.
4. **Make a portable memory store.** Store local transcripts and indexes in Markdown/SQLite, with corrections, source links, and deletion propagation. Offer read-only queries to Codex or another assistant. A local store can integrate with existing projects after explicit selection; it should not automatically ingest transcripts into unrelated personal records.
5. **Test live captions and deliberate voice shortcuts.** A phone can display captions or speak an answer using its own output. Measure latency and background reliability; no Frontier performance claim is established yet.
6. **Pursue firmware changes only for a demonstrated gap.** Candidates include different VAD rules, connection behavior, codec settings, or capture controls. Offline wearable storage requires verified storage hardware and a protocol; adding a firmware feature cannot create missing memory, speaker, or other components.

A reasonable first target is **Bee -> Android collector -> local receiver -> transcript + searchable notes + reviewed tasks**. RTB already covers much of this. Reuse it before building another full stack. Local inference remains a later, explicit action; no model or inference service was started here.

## Unanswered questions and decisive evidence

| Question | Evidence needed next |
|---|---|
| Is the tested unit Frontier C/D, another revision, or Pioneer? | Regulatory label plus advertisement and firmware response |
| What firmware shipped? | `C005` response and SMP image state before updates |
| Does Frontier expose MCUmgr? | GATT service discovery and successful read-only query |
| Does USB expose data? | Before/after descriptors with a proven data cable, normal and documented recovery states |
| What signs the update? | Actual OTA package, image TLVs, and bootloader validation evidence |
| Can custom code boot? | Verified trust policy or a reversible hardware-specific experiment with recovery |
| Does the signed audio token persist or rotate? | First-pair capture, reconnect capture, and controlled device test |
| Does disconnected audio exist anywhere? | Explicit no-phone experiment and subsequent observable retrieval |
| Is the silicon nRF54L15, and where is SWD? | Legible Frontier PCB markings, verified board mapping, or trustworthy device identification |
| Can original firmware and provisioning be restored? | Exact compatible factory images, accessible backup/recovery route, and preserved device data |

Searches did not locate a verified Frontier custom-firmware release, complete public flashing guide, public factory firmware bundle, or confirmed Frontier SWD pinout. The patent-name searches were inconclusive; this is a technical reuse survey, not a patent novelty or freedom-to-operate assessment. The next progress comes primarily from the tested unit and first pairing, rather than more repetitions of launch coverage.
