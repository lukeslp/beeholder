# Deployment log

Dated status notes from my own test phones and Macs. Each entry describes the deployment at that checkpoint; later entries
supersede earlier ones. The [roadmap](ROADMAP.md) covers what comes next.

## December 2: capture path restored, code35 on Pixel10

Nothing had reached the host Mac since November 10. A November 15 workspace sweep removed
the Python environment the receiver, the inference Mac tunnel and backup ran from. A logged-out
Homebrew Tailscale daemon left the private HTTPS route without a Serve mapping, and
Tailscale on the Pixel10 had stopped. The handoff lists each fix.
The receiver runs the November 8 decoder release again (`55d7ea65`). The phone delivered
14 recordings from November 10, and all 14 now have transcripts and summaries. Four of
them first failed while the tunnel was down; one explicit retry each fixed them.

The inference Mac was not cabled to the host Mac at first, so the tunnel ran over the private LAN with
the new `--route prefer-direct` option and strict host-key checking. That evening I
recabled the inference Mac to the host Mac's free Thunderbolt port. A restart moved the tunnel back to
the direct link, and speech and summaries answer through it. The daily backup verified
again (snapshot `20261203T000846-d7fae3ea`, receipt checked on the inference Mac) once two things
were in place: the cable, and the receipt step's pinned guard module, which the sweep
had also deleted. The previous verified backup was from November 15.

Pixel10 then moved from code34 to code35 / `0.7.2-beeholder.1` through a compatible
in-place update. Signer and UID were verified, and all 307,219 checkpointed encrypted
source files were byte-identical afterward, with no extras or missing files. The phone
was freshly muted with an empty queue before the update. Afterward, one ordinary
Connect brought back a fresh muted link with all five command capabilities and no Record
request. Code35 adds the neutral "your Mac" labels to the daily review merged from code34.
It passed 507 JVM tests with lint at 0 errors / 18 warnings; emulator checks were not
rerun. The Transcript review panel did not appear, because the November 8 read access
has expired, so I have not seen the new label on the device. Samsung and Pixel9a remain
code29, and Gadget is unchanged. No firmware, key or bond changed.

## November 8, later: code34 daily review

Pixel10 moved from code32 to code34 / `0.7.1-beeholder.1` through compatible 32→33
and 33→34 updates, built from `codex/beeholder-daily-review`. Signer and UID were
verified, and all 263,272 checkpointed encrypted source files were byte-identical
afterward, with no extras or missing files. Recordings gains a Transcript review
panel with timed rows, Play from a chosen segment, and word or speaker correction
with Leave unknown. The build passed 507 JVM tests, 25 emulator checks, 1,032 Python
tests and 76 receiver tests, with lint at 0 errors / 22 warnings. Owner listening,
word and speaker review and assistive-input acceptance stayed open. The
[daily review record](technical/2026-11-08-daily-review.md) has the details. This
branch was not merged into `main` until December 2, so `main` kept describing
code32 in the meantime.

## November 8

Pixel10 runs code32 / `0.6.2-beeholder.1`.
The compatible31→32 update preserved signer/UID and all 263,271 checkpointed encrypted
files exactly. The earlier code31 recovery preserved its 260,458-file deployment
baseline; later recovery advanced one mutable delivery cursor while all 196,427
original audio-frame files remained unchanged. The
[code32 update record](technical/2026-11-08-code32-update.md) separates those
checks. The [two-minute reference](technical/2026-11-08-timed-reference.md)
preserves its clock within quarter-second analysis resolution and has a complete
phone receipt. Phone playback reached its end, and the owner confirmed the recording
sounds good.
The [legacy host decoder repair](technical/2026-11-08-legacy-decoder.md) is
deployed from 3478aa2, with all 66 original journals unchanged and 1,031 tests passing.
The selected long-recording retry completed with 544 transcript segments and a
summary, with damaged intervals and unknown timing retained. All 66 source journals
remain unchanged, and the phone queue has drained with fresh mute confirmed.
Samsung and Pixel9a remain code29; Gadget installations are unchanged.

## November 7

All three phones ran Beeholder code29 /
0.5.9-beeholder.1, built from `main` and installed in place with signers, UIDs and
retained recordings preserved. Bee is bonded to Pixel10. Its physical button works
there after Connect, after a real disconnect and reconnect, after the phone redials
a dropped link, and on the fresh code29 link. That fix (code27) makes ordinary muted
Connect request Bee's session nonce, then mute again
([cold-button note](technical/2026-11-06-cold-button-initialization.md)).
Code28 and code29 add Settings → Import Bee audio key file for a fresh install. The
Samsung could not establish a connection or bond; a restriction to the existing
bonded phone is inferred, not a verified security policy
([second-phone note](technical/2026-11-07-second-phone.md)). The receiver is
unchanged. Android passes 443 JVM tests with lint at 0 errors.
Per-device outcomes keep installation, setup, capture,
playback and delivery separate. Gadget stays at 18 on Samsung and 17 elsewhere.
All three phones have verified TLS wireless ADB. The experimental muted Connect is
still built in, off by default, and superseded by ordinary Connect.

## Button actions candidate

The [code30 candidate](BUTTON_ACTIONS.md) adds owned Settings for double-press
and hold assignments, a bounded short-note limit and named Start/Finish short-note
controls. It preserves existing preferences and stock single-press Record/Mute.
The installed baseline remains code29. Candidate build, synthetic interaction and
physical gesture acceptance are recorded separately; no firmware change is needed.

## Compact candidate, November 6 (now part of code27)

The [current compact integration](COMPACT_CURRENT23_20261106.md) preserves
Beeholder 23's Bee/Recordings split and consent binding. It passes 374 JVM/65 native
cases and was installed on Samsung as exact APK 22cf43b9…, keeping the existing
signer and data. Other 23 deployment receipts remain separate. Samsung's Gadget
is 18/f39aa235; other devices' 17 records are unchanged. One actual quiet
cover/inner/cover round trip preserves both drafts; Bee's unchanged temporary
sample is cleaned without saving and Gadget's input is preserved. TalkBack stayed
off. Process-death and live hardware actions remain separate. The isolated
muted-start24 artifact is historical. Combined26 retains this UI fix; merging
its default-off experiment does not establish hardware acceptance.

## Native compact-layout follow-up, November 5

The [November 5 native status correction](COMPACT_COLLECTOR_20261105.md)
keeps capture and receiver state readable at narrow widths and larger text.
Its separate v8/code14 collector was a source candidate at that checkpoint.
The later owned-app compact integration and bounded Samsung cover/inner/cover
observations are recorded above; neither establishes assistive-input acceptance.

## Earlier measurements

I confirmed the speech in a **5.440-second** recording, decoded as 16 kHz mono AAC
and transcribed/indexed locally. Real-time replay reached its first caption in
**4.827 seconds**, final processing in **6.177 seconds**. A separate fresh-connection
capture decoded **2.112 seconds**, with a **44-byte** partial tail. A failed acoustic
calibration and counter-diagnostic correction remain in my
investigation log.

Mac migration preserved **4 entries / 74,953 raw audio bytes**, matching all four raw
hashes before removing legacy application plaintext. That historical source
checkpoint passed **416 Python tests**. The Android build installed at that time,
**0.4.3-freebee.7 / code 13**, passed **150 unit tests** and lint
**0 errors / 43 warnings**. V7 passed ordinary muted controls,
pending Connect-to-Disconnect cancellation and a muted receiver restart, ending
with fresh mute, an empty queue and authenticated delivery. No recording started
in those checks; the native network banner was not observed.

On receiver source `b400a63`, the v7 physical-button baseline produced an
owner-confirmed clear **11.328-second** recording. A bounded USB-loss capture
replayed successfully. A later return recovered **3:14:26.816** of mostly
screen-off/locked capture, with owner-confirmed beginning/middle/end playback.
That replay took about 20 minutes and exposed a phone delivery bottleneck.
[Measurements and limits](HARDWARE_ACCEPTANCE.md) keep these historical
observations separate from the later code27/code29 physical trials above. Neither
set closes all current interruption or daily-use acceptance.

Capture preemption requires both fresh settled-ACK and independent-write capabilities.
Connect cancellation has its own fresh capability and waits for local closure and
recording finality. Failed final markers remain retryable; a lifecycle failure needs
a new service instance before connection control resumes. Exact ASR accuracy,
receiver/collector interruption capture and physical pending-Record cancellation
remain open.

At the historical Gadget code16 checkpoint, **0.11.1-bee.1** passed **304 JVM tests**,
lint **0 errors / 20 warnings** and 242-file source verification. The November 4
installed Pixel 9a build was **0.11.1-agent-dev / code 15**, with its source and
signer verified for the compatible upgrade. The Pixel 10 was unavailable; its
historical code13 identity then needed a fresh check. Current Gadget installations
are code18 on Samsung and code17 elsewhere. The synthetic browser
Open/Bookmark path passed, including scope revocation. The synthetic watch file
still needs manual import, source selection and the physical watch/phone handoff.
