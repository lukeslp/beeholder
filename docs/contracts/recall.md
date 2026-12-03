# Reviewed recall and its quality gate

Generated recall is disabled by default. Verbatim quotes, episode selection,
owner labels and the exact evidence preview remain useful while the gate is
closed. The historical November 4 evaluation failed and remains preserved.
The [new frozen typed phase](../technical/2026-11-05-recall-typed-quality-phase.md)
also failed its sole final: 38/40 contracts, 26/30 usable answerable cases, 8/10
correct insufficient-evidence cases and zero unsupported accepted claims.
The production profile is unchanged; generated recall remains disabled.

No qualifying report authorizes the current pipeline. Models are not loaded,
endpoints discovered, calls retried or providers changed automatically during
calibration. The evaluator reads only the explicit public profile and fictional
fixtures, never the owner library.

## Owner API

`RecallService(vault, store, episodes, integrations, config,
base_url=app.public_origin)` uses the selected summary profile. HTTP handlers
must authenticate the owner before every call. Collector, scoped-share and MCP
credentials confer no recall or history authority.

- `preview(recording_id, selection)` returns exact `messages`, `manifest`,
  `coverage`, `omissions`, `profile`, `answer_schema`, `question`, and
  `preview_digest`, plus an opaque `preview_id`, a 120-second expiry and the
  current quality-gate state. Building it sends no inference. Selection accepts
  `source_revision`, episode metadata `revision`, `question`, `episode_ids`,
  `include_labels`, `context_ids`, and optional bounded
  `transcript_budget_chars` / `context_budget_chars`.
- `submit(recording_id, {request_id, preview_id, preview_digest, reviewed:true,
  authorize_remote_context:bool})` durably creates a queued job. The request ID
  is a UUID. Repeating the same request returns the same job; changing its
  arguments raises `RecallConflict`. A failed or interrupted job needs a fresh
  preview and a new request ID. Queuing never sends inference itself.
- `run(job_id)` is the worker callable. The parent submits it to a bounded
  executor. At most four jobs can remain pending. A durable queued-to-running
  transition is required before dispatch; a second worker cannot send it again.
- `list(recording_id)` returns job metadata. `get(recording_id, job_id)` adds
  the validated answer only for a current completed job. Proposed routes are
  `/freebee/api/episodes/{id}/answers` and `/answers/{job_id}`. Unknown IDs raise
  `KeyError`; stale selections and replay conflicts raise `RecallConflict`
  (normally HTTP 409); malformed inputs raise `ValueError`.
- `close()` interrupts outstanding work and clears pending reviews. It does
  not wait for or retry a provider call. A late result cannot publish.

The existing context-preview handler should call `preview`; it must not rebuild
or alter messages after the reviewed digest. The `claims-v1` builder mode binds
the schema and question into the exact messages. Retrieval first uses existing
verbatim matching. When that finds nothing, a selected scope of at most 50
complete segments is included only if all its text fits the same budget. This
fallback never crosses selected episode boundaries or truncates a line. The
preview reports that method so the owner sees all text before approving it.

## Output and validation

The model must return the internal typed representation exactly:

```json
{"contract":"typed-claims-v2","status":"answered","claims":[{"statement":"the spare whistle is on the green hook.","origin":"transcript","citations":["S0"]}]}
```

Statuses are `answered`, `insufficient_evidence`, and `conflicting_evidence`.
Insufficient evidence requires zero factual claims. Conflicts require at least
two separately attributed claims with distinct competing evidence. Every claim
needs one or more selected manifest IDs. Unknown fields, duplicate citations,
unselected IDs, embedded citation URLs, missing attribution and mixed-origin
claim groups are rejected. A claim's leading attribution must match its
citations: transcript statement, owner assertion or selected observation.

Successful answers add a support object beside each claim, with the original
selected evidence excerpt, origin, source revision and canonical source link.
They also record the preview manifest, requested and returned model identities,
profile fingerprint and input digest. Generated notes retain their separate
validator; the shared `generate_json` transport does not weaken note validation.
Transport refuses redirects, proxy fallback and oversized provider replies.
The model-output parser rejects duplicate JSON keys and non-finite constants.

These mechanical checks prove citation scope and structure, **not semantic
entailment**. A correctly cited paraphrase can still change a deadline or invent
a purpose. The failed held-out runs demonstrated both. Therefore structural
tests alone cannot enable generated recall.

Historical transcripts without `transcript.audio_timeline` equal to
`retained-framed-audio` retain usable text. Their unverified segment offsets are
removed from generated evidence and source support links, which expose
`timing_available:false` and no seek time. The system does not silently
reprocess old recordings or invent source-aligned timestamps.

## Authority, persistence and deletion

The encrypted logical object `recall` contains `jobs`, `answers`, `history`,
`quality_gates` and immutable `quality_reports`, under `version:1`. A gate key
binds phase/profile/pipeline and references a report digest; recording a report
does not enable it. Legacy gates cannot authorize this typed phase. Publication uses one atomic encrypted write;
uncommitted results are not exposed. Preview receipts are in memory only.
On restart, queued/running work becomes `interrupted`, with no automatic send.

Before dispatch and again before publication, the service reconstructs the
preview from the current recording and selected attachments. It rechecks source
and authority revisions, episode revision, context identity/content, budgets,
pipeline, model destination, recording permission and quality gate. Remote
owner labels or observations also require the separate exact-preview
`authorize_remote_context` choice. Recording permission alone is insufficient.
Results from a different returned model name are rejected.

Call `source_changed(recording_id)` from the catalog change callback and
`purge_context(context_id)` from `integrations.on_context_deleted`. Reads and
startup repeat these checks, including durable context-deletion tombstones, so
missed callbacks cannot authorize stale output. Source/label changes invalidate
current answers but retain immutable, explicitly historical owner versions.
Full recording deletion and explicit context deletion purge affected current
and historical answers. Audio-only expiry retains text.

`history_list` / `history_get` implement the existing HistoryReader interface
with kind `recall`. Include the service as another owner. No historical answer
or transcript participates in new retrieval, sharing, FTS or MCP. Recovery may
move old `jobs` and `answers` into `recovery_archive`; startup retains only
validated answer versions as owner history and discards execution state.

## Reproducible quality decision

`tools/benchmark_recall.py` uses the new fixed fictional development12/final40
fixtures. The [phase contract](../technical/2026-11-05-recall-typed-quality-phase.md)
defines independent preregistration, exact input/schema freezes, one durable
attempt ledger, baseline plus two development refinements, and one final for the
selected candidate. The sole final is consumed and failed. Do not overwrite or
rerun it. Default operation is offline; explicit runs call only the selected
private profile without owner data, discovery, retry or fallback.

The lexical rubric is a review aid. An assessor must inspect each actual answer
against its selected evidence, bind the assessment to the response digest and
record a rationale, correctness and unsupported accepted-claim count. A second
agent independently checked the final 18/24 assessment. Contract-rejected
outputs count as missed answerable cases, even if their underlying text looks
plausible. Abstaining on every question cannot pass.

A qualifying report needs at least 30 cases, valid claim/citation/access checks
for every case, semantic review of every response, zero unsupported accepted
claims and at least 90% usable correctness on answerable cases. Its exact
configured profile and pipeline fingerprints must match. Owner setup may call
`record_quality_report(report)` to persist a disabled failure; only
`install_quality_gate(report)` with a qualifying report enables a profile.
Neither operation is a browser toggle. Stored summaries omit synthetic answer
text and retain the full report's digest.

The configured profile fingerprint and returned model name bind a destination
and model **name**, not immutable weights. A provider can replace weights behind
an unchanged alias; model replacement requires reevaluation. No weight-level
attestation is claimed. The gate is a bounded evaluation, not a guarantee that
every future paraphrase will be correct.
