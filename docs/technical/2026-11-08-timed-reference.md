# November 8: known-duration reference on Pixel10

The code31 trial preserves the reference clock within the analysis resolution.
It does not reproduce the earlier long recording's large duration discrepancy.
Phone playback later reached its end, and the owner confirmed the recording is good.
This completes the selected clip's listening check.

## Method

A synthetic mono16kHz reference contains exactly 1,920,000 samples:120 seconds,
changing tone every ten seconds, with a quiet interval from 40 to 60 seconds.
The expected frequencies are 440,550,660,770Hz, then silence, then880,990,1100,
1210,1320,1430Hz. The owner confirmed hearing the speaker reference. The host Mac's
original output-mute setting was restored after preview and full playback.

Pixel10 was reattached and identity-verified. Two other recordings had arrived
since the earlier baseline; those were kept separate from the explicit new test
identity. An authenticated app Record command acknowledged in 0.519s. The full
reference played once, with afplay returning success; its 122.382s process lifetime
includes startup/drain and is not the sample duration. Capture includes padding
before and after the reference, so the saved recording is longer than two minutes.

The owner reported completing the requested physical stop. An overlapping app
Mute request failed to acknowledge. Subsequent fresh state and finalization
confirmed mute; this overlap is not recorded as successful command acknowledgment.
A later quiet Mute request acknowledged in 0.512s without starting capture.

## Results

| Check | Observed result |
|---|---|
| Complete recording decode |232.192s,3,715,072 samples |
| Phone packet timestamp span |232.060s |
| Largest adjacent packet timestamp gap |0.360s |
| Raw retained bytes |928,972 |
| Phone/host notifications |1,892 on each |
| Complete AAC frames |3,628; all decode |
| Decoder rejection/resynchronization |Zero skipped packets, unusable headers or discarded bytes |
| Partial final source |Seven bytes retained; unknown-timing flag remains |
| Counter diagnostic |Observed AES block stride, zero detected gaps; not independent radio-loss proof |
| Acoustic reference edge span |119.75s in quarter-second analysis windows |
| Quiet interval edge span |20.25s in the same windows |
| Tone sequence |All ten expected frequencies detected in order |
| Delivery |Host finalized/processed; phone retains source/end marker and exact final received receipt |
| Phone presentation |The selected test recording shows a complete receipt and enabled Play; audio was not started |

The reference appears around0:48–2:48 in the saved recording. The quiet interval
appears around1:28–1:48. Some low-frequency spectral detections are intermittent;
the longest continuous detected run is not a measure of missing audio. First/last
edges provide the bounded timing comparison above. No audio was stretched, filled
or rewritten. The seven-byte tail still warrants conservative unknown-duration
diagnostics and does not establish a complete uninterrupted recording in general.

The decoded clock differs from packet arrival span by 0.132s over this232-second
capture. This is evidence for this bounded run; it neither explains nor repairs
the earlier45m46 packet-span/30m39 decode observation. It also does not establish
sustained long-to-next-recording throughput. Phone playback quality is separately
accepted by the owner's subsequent listening confirmation.

Private identities, ciphertext hashes, numeric analysis, reference and stop
receipts are under `private/two-minute-20261108/`. PCM was decoded in memory;
no speech/transcript content or plaintext recording artifact was added to Git.
The phone/host notification-count comparison and phone final receipt are not an
independent decrypted phone-to-host byte-hash comparison. The older recording's
recovery remains separate; global empty-queue acceptance is not claimed.

## Receipt follow-up

A deterministic regression reproduced command-file lookup/save waiting behind a
blocked retained-source finalization. Code32 / `0.6.2-beeholder.1` gives command
files a separate lock while serializing quota/rename/accounting under a short
file-I/O lock. Neither path acquires the queue monitor from that I/O lock.
The regression failed on code31 and passes after the split. Qualification passes
499 JVM/48 Python/23 emulator checks, lint 0 errors/18 warnings, with 212 source
inputs matching APK `6eb9b60e60d4…`.

This addresses a demonstrated software stall that could expire acknowledgment
freshness. The real overlapping-stop failure's exact cause remains uncertain.
While the owner was away, Pixel10 remained on code31 and no second capture or
phone update was started. On return, the [preserving code32 update](2026-11-08-code32-update.md)
completed, followed by the owner's confirmation that the recording is good. The
legacy host decoder failure and unresolved old phone queue remain separate work.
