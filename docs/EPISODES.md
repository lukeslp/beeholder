# Episodes and recall context

I want to find the useful moments in a long recording without treating its whole
transcript as one prompt. This first slice adds virtual episodes, owner labels and
an exact input preview. It leaves the recorded audio and final transcript intact.

## Use

Open a completed session and expand **Episodes & context**. Edit the trip label,
then add ranges in seconds. Each range can have a short label, purpose and companions.
Ranges can overlap; they are views over the same recording, not copied audio files.
Save commits the labels to the encrypted vault. Cancel leaves the saved version alone.

For recall, enter a question, choose the whole session or specific ranges, and
explicitly include owner labels or selected imported context. **Preview** shows the
exact messages, evidence citations, coverage, omissions, destination and manifest.
It makes no model request. There is no automatic context-aware summary or new
context-sharing grant in this slice. Existing summary and share paths keep their
existing inputs.

Labels are owner assertions. A companion label does not identify a voice; a nearby
place does not establish entry or purchase. Sparse, missing and conflicting
observations remain evidence with their original source, time, status and coverage.
The preview instructions ask for supported answers and abstention where evidence
is missing. Those instructions are not a guarantee that a model will comply.

## Source and permission boundaries

- Episode source identity covers recording ID, transcript and recording timing.
  Labels have a separate optimistic revision. Generated titles and summaries do not
  change either identity or remove ranges.
- A transcript/timing correction marks ranges stale. Review them against the changed
  source before saving again. Concurrent saves fail without replacing the newer
  saved document. Removing ranges removes metadata, not source audio.
- Episode metadata belongs to its recording. Recording deletion purges it, including
  cleanup after restart. Audio-only expiry retains text and labels.
- Context is selected from current owner-imported attachments. Removed, stale or
  other-recording attachments cannot be borrowed for a preview. Existing context
  import restrictions still exclude location and health namespaces.
- Preview authorization is owner-only. Collector credentials and frozen excerpt
  grants cannot read episodes. Saving a label does not expand existing shares.
- Previews are computed on request, not stored as a second transcript. Their digest
  binds the exact messages, source/metadata/context hashes, budgets and profile.
  A future send action must recheck all inputs and independently authorize context
  at its selected destination. A preview is not such a grant.

Transcript retrieval is deterministic and uses transcript text and the explicit
range selection. Label/context inclusion does not secretly change the transcript
evidence in the comparison. The character budget is explicit; it is not a token
count or a claim of complete coverage. Omitted or over-budget evidence is reported.

## Owner API

These use the existing owner authentication and local-origin checks:

| Method/path | Contract |
|---|---|
| `GET /freebee/api/episodes/{recording_id}` | Current `source_revision`, metadata `revision`, `stale`, `trip_label` and `episodes` |
| `PUT /freebee/api/episodes/{recording_id}` | Full replacement with `source_revision`, `expected_revision`, `trip_label`, `episodes`; stale sources also require `reviewed_source: true` |
| `POST /freebee/api/episodes/{recording_id}/preview` | `source_revision`, `revision`, `question`, `episode_ids`, `include_labels`, `context_ids`; returns exact `messages`, `manifest`, `coverage`, `omissions`, public `profile` and `preview_digest` |

Each episode has `id`, `start_s`, `end_s`, `label`, `purpose` and `companions`.
Up to 64 distinct ranges are allowed, with finite `0 <= start < end <= duration`.
The source must have a completed transcript. Empty `episode_ids` explicitly means
whole session; otherwise every selected ID must still exist. Labels default off
and contexts default empty. Whole-session preview includes only the trip label
when labels are enabled; range-specific labels require selecting their ranges.
Unknown, removed or out-of-recording context IDs fail instead of expanding scope.
Conflicts return 409, malformed requests 400, missing recordings 404. The existing
HTTP request-size limit still applies. There is no episode share/send endpoint.

## Synthetic test

The isolated fixture opens no real library, starts no model and uses no Keychain:

```sh
uv run --frozen python tools/preview_ui.py --api --scenario episodes --port 18742 \
  --session-file private/checks/episodes-session.json
```

Open the one-use link from that private file locally. Do not paste the link into
logs. In the fixture:

1. Edit the trip label and a range. Cancel; confirm the saved values remain.
2. Edit again and Save. Check that playback position is retained.
3. Ask what to bring, select the garden range, and preview without labels. Include
   labels and preview again. Check the same transcript citations remain selected.
4. Select the synthetic coarse context explicitly. Confirm its uncertainty and
   coverage are visible in the exact input. Uncheck it and preview again.
5. Try keyboard-only editing and preview, then a narrow display. Check labels,
   focus, draft retention and errors. Actual zoom, TalkBack, switch and voice checks
   remain separate acceptance work.

The benchmark uses only the checked-in fictional corpus and the shipped evidence
builder. A local model call requires the explicit run flag; it does not use the
active receiver's config, credentials or recordings:

```sh
uv run --frozen python tools/benchmark_context.py --help
```

The [completed comparison](benchmarks/CONTEXT_RECALL.md) records 3, 6 and 7 supported
answers across the three arms, along with abstention/citation failures and limits. The
experiment tests recall over supplied synthetic evidence, not ASR accuracy, actual
location sensing, clinical validity or general reliability on an all-day recording.

<details>
<summary>Synthetic console</summary>

<img src="images/episodes-context-desktop.png" width="800" alt="Synthetic session with virtual ranges, explicit context selection and a preview that sends no model request">

<img src="images/episodes-context-390.png" width="390" alt="The episode and context controls reflowed at 390 CSS pixels">

</details>

## Affect and mental-health work to plan

I also want an optional reflection layer. That is future work, with a separate
purpose and data contract; this slice performs no affect or mental-health analysis.

Keep these records distinct:

| Record | Meaning | Future control |
|---|---|---|
| Owner check-in | A self-report, with its own time and wording | Optional entry, correction and deletion |
| Audio measurement | A specified acoustic feature and its usable coverage | Explicit source/window selection and local processing option |
| Model estimate | An uncertain estimate with method, model and supporting evidence | Separate opt-in, destination, preview and revocation |
| Reflection | An owner-reviewed interpretation or question | Editable; never silently promoted to fact |

Design questions include individual baselines, language/noise/microphone effects,
missing data, conflicting self-report, abstention and what an owner finds useful.
Do not assign the owner's mental state from a nearby person's speech, infer a
companion's condition, or turn a trip label into a speaker identity. No diagnosis,
alerting, automatic action or health-source import is authorized by this plan.

A future evaluation should use deliberately selected synthetic or separately
consented material, report uncertainty and counterexamples, and test deletion
through derived views and indexes. Evidence of useful recall would not validate
mental-health inference. The existing health-source denial stays in place until a
specific feature and permission boundary are designed and tested.
