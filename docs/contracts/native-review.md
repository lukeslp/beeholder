# Beeholder native reviewer v1

This is a separate, explicitly enrolled authority for selected **existing**
recordings. It cannot grow an ordinary native reader, collector, share or owner
credential into reviewer authority. It provides no audio, inference, administration,
grant creation, generic search/recall or device command route. No phone operation
or service change is part of this implementation.

## Enrollment

Owner routes are `/freebee/api/native-reviewers`, `/preview`, and `/{id}`, with the
same preview/create/inspect/revoke and bounded list mechanics as native readers.
For reuse of the owner enrollment component, response keys stay `reader`,
`credential`, and `readers`/`next_cursor`; public records additionally contain
`capabilities`. List limit defaults/maxes to 25, opaque cursor at most 1,024 chars.

Preview body has exactly `recording_ids`, `fields`, `audio`,
`expires_in_seconds`, `label`, `capabilities`. Select 1–100 existing saved recording
IDs. `fields` must contain exactly title/summary/transcript; `audio` must be false.
Capabilities are a nonempty unique subset of `corrections`, `tasks`, `history`,
`context`, `watch`. The reviewed receipt binds those permissions, selected source
identities, origin, label and absolute expiry. It discloses full current selected
text and the selected historical/context/write powers, rather than an excerpt.
Create accepts only `{preview_id,preview_digest,reviewed:true}`. Its credential is
issued once after durable commit; exact create replay returns it as null, including
after server restart. No automatic registration or owner credential fallback exists.

Credential fields are exactly the reader-v1 fields plus capabilities:

```text
version:1, kind:"beeholder-native-reviewer", id:UUID, epoch:UUID, token,
base_url:exact origin, expires_at:Unix seconds,
fields:["title","summary","transcript"], audio:false,
capabilities:[explicit chosen capabilities]
```

The encrypted logical registry is `native-reviewers`. Tokens are stored as hashes,
and pending enrollment previews are process-local. Recovery must clear this
registry and its operation receipts; restoring a backup never restores reviewer
authority. Ordinary native-reader/search/recall responses remain unchanged and
continue excluding history and external context.

## Native routes and source identities

Prefix: **`/freebee/native/review/v1`**. Every response has `scope:{id,epoch}`.
Recording IDs are 1–64 ASCII letters/digits/underscore/hyphen; revisions are 64-hex
identities. `revision` is the current authority revision and `source_revision` the
current source revision. Both are checked for all capability reads and writes.
Current text routes use the same shapes/permissions as native reader v1:

| Method/path | Result |
|---|---|
| `GET /catalog?cursor=&limit=25` | `{scope,recordings,next_cursor}`; max 100 |
| `GET /recordings/{id}?revision=R` | `{scope,recording,capabilities}` |
| `GET /recordings/{id}/transcript?revision=R&cursor=0&limit=100` | Existing source-bound segment page |
| `GET /operations/{request_id}` | `{scope,operation}`; metadata only |

All other GETs require `revision=R&source_revision=S`:

| Capability; method/path | Result |
|---|---|
| tasks; `GET /recordings/{id}/tasks?cursor=0&limit=25` | `{scope,recording_id,revision,source_revision,tasks,next_cursor}`; includes dismissed rows for Undo |
| history; `GET /recordings/{id}/history?kind=&cursor=0&limit=25` | `{scope,recording_id,revision,source_revision,versions,next_cursor}` |
| history; `GET /recordings/{id}/history/{version_id}` | `{scope,recording_id,revision,source_revision,version}` |
| context; `GET /recordings/{id}/episodes` | `{scope,recording_id,revision,source_revision,document}` |
| context; `GET /recordings/{id}/contexts?cursor=0&limit=25` | `{scope,recording_id,revision,source_revision,contexts,next_cursor}` |

Tasks contain id, entry_id, text, approved/dismissed booleans, due, source_revision,
current_source_revision, source_changed, source_start, source_time_revision,
source_timing_available, and `task_revision` (the task's epoch-bound digest).
History metadata has the existing version_id/recording_id/kind/subject_id/date,
actor/reason/source_revision/parent_version_id/payload_digest fields. History alone
permits transcript/analysis versions. Task history additionally needs tasks;
episode/context history additionally needs context. Payloads are allowlisted by
kind and exclude inference credentials/configuration. No history mutation or
restore route exists: copy a permitted payload to the appropriate ordinary editor
and submit a new reviewed mutation against the **current** source identity.

## Reviewed writes and preparation

Every business mutation includes exactly the common envelope plus its payload:

```text
request_id:canonical UUID, revision:R, source_revision:S, reviewed:true
```

| Capability; method/path | Additional payload / builder |
|---|---|
| corrections; `POST /recordings/{id}/corrections` | `changes:{segments?,title?,summary?}`, at least one; existing segment validator and Store update/history |
| tasks; `POST /recordings/{id}/tasks/{task_id}` | `task_revision`, `changes:{text,approved,due}` or `changes:{dismissed:boolean}`; existing Index review/dismiss |
| context; `POST /recordings/{id}/episodes` | `document:{source_revision,expected_revision,trip_label,episodes,reviewed_source?}`; existing EpisodeStore save |
| context; `POST /recordings/{id}/contexts` | `preview_digest`; existing reviewed Integrations context import |
| context; `DELETE /recordings/{id}/contexts/{context_id}` | Common envelope only; selected recording membership checked before deletion |
| watch; `POST /recordings/{id}/watch/confirm` | `preview_digest`, `action:"open"\|"bookmark"`; existing WatchReview confirm |
| watch; `POST /recordings/{id}/watch/opened` | `receipt_id:UUID`; existing Integrations opened, after actual native source presentation |

Preparation routes require current R/S and the relevant capability but do not
require `reviewed:true` before the owner has seen their preview:

| Method/path | Exact body / result |
|---|---|
| `POST /recordings/{id}/context/preview` | `{revision,source_revision,source_record,selected_observations}`; `{scope,recording_id,revision,source_revision,preview}` from the existing selected-context builder |
| `POST /recordings/{id}/evidence-preview` | `{revision,source_revision,question,episode_ids,context_ids,include_labels,transcript_budget_chars?,context_budget_chars?}`; same envelope with `preview` from `build_context_preview`, forced no-inference profile and `inference_sent:false` |
| `POST /recordings/{id}/watch/preview` | `{revision,source_revision,binding}`; same envelope with existing WatchReview `preview` |

Watch binding stays exactly `{grant_id,recording_id,revision,start,request_id,
watch_request_id}`. It must name this selected recording/current revision and a
timestamp actually permitted by an existing share. Native reviewer authority
cannot create that share or widen its selected excerpt. Native context/watch
preview handles bind reviewer identity/source and cannot confirm an owner/other
reviewer's preview. Open prepares the existing handoff; it neither reports a
physical open nor changes the watch protocol.

After the owner explicitly chooses to show the full recording, and the native
client actually presents that source, it may submit `watch/opened` as a separate
reviewed mutation. The receipt must come from this reviewer's completed
`watch-confirm`/open operation, the same current recording/source identities, and
the original still-valid selected share/timestamp. Its metadata provenance
survives restart; arbitrary owner or other reviewer handoffs cannot be claimed.
The standard mutation result is the existing handoff receipt object, with
`state:"opened"`, `opened_at` Unix seconds and
`evidence:"reported-by-owner-client"`. That inherited evidence label means a
reported client presentation, never verified physical-watch interaction. No new
watch command, automatic browser navigation or device connection is introduced.

## Mutation receipts and crash behavior

Successful mutation response:

```text
{scope,
 operation:{request_id,recording_id,kind,state:"complete",revision,source_revision},
 recording:{id,revision,source_revision}, result:<allowlisted business result>,
 replayed:false}
```

Only the acting enrollment advances its selected binding after an authorized
source edit. This advance is durably committed under the common source lock before
source callbacks run. Other enrollments observe an external source change and lose
that binding. A→B→A edits therefore never revive old access. Metadata/task/context
mutations also serialize with source checks; task/document revisions fence their
own changes when the recording text has not changed.
Wire identities must both be concrete 64-hex strings; null never means "use the
current source". A manually edited summary submitted with transcript changes is
anchored to the resulting new source epoch, using the normal Store history path.

A content-free operation intent commits before any business write. Exact completed
request replay never reruns business logic; it returns metadata, `result:null`,
`replayed:true` and the **current** selected recording identity. Reusing a request
ID with different arguments fails. Any failure after intent makes the operation
uncertain, fences that enrollment's affected recording, and returns 409
`native_review_uncertain`. Status remains available with no text/payload. The client
must not automatically resubmit an uncertain mutation. Cross-vault commits are not
presented as atomic: after a crash, pending means uncertain, never permission to
replay. The owner reconciles the actual stored state and deliberately re-enrolls or
uses the existing owner workflow. Completed historical operation metadata cannot
replace a newer current revision in the client.

Native reviewer calls run through a background request wrapper supplied by server
integration. JSON is no-store and at most 512KiB; lists are paginated/bounded and
oversized historical payloads fail explicitly. Scope denial is 403
`native_review_unavailable`, selected-source denial 403
`native_review_source_unavailable`, stale identities/cursors 409
`native_review_conflict`, uncertain writes 409 `native_review_uncertain`, malformed
requests 400. Unsupported methods/families deny without owner-route delegation.
