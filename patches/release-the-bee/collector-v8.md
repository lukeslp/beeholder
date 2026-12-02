# Durable collector v8

Version `0.4.3-freebee.8`, code `14`, applies only to upstream RTB commit
`2cf054485c2b59e735cf82bb79ca6b54ee65047a`. The immutable v7 predecessor is
`freebee-debug-bridge-v7.patch`, SHA-256
`9c47de57d3e108d3dd14f3dca66132e68acd4a0ff78097ae4bc2ba2e6c972e6d`.
The build tool recognizes exact v1–v7 checkouts and preserves unrelated changes.
No upstream protocol, bond, firmware or provisioned key is changed.

## Delivery and retry contract

Only an HTTP 409 with `error` exactly `session_conflict` or `offset_conflict`
permanently parks that recording. Its immutable encrypted flight, frame files,
offsets and final marker remain. The collector continues other recordings.
Reconnect and restart do not unpark it. Authentication failures (401/403),
network failures, server failures (5xx), invalid acknowledgements and other HTTP
failures retain the existing retry/backoff behavior and never park a recording.
The finalized-discard `owner_delete_required` flow remains separate.

The authenticated device-status message adds
`delivery_conflicts: "durable_session_parking"`. Existing `delivery.state` values
remain unchanged. Its `delivery` object adds:

| Field | Meaning |
| --- | --- |
| `parked_sessions` | Total permanently parked recordings. |
| `conflicts` | At most 16 rows: `session_id`, `conflict_id`, `reason`, `offset`, `end_offset`, `batch_sha256`. |
| `conflicts_truncated` | More parked recordings exist than rows shown. |
| `error` | `null`, `authentication`, `network`, `server`, `invalid_ack` or `http`. |

This is bounded queue metadata. It includes neither audio nor receiver response
text. Storage failure remains separately represented by the existing storage
state. A connected status with parked recordings does not claim they delivered.

An authenticated receiver can send the following control message, separate from
hardware `device_command`:

```json
{"type":"delivery_retry","id":"request_id","session_id":"recording_id","conflict_id":"conflict_uuid"}
```

All three identifiers must be 1–64 ASCII letters, digits, underscores or hyphens.
The response repeats all three identifiers:

```json
{"type":"delivery_retry_receipt","id":"request_id","session_id":"recording_id","conflict_id":"conflict_uuid","state":"acknowledged","reason":"retry_scheduled"}
```

`acknowledged` confirms durable retry scheduling; it does not confirm delivery.
Failure reasons are `stale_conflict` or `storage_unavailable`. Malformed requests
are ignored. Each new park receives a new conflict UUID even when the frozen
body is unchanged. An earlier request cannot release a newer park. Repeating a
request for the same inactive marker is idempotent while that recording remains
in the queue. Completed/deleted recordings no longer have a pending conflict and
return `stale_conflict`. The owner server must correlate the whole receipt and
use a fresh, capability-bearing collector status; the collector credential is
not an owner-library credential.

Retry persists the inactive marker before making the exact existing flight
eligible. If directory synchronization fails, this process conservatively keeps
the recording parked; restart recovers whichever authenticated marker reached
disk. Owner deletion uses existing durable tombstones. Discard intent is
committed before retiring parked audio, preserving prior deletion semantics.

## Frame index and checks

The index maps committed byte offsets to encrypted frame files. Startup rebuilds
it once per pending recording, authenticates the frames and checks filename
offsets. Successful durable append inserts an entry; successful unlink removes
it. An uncertain append invalidates the index, forcing one rebuild before
another append or replay. An uncertain unlink removes the in-memory entry when
the file is already absent. The index is derived and is never a second source
of durable truth.

Native tests cover both conflict reasons, encrypted marker recovery, retained
identical wire bodies, other-recording progress, reconnect behavior, explicit
authenticated retry, stale retry exclusion, owner deletion, bounded status,
directory-sync interruption during parking/retry/append/prune, and global
failure distinctions. Existing frozen-request, finality and bad-ACK checks stay.

`OutboxReplayBenchmarkTest` appends 23,784 synthetic 491-byte frames, restarts,
then replays and acknowledges 496 batches with exact frame/offset validation.
It asserts one frame-directory scan for restart plus complete replay, and zero
during initial appends. It prints elapsed restart/replay time and scan count.
Directory fsync is disabled only in this synthetic benchmark; file encryption,
file sync and ordinary disk operations remain. These timings are host evidence,
not phone throughput or screen-off acceptance. On the 2026-11-04 host run,
restart and replay took 10,078 ms for 11,677,944 bytes in 496 batches with one
frame-directory scan. All 161 native tests passed. Lint completed with no errors
and the same 43 warnings (24 distinct issue/message/location groups) as the
existing v7 build artifact.

Run `python3 tools/build_android.py --verify-source` for provenance, or
`python3 tools/build_android.py` for native tests, debug assembly, Android lint
and merged-manifest bridge verification. Builds do not install the app. Signed
in-place device upgrade, native/background acceptance and signer compatibility
remain the separate assisted check. Returning to older collector behavior also
returns its automatic conflict retries; a v7 source checkout is not a supported
Android data downgrade procedure.
