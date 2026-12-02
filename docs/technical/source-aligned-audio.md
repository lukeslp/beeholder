# Source-aligned audio and derived playback

Final transcription and owner playback consume the same 16 kHz mono signed
16-bit PCM windows, bounded to 30 seconds. The incremental decoder reuses the
pinned ADTS reassembler. A complete packet whose AAC payload cannot decode
contributes silence for its header-derived duration. Later retained frames keep
their positions. Unknown discarded bytes and incomplete tails receive no invented
time: the timeline is explicitly `retained-framed-audio`, with `unknown_loss` and
content-free byte/gap diagnostics. Transport gap reports also mark final capture
metrics uncertain. This timeline cannot reconstruct missing radio audio or an
unknown wall-clock gap. Live captions remain provisional.

All-corrupt or unframed input is unavailable, with `UndecodableAudio.info`
diagnostics and no published cache or model request. Final error entries retain
those diagnostics. Raw encrypted journals are never rewritten by normalization.

`PlaybackCache` stores a purgeable sibling `playback-cache/` directory, separate
from the library vault. It must be excluded from recovery archives. Manifests and
PCM chunks are independently authenticated/encrypted with the existing vault key
and separate associated-data names. A manifest commits only after all chunk
writes and directory synchronization complete. It records the raw SHA-256,
source generation/stat snapshot, normalized format, decoder implementation and
PyAV/libavcodec versions, sample count, per-chunk checksums and bounded diagnostics.
No decoded plaintext file is created. Cache chunks are at most 960,000 plaintext
bytes; journal reads are bounded by the existing record limit. Diagnostic gaps
are capped at 4,096; manifests/chunk counts also have explicit bounds.

The engine exposes one shared `engine.playback` manager. HTTP integration uses:

```python
result = engine.playback.wav_response(id, range_header, authorize=owner_check)
# result.status, result.headers, result.length, result.body
# Stream result.body. Do not join it into an in-memory response.
```

Run construction and stream iteration on a worker. The callback must recheck the
owner/source access contract. WAV responses implement single byte ranges,
including suffix and open-ended ranges; invalid/unsatisfiable ranges return 416.
The iterator yields at most 64 KiB per block and rechecks authorization, source
generation, retention/finality and cache invalidation before each block. A
requested range decrypts only its intersecting chunks. Corrupt cached chunks
trigger bounded rebuild from the original and identity verification before the
stream resumes. WAV's 32-bit size limit fails explicitly rather than wrapping.
The existing raw AAC endpoint can remain as a compatibility/download path.

`ensure(id, authorize=None)` builds or validates the committed cache and returns
its manifest. `ready(id)` returns committed metadata or `None`; chunk integrity
is checked upon use. `iter_pcm(id, manifest, authorize=None)` feeds final STT.
`invalidate(id)` fences builders/readers and removes derived files. Call it for
recording deletion and audio expiry. Startup completes cache cleanup for sources
already tombstoned or expired after an interrupted deletion. Source generation
changes independently stop old builders and streams, even without invalidation.
A new generation can rebuild from retained raw audio; cache presence grants no
inference permission and triggers no automatic historical transcription.

Synthetic checks cover corrupt head/middle/tail packets, alternate sample rates,
fragmented input, unknown byte loss, all-corrupt input, 61-second bounded windows,
identical API speech/playback samples, precise WAV ranges, targeted chunk reads,
corrupt-cache repair, restart reuse/cleanup and deletion/expiry/reprocess races.
These tests do not establish physical capture quality or model accuracy.
