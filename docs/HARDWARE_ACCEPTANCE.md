# Physical acceptance record

Later version-specific checks are appended below, including the
[November 7 returned code29 recording](#november-7--returned-code29-recording).
The configuration and baseline immediately below remain historical November 3 evidence.

November 3, 2026. These are bounded observations on the provisioned Frontier unit,
not a daily-use reliability claim. I keep audio, recognized speech, device identifiers
and raw phone logs out of this record.

## Test configuration

- Frontier D / revision 4; stock firmware 1.0.12, inactive 1.0.11 preserved.
- Pixel 10: collector `0.4.3-freebee.7` / code 13. USB operations explicitly target
  this model and refuse its absence even with a second phone attached.
- Mac receiver source `b400a63964145fe9730639d63a6269e3f65f447b`.
  Cached MLX Whisper base, four-second caption windows, local Ollama summary profile.
  No remote inference profile was selected. This short clip used extractive notes.
- The official Bee package was disabled. This test did not enforce external-network
  isolation or measure traffic; [vendor independence](VENDOR_INDEPENDENCE.md) remains
  a separate acceptance boundary.

Before capture, the receiver was deliberately restarted onto this source while Bee
was freshly muted and the encrypted queue was empty. Fresh phone/Bee evidence,
connected delivery, ASR ready and all three v7 control capabilities returned.
The second phone was untouched. No firmware, provisioning or bond change was made.

## Baseline: physical button, short spoken sample

The owner started capture with Bee's button, spoke, and pressed again to mute.
The observer did not start capture. Exactly one new recording reached `done`.

| Measurement | Observation |
|---|---|
| Raw / complete AAC | 11,784 / 11,740 bytes |
| Complete frames / decoded duration | 177 / 11.328 seconds |
| Incomplete tail / resynchronization discard | 44 / 0 bytes |
| Notifications | 24 |
| Counter diagnostics | AES-block stride; 23 deltas of 31, zero detected gap events or missing notifications |
| Durable storage | Final journal marker present; committed offset equals raw length |
| Muted stability | Raw hash unchanged across two reads two seconds apart |
| Draft captions | Three events; first about 3.079 seconds after recording was observed |
| Final processing | Two ordered, finite timestamped segments; transcription reported 0.104 seconds |
| Final state | Fresh known mute, no active recording, zero queued bytes |

Timing comes from roughly 250 ms polling plus API work. Final text and mute first
appeared in the same polling cycle; this does not establish zero finalization latency
or measure button-to-audio latency. Counter continuity is a diagnostic, not proof of
every spoken word or radio packet. The incomplete tail remains in the original;
only complete frames are decoded, in memory.

The final recognition contained 17 words. Its normalized word edit distance from
the supplied 17-word prompt was seven. The owner subsequently confirmed clear audio
and successful Chrome playback. Exact prompt adherence remains unscored, so the
comparison is not a measured word error rate. Timestamp checks establish valid
ordering, not alignment accuracy.

### Playback investigation

An apparent crash was initially reported during the listening check. At inspection, the receiver and collector
were running, Bee was freshly muted, the encrypted queue was empty and delivery was
connected. The foreground activity was the native RTB recording viewer. No collector
fatal event or crash exit was found in the available Android metadata; absence there
does not rule out a viewer/browser failure.

The restricted collector credential receives HTTP 401 for recording detail and audio,
as intended. The native viewer's source still requests those endpoints with its sink
credential; that path cannot establish owner playback. The authenticated Mac audio
endpoint returned HTTP 200 with 11,740 bytes and HTTP 206 for first/suffix 1,024-byte
ranges. The exact clip was then opened in Chrome with a one-use owner ticket and no
autoplay. The owner withdrew the apparent-crash report and confirmed that Chrome
plays the clear audio correctly. No crash was reproduced and no crash fix was made.
The native viewer's separate authority limitation remains.

## Capture across physical USB loss

From fresh mute and an empty queue, the owner started another button recording,
spoke before and after unplugging Pixel 10, muted with the button while unplugged,
then reconnected. Pixel 9a remained attached and untouched. Polling observed Pixel
10 absent for 17.9 seconds. Before restoring its tunnel, I found one ended encrypted
session, 21 retained frame files and one frozen request. The tunnel was absent; the
receiver reported stale phone evidence, unknown capture and waiting delivery.

After restoring only the selected Pixel 10 route:

| Measurement | Observation |
|---|---|
| New recordings / final state | One / `done` |
| Raw / complete AAC | 17,185 / 17,133 bytes |
| Complete frames / decoded duration | 262 / 16.768 seconds |
| Partial tail / resynchronization discard | 52 / 0 bytes |
| Counter diagnostics | 35 notifications; 34 AES-block deltas of 31; zero detected gaps or missing notifications |
| Receiver journal | 16 contiguous durable batches; final marker present; committed offset matches all raw bytes |
| Muted stability | Raw hash unchanged across two reads two seconds apart |
| Retained phone queue after replay | Zero frame files, end markers or frozen requests |
| Recovered status | Fresh known mute, delivery connected, zero queued bytes and no active recording |

This passes the bounded capture/storage/delivery interruption check. It did not
restart either process, replace a bond or inject a lost response. Two caption-backlog
events occurred during replay; final processing completed. The final recognition
contained the after-unplug marker but did not match every before/end prompt word.
I opened the exact outage clip in Chrome without autoplay; owner listening to both
halves remains pending. Contiguous counters and journal offsets alone do not prove
spoken completeness. This short test does not establish whole-day/background use.

## Long offline capture and return

The owner returned with Pixel 10 after a longer recording. The installed collector
was still `0.4.3-freebee.7` / code 13, and its installed APK hash matched the locally
verified build. The official Bee package remained disabled. Active speech/summary
profiles were local MLX base and loopback Ollama `qwen3:8b`.

Before restoring the absent USB tunnel, I found two ended encrypted sessions:
23,784 frame files, two end markers and one frozen request. A private encrypted
queue snapshot retained all 23,814 files (36,566,016 tar bytes); its file inventory
matched the phone. No keys were copied. The receiver was kept running throughout
replay, with no phone or firmware upgrade.

After restoring only the selected Pixel 10 tunnel, all queued notifications arrived
and both journals finalized. The first observed empty queue and completed ingest
were about 20 minutes after arming the observer. This includes a short pre-tunnel
interval and the ten-second profiling sample below.

| Measurement | Long recording | Short recording |
|---|---:|---:|
| AAC duration | 3:14:26.816 | 10.368 seconds |
| Raw bytes | 11,667,142 | 10,802 |
| Complete bytes | 11,667,114 | 10,758 |
| Complete AAC frames | 182,294 | 162 |
| Preserved incomplete tail | 28 bytes | 44 bytes |
| Resynchronization discard | 0 bytes | 0 bytes |
| Phone frame files / received notifications | 23,762 / 23,762 | 22 / 22 |
| Durable journal batches | 496 | 1 |
| Detected counter gaps / missing notifications | 0 / 0 | 0 / 0 |

Every received notification was 491 bytes. All 23,761 counter deltas in the long
session were 31, consistent with the established AES-block stride. Journal offsets
are contiguous, final markers are present, committed offsets match all raw bytes,
and raw hashes stayed stable over two seconds. Verification read journals without
their recovery/truncation constructor.

About 30 seconds each from the long recording's beginning, middle and end decoded
to finite, nonzero PCM in memory. These are codec checks, not listening or semantic
accuracy evidence. The phone's notification-arrival span was 11,666.574 seconds;
its median interarrival was 495 ms and maximum was 3,914 ms, with no backwards
timestamps. Those are phone receipt times, not microphone acquisition times or an
independent radio-loss measurement.

Both entries reached `done`, with no processing error. The long final pass produced
1,908 ordered, finite timestamped segments / 11,440 words in 292.74 seconds, followed
by a local Ollama note. The short pass took 0.106 seconds and used extractive notes.
The observer's 25-minute limit ended during summarization; a subsequent direct
status check confirmed successful completion and fresh known mute, connected delivery,
zero queued bytes/sessions, no active recording and no retained frame/end/flight files.

The highest polled receiver RSS was about 1.71 GB, compared with roughly 100 MB
during ingest. This is process RSS, not complete system/GPU/Ollama memory accounting.
The owner reported several hours of use with the screen off/locked for most of it,
and confirmed expected audio near the beginning, middle and end. This is one
owner-confirmed long background capture/replay result; exact word/alignment accuracy,
repeatability and controlled battery/thermal measurements remain open.

The summary was generated, but its full-session coverage is not established. The
current single-request Ollama path uses an 8,192-token context configuration; this
recording has 11,440 transcript words. Episode-level evidence selection and bounded
summary construction need testing before richer context is added to that prompt.

### Measured replay bottleneck

Replay initially sustained about 8 KB/s and rose above 10 KB/s as the directory
shrank. A ten-second sampled method trace of `freebee-durable` attributed about
79.3% of its observed wall time to `DiskOutbox.frameFiles`; filename-regex compilation
alone accounted for 26.7%. The trace's 29,184 records matched its v3 dual-clock
header/method/thread tables with no unknown records or unbalanced transitions.
Sampling has overhead; these fractions describe the sample, not the whole run.

The source recompiles `Regex` per filename and lists/sorts the remaining frame
directory again during batch selection and acknowledged-frame pruning. That is a
measured phone-side replay cost. A useful next fix is a validated ordered frame
index rebuilt once from disk, with precompiled filename validation, preserving the
encrypted files, frozen requests and acknowledgement/deletion ordering. No such
optimization was installed during this observation.

## Away from the Mac

The current receiver is loopback-only, reached through the selected USB tunnel.
There is no configured LAN/public receiver. The phone can retain bounded encrypted
audio while that route is absent; captions and final notes wait for reconnection.
Keep the configured Pixel 10 with Bee and the collector service running. Physical
screen-off, long-duration, thermal/battery and radio-loss acceptance remain open.

Single press starts a recording and another press mutes/ends it. An open ordinary
session does not need a press per utterance. This setup starts cold-muted and has
no accepted speech-triggered unmute or silence-stop policy. Reconnect intent is
different from a new service lifecycle; do not assume a restart resumes capture.

## Remaining tests

| Test | Status |
|---|---|
| Current-build button capture, decode, delivery and fresh mute | Observed; owner confirms clear baseline audio and Chrome playback; exact ASR accuracy unscored |
| Capture across USB loss, then encrypted replay | Bounded transport/storage pass above; owner listening to both halves pending |
| Capture across receiver restart | Pending; the earlier idle restart does not cover this |
| Collector process interruption and retained finality | Pending |
| Pending Record superseded by actual Mute write ACK | Pending on hardware |
| Long offline/background capture and replay | 3:14:26.816 recovered and processed; owner reports mostly screen-off/locked and expected beginning/middle/end audio |
| Repeatability and heat/battery | Controlled measurements pending; this run does not establish whole-day reliability |
| Real radio loss/range and delayed callbacks | Pending |
| Wrist → Gadget → owner-browser source review | Pending on the separate phone/watch surface |
| Zoom, TalkBack, switch/voice and reduced motion | See [access acceptance](ACCESS_ACCEPTANCE.md) |
| Electrical microphone state, connector/debug wiring and recovery | Pending; no firmware write justified |

Follow [the test procedures](TESTING.md) one interruption at a time. Keep Bee's
button available. If hardware state is unknown, a closed receiver or USB route is
not a mute confirmation. Preserve queued audio; do not clear app data, unpair or
reset to recover a test.

## November 7 — returned code29 recording

Read-only investigation on the host Mac of the attached identity-verified Pixel10,
Beeholder 29, found one new long recording after the earlier offline trial. The
receiver had already finalized it and completed processing. No capture, service,
app, provisioning, bond or firmware command was issued. Existing recording and
inference profiles were preserved; this inspection ran decoding, not inference.

| Measurement | Result |
|---|---|
| Retained phone notifications / host journal notifications | 14,986 / 14,986 |
| Received raw audio | 7,358,126 bytes; contiguous finalized encrypted journal |
| Phone persistence | Source files, end marker and a final received-receipt file retained |
| Complete AAC frames / decoded frames | 28,741 / 28,741 |
| Decoded source duration | 1,839.424 seconds, about 30m39s |
| Rejected frames / resynchronization discard | 0 / 0 |
| Partial final tail | 202 bytes; retained, timing unverified |
| Packet counter | Observed AES-block stride31, no detected counter gaps |
| Processing | Done, no processing error,432 transcript segments and summary present |
| Final live state | Fresh known mute, queue0, no active session |

**Timing remains unresolved.** Phone notification timestamps span2,746.340 seconds,
about 45m46s. Their largest adjacent interval is 1.182 seconds, with none at least2s.
Each full five-minute bin contains roughly188–220 seconds of framed audio, so the
difference accumulates while packets are arriving rather than appearing as one
large timestamp gap. The catalog's start-to-ended_at interval is 3,058.932 seconds,
but the inspected server code assigns ended_at at host finalization. Its312.468
seconds after the last packet are not evidence of an additional capture gap.

The normal ingest interrupted=false flag is not independent continuity proof;
that code derives interruption from wake-specific reasons. Available bounded
Bluetooth history contained no matching connection events, which does not prove
there was no drop. No radio-level, exact intelligibility, playback-speed or
continuous-wall-time capture acceptance follows from successful codec decoding.
The phone's decrypted source hash was not independently compared to the host;
notification count, retained ciphertext hashes and final-receipt presence were checked.

Exact identity, timestamps, hashes, input/output metrics and bounded scripts remain
under ignored `private/home-return-20261107/` on the host Mac. The owner was asked about
quiet periods and playback speed; response is pending. A deliberately selected
known-duration reference would compare wall time, phone packet timestamps and
actual decoded samples. Do not fabricate silence or overwrite/reprocess the source
to make the clocks agree. Current source and receipts remain intact; no rollback
or device reset is needed.
