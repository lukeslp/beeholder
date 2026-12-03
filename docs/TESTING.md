# Test FreeBee

These are the steps I use to set up and test FreeBee with a real phone and Bee. They are
instructions, not a record that every check has passed. Use short, nonprivate speech,
and keep recordings, transcripts, credentials and raw phone logs out of issues and chat.

The console has Sessions, Access and Storage views. Android collects Bee audio and the
Mac processes it locally. The receiver binds `127.0.0.1:8740` and is reached through a
USB tunnel. While the receiver is away, the phone queues encrypted audio; this setup has
no deployed remote WSS receiver and no on-phone transcription.

Before you start:

- If the LED is dark or the button does not respond, begin with the
  diagnostic and wake-only checklist
  added on November 4. A paired label or a receiver connection does not prove the
  microphone works now. Do not substitute repeated button gestures, a reset or a key
  replacement for that diagnostic sequence.
- Some commands below describe earlier installed builds. Check the collector version on
  the phone before using the newer Listen and Arm controls.
- Check the current software prerequisites before an interruption test.
  The latest physical receiver record uses `b400a63`; source checks on a later checkout
  do not establish deployment or hardware acceptance.

## Start and target the phone

With legitimate provisioning, receiver credentials and local models prepared:

```sh
uv run --frozen freebee start
uv run --frozen freebee phone target --model Pixel_10
uv run --frozen freebee phone tunnel
uv run --frozen freebee open
```

Target selection requires exactly one authorized USB phone with that ADB model
label. Its identifier stays in a private file. Subsequent USB operations revalidate
and target that phone only, so another phone can remain attached. Select again only
when changing targets; absence or ambiguity must fail rather than choose another
device. Do not put serials in shareable commands.

Open Release the Bee and choose native **Start** if its foreground service is stopped.
Use console **Connect** if needed. Confirm fresh `muted` state, then check BLE, Rx,
Queue and ASR separately. **Diag** exposes content-free hardware age/generation,
command, storage, delivery and worker state. Rx reachability does not confirm mute.

For the phone browser:

```sh
uv run --frozen freebee phone dashboard
```

Browser login uses a one-use ticket. Ordinary Record, Mute, Connect and Disconnect
use the authenticated application connection, without ADB. Native **Stop** ends
that channel; native **Start** resumes it. After a USB reconnect, restore the selected
phone’s tunnel with `uv run --frozen freebee phone tunnel`. `phone setup` is an
explicit provisioning operation that stops the collector, not an everyday control.

Installed v7 advertises both `command_confirmation:"settled_write_ack"` and
`command_ack_tracking:"independent_state_write"` in fresh Diag evidence. Capture
commands require a post-request settled state-write ACK for the latest desired state.
GET replies, events and early audio update evidence without confirming the command.
Both capabilities are required before Mute may supersede a pending Record. The
pending write ticket and deadline survive early audio; no second state write precedes
its ACK. Only the actual Mute ACK settles Mute after it becomes wanted. An uncertain
ACK timeout retires the link, reconnects cold-muted and fails the unconfirmed request;
it does not replay an unconfirmed Record. A new explicit Mute can settle with the
cold-Mute ACK. A new-ID Record while streaming is refused as busy.

Physical pending-Record cancellation remains open. V7 separately advertises
`connection_cancellation:"retired_link_epoch"`, allowing Disconnect to supersede a
pending Connect. Handshake Mute and other overlaps remain disabled. The physical
ordinary muted control cycle and Connect-to-Disconnect cancellation passed, ending
freshly muted with queue zero after reconnection. No recording started. A six-second,
24-check stopped interval observed no revival; this is not delayed-radio fault injection.

Disconnect now waits for local release and durable recording finality. Failed end
markers retain encrypted data and retry. A lifecycle failure stays latched even if
data later finalizes: after storage recovers, native Stop/Start must create a new
service instance before connection control resumes. Do not erase the queue to clear
that failure. Execution-time epoch checks reject retired queued callbacks.

## Capture and session tools

1. Wait for fresh `muted`, writable encrypted phone storage and ASR ready.
   A stale hardware report must become `unknown`. An out-of-range legacy Frontier
   battery percentage is not a valid charge reading.
2. Choose **Record**. Check the pending request, then a newer `recording` report.
   Speak for 10–20 seconds, for example: “This is a caption test. Remind me to water
   the plants tomorrow.” This phrase creates no external action.
3. Open **Live**. Check draft chunks, Size and Window controls, and opt-in **Announce**.
   Scroll back while captions arrive; **Latest** should return to the end without
   new words pulling you away from history. Window changes affect new caption work,
   not the timing of an earlier benchmark.
4. Choose **Mute** and confirm fresh `muted`. A sent request is not confirmation.
   If mute fails or state is unknown, use Bee’s physical button. Wait for the saved
   final transcript, which replaces drafts.
5. In **Sessions**, search for `plants`, select the result and compare playback with
   the transcript. Timestamp buttons play from that source position. Use **Edit**,
   change a line and **Save**; verify the correction appears in search. Polling must
   retain an open draft and offer **Reload** or **Keep draft** on a source conflict.
6. Check the Summary’s source and refresh a stale summary with **Refresh**. Under
   Tasks, edit, approve or dismiss a proposal against its timestamp. Approve/Dismiss
   should stay disabled during editing so a draft is preserved. **Undo** restores
   dismissal. Source changes invalidate prior approval. Set **Due** for ICS export.
7. Use the header **Export** menu for approved tasks as Markdown, JSON or ICS.
   Unapproved tasks are excluded; ICS also needs a chosen time. A session’s **Markdown**
   and **JSON** actions export that source. Downloads do not send messages or create
   external calendar events.
8. Pause playback at a known position and choose **Bookmark**. Check its time under
   **Meta**, play it, then **Remove** it. Removal must survive refresh and an old
   request retry must not recreate it. Other bookmarks should remain unchanged.
9. Choose **Link** and reopen it in an authenticated browser. It should select the
   session and source time without autoplay. A deliberate handoff URL records an
   opened receipt only after that source is visibly presented by the owner client.
   Test the physical watch handoff separately below.
10. While muted, choose **Disconnect**, then **Connect**. Confirm fresh mute before
    making a second recording. Disconnect retains the foreground delivery channel;
    it does not prove electrical microphone mute.

A bounded CLI test after the collector is connected is:

```sh
uv run --frozen freebee phone record --seconds 10
```

It waits for the matching recording receipt and requests mute in cleanup. Check the
result; a timeout does not establish physical microphone state.

For manual episode ranges, labels and exact context previews, use the separate
[episode procedure](EPISODES.md#synthetic-test). Its isolated fixture opens no real
library and sends no model request. Preview and sharing are separate permissions.

## Keyboard and input checks

`/` searches; `j`/`k` select next/previous session; `r` records; `m` mutes; `c`
connects; `d` disconnects; `l` opens Live; `e` edits; `g` previews a grant; `b`
bookmarks playback position; `?` opens Keys. Shortcuts respect disabled controls and
are suppressed in text fields, audio controls and open dialogs.

Use the **?** button to open Keys and uncheck **Single-key shortcuts** to disable
them. That preference persists in this browser when local storage is available;
use the button to reenable it. Test ordinary Tab/Shift-Tab/Enter operation with
shortcuts both on and off. Verify focus after closing a dialog, saving/canceling an
edit, removing a bookmark and changing sessions. Typing in an editor must not
trigger capture commands. An unsaved draft must not be silently discarded. Reverse
Tab through the fixed header: each focused target must remain visible. In Access,
revoking a grant must return focus to its row rather than lose it.

Screen-reader, voice/switch, narrow-screen, zoom and color-perception checks require
actual input/perception evidence. A pointer test or listed shortcut map is not a
substitute for those checks.

## Recovery checks

Record the collector version for each result. V3 receiver restart passed, and v4’s
fresh muted/empty-queue connection was observed before its upgrade. V5 passed
ordinary control and muted receiver-restart checks without starting a recording.
Installed v6 passed ordinary controls and a muted idle receiver restart: listener
and lease closed, then authenticated delivery, fresh mute and an empty queue returned.
V7 repeated the idle restart and recovered fresh mute, zero queue, connected delivery
and all three capabilities. The native banner was not observed. The November 3
[physical record](HARDWARE_ACCEPTANCE.md) adds an owner-confirmed clear v7 baseline
and bounded USB-loss capture/queue replay. A later 3:14:26.816 recording adds
owner-reported mostly screen-off/locked use and expected beginning/middle/end playback.
Listening to both USB-outage halves, receiver/collector process interruption,
repeatability, controlled battery/thermal and radio-loss measurements, and physical
pending-Record cancellation remain open.

For a muted receiver restart:

1. Confirm fresh mute and queue zero; keep the native collector service available.
2. Run `uv run --frozen freebee stop`. Check shutdown confirmation. The receiver must
   release its listener and exclusive library lease; the phone should lose receiver
   reachability rather than retain a stale success.
3. Run `uv run --frozen freebee start`, restore `freebee phone tunnel`, and connect if
   needed. Confirm fresh mute, queue zero, authenticated delivery connected and
   all three fresh command capabilities. Observe any native network banner separately.

For cable loss during a new v7 recording, use short synthetic speech and keep Bee’s
button available. Start capture, briefly remove USB, then mute physically. The phone
should retain encrypted waiting audio. Reconnect USB, restore the selected tunnel
and wait for delivery. Verify both sides of the gap in playback, one recording only,
and queue reduction only after acknowledgement. Test a collector process restart
separately while muted; retained interrupted audio must keep its identity and bytes.
Do not fill storage, clear app data or remove keys to test recovery.

V4 introduced exact frozen outgoing requests, retained in v5–v7. V3 did not persist
the old wire body, so an ambiguous lost acknowledgement from a pre-v4 queue cannot be
reconstructed with the same guarantee. Preserve ambiguous old queues for review;
do not erase them or weaken deduplication to hide a conflict. An owner-delete-required
notice means completed-source deletion needs owner authority, not that the network
is unreachable. Independent uploads must continue, but parking a permanently rejected
session is still an open native follow-up; do not treat that requirement as a verified path.

Before finishing, mute and confirm, then run:

```sh
uv run --frozen freebee stop
```

Mac shutdown and phone disconnect are separate results. If phone stop is unconfirmed,
use Bee’s button. A closed socket does not prove electrical mute.

## Access and storage

In a saved session, **Select** individual transcript lines, then **Grant...**.
The direct **Grant...** action previews the current selection, or all lines when none
are selected. Review the exact preview and its included-line/character counts,
set Client and TTL, check **Reviewed**, then **Export grant**. Keep `bee-client.json`
private; it contains a credential for that read-only text snapshot, never audio or
the owner’s whole library. In **Access**, **Revoke** ends future reads. Source edits
or deletion also invalidate access; received copies remain with the client.

Install a downloaded grant as a private mode-0600 local file:

```sh
uv run --frozen freebee sharing install --file "$HOME/Downloads/bee-client.json"
uv run --frozen freebee mcp --grant-file /path/to/private/client.json
```

Use the installed path reported by the first command for the second. The MCP command
is a stdio process for a manually configured client to launch, with scoped read-only
search/lookup. It refuses missing grants and never falls back to owner credentials.
The optional host profile adds quote retrieval within that same boundary. No client
registration or model starts automatically. Manage the original downloaded grant
separately; a receiving assistant may use a remote provider.

In **Storage**, check encryption and phone backlog. Set Notes/Audio retention and
**Save**. **Expire...** previews exact affected IDs and counts; **Delete expired**
applies that reviewed set. Audio-only removal keeps text/search but ends playback.
Full session deletion removes Mac audio, text, tasks, search and grants. An offline
phone receives a tombstone when it reconnects. Independent phone archives, research
captures, downloads and already received client copies have separate lifetimes.

```sh
uv run --frozen freebee status
uv run --frozen freebee vault status
```

These commands show status without transcript content. For an old plaintext library,
stop the receiver before `uv run --frozen freebee vault migrate`. Migration verifies
encrypted bytes before removing originals and refuses ambiguous data. Do not delete
files to bypass a refusal. Losing the Mac Keychain key makes its vault unreadable;
keep data and key recovery in the backup plan.

## Pixel 9a watch handoff fixture

This is an outstanding manual test. The recorded installation put
Gadget `0.11.0-bee.1` / code 14 on the Pixel 9a; the Pixel 10 kept code 13 and the Bee
collector role. Use the isolated fixture at `127.0.0.1:18741` on the 9a,
not the normal receiver on 8740. Its client file grants only synthetic data. No real
recording is shared and no new model/provider call is needed for an existing ready
watch reply. Import a current grant; if an older copy expired, prepare and import
a fresh one, then select its source again. The reproduction helper defaults to one hour.

1. Keep the prepared fixture and its 9a USB route available. Confirm the fixture's
   owner browser is signed in. Chrome authorization was requested, but has not been
   visually verified on this phone. The normal `freebee open` login targets the
   normal receiver; it does not authenticate this isolated fixture. Complete fixture
   login privately if it shows access required; do not paste its ticket or grant.
2. In Gadget, choose an existing ready reply from the currently selected watch.
   Choose **Bee source…**, import **Downloads → bee-synthetic-watch.client.json**,
   search `seed`, and explicitly select **Bring the seed packets.** Import and
   binding are still pending. Do not substitute a URL or words from a model answer
   for that source selection.
3. On that same watch reply, hold Select or use its existing Reply on phone action.
   Open Gadget in the foreground, then choose **Review Bee source**. The existing
   handoff screen should open the Bee owner review; it must not send an owner key
   through Gadget or launch the browser from a background service.
4. Check the synthetic quote and its source time in the browser dialog. **Cancel**
   must leave owner data unchanged. **Open** should visibly select the source at
   **6.0 seconds**, without autoplay, and report its matching opened receipt only
   after presentation. **Bookmark** should save only that reviewed source. Opening
   the review URL alone must not load the full session or create a bookmark.
5. Repeat deliberately to check the other action and idempotence. Reusing this binding
   must not duplicate its bookmark. Inspect/remove only the synthetic bookmark under
   **Meta**. If its grant is revoked while preview is open, confirmation must fail
   with a scope error in the dialog.

The phone uses a scoped read credential, while owner actions require the browser's
separate authentication and confirmation. The native picker, watch gesture, foreground
handoff and phone browser are the remaining physical path. The synthetic App/API/
browser half already passed Open/Bookmark and revocation checks; that does not verify
these device steps. See the [adapter source and build notes](../patches/dick-tracy-watch/README.md).

## Development setup and checks

Use Apple Silicon, Python 3.11+, uv, JDK 17–21, SDK 35, ADB and Android 13+. Obtain
that owner’s legitimate provisioning material through [first pairing](FIRST_PAIRING.md).
The [pairing analysis](PAIRING_SECURITY.md) describes the recorded initial association,
not a demonstrated takeover or ownership bypass.

For collector v9, first prepare the verified model/runtime bundle described in
[the collector contract](../patches/release-the-bee/collector-v9.md). Supply its
absolute path explicitly; the build never downloads runtime/model assets implicitly.
The prepared failed benchmark keeps wake disabled while allowing manual capture.
Existing installations follow the checkpoint and upgrade steps in
the assisted-acceptance checklist before running an install command.

```sh
uv sync --frozen
uv run --frozen freebee phone target --model Pixel_10
uv run --frozen python tools/build_android.py --wake-bundle /absolute/path/to/verified/wake-v9 --install
uv run --frozen freebee start
uv run --frozen freebee phone setup
uv run --frozen freebee open
```

Use the intended phone’s exact model label. The build helper verifies pinned source
plus the adaptation, tests/lints/builds, and installs in place on that selected USB
phone. It never uninstalls or clears data. Preserve a provisioned collector if a
signing key is incompatible. The debug-only DUMP-protected setup bridge consumes an
app-private file, stores its restricted receiver credential in Keystore, disables
boot restart and leaves recording disabled. It preserves the audio key and bond.
Open native **Connect** after setup, then use **Record manually** for deliberate
capture. Credential import/screens remain owner-only.

Native Settings also accepts manual receiver setup: destination, restricted collector
credential, **Save destination**, then **Start**. Phone-only capture, authenticated WSS
and loopback WS through a prepared USB tunnel are supported inputs. Saving a URL does
not create that tunnel or deploy a remote service; this Mac receiver is loopback-only.

Whisper uses `mlx-community/whisper-base-mlx`. Run `freebee inference prepare speech`
deliberately during setup to download it; ordinary startup resolves only cached/local
weights and fails unavailable without a network fallback. Longer
summaries use local `qwen3:8b` through loopback Ollama. Unavailable summaries do not
prevent transcript/search use; there is no cloud fallback.

[Vendor independence](VENDOR_INDEPENDENCE.md) requires separate official-app isolation
and an offline/network-restricted acceptance pass. Local model selection alone is not
that evidence. Preserve app data, legitimate provisioning and both firmware slots.

```sh
uv run --frozen pytest -q
PYTHONPATH=upstream/release-the-bee/receiver uv run --frozen python -m unittest discover -s upstream/release-the-bee/receiver/tests
uv run --frozen python tools/build_android.py --verify-source
python3 tools/release_check.py --all
```

**Historical November 3 checkpoint:**416 Python tests. Current counts and installed
identities belong to my build ledger. Use the explicit verified
[artifact manifest/compatible upgrade](ANDROID_DELIVERY.md) for current delivery;
the older direct-build/install setup example above is retained as a preparation
reference, not the authoritative deployment procedure.
That checkpoint's installed Android `0.4.3-freebee.7` / code 13 build passed **150 tests**,
with lint **0 errors / 43 warnings**
and source `b56b364`. Source/upgrade checks and an in-place install passed. The separate
Gadget build uses JDK 21 / SDK 37 and its [own helper](../patches/dick-tracy-watch/README.md):
**301 JVM tests**, lint **0 errors / 20 warnings**, APK assembly and **242-file**
verification passed. The helper does not install it. Earlier checkpoints included
v5’s 147 Python / 123 Android tests, v4’s 118 Android tests, 117 Python / 106 Android
tests and 76 pinned receiver tests; results are dated in the
investigation log.

The v3 physical sample decoded **137 complete AAC frames / 8.768 seconds** from
**34,861 raw bytes**, retaining a **143-byte partial tail**. Local processing produced
two transcript segments in **0.42 seconds**; their semantic content has not received
owner confirmation. V4 was observed freshly muted, queue zero and connected to
authenticated delivery before its upgrade; v4 speech/outage was not tested. V5 was
then observed freshly muted, queue zero, worker ready and connected to authenticated
delivery with `settled_write_ack`. Its normal control cycle and idle receiver restart
passed. V6 ordinary Mute/Disconnect/Connect/Mute then passed with fresh mute and queue
zero, without recording. V7 repeated ordinary controls, canceled a pending Connect
with Disconnect and passed an idle receiver restart. None establishes speech,
audio-outage survival or physical cancellation of a pending Record on v7. The v5
early-audio ACK gap is documented in the
[collector contract](contracts/collector-status.md).

English is the current speech/task default; diarization is not implemented. Draft
chunks can split words; transcripts and summaries need review. The later v7 baseline,
USB-loss and long-background results are in the [physical record](HARDWARE_ACCEPTANCE.md).
Exact ASR accuracy, repeated long/background capture, receiver/collector interruption,
pending-Record cancellation, controlled battery/thermal behavior, electrical microphone
state, radio-level loss, assistive technology and the physical wrist/phone adapter
remain open. Raw partial AAC tails are preserved and counted; decode uses a
complete-frame view.

| Symptom | Check |
|---|---|
| Native “network: unreachable” after recovery | Diag: distinguish reachability, audio delivery and owner-scope denial. V3 native-state recovery passed; v5 idle transport recovery passed without a native banner observation. V6/v7 idle transport recovery passed; their native banners were not observed. |
| No phone or command unavailable | Start native collector, unlock the selected phone, restore `freebee phone tunnel`. |
| Multiple USB devices | Select the exact authorized model with `freebee phone target --model Pixel_10`; other phones can remain attached. |
| Access required | Use `freebee open` or `freebee phone dashboard`; do not paste credentials. |
| Mic unknown | Obtain a fresh Bee report; use the physical button if mute is uncertain. |
| No captions | Check hardware recording, encrypted storage, delivery and ASR independently. |
| Owner-delete-required | Review the completed source under owner access; a collector cannot erase arbitrary completed records. |
| Empty ICS export | Approve the task and set Due. |
| Locked library | Unlock Keychain; do not generate a replacement key or erase the vault. |

Named browser/native accessibility procedures and result fields are in
[ACCESS_ACCEPTANCE.md](ACCESS_ACCEPTANCE.md); keep source screening separate from
actual zoom, TalkBack, switch and voice acceptance.
