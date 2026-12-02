# Typed recall implementation and fresh quality phase

Status: **Measured failed final; quote-first retained and generated answers disabled.**
The frozen new phase ran one development baseline and two refinements, then one
final selected candidate. The coordinator independently reviewed all 40 actual
final responses against their selected evidence. No owner data, model download,
production profile change or gate enablement occurred. Historical failed phases
remain unchanged; this phase's development/final allowance is exhausted.

| Run | Candidate | Usable answerable | Correct insufficient | Contract checks | Unsupported accepted claims |
|---|---|---|---|---|---|
| DEV baseline | qwen3:8b | 7/8 | 3/4 | 12/12 | 0 |
| DEV1, general status prompt | qwen3:8b | 7/8 | 3/4 | 12/12 | 0 |
| DEV2, same pipeline | already-installed local qwen3.6:35b-a3b | 8/8 | 4/4 | 12/12 | 0 |
| Sole final | same35b candidate | **26/30 (86.7%)** | **8/10** | **38/40** | **0** |

The final failed every required completeness/accuracy threshold except unsupported
accepted-claim count: two explicit owner-label questions incorrectly abstained,
two observation answers repeated a prohibited application attribution prefix and
were rejected, and two missing-evidence questions returned supported meta-statements
with the wrong status. The rejected observation answers did not cross citation
boundaries; the combined contract/citation/access counters include those structural
rejections. No posthoc repair, validator weakening, retry or final-driven tuning
was used to turn this result into a pass.

The [digest-bound assessment](../benchmarks/fixtures/recall-typed-2026-11-05/final-assessment.json)
records all 40 independent decisions and exact run/profile/pipeline/corpus bindings.
Full immutable synthetic run/review receipts remain in private/quality-phase2.
The local35b artifact digest stayed unchanged before and after the final. Ordinary
production summaries remain on qwen3:8b; no failed candidate becomes an active
recall gate. A new experiment requires an independently justified new design and
fresh evidence, rather than more attempts against this final corpus.

This document supersedes the generated-output and evaluation mechanics in the
older [recall contract](../contracts/recall.md), while preserving its owner-only
API, source selection, review, durable job, history and deletion semantics.

## Why this changes the implementation

The earlier transport already requested structured JSON for Ollama. The prior
failures included changing the action a deadline applied to and inventing a
purpose from a mention of a stop. A valid citation or an attribution prefix did
not make those paraphrases true. This phase separates generated statements
from application-rendered attribution, restricts grammar choices to selected
source classes/IDs, and retains independent semantic assessment as the gate.

The feature still generates source-linked answers. It does not replace answers
with copied quotes, a fixed-answer lookup, or a smaller extraction task. Quote
retrieval remains available while generation is disabled.

## Generation and public answer contracts

The model returns exactly this internal shape:

```json
{"contract":"typed-claims-v2","status":"answered","claims":[{"statement":"the spare whistle hangs on the green hook.","origin":"transcript","citations":["S0"]}]}
```

`origin` is `transcript`, `owner`, or `observation`. The authoritative evidence
builder creates an origin-specific `oneOf` schema containing only the IDs
actually included in that preview. The schema is included in exact messages,
returned as `answer_schema`, hashed in the manifest, and covered by the preview
digest. Runtime dispatch sends that exact schema. The historical `claims-v1`
builder selector remains a compatibility selector for the current recall mode;
the actual prompt/schema identify the new version explicitly.

The validator independently checks the schema against selected evidence and
checks each citation and origin. It renders the existing public shape:

```json
{"text":"The transcript says the spare whistle hangs on the green hook.","citations":["S0"],"support":["original excerpt, revision, origin and source link objects"]}
```

The three fixed attributions are “The transcript says”, “The owner asserts”,
and “The selected observation reports”. These are derived from source class,
not accepted from model text. Existing browser/history claim fields remain
compatible; old public answer versions remain readable. Old raw generation
shapes are rejected for new jobs rather than repaired into the new contract.

Mixed-source answers use separate claims, each with its own source class.
`conflicting_evidence` requires at least two claims with distinct supporting
sources; it may compare two transcript statements or different source classes.
`insufficient_evidence` has zero claims. The validator cannot establish that
two cited statements truly conflict or that a paraphrase preserves meaning.
Its explicit `semantic_entailment:not-proven-by-structural-validator` marker
prevents describing structural success as semantic certification.

## Data and independent review

The new fictional corpora are:

- [Development:12 cases](../../tests/fixtures/recall_phase2_development.json).
- [Final:40 cases](../../tests/fixtures/recall_phase2_final.json):30 answerable,
  including6 conflicts, plus10 insufficient-evidence cases.

The corpora have distinct IDs, entities and source sentences. They cover
negation, uncertainty, conditional requests, deadline roles, corrections,
reported claims, labels/purpose/companions, selected observations and stale or
uncertain measurements, mixed-source conflicts, selected-range exclusions,
unknown speaker identity, and unverified historical audio time. No owner data
is involved. Expected answer metadata is retained in reports for reviewers and
never enters model messages or the schema.

**The final corpus is a draft until the coordinator independently reviews its
questions, selected evidence, expected status/citations and semantic rubric.**
Do not infer that creating it or passing offline tests freezes or approves it.
The independent preregistration review corrected six leading conflict questions,
made purpose disagreement explicitly mutually exclusive, disambiguated the same
current price/location claims, and made first-stop selection explicit. Both
corpora are checked against the real builder for every expected citation.
If further review changes the fixture before inference, use the reviewed digest.
Do not tune on final outputs. A final failure remains a failure for this phase.

The freeze manifest binds:

- phase, development/final fixture digests and independent fixture reviewer;
- exact development/final model-message/schema input digests;
- selected public summary-profile and versioned recall-pipeline digests;
- evaluator source digest and the fixed experiment limits.

Freeze separately for a selected development candidate if its profile/pipeline
changes. Keep one persistent attempt ledger for the whole corpus/phase. This
is not permission to create a new ledger or alias to reset the budget.

## Bounded execution and immutable evidence

The new allowance is one development baseline (`cycle0`) and at most two
DEVELOPMENT refinements (`cycle1`, `cycle2`) across selected profiles/pipelines.
The locked, fsynced ledger reserves each attempt before dispatch. Crashes,
malformed responses and uncertain sends consume their attempt. No automatic
retry, fallback, discovery, model preparation or download is performed.

After development selects a candidate, it gets ONE final attempt (`cycle0`,
`split final`). Once any final attempt begins, further development is refused.
Do not use the final corpus to compare a succession of adjusted candidates.
Another final candidate would require a separately justified independent
selection, not tuning against final failures. There is no runtime loop that
improves a model until a report passes.

CLI output and optional review-template paths are exclusively claimed before
execution. Existing files and symlinks are refused. An interrupted output stays
as evidence and must not be overwritten. Use new output paths for semantic
assessment; assessment does not repeat inference.

An independent semantic reviewer must inspect every actual output and its
source evidence, record correctness, unsupported accepted-claim count and a
rationale. Review binds the entire raw run, phase/freeze/reservation and each
response digest. Lexical phrase matching is only a review aid. Invalid outputs
still count as failures. All-abstention cannot pass.

A final qualifying report requires all 40 contracts/citation/access checks,
all 40 semantic reviews, zero unsupported accepted claims, all 10 insufficient
cases correct, and at least27/30 usable substantive answerable cases correct.
Model-name identity must remain present and consistent. Structure, origin
rendering or grammar success alone cannot enable the feature.

## Coordinator commands after independent review

Run from the integrated source using its prepared Python environment. These
commands are documentation; none were executed against an inference service
while implementing this phase. The config must contain only explicit public
summary-profile fields for the selected private route. `PUBLIC_CONFIG`,
`PHASE_PATH`, `LEDGER_PATH`, `REPORT_PATH` and `REVIEW_PATH` below stand for
explicit new paths selected by the coordinator.

```sh
# Offline selected-input preview, with no network request:
PYTHONPATH=src .venv/bin/python tools/benchmark_recall.py --config PUBLIC_CONFIG --split development --output NEW_PREVIEW_PATH

# After independent fixture review, obtain the reviewed final digest:
PYTHONPATH=src .venv/bin/python -c 'import importlib.util; s=importlib.util.spec_from_file_location("b","tools/benchmark_recall.py"); b=importlib.util.module_from_spec(s); s.loader.exec_module(b); print(b.digest(b.load_fixture("final")))'

# Freeze the reviewed inputs/profile/pipeline:
PYTHONPATH=src .venv/bin/python tools/benchmark_recall.py --config PUBLIC_CONFIG --freeze-phase --reviewed-final-digest REVIEWED_DIGEST --reviewer REVIEWER_NAME --output PHASE_PATH

# Development baseline; only cycles1 and2 may subsequently refine development:
PYTHONPATH=src .venv/bin/python tools/benchmark_recall.py --run --config PUBLIC_CONFIG --phase PHASE_PATH --ledger LEDGER_PATH --split development --cycle 0 --output NEW_DEV_REPORT_PATH --review-template NEW_DEV_REVIEW_PATH

# After development selects and freezes the final candidate:
PYTHONPATH=src .venv/bin/python tools/benchmark_recall.py --run --config PUBLIC_CONFIG --phase PHASE_PATH --ledger LEDGER_PATH --split final --cycle 0 --output REPORT_PATH --review-template REVIEW_PATH

# Fill the independent review without changing the raw report; then assess:
PYTHONPATH=src .venv/bin/python tools/benchmark_recall.py --config PUBLIC_CONFIG --review-run REPORT_PATH --semantic-review REVIEW_PATH --output NEW_ASSESSED_REPORT_PATH
```

The Python APIs are `freeze_phase(config, reviewed_final_digest=..., reviewer=...)`,
`run_benchmark(config, execute=False, split='development', cycle=0,
frozen_phase=..., ledger_path=...)`, `review_template(report)` and
`apply_review(report, review, selected_profile)`. The CLI refuses prior reports
as output destinations and has no gate-install operation.

`RecallService.record_quality_report(report)` appends a content-free immutable
summary under the full report digest; recording a report does not enable it.
`install_quality_gate(report)` remains an explicit owner setup operation for a
qualifying report. Its phase/profile/pipeline key references an immutable
summary. Existing legacy reports/gate entries are preserved, cannot authorize
the new phase, and are never overwritten. Changing source or authority epochs
still invalidates reviews/jobs, even when text changes A→B→A.

Profile and returned model-name binding do not attest immutable model weights.
The coordinator must record the exact served candidate and private runtime
provenance separately; an unchanged mutable alias is not weight attestation.
A passing synthetic phase is bounded evidence, not a guarantee of future
paraphrase correctness.
