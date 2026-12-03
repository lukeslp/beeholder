# Beeholder

Local capture, captions, search and controls for the Bee Frontier wearable, with the
stock Bee firmware left intact. An Android phone collects audio over Bluetooth LE and
an Apple Silicon Mac stores, transcribes and summarizes it. Nothing in the normal
recording path talks to Amazon or Bee servers or the official app, though I haven't yet
run the test that proves a full session works offline.

This is independent research. It is not affiliated with, endorsed by or supported by
Amazon or Bee. It only works with a Bee you own that was first paired through the
official app, and it does not change or replace the firmware.

The Android app is [Beeholder](docs/OWNED_ANDROID_APP.md), which also names this
repository. The Mac command-line tool is `freebee`.

No hardware? The web console runs on synthetic test data (generated, not real
recordings); see [docs/images/README.md](docs/images/README.md).

## Status

It works on my own devices. It is not yet ready for anyone else's daily use.

- Capture, encrypted phone storage, delivery to the Mac, local transcription,
  summaries and playback have run end to end on a real Bee, including a recovered
  capture of more than three hours.
- The Bee's physical button works for Record and Mute after connects, disconnects
  and reconnects.
- Spoken-word accuracy, sustained wireless use, outage recovery, battery and
  thermal behavior are still open.
- Generated recall (answers to questions about past recordings, with citations) and
  the **hey geepers** wake phrase are built but disabled. Both failed their quality
  gates on synthetic test data.
- A closed connection does not confirm that the microphone is electrically muted.
- No custom firmware, firmware recovery or provisioning without the official app
  is established.

The [deployment log](docs/DEPLOYMENT_LOG.md) has dated per-device results, and the
[roadmap](docs/ROADMAP.md) covers what comes next.

## How it fits together

- **Bee** records audio and streams it over BLE. It keeps its stock firmware,
  provisioning and bond.
- **Beeholder** (Android) runs the collector. Its **Bee** section holds connection,
  Record/Mute and diagnostics; **Recordings** holds saved audio, receipts and review.
  Audio waits in an outbox encrypted with the Android Keystore until the Mac
  acknowledges it. The
  collector began as an adaptation of Release the Bee and now lives under
  [android/](android/README.md).
- **The Mac** receives recordings over authenticated private HTTPS (I use Tailscale
  Serve) or a USB fallback. It keeps an encrypted library and runs speech and
  summaries locally or on a second Mac
  ([remote inference setup](docs/REMOTE_INFERENCE.md)).

## Features

- Draft captions, final transcripts, timestamped playback, search and corrections.
  Local Whisper and Ollama by default, or separate compatible API backends with your
  own keys for speech and summaries. Reviewed task exports as Markdown, JSON or
  calendar files.
- Virtual episodes, trip labels and a bounded recall-context preview. You can select
  time ranges, labels you add and imported observations, then inspect the exact model
  input and what was left out before any model call
  ([usage and synthetic comparison](docs/EPISODES.md)).
- Separate phone, BLE, capture, delivery and worker state. A capture command counts
  as done only after the Bee confirms its new state, which is tracked separately from
  the first audio to arrive.
- Keychain-backed encryption on the Mac for audio, metadata, tasks, search snapshots
  and runtime credentials. Decoding and search run in memory.
- Previews that show exactly which excerpt would be shared, expiring and revocable
  read-only grants, and scoped access through MCP (Model Context Protocol). Source changes invalidate access. There is no owner-credential fallback,
  automatic client registration or action execution from transcript text.
- (Physical gesture testing pending.) Assignable double-press and hold actions on the
  Bee button, with short notes ([button actions](docs/BUTTON_ACTIONS.md)).
- (Physical watch testing pending.) A Dick Tracy phone adapter can attach a selected
  excerpt to an existing watch reply. Open and Bookmark need a separate review in the
  owner's browser.

The web console has **Sessions**, **Access** and **Storage** views, capture
controls, connection, receive, queue and speech-recognition (ASR) state, and
expandable **Diag** (diagnostic) output. Session actions
include Edit, Grant, Link, Bookmark and exports. **Episodes & context** holds ranges
and input previews; bookmarks and diagnostic metadata are under **Meta**.

Keys: `/` search; `j`/`k` next/previous session; `r` record; `m` mute; `c` connect;
`d` disconnect; `l` live; `e` edit; `g` grant preview; `b` bookmark playback position;
`?` help.

## Screens

Synthetic data throughout. Captured at 1280 × 720 and 390 × 844; the episode
images include the full page height.

| Sessions and task review | Live captions |
|---|---|
| [<img src="docs/images/sessions-desktop.jpg" width="480" alt="Sessions with source timestamps, a summary and task review">](docs/images/sessions-desktop.jpg) | [<img src="docs/images/live-desktop.jpg" width="480" alt="Live draft captions with capture state and caption controls">](docs/images/live-desktop.jpg) |
| **Selected excerpt access** | **Storage and retention** |
| [<img src="docs/images/access-preview-desktop.jpg" width="480" alt="An exact read-only excerpt preview with client, expiry and review controls">](docs/images/access-preview-desktop.jpg) | [<img src="docs/images/storage-desktop.jpg" width="480" alt="Encrypted storage status, separate note and audio retention, and copy boundaries">](docs/images/storage-desktop.jpg) |

<details>
<summary>Narrow layout</summary>

<img src="docs/images/sessions-narrow.jpg" width="390" alt="The session workflow at 390 pixels wide, with capture controls and wrapped task actions">

<img src="docs/images/watch-review-390.jpg" width="390" alt="Watch source review at 390 pixels, disclosing that Open full recording includes material outside the selected excerpt">

</details>

<details>
<summary>Episodes and context preview</summary>

<img src="docs/images/episodes-context-desktop.png" width="800" alt="Synthetic trip labels and time ranges with explicitly selected context and a preview that sends no model request">

</details>

To try the console with synthetic data and no hardware, follow
[docs/images/README.md](docs/images/README.md).

## Requirements

- A Bee Frontier you own, already paired through the official app. That first pairing
  provisions the device key and bonds the Bee to one phone. My reference
  unit is **Frontier D / hardware revision 4 / firmware 1.0.12**.
- An Android 13+ phone for Beeholder.
- An Apple Silicon Mac with Python 3.11+ and [uv](https://docs.astral.sh/uv/). The
  vault and launcher use the macOS Keychain, so the Mac side does not yet run on
  Windows or Linux.
- To build Beeholder: ADB, JDK 17–21 and Android SDK 36 with build-tools 35. The
  separate Gadget watch adapter uses JDK 21 and SDK 37.

[TESTING.md](docs/TESTING.md) covers setup and test procedures, and
[first pairing](docs/FIRST_PAIRING.md) covers capturing the device key during the
official app's pairing. Do not uninstall or clear a provisioned collector to resolve
a signing mismatch.

## Running

With the collector service, legitimate provisioning and models prepared:

```sh
uv run --frozen freebee start
uv run --frozen freebee phone target --model Pixel_10
uv run --frozen freebee phone tunnel
uv run --frozen freebee open
uv run --frozen freebee phone dashboard   # optional phone browser
uv run --frozen freebee status
```

`phone target` selects one USB-authorized phone by its exact model label. The
identifier stays private, and later USB actions recheck that phone even when another
is attached. You only need it once, or when changing phones.

Mute and confirm before `uv run --frozen freebee stop`. A closed connection does
not confirm that the microphone is electrically muted.

## Inference

Speech and summary providers are chosen separately.
[Backend and key setup](docs/INFERENCE.md) covers local servers, hosted compatible
APIs and restoring the defaults. Keys stay in the encrypted config vault or a named
environment variable, never in a command argument or the repository.

`freebee inference prepare speech` downloads the default local speech model during
setup. Ordinary model loading uses only local or cached files.

```sh
uv run --frozen freebee inference status
uv run --frozen freebee inference set speech --backend openai \
  --base-url http://127.0.0.1:8000/v1 --model my-whisper-model
```

API speech needs timestamped transcription support. It defaults to final transcripts;
live uploads are a separate opt-in. Remote destinations require `--allow-remote` and
apply only to newly received recordings, with a reported-start cutoff for old phone
queues. Changing providers does not authorize sending existing Mac recordings, and
setup makes no provider calls.

[Amazon/Bee independence](docs/VENDOR_INDEPENDENCE.md) records the runtime,
official-app and initial-provisioning boundaries and the remaining offline test.

## Limits

- Read-only queries to the Bee's bootloader (MCUboot) found two firmware slots: the
  active one confirmed on **1.0.12**, and an inactive, bootable one on **1.0.11**. Neither exact image was in the inspected official APK, so
  there is no complete recovery path and no custom firmware.
- Initial provisioning still needs the official app. A second phone could not
  connect or bond; a restriction to the already bonded phone is inferred, not a
  verified policy ([second-phone note](docs/technical/2026-11-07-second-phone.md)).
- One long run does not establish repeatability or daily-use reliability.
  Controlled battery, thermal, microphone-state and radio-loss measurements are open.
- Encryption (see Features) does not protect an unlocked process or erase copies
  already received.
  Research captures, downloads and phone archives have separate lifetimes. Losing
  the Keychain keys makes their vaults unreadable.
- The [first-pairing analysis](docs/PAIRING_SECURITY.md) describes an allowed initial
  association, not a demonstrated takeover or ownership bypass.

## Development

```sh
git config core.hooksPath .githooks
uv sync --frozen
uv run --frozen pytest -q
PYTHONPATH=upstream/release-the-bee/receiver uv run --frozen python -m unittest discover -s upstream/release-the-bee/receiver/tests
uv run --frozen python tools/build_android.py --verify-source
python3 tools/release_check.py --all
```

Run from this checkout with `uv`. The wheel content check does not establish a
standalone install without the pinned local upstreams. Read
[CONTRIBUTING.md](CONTRIBUTING.md) before sending changes.

## Credits and license

I wrote the web interface, the Mac application adapters and Beeholder's own app and
interface. The Android collector inside it began as
[Release the Bee](patches/release-the-bee/README.md), and the BLE protocol, decoder
and models have upstream origins, including [beefree](https://github.com/lucataco/beefree)
(also called FreeBee). The [watch phone patch](patches/dick-tracy-watch/README.md)
reuses the MIT Dick Tracy kit and leaves its watch binary unchanged.
[Original work](docs/ORIGINAL_WORK.md) and [pinned sources](THIRD_PARTY.md) record
provenance.

My additions are under the [MIT license](LICENSE); upstream notices stay with their
code. Credentials, recordings, transcripts, phone logs, APKs and firmware stay out of
Git.

## Documentation

- Design: [architecture](docs/COMPOSITION.md),
  [collector state and delivery](docs/contracts/collector-status.md),
  [storage and sharing](docs/contracts/private-storage.md),
  [host, watch and context](docs/contracts/integrations.md),
  [accessibility checks](docs/ACCESSIBILITY.md)
- Operation: [testing](docs/TESTING.md), [recovery](docs/RECOVERY.md),
  [private access](docs/PRIVATE_ACCESS.md), [inference](docs/INFERENCE.md)
- Research: [research notes](docs/RESEARCH.md), [sources](docs/SOURCES.md),
  [firmware](docs/FLASHING.md), [physical acceptance](docs/HARDWARE_ACCEPTANCE.md)
- Project history: [roadmap](docs/ROADMAP.md), [deployment log](docs/DEPLOYMENT_LOG.md),
  [naming](docs/NAMING.md)

Everything under docs/, grouped by purpose, is listed in [docs/README.md](docs/README.md).
