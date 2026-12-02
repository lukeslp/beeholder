# New phoneme wake-word phase — 2026-11-05

**Measured outcome: failed; activation remains disabled.** The sole final run
achieved 24/36 nominal phrase-window successes (66.7%) with zero false
activations across 7771.2615 s of distinct negative speech. Independent positive
coverage was also insufficient: 9 distinct wake-prefix artifacts, 3 overlapping
development, leaving only 6 unseen source clips. The actual owner/device gate
remains unavailable. This was a new phoneme-based model phase, not a refinement of the
exhausted English BPE experiments. The failed results in `WAKE_WORD.md` and the
original `tools/wake-model.json` remain unchanged. No phone assets, service, or
activation settings are changed by preparing or evaluating this phase.

## Frozen inputs before inference

The authoritative protocol is `tools/wake-phase-2026-11-05.json`, SHA-256
`85b2c39b6c6a9fcd24454f62451c3972c3eb827c2795475744fb2ba63ee8b9db`.
The baseline catalog is `tools/wake-model-phoneme.json`, canonical JSON SHA-256
`bc105e4bc062aa4da59fdb870735fadd0a54247a698df0e033733125202e20c3`.
Its file SHA-256 is
`648340e10ef6d34dfd487239b64b85d56b57274b4a15da8be129d81681b4b658`.

**Observed:** corpus creation, asset verification, and static API inspection have
completed. The coordinator independently reviewed the protocol and candidate
before the first constructor. **Measured:** development and final load and
decode successfully on pinned host runtime 2.0.1. The coordinator reviewed the
exact selection and implementation before authorizing the sole final run.
Actual owner pronunciation, Bee acoustic performance, Android sustained power,
and request-front preservation remain physical acceptance items.

| Split | Frozen manifest SHA-256 | Composition |
| --- | --- | --- |
| Development | `1524375313cfeaefe2133d55de7c92b2e9e358efe3d44caddd0144dca5edb680` | 12 unique synthetic requests, 4 near-matches, 4 dev-clean chapters; 657.5448125 s licensed speech; 669.0203125 s total negative speech |
| Final | `be0ff6babfd770a48ff686171f34c43795d7ab320a47559907745096f5d6778f` | 36 unique synthetic requests, 8 different near-matches, 35 test-clean chapters; 7749.870625 s licensed speech; 7771.2615 s total negative speech |

The exact metadata manifests are retained under
`docs/benchmarks/fixtures/wake-phoneme-2026-11-05/`. Audio stays in the ignored
`private/wake-phase-2026-11-05/{dev-corpus,final-corpus}/` directories. The
development split has 20 WAVs and 105 negative source components; final has 79
WAVs and 1034 negative source components. Both stay below 1000 files and eight
hours per run. Final exposure including positives is 7930.840875 s.

Each chapter is assembled in sorted source order. The builder skips repeated
normalized text and literal target phrases, and stops only after a complete
chapter passes the predeclared duration. It does not use detector results to
select audio. Component FLAC hashes, source IDs, text hashes, frame counts, and
ordered component-inventory hashes prevent rearranging, reencoding, repeating,
or changing voice/speed from increasing distinct negative coverage. Development
text is excluded before final chapter assembly, and the evaluator independently
checks disjoint underlying component IDs, hashes, and text hashes. The common
positive wake phrase is the sole permitted cross-split component exception;
the 48 request sentences are distinct across both splits. **This phrase
exception was inadequate for independent positive coverage:** different trailing
requests do not create independent wake-prefix realizations. The separate
qualification assessment below rejects that inflation without rewriting the
original protocol, corpus, or raw detector report.

**Observed source provenance:** [OpenSLR SLR12](https://www.openslr.org/12)
publishes LibriSpeech at 16 kHz under CC BY 4.0, derived from LibriVox audiobooks.
Attribution: Vassil Panayotov, Guoguo Chen, Daniel Povey, Sanjeev Khudanpur,
*LibriSpeech: an ASR corpus based on public domain audio books*, ICASSP 2015.
See the [license](https://creativecommons.org/licenses/by/4.0/).

| Official archive | Bytes | Official MD5 | Measured SHA-256 |
| --- | ---: | --- | --- |
| `dev-clean.tar.gz` | 337926286 | `42e2234ba48799c1f50f24a7926300a1` | `76f87d090650617fca0cac8f88b9416e0ebf80350acb97b343a85fa903728ab3` |
| `test-clean.tar.gz` | 346663984 | `32fa31d27d2e1cad72775fee3f4849a9` | `39fde525e59672dc6d1551919b1478f724438a95aa55f874b576be21967e6c23` |

Positive audio uses original fictional sentences rendered locally by macOS
`say` at 165 words/minute. Each request is used once, rather than counting voice
or speed variations as new request cases. The phrase and request are rendered
separately and assembled with 0.4 s lead silence and 0.2 s separation. The
rendered phrase's exact frame interval is annotated. This permits a bounded
phrase-window check, but includes renderer pauses and is less natural than
continuous owner speech. It does not establish acoustic-end latency or prove
that a live request loses no beginning. Runtime/voice changes may produce
different audio; preserve the frozen WAVs for this phase instead of replacing
their hashes after observing results.

## Candidate, licensing, and API evidence

**Observed:** the [official pretrained model documentation](https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html)
lists the `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20` phone-based model.
The official release archive is 32885699 bytes and its SHA-256 is
`68447f4fbc67e70eee3a93961f36e81e98f47aef73ce7e7ca00885c6cd3616a6`.
Its 26 members contain no README or license file. The
[upstream collaborator's licensing statement](https://github.com/k2-fsa/sherpa-onnx/issues/3802#issuecomment-6415898531)
explicitly names this model and states Apache 2.0; it links the
[model card](https://www.modelscope.cn/models/pkufool/icefall-kws-zipformer-zh-en-3M-2025-12-20).
The catalog records this external evidence rather than inventing an archive
license. The [runtime license](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.1/LICENSE)
is pinned separately.

Static ONNX metadata identifies `model_type=zipformer2`, version 1, chunk-16
encoder, decoder context size 2, vocabulary size 263, and joiner dimension 320.
The runtime stays **2.0.1**: exact Android AAR SHA-256
`a8d09d1d32f3eb8520482c6d3d43fae674681c5b050385967c70a3c2c9bf0ee7`,
49441341 bytes. No binary upgrade is part of this phase.

**Inferred before constructor testing:** the model family and pinned Python API
fit the existing runtime. Version 2.0.1 exposes the required detector constructor,
and its [KeywordResult binding](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.1/sherpa-onnx/python/csrc/keyword-spotter.cc)
exposes token timestamps. The high-level convenience method returns a string;
the new evaluator reads the pinned underlying result to retain timestamps.
Actual loading and decoding must still succeed in the reserved development run
before calling compatibility measured.

Exact native integration contract if subsequently qualified:

| Setting | Required value |
| --- | --- |
| Encoder | `encoder-epoch-13-avg-2-chunk-16-left-64.int8.onnx` |
| Decoder | `decoder-epoch-13-avg-2-chunk-16-left-64.onnx` — float decoder, not the old int8 filename |
| Joiner | `joiner-epoch-13-avg-2-chunk-16-left-64.int8.onnx` |
| Tokens | `tokens.txt` from this archive, not the old BPE vocabulary |
| Model type | `zipformer2` |
| Keywords | `HH EY1 JH IY1 P ER0 Z @hey_geepers` plus newline |
| Features/provider | 16 kHz mono, 80 feature bins, CPU, one thread |
| Baseline search | 4 active paths, score 1.0, threshold 0.25, 1 trailing blank |
| Compile-time lexicon | `en.phone`, tokens type `phone+ppinyin` |

The lexicon and tokens type are for authoring phonetic keyword sequences; the
runtime consumes the frozen `keywords.txt`. `HEY` appears as `HH EY1` in the
English lexicon. “Geepers/jeepers” is absent; `JH IY1 P ER0 Z` is the reviewed
synthetic pronunciation. It is an explicit approximation, not owner evidence.
All five exact archive members are pinned in the new catalog. Their combined
size is 8778103 bytes; a release notice must retain the model and runtime license
attributions if these assets are later distributed.

## Trial protocol and acceptance

1. Independently review the frozen protocol, corpus inventories, and baseline.
2. Run at most baseline plus two **development** candidates on dev-clean and the
   development synthetic material. Only the finite parameter values in the
   protocol are allowed. A hard-G keyword may be compared on development only.
   Dual-keyword expansion is outside this frozen protocol.
3. Select one already completed development candidate, recording its catalog
   hash, development report hash, protocol hash, and reason in a new immutable
   selection JSON. Review that exact selection before final execution.
4. Run that candidate **once** against the final frozen corpus. No final-driven
   tuning, new synonyms, substituted WAVs, or second final attempt.
5. Preserve every report and failed gate. A failed final leaves generated wake
   listening disabled. Physical acceptance remains separately open on a pass.

`tools/evaluate_wake_phase.py` reserves a durable attempt under a file lock
**before** constructing the detector. An interrupted or failed attempt consumes
its slot; it is not silently retried. A completed report is exclusively created,
validated, fsynced, then bound to the ledger. After any final reservation,
development closes. Local ledger receipts enforce the reviewed runner and are
not cryptographic proof about executions outside that runner.

The final quality gate requires at least 30 unique positive requests, at least
7200 s distinct negative speech, at least 90% positive successes, and at most
one false activation per distinct negative speech hour. A positive success is
exactly one hit in the whole file, whose first/last token times lie within the
annotated wake phrase with 160 ms tolerance, and whose input clock is no later
than 0.8 s after the phrase. A hit later in the request does not pass. Every hit
retains keyword, tokens, token times, and input clock. The one-second model flush
does not inflate negative speech coverage and does advance detection time.

Preparation and evaluation are explicit commands, always with the new catalog:

```sh
python tools/prepare_wake_model.py prepare \
  --catalog tools/wake-model-phoneme.json \
  --archive private/wake-phase-2026-11-05/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2 \
  --aar /explicit/path/to/sherpa-onnx-2.0.1.aar \
  --output private/wake-phase-2026-11-05/baseline-prepared

# Only after independent review; use the existing pinned Python 2.0.1 environment.
python tools/evaluate_wake_phase.py \
  --prepared private/wake-phase-2026-11-05/baseline-prepared \
  --catalog tools/wake-model-phoneme.json \
  --dataset private/wake-phase-2026-11-05/dev-corpus/dataset.json \
  --protocol tools/wake-phase-2026-11-05.json \
  --ledger private/wake-phase-2026-11-05/attempts.json \
  --output private/wake-phase-2026-11-05/development-baseline.json
```

Final additionally requires `--tuning-dataset` and `--selection`. Preserve old
bundles and reports. The original command defaults and schema-1 manifest remain
compatible; schema-2 reports cannot qualify an old schema-1 model.

## Evidence ledger

| Item | Status/evidence |
| --- | --- |
| Archive and model member identities | Observed; exact file hashes in catalog |
| Public speech license/provenance | Observed; OpenSLR metadata and pinned archives |
| Frozen component and split checks | Measured offline; strict loader/exclusion validation passes |
| Pinned model/runtime preparation | Measured; prepare/verify succeeds inactive |
| Original plus new offline tests | Measured; 65 passed including prefix-inflation admission regressions |
| Actual 2.0.1 constructor and decoding | Measured; reserved development baseline completed |
| Development quality | Measured; 12/12 phrase-window successes, 0 false activations / 669.0203125 s distinct negative speech |
| Final quality | Measured; 24/36 nominal successes, 0 false activations / 7771.2615 s distinct negative speech; failed |
| Distinct positive prefix coverage | Measured; 9 exact artifact hashes across 6 voice configurations, 3 hashes shared with development, 6 unseen; insufficient |
| Inactive final evidence bundle | Measured; prepare/qualify/verify succeeds with `activation_approved=false` |
| Owner pronunciation and physical behavior | Unavailable; assisted acceptance required |

Rollback is to keep the existing installed manual workflow and old disabled
gate. This phase changes only offline tooling and metadata; retain raw source
archives, frozen audio, attempt ledger, all reports, and the chosen selection.

### Development selection and sole final outcome

The single reserved baseline trial completed in 5.658184 s for 722.567375 s
audio (real-time factor 0.007831, macOS process maximum RSS 99401728 bytes).
All 12 positive files have exactly one hit within the frozen phrase window;
four licensed chapters and four near-matches produced no hits. Development is
too small to qualify the final gate, so `bench_gate_passed` is correctly false.

The preserved report is `fixtures/wake-phoneme-2026-11-05/development-baseline-report.json`,
SHA-256 `047d244aaa9cb66e9a6fa49aa226d46365f3d814e97230bb0e53c0a23f8a3dbc`.
No development failure warrants a refinement. The proposed selection keeps the
exact frozen baseline: one soft-J phonetic keyword, score 1.0, threshold 0.25,
one trailing blank, four paths, one thread, 16 kHz. The selection file is
`fixtures/wake-phoneme-2026-11-05/selection.json`, SHA-256
`f284121b95db91907da9505dfd2d082a9b5f0c12320c90a4b1b74de69c9da54d`.
Two development slots were unused. The coordinator independently approved this
exact selection after implementation commit `d2e8313` and passing release scans.
The single final reservation closed development, including those unused slots.

The final report is `fixtures/wake-phoneme-2026-11-05/final-selected-report.json`,
SHA-256 `55351cfb6989518cd122ab6f999456dda321b67b8d917a1ff2851714c28e76c0`.
It completed in 56.758344 s for 7930.840875 s audio (RTF 0.007157; host process
maximum RSS 100892672 bytes). All 35 public chapters and 8 near-matches had zero
hits. The Kathy and Albert rendered positives missed; the other four voice
configurations passed the phrase-window check. The nominal 66.7% recall is
below the frozen 90% requirement. These host measurements do not establish
Android latency, memory, power, or thermal behavior.

The separate source-coverage assessment is
`fixtures/wake-phoneme-2026-11-05/final-coverage-assessment.json`, SHA-256
`fa482a2bc4ac8566dea850666680378779348279e4af044d8288c1f5cdeccb9c`.
It binds the unchanged report, protocol, candidate, and final dataset hashes.
There are 9 exact phrase-source hashes across 6 voice/render configurations;
the classic voices produced two waveform variants each. Three hashes overlap
development. Of the 6 unseen phrase-source artifacts, 2 passed (33.3%), far
below the minimum 30 distinct unseen sources and 90% success admission.
Distinct hashes are only a necessary lower bound, not proof of statistical
independence. Actual PCM inspection confirmed the same 9 distinct waveform
counts; the additional variants are not merely WAV container metadata.

`tools/wake_phase.py --report ... --catalog ... --output ...` computes this
assessment without running a model. Schema-2 qualification now also enforces
distinct unseen wake-prefix coverage. It derives the rule from bound source
components, and rejects the same prefix attached to many different requests
even when a counterfactual nominal report passes. This strengthens admission
without modifying the frozen nominal metrics, original schema-1 behavior,
protocol, source inventories, selection, or actual raw report.

The verified inactive evidence bundle is retained under ignored
`private/wake-phase-2026-11-05/final-inactive-evidence-bundle/`; its manifest
SHA-256 is `b7a1e7e91e33218594a7ceddd4ddfbd5ac16a3592dbcf2d1405d0cced50312bc`.
It contains the pinned assets/runtime and exact failed report, with
`activation_approved=false`. No model assets were installed and no listening
was enabled. The phase is closed: one development run, no refinements, one
final run. Preserve these failures; do not retune or rerun the final corpus.
