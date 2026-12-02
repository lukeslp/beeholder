# November 8: legacy AAC decoder repair

The preserved long source exposed two decoder failures. Neither repair changes
recorded audio, phone source, keys, pairing or firmware.

## Reproduction and fix

A damaged AAC payload with ADTS channel configuration7 reaches the rejected-packet
fallback. That configuration represents eight channels. On PyAV19.0.2, enumerating
a newly allocated planar7.1 frame raises `plane index 8 out of range for 8 planes`.
A synthetic mono tone with one damaged payload and altered channel bits reproduces
the exception. The seven-configuration regression passed for1–6 and failed for7
before the fix. Use a packed-float silence frame for that fallback configuration;
all other fallback formats and valid decoded content retain their existing paths.
The known damaged interval remains explicit rather than discarding the valid tail.

Passing that point exposed cumulative output rounding across resampler transitions.
A synthetic repeated44.1/16kHz stream reproduced the final clock-check failure.
Flush and align each format/rate boundary to the rounded rational source clock,
allowing at most one sample per boundary. Hold one pending sample so a boundary
can trim it without retracting already yielded playback/transcription data. Record
alignment events and signed sample adjustments. Discrepancies larger than one sample
still fail closed; an injected ten-sample discrepancy regression verifies that rule.

Decoder identity advances to `source-pcm-v2` so existing derived PCM caches cannot
silently stand in for the new algorithm. Encrypted original journals are untouched.
[PyAV's audio documentation](https://pyav.basswood.io/docs/stable/api/audio.html)
distinguishes packed and planar formats and documents resampler flush semantics.
The plane failure itself was reproduced against the installed library.

## Read-only full-source verification

The selected source contains86,416,491 raw bytes in 176,001 retained notifications.
A complete read through its final marker now produces720 bounded PCM windows:

| Check | Result |
|---|---|
| Complete ADTS packets |337,046 |
| Decoded frames |336,285 |
| Rejected packets |755 |
| Unusable-rate headers |6 |
| Framed source clock |21,573.510530612s |
| Decoded portion |21,522.24s |
| Known undecodable framed duration |51.270530612s |
| Resynchronization bytes |40,762 |
| Partial tail bytes |250 |
| Boundary alignment |7 events, net−7 samples |
| Output samples |345,176,168 |
| Source ciphertext before/after |Identical |

The framed clock is not independently verified wall time. Unknown loss remains
true; resynchronization and unusable headers have no invented missing duration.
Rejected packets use explicit silence only for their framed intervals. This does
not repair the older recording's distinct packet-time/decode discrepancy.
No model was called for this verification, and no plaintext audio was retained.

## Qualification and preservation

The canonical-source test suite passes 1,031 tests. Both reproductions failed before
the corresponding fixes. Focused audio/playback tests and the fail-closed guard
pass. The source is tested through explicit canonical `PYTHONPATH`; the shared
virtualenv's editable application otherwise points at a different checkout.

A new encrypted backup independently verified all 66 retained audio journals and 75
objects, with every file hash matching. The selected ciphertext also has a private
local copy and pre-decode hash. Original phone preservation archives remain intact.

The fix is deployed from source 3478aa2 in a new immutable runtime release. Its49-file
startup identity is 55d7ea65…; only `audio.py` differs from the verified prior runtime,
which remains available for rollback. The staged runtime passed 115 focused tests.
All 66 original journal ciphertext hashes matched before/after cutover and public
configuration stayed byte-identical. The phone reconnected fresh and muted, with
no phone capture command sent; its old zero-byte queue remains separate.

One selected failed recording was explicitly submitted once through the existing
authenticated reprocess route with its current revision. It completed in 813 seconds
using the committed720-window `source-pcm-v2` cache, saving544 transcript segments
and a summary with no processing error. Segment timestamps are finite, bounded and
nondecreasing; transcript timeline/decoder and existing speech-profile provenance
match. All 66 original ciphertext journal hashes still match after processing, with
no additional journals or source changes. No other historical recording was selected
for retry. Unknown-loss and 755 rejected-packet diagnostics remain attached.

This establishes processing and preservation, not human-verified word accuracy.
After completion, two fresh full idle gates at 00:38Z on November 9 UTC (November 8
Pacific) confirmed mute, zero queued bytes/sessions and zero live recordings. The
previous phone queue has drained; this is an observation, not proof the host decoder
change caused that drain. A second independently verified encrypted backup includes
the new transcript/summary and again authenticates66 journals/75 objects/all hashes. Private receipts and numeric checks live under
`private/legacy-decoder-20261108/`.
