# Local “hey geepers” wake preparation and benchmark

**Measured, 2026-11-04: this profile fails the activation gate.** The real
sherpa-onnx CPU detector accepted 20/30 held-out synthetic positive utterances
(66.7%) and produced 51 false activations over 2.01953 hours of repeated negative
speech (25.253/hour). The prepared bundle records `activation_approved: false`.
A compatible Android build must refuse Arm with `quality_gate`; this preparation
does not enable listening or constitute phone/device acceptance.

## Model and runtime provenance

The pinned catalog is [`tools/wake-model.json`](../../tools/wake-model.json).
It describes the official English GigaSpeech 3.3M int8 KWS model and the official
sherpa-onnx 2.0.1 Android AAR. Every imported file has an exact SHA256 and size.
The three int8 ONNX weights total 5,248,524 bytes. Model assets and runtime remain
under ignored `private/`; no binaries, private audio, credentials or real
recordings are tracked by this work.

- [Official pretrained-model documentation](https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html)
  identifies the target model and download.
- The **actual downloaded archive's README** declares `Apache License 2.0`,
  GigaSpeech XL (10,000 hours), and BPE tokens. The
  [maintainer's issue #3802 clarification](https://github.com/k2-fsa/sherpa-onnx/issues/3802#issuecomment-6415898531)
  explicitly covers both pretrained KWS models; [#3760](https://github.com/k2-fsa/sherpa-onnx/issues/3760)
  points to that clarification. This is model-specific evidence, rather than
  an inference from the runtime's license.
- [Runtime license at v2.0.1](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.1/LICENSE)
  is independently recorded. The downloaded AAR hash matched its official
  GitHub release asset digest. The older model release supplies no server-side
  asset digest; the catalog pins the measured official HTTPS download.

| Identity | SHA256 |
| --- | --- |
| Official model archive | `f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a` |
| Android AAR 2.0.1 | `a8d09d1d32f3eb8520482c6d3d43fae674681c5b050385967c70a3c2c9bf0ee7` |
| Frozen detector profile | `86e3b312ed3389987ea4c18ca82754d20b91ac5f48a2859a44956c272289e036` |
| Bound final benchmark receipt | `bc3d465c38345f703998626e7b34b50fda1da767f935071055f7c7707a9057b6` |

The receipt is [`wake-evaluation-2026-11-04.json`](wake-evaluation-2026-11-04.json).
It contains source identities and measurements, without speech content. Its
input WAVs and original fictional synthesis prompts remain private local
fixtures. Dataset/exclusion binding and the stricter distinct-duration gate
were attached after the single frozen-profile inference run; detection counts,
audio durations and timing measurements were unchanged. No further inference
or tuning followed the held-out result.

## Measurements and limits

A separate tuning split used three positives and three near-match negatives,
with locally installed Samantha, Daniel and Karen voices. Exactly two bounded
refinements were tried. The original baseline had the highest tuning detection
rate and was selected **before** opening held-out detector results.

| Tuning profile | Score / threshold / trailing blanks | Positive hits | Negative hits |
| --- | --- | --- | --- |
| Baseline, GEEPERS BPE | 1.5 / 0.25 / 2 | 2/3 | 1 |
| Refinement 1, additional JEEPERS phonetic alias | 1.5 / 0.5 / 2 | 1/3 | 0 |
| Refinement 2, same alias | 2.0 / 0.35 / 1 | 1/3 | 1 |

The final baseline uses `▁HE Y ▁G E E PER S @hey_geepers`. Held-out positives
combine three synthetic voices with ten different post-wake requests and four
speaking rates. Their file hashes do not overlap tuning. A “hit” here means
exactly one detection somewhere in the whole phrase-plus-request utterance.
This does **not** measure acoustic wake boundaries, request-front trimming,
owner pronunciation, or performance on actual Bee AAC audio.

Negative speech contains original fictional sentences with nearby phrases
such as “hey keepers,” “beekeepers,” “the jeep,” and ordinary conversation.
There are **149.681 seconds of distinct rendered negative speech** across three
voices. These sources were repeated continuously as follows; repeats are
stress exposure, not independent speech coverage.

| Negative source | Repetitions | Speech seconds | False activations |
| --- | ---: | ---: | ---: |
| Samantha | 49 | 2441.700625 | 0 |
| Daniel | 46 | 2426.678250 | 37 |
| Karen | 51 | 2401.931063 | 14 |

Additional controls contained 12 seconds of deterministic startup clicks and
31 seconds of synthetic negative speech with inserted 100 ms gaps. Both had
zero detections. Their 43 seconds are excluded from the speech-duration gate
and false-activation denominator. The one-second decoder flush per source is
also excluded from exposure duration.

The benchmark processed 7409.873 total source seconds in 83.627 seconds on
The host Mac/macOS arm64, using Python 3.12.15 and sherpa-onnx 2.0.1 CPU, one thread.
Measured real-time factor was **0.01129**. Process peak RSS was **100,909,056 bytes**
(about 96.2 MiB), including Python and the model. These are desktop measurements;
Android JNI throughput, memory, battery and thermals remain **Unavailable**.

The gate now requires at least 30 held-out positive cases with >=90% exactly-one
hits, >=2 hours of SHA-deduplicated negative speech, and <=1 false activation
per distinct speech hour. All repeated false triggers are counted against that
conservative denominator; easy repetitions cannot dilute a failed quality gate.
The repeated-stress false activation rate is reported separately. Repeated exposure and non-speech controls cannot inflate
coverage. This run fails detection and false activation thresholds, and the
required two hours of distinct negative speech remain **Unavailable**. No
physical or owner-speech acceptance was attempted. Improvement requires a new
reviewed profile and fresh held-out data; this run used its two refinement
cycles and stops here.

## Reproducible preparation

Preparation verifies pinned sizes/hashes, extracts only expected regular tar
members, rejects extra files/symlinks, and publishes a complete bundle by
same-filesystem rename after file/directory flushes. Existing bundles are
verified without overwriting them. There is no automatic download, inference,
phone connection or activation.

```sh
python3 tools/prepare_wake_model.py prepare \
  --archive /absolute/path/to/model.tar.bz2 \
  --aar /absolute/path/to/sherpa-onnx-2.0.1.aar \
  --output private/wake-prepared
python3 tools/prepare_wake_model.py verify --output private/wake-prepared
```

Alternatively, `prepare --download --output private/wake-prepared` explicitly
fetches only the two pinned official release URLs. The local evaluation runtime
is isolated from the application environment:

```sh
uv venv --python 3.12 private/wake-env
uv pip install --python private/wake-env/bin/python \
  sherpa-onnx==2.0.1 numpy==2.5.4 sentencepiece==0.2.2
python3 tools/evaluate_wake.py generate-synthetic \
  --split tuning --output private/wake-evaluation/tuning
python3 tools/evaluate_wake.py generate-synthetic \
  --split held_out --output private/wake-evaluation/held-out
private/wake-env/bin/python tools/evaluate_wake.py run \
  --prepared private/wake-prepared \
  --dataset private/wake-evaluation/held-out/dataset.json \
  --tuning-dataset private/wake-evaluation/tuning/dataset.json \
  --output private/wake-evaluation/result.json
python3 tools/prepare_wake_model.py qualify \
  --source private/wake-prepared \
  --report private/wake-evaluation/result.json \
  --output private/wake-qualified
```

Generated fixtures alone intentionally cannot pass the distinct-duration gate.
For future qualification, an explicit licensed/synthetic dataset needs enough
distinct speech; the loader accepts only hash-bound mono16k PCM16 WAVs, limits
individual file size/duration, bounds JSON/items, and limits aggregate exposure
to eight hours. Different macOS voice revisions may produce different WAVs;
receipts bind actual files rather than treating synthesis as bit-reproducible.

`qualify` binds the pristine model manifest, canonical detector profile,
dataset identities, row measurements, and explicit tuning exclusion set. It
recomputes the gate rather than trusting a report boolean. It publishes a new
bundle with `evaluation.json` and its hash in `manifest.json`, retaining the
original. This is a local consistency receipt, not a cryptographic attestation
that inference was executed. A false receipt leaves activation disabled.

## Android asset contract

Build tooling takes the prepared `model/` directory and sibling runtime AAR.
All immutable model filenames are in the catalog. The runtime must validate
model hashes and the receipt before Arm, and remain disarmed after restart.
The pinned [Kotlin API](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.1/sherpa-onnx/kotlin-api/KeywordSpotter.kt)
uses `KeywordSpotter`, `OnlineModelConfig`, `OnlineTransducerModelConfig`,
`KeywordSpotterConfig`, and `FeatureConfig(sampleRate=16000)`. Call
`createStream()`, `stream.acceptWaveform(FloatArray, 16000)`,
`isReady(stream)`, `decode(stream)`, `getResult(stream)`, and `reset(stream)`;
release both stream and engine. Float PCM must be scaled to [-1,1].
The Android and desktop evaluators use the same model, runtime release and
parameters, but are distinct platform binaries. APK/native load verification
and the local capture/trim state-machine tests are separate evidence.

For this run the final verified bundle is
`private/wake-qualified-final/model` with
`private/wake-qualified-final/runtime/sherpa-onnx-2.0.1.aar` in the model-preparation
worktree. Its activation flag is false. Preserve it as failed benchmark evidence;
do not bypass the gate for a hardware window.
