# Owner revision history

The current catalog, tasks, episode document and context imports remain
authoritative. History is an owner-only, read-only inspection surface. It has no
restore, sharing, search, MCP or inference path. Opening a version changes no
permission, source identity, current text or review status.

`HistoryReader(store, index, episodes, integrations)` provides:

- `list(recording_id, kind=None)`: newest-first metadata, with no payload text.
- `get(recording_id, version_id)`: one immutable envelope and its payload.

The HTTP adapter must authenticate the owner first. The reader holds the catalog
lock, rejects deleted/missing recordings, and requires a version to belong to
the requested recording. Unavailable recordings and versions raise `KeyError`.
Digest mismatch raises `ValueError`; the adapter must fail closed. Returned
values are copies. There are no writable history methods exposed to the owner.

An envelope contains `version_id`, `recording_id`, `kind`, `subject_id`,
`created_at` (Unix milliseconds), `actor`, `reason`, `source_revision`,
`parent_version_id`, `payload_digest`, `dependencies`, and `payload`. Kinds are
`transcript`, `analysis`, `task`, `episodes`, and `context`. A task subject is its
task ID; a context subject is its import ID. Other subjects are recording IDs.
The parent is the preceding version of the same kind and subject. Display order
within an owner preserves append order for simultaneous timestamps.

Transcript versions preserve timing, capture evidence, correction attribution
and producer metadata. Analysis versions preserve generated notes, task drafts,
method/provenance and the stale flag. A historical analysis snapshot does not
claim to be valid against today's source. Task snapshots record proposals,
edits, approvals, dismissals and restoration from dismissal. Episode snapshots
record owner labels/ranges and the source they were reviewed against. Context
snapshots contain only the explicitly imported selection, never unselected
Signal Station values or its question/answer history.

Snapshots and their reference lists live inside the same atomic encrypted owner
object as the corresponding current state: `catalog`, `episodes`,
`integrations`, or the `owner_history` table in the encrypted SQLite `search`
snapshot. Task history is not inserted into FTS. SQLite commits FTS before
serialization and restores its preceding RAM image if the encrypted write
fails. Catalog, episode and new context writes do not return success on failure.
The optional plaintext legacy index does not create history.

Existing encrypted stores require explicit stopped-library history enrollment
before the receiver starts. `history_migration.pending(vault)` is a read-only
startup barrier and must run before Index/Store constructors or `Store.load` can
write. `enroll(data_path, config_path=None)` takes the receiver lease, looks up the
existing path-bound library key with `create=False`, and does not load runtime
credentials, inspect/repair audio journals, stop/start services or invoke models.
The optional config path is validated for existence only. Synthetic tests may
inject a key directly; production never accepts one in CLI arguments.

Enrollment writes `history_schema: 1`, a `history_migration_id` and
`history_migration_pending: true` atomically with source/authority epochs and
catalog baselines. It then durably revokes old share grants, removes context and
action previews, preserves imported context as owner history, marks task approvals
unreviewed, and invalidates recall jobs/answers and quality gates. Episode labels
retain their original source identity and require fresh review. Task text,
owner edits/dismissal state, notes, transcript payloads and existing owner history
are retained. Old analysis source attribution is preserved. Historical grants and
permissions are never remapped to the new revision IDs.

Only after every derived write succeeds does the catalog clear its pending flag.
An interrupted enrollment blocks receiver startup and is safe to rerun: source
epochs are not rotated again, task epochs are deterministic for that enrollment,
and immutable snapshot deduplication prevents duplicate baselines. Successful
reruns write nothing. Fresh empty libraries start enrolled and new entries have
epochs from creation. Legacy plaintext-to-encrypted migration remains a separate
step and does not imply history enrollment. Raw audio, metadata, capture delivery
offsets, generations, bonds and firmware are untouched by history enrollment.

Existing current subjects get a `migration-baseline` version. Enrollment cannot
reconstruct overwritten revisions. Identical
payload/source pairs deduplicate; transient processing statuses and delivery
checkpoints create no versions. History currently grows with meaningful edits
until its recording is deleted; no arbitrary automatic version cap silently
discards owner history.

Source and authority epochs are owned by the catalog and persist in its entry.
Source identity covers transcript, recording time/duration and capture evidence;
note-only changes leave source identity unchanged. Authority additionally covers
title and summary. A meaningful edit rotates the corresponding epoch, so an
A → B → A edit cannot revive old grants or previews even if callbacks were
missed. Episode metadata and reviewed tasks have their own change epochs.
Epochs supplied with an old entry snapshot are not restored by `_write`.

Full recording deletion and full retention remove all its snapshots and
references. Startup reconciles deleted sources, including historical-only
contexts, after an interrupted callback. Audio-only expiry preserves text
versions. Superseding a source removes its active context attachments while
retaining their owner history. Explicit context deletion also removes that
context's historical versions and matching dependency snapshots. It leaves a
content-free `deleted_context_ids` tombstone and cannot revive an old import.

Derived stores must reconcile `integrations.deleted_context_ids` at startup and
install `integrations.on_context_deleted = purge_dependency`. This callback
runs after the deletion tombstone is durable. A callback failure propagates;
repeating DELETE retries it. Derived readers must also reject dependencies with
these tombstones until their own purge is durably complete.

Validation uses synthetic encrypted fixtures: immutable reads, no transient
growth, baseline migration, A → B → A invalidation without callbacks, task and
episode failures, context dependency deletion, complete deletion/retention,
restart reconciliation, and retained text after audio expiry. No model, device,
network endpoint or personal library is accessed by these tests.
