# Beeholder selected host readers

Version 1 enrolls **explicitly selected existing saved recordings**. It grants no
future recordings, owner-wide discovery, history, context, actions, administration,
MCP access, sharing or collection authority. The existing text-only `Shares`
contract remains unchanged. A collector credential never reads this library; a
native reader never substitutes for owner or collector authentication.

## Integration and persistence

Construct `NativeReaders(app.vault, app.store, app.playback,
base_url=app.public_origin)` as `app.native_readers` after the source store and
playback cache exist. Call `route_native_readers(app, method, target, headers,
body, listener=listener, audio_request=AudioStreamRequest)` after listener/origin
validation and **before** the generic owner gate/delegation. A `None` result means
an unrelated path, not permission to delegate a related unsupported operation.
The router repeats listener checks, authenticates each route family independently,
and returns a denial for every related unsupported method/path.

Both audio-manifest preparation and WAV preparation return the supplied background
request wrapper. Its worker may return an ordinary JSON `Response` (manifest), or
a `WavResponse` with a bounded iterator (audio). The async adapter sends the former
normally and the latter with its existing streaming path; `HEAD` emits no body.
Preview and catalog do not open/scan audio, decode PCM, invoke inference or create
playback caches. Their audio binding uses indexed/catalog finality and file metadata.

Add only the owner management and native GET/HEAD route families below to the
private ingress allowlist. Existing exact Host/Origin checks still apply. Cookies
authorize owner management only; reader routes require the separate native bearer.
No redirect, owner-credential fallback or automatic registration is provided.

The encrypted vault key is **`native-readers`**, containing
`{version:1,readers:{ENROLLMENT_ID:record}}`. Records contain token **hashes**, origin,
id/epoch, reviewed permission fields, expiry, source bindings, request receipt and
label. They contain no frozen transcript, summary, audio, owner key or collector key.
Pending previews are process-local, at most 100, and last 60 seconds. The registry
is bounded to 256 enrollments; each selection is at most 100 recordings.

Call `app.native_readers.source_changed(id)` from source reconciliation, including
startup reconciliation. Current-source checks also deny stale content without that
notification. Revocation/source purges deny reads in RAM before attempting the
encrypted commit; subsequent operations retry a failed commit before returning
success. Registry corruption is an error, never an empty new registry.

**Recovery must clear this registry** (`{version:1,readers:{}}` or delete the blob)
and discard pending previews. Restoring data does not restore native read authority.
The source store owns authority/source epochs, preventing A→B→A edits from reviving
an old permission. The configured enrollment origin cannot silently change.

## Owner enrollment

All paths here require existing owner authority. No native credential can call them.

| Method/path | Body/result |
|---|---|
| `POST /freebee/api/native-readers/preview` | Exact selection below; returns a transient reviewed scope receipt |
| `POST /freebee/api/native-readers` | Exactly `{preview_id,preview_digest,reviewed:true}`; returns `{reader,credential}` |
| `GET /freebee/api/native-readers?limit=25&cursor=...` | `{readers:[public enrollment...],next_cursor:string\|null}`; default/max 25 |
| `GET /freebee/api/native-readers/{id}` | `{reader:public enrollment}` |
| `DELETE /freebee/api/native-readers/{id}` | Durably revoke/purge source bindings; `{id,revoked:true}` |

Preview accepts exactly:

```json
{"recording_ids":["synthetic-recording"],"fields":["title","summary","transcript"],
 "audio":true,"expires_in_seconds":3600,"label":"Beeholder on my phone"}
```

Recording IDs are 1–64 ASCII letters/digits/`_`/`-`, not necessarily UUIDs. They must
exist and not be actively recording. No wildcard, implicit all-selection, duplicate
IDs or additional permission fields are accepted. `fields` is an explicit subset of
title/summary/transcript; it may be empty only when audio is selected. Expiry is
60–2,592,000 seconds. Label is 1–100 characters without control characters.

The receipt returns normalized selection, `base_url`, absolute `expires_at`,
`preview_id` (opaque 64 hex), `preview_digest` (64 hex),
`preview_expires_in_seconds:60`, and `recordings:[{id,revision,source_revision,
started_at,duration_s,audio_available,title?}]`. The digest binds label, fields,
audio permission, expiry, origin and exact source bindings. This preview discloses
permission to the selected **full recording/text fields**, not an excerpt. Audio
currently unavailable remains unavailable under that enrollment; later audio does
not silently become authorized. Source/audio changes before create require a new
preview. Expiry starts at preview time and its absolute date is part of the receipt.

The credential is emitted once, only after the encrypted enrollment commits:

```json
{"version":1,"kind":"beeholder-native-reader",
 "id":"11111111-1111-4111-8111-111111111111",
 "epoch":"22222222-2222-4222-8222-222222222222",
 "token":"SYNTHETIC-PLACEHOLDER-NOT-A-CREDENTIAL",
 "base_url":"https://bee.example.test","expires_at":2000000000,
 "fields":["title","summary","transcript"],"audio":true}
```

The owner explicitly transfers this private file to the app. Neither URL fragments
nor browser login tickets carry this credential. A repeated identical create
request, including after preview expiry or server restart, returns the same public
reader, `credential:null`, and `credential_already_issued:true`; it never creates a
second reader or reissues the secret. Public owner metadata includes `request_id`
for lost-response reconciliation. A lost credential requires deliberate revocation
and fresh review, not fallback to an owner key. Inspect/list never return secrets.

Owner list pagination projects at most 25 public rows before JSON serialization;
it does not first materialize the full public registry. This keeps even 256
enrollments selecting 100 maximum-length recording IDs within the 512KiB response
bound. Follow `next_cursor` until null before replacing a complete owner list.
The opaque cursor is at most 1,024 characters and binds the sorted enrollment ID
set plus its next offset. Creating an enrollment invalidates outstanding cursors
with 409 `native_source_changed`; refresh the list. Revocation/source removal
updates rows without changing their position. Only this owner-list GET accepts
`cursor`/`limit`; all other owner endpoints still reject queries. The internal
`NativeReaders.list()` convenience API is not used by the HTTP list route.

## Native reads

Every JSON read response includes `scope:{id,epoch}`. Match both against the imported
enrollment. Timestamps `started_at` are Unix **milliseconds**; credential expiry is
Unix **seconds**. Source revisions are 64-hex identities from the existing store.

| Method/path | Result |
|---|---|
| `GET /freebee/native/v1/catalog?limit=50&cursor=...` | `{scope,recordings:[metadata...],next_cursor:string\|null}`; limit 1–100 |
| `GET /freebee/native/v1/recordings/{id}?revision=R` | `{scope,recording:{metadata...,summary?,summary_method?,summary_source_revision?,transcript?}}` |
| `GET /freebee/native/v1/recordings/{id}/transcript?revision=R&cursor=0&limit=100` | `{scope,recording_id,revision,source_revision,segments,next_cursor:int\|null}` |
| `GET /freebee/native/v1/recordings/{id}/audio-manifest?revision=R` | Source-bound WAV descriptor below; prepared on the background worker |
| `GET/HEAD /freebee/native/v1/recordings/{id}/playback.wav?revision=R&audio_source=S` | Source-bound WAV/range response; prepared on the background worker |

Catalog metadata is exactly id, revision, source_revision, started_at, duration_s,
status, audio_available and permitted title. Transcript permission adds
`transcript_state` (ready/no_speech/failed/running/waiting/unavailable). Summary
permission adds `summary_state` (stale/ready/running/unavailable) and
`summary_stale`. Processing status and audio availability remain separate; empty
text is not evidence that audio failed to arrive.

Detail adds only permitted summary text and provenance, plus transcript metadata
`{segment_count,language?,audio_timeline?,decoder_version?}`. Transcript segments
are fetched separately, up to 100/256KiB per page, with only start/end/text/speaker.
A segment over 128KiB fails explicitly instead of silently truncating it. Summaries
over 128KiB likewise fail rather than misrepresenting complete content. Total JSON
responses are bounded to 512KiB. No inference-provider configuration, raw errors,
tasks, history, external context or command fields pass through the projection.

The manifest contains:

```text
scope, recording_id, revision, source_revision,
audio_source: 64hex representation identity, etag: quoted audio_source,
format: "wav-pcm-s16le-16000-mono", content_type: "audio/wav",
byte_length: 44 + total_samples*2, raw_sha256: retained AAC hash,
wav_sha256: null, decoder_version, sample_rate:16000, channels:1,
total_samples, duration_ms: floor(total_samples*1000/16000),
info: {complete_frames,decoded_frames,skipped_packets,resync_discarded_bytes,
       partial_tail_bytes,duration_seconds,decoded_duration_seconds,
       undecodable_duration_seconds,gaps,gap_details_truncated?,unknown_loss,timeline},
download_path: exact relative native WAV path with revision/audio_source
```

`audio_source`/ETag is an identity of the representation descriptor; **it is not a
WAV payload digest**. `raw_sha256` is the retained AAC digest. The app computes its
own downloaded WAV digest after validating authenticated transport, exact length,
WAV format, matching source headers and bounded ranges. It never labels either
descriptor identity or AAC digest as a WAV hash.

`gap_details_truncated:true` preserves the decoder's warning when its bounded gap
list omits further damaged intervals. Absence means false; the phone must not
describe the returned gap list as complete when that flag is true.

Every Range requires exact `If-Match` with the manifest ETag. Missing/mismatched
preconditions return 428/412. Satisfiable ranges return 206 and exact Content-Range,
including `bytes=0-...`; unsatisfiable ranges return 416. Responses include ETag,
Content-Length, Content-Type, Accept-Ranges, and `X-Freebee-Scope`,
`X-Freebee-Scope-Epoch`, `X-Freebee-Recording`, `X-Freebee-Revision`,
`X-Freebee-Audio-Source`. The existing playback iterator authenticates source and
enrollment before and between writes of at most 65,536 bytes. Revocation, source
change or audio retention stops an in-progress body; a truncated download never
becomes an available local recording. No plaintext temporary audio is necessary.

Native JSON failures use 400 (invalid request), 403 (reader/source unavailable),
404 (unsupported/missing read target), 405 (unsupported method), or 409 (stale
review/revision/cursor). Worker preparation failures follow the existing audio
adapter's 409/422/503 mapping. Owner credential failures are 401. All responses
are no-store; permission failures disclose no transcript, token or private path.

A 403 with `code:"native_source_unavailable"` means the enrollment is still
current but this recording, requested field or audio is unavailable/out of scope.
The response contains only `error` and `code`, not a recording identity or content.
The app invalidates that host source, and can continue reading other selected
recordings. A 403 with `code:"native_read_unavailable"` means authentication,
expiry or revocation denied the enrollment; the app fences its complete host-read
authority. The router rechecks enrollment under the source lock before making
this distinction. Invalid credentials never receive a source-specific response.

## Phone lifetimes and limits

Downloads require a deliberate owner action and commit encrypted chunks plus a
source/provenance manifest before appearing offline. Host audio is a derived copy,
not fabricated local capture or an exact historical phone delivery receipt.
Historical non-UUID IDs must keep their exact host identity in a separate host
reference; they cannot be silently coerced into local capture UUIDs.

Host caches use a phone authority generation separate from capture. Removing or
replacing enrollment, local expiry, or observed server revocation fences host reads,
downloads and playback; collector operation and independently captured audio remain
separate. An offline phone cannot discover remote revocation until it reconnects.
Revocation cannot promise erasure of already received external copies. Local
retention/download policy and host enrollment are distinct lifetimes.

This contract implements no enrollment activation, network deployment, model
invocation, owner-library retrieval or physical-device operation by itself.
