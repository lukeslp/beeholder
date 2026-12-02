# What I added

I’m building an application around existing Bee work and testing it on Frontier.
This page separates that application from the protocol, collector and models it
uses. It records implementation provenance; it does not establish who first
conceived a feature or discovered a protocol behavior.

**Current product, November 7:** Beeholder owns its source/UI, recording library
and player, with the existing collector retained as an attributed component under
android/. Code29 is installed on all three phones; Pixel10 has physical capture
evidence. [The owned app](OWNED_ANDROID_APP.md) and execution ledger
separate implementation, deployment and remaining acceptance. The upstream RTB UI
remains separately attributed and is excluded from the owned build.

## Code written for this repo

| Addition | Where it lives | Existing foundation |
|---|---|---|
| Web dashboard layout, styling, captions, playback controls, transcript editing and task review | [web.html](../src/freebee/web.html) | Browser controls and the receiver’s entry API |
| Authenticated local dashboard/API and adapter around recording sessions | [server.py](../src/freebee/server.py) | Pinned RTB receiver, recorder, session and entry classes |
| Caption scheduling, backlog limit, final replacement and source-faithful short notes | [engine.py](../src/freebee/engine.py) | FreeBee streaming decoder and Whisper wrapper; RTB summary prompt/schema |
| Search index, correction/deletion integration, task review and portable exports | [library.py](../src/freebee/library.py), server and engine | SQLite FTS5 and existing recording metadata |
| Read-only MCP adapter for this local library | [mcp_server.py](../src/freebee/mcp_server.py) | Official MCP SDK; existing MCP concepts and prior Bee integrations |
| Local startup/setup commands and private receiver configuration | [CLI](../src/freebee/cli.py), [runtime](../src/freebee/runtime.py), [phone adapter](../src/freebee/phone.py) | uv, ADB and upstream Keystore storage |
| Debug-only Android setup/control bridge | [separate patch](../patches/release-the-bee/README.md) | RTB’s existing DUMP-protected debug receiver and services |
| Complete-frame derivative accounting and Frontier counter diagnostics | [audio adapter](../src/freebee/audio.py), [counter](../src/freebee/counters.py) | FreeBee ADTS reassembler; observed notification counters |
| Fresh hardware evidence, identified command receipts and durable encrypted delivery | [status](../src/freebee/status.py), [collector adaptation](../patches/release-the-bee/README.md) | RTB BLE/service/Keystore classes; Android lifecycle and standard AEAD primitives |
| Encrypted library, revision-bound sharing and selected context | [vault](../src/freebee/vault.py), [sharing](../src/freebee/sharing.py), [integrations](../src/freebee/integrations.py) | OS credential stores, cryptography AEAD, SQLite and published host contracts |
| Explicit watch-source binding and owner Open/Bookmark review | [phone adaptation](../patches/dick-tracy-watch/README.md), [owner review](../src/freebee/watch_review.py) | MIT Dick Tracy Gadget source picker/handoff flow and unchanged watch action |
| Build/replay tools, privacy guards, regression fixtures and research record | [tools](../tools), [tests](../tests), investigation log | Existing parsers, upstream scanner and credited source material |

The web interface and Beeholder Compose interface in this repo were written here.
Beeholder's retained recording/receipt repository and playback integration are
owned code, using Android MediaCodec and Media3. Its collector-core preserves
the MIT attribution and provenance of the adapted RTB components. The old native Android Home,
Summaries, Notes, To-do and Settings interfaces belong to Release the Bee.
A separate patch adds collector destination setup and state/control evidence.
The Gadget adapter extends the existing Dick Tracy phone interface; it does not
make that interface or the watch protocol original to this repo.
A capability appearing in my dashboard does not make the underlying idea new.
RTB already provides substantial notes, reminder, playback and processing features.

## Reused code and models

[FreeBee](https://github.com/lucataco/beefree) supplies protocol/HCI tooling, AAC
reassembly and decoding, and the MLX Whisper wrapper. Its display name is FreeBee;
`beefree` is the same project’s repository slug.

[Release the Bee](https://github.com/pablo-collantes/Release-the-Bee) supplies the
Android BLE collector/decryption, stream format, receiver/session storage,
processing helpers and secret scanner. Its published documentation also describes
diarization, spoken notes and reminders, which I have not reproduced end to end
in this adapter.

Whisper, Qwen, MLX, PyAV, SQLite, Ollama and the MCP SDK are existing software.
I have not trained a new speech or language model, written a new Bluetooth stack,
or replaced the audio codec. Exact incorporated revisions and licenses are in
[THIRD_PARTY.md](../THIRD_PARTY.md). The 28 vendored files remain unmodified.

## Evidence from this investigation

I identified this unit as Frontier D / revision 4 and read its firmware/slot state.
I verified local AAC capture, decoded it, confirmed a short spoken sample, and
measured replay captions and fresh-connection audio. I also recorded the failures:
Mac discovery, an unsuccessful acoustic calibration and the initial misleading
counter diagnostic. These are results from this unit, rather than a worldwide
novelty claim.

The observed +31 step for 491-byte notifications led me to correct the local loss
accounting. The cipher-block interpretation is an inference; independent radio
loss remains unmeasured. No custom firmware, signature bypass, original firmware
image or validated flashing/recovery procedure has been produced here.
