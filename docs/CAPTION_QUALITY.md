# Caption quality on synthetic speech

I compared the current four-second caption windows with six-second windows,
the pinned upstream pause-aware chunker, and an experimental one-second overlap.
The small improvement from longer windows came with later first captions. I would
keep four seconds as the default, offer six seconds as an explicit accuracy option,
and finish the source transcript after recording ends. This evidence does not
support append-only overlapping captions.

## What I measured

On November 2, 2026, I generated three known utterances with the installed macOS
Samantha voice at 165 words/minute. They contain 52 reference words, speech that
crosses chunk boundaries, a 1.3-second internal pause and a 4.5-second trailing
pause. I also tested eight seconds of digital silence. The references are in
[the benchmark tool](../tools/benchmark_captions.py); no owner audio is used.

The tool encodes synthetic 16 kHz mono AAC, feeds it in 491-byte pieces through
the existing `beekit.transcribe.AacDecoder`, and uses the existing `Transcriber`
with its unchanged inference/filtering settings. It resolves the cached model
with `local_files_only=True` and sets both Hugging Face and Transformers offline
flags before importing model libraries. Temporary audio is removed. The JSON
contains metrics and reference counts rather than recognized text.

Model: `mlx-community/whisper-base-mlx`, cached revision
`1e3e249fb8d01c655324bd6841b1deadffd6d04c`. Environment: Apple Silicon,
macOS 27.2, mlx-whisper 0.4.3, PyAV 19.0.2 and NumPy 2.5.4. Three bounded trials
reused the same utterances with mode order rotated. They are repetitions of 52
words, not 156 independent reference words. The lexical errors were stable across
all three trials.

| Mode | Lexical errors per 52 words | WER | Repeated seam words per trial | First caption on the continuous boundary fixture, median |
|---|---:|---:|---:|---:|
| Current fixed 4 seconds | 2 | 3.85% | 0 | 4.062 s |
| Fixed 6 seconds | 1 | 1.92% | 0 | 6.082 s |
| Pause-aware, minimum 4 / maximum 12 seconds | 1 | 1.92% | 0 | 6.225 s |
| 4-second window / 1-second overlap, appended | 7 | 13.46% | 6 | 4.064 s |
| Final transcript | 1 | 1.92% | 0 | 6.225 s, after this fixture ended |

The two continuous utterances transcribed without lexical errors in four-second,
six-second, pause-aware and final modes. The paused fixture accounts for their
remaining differences. WER here lowercases and removes punctuation; a numeral
versus a spelled number can still count as a lexical substitution. This is not a
semantic accuracy score.

All modes returned zero words on the digital-silence fixture. No segment violated
its input window's timestamp bounds with a 100 ms tolerance. That check establishes
valid bounds, not accurate word-level alignment. Digital silence also does not
represent room noise, music, distant voices or quiet speech.

The overlap experiment repeated words at chunk seams. A deliberately limited text
suffix/prefix deduplicator reduced its lexical WER to 1.92% on this sample. I would
not deploy that heuristic: it can erase intentional repetitions and does not
recover word timestamps for partial segment replacement. A real overlap path needs
source-time revision or alignment, rather than appending every hypothesis.

## Latency and scope

First-caption times above simulate real-time audio availability plus a single ASR
worker using measured processing durations. They are not measured phone-to-screen
latency. The benchmark does not drive Engine's pending-job cap, network delivery,
status events or browser rendering. It mirrors the present fixed windows and
quarter-second tail threshold while directly exercising the existing decoder and
transcriber. The final mode decodes the complete AAC and uses a full window; every
fixture is shorter than the application's 30-second final-processing window.

The existing one-second silence warm-up took 0.264 seconds. It did not eliminate
all first-speech work: the first measured four-second garden chunk took about
0.460 seconds, while subsequent comparable chunks took about 0.063 seconds.
The continuous boundary fixture's slowest measured per-window processing was
0.063 seconds for four-second captions and 0.082 seconds for six-second captions.
Compilation, shape caching, thermal state and competing work can change those
numbers. These results do not establish all-day worker capacity or a latency
service level.

## What I would change next

1. Keep the faster four-second default and final replacement. Make the caption
   accuracy/latency tradeoff explicit if adding a six-second setting.
2. Exercise final transcript replacement, paused speech and silence through the
   actual encrypted ingest path. Keep final text and source timestamps distinct
   from provisional captions.
3. Before adopting pause-aware or overlapping revisions, test longer synthetic
   speech, intentional repetitions, names, numbers, low volume and room noise.
   Then run an owner-confirmed spoken test on Bee. This tiny TTS sample cannot
   justify claims about the hardware acoustic path or natural conversation.

## Reproduce

The existing project dependencies, installed Samantha voice and cached base model
are required. The tool fails when the voice/model is absent; it does not download
one or fall back to a service.

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  uv run --frozen python tools/benchmark_captions.py --overlap --trials 3 \
  --output private/caption-benchmark/metrics.json
uv run --frozen pytest -q tests/test_caption_benchmark.py
```

The offline unit tests verify word-error alignment, silence accounting, chunk/tail
coverage, overlap diagnostics, serialized-worker timing and timestamp-bound checks.
They do not load a model. The benchmark itself performed the local model runs.
