# Private storage and sharing contract

The application library uses authenticated AES-256-GCM objects. The root key is
stored in the macOS login Keychain; a missing/locked key fails closed. Tests inject
an explicit ephemeral key. There is no persisted plaintext key fallback.

Entry metadata, grants, task/search state and raw audio are encrypted. SQLite runs
in memory with memory-only temporary storage and journaling; its serialized image
is encrypted on persistence. Audio batches are independently authenticated and
fsynced before an acknowledgement. A torn unacknowledged tail can be recovered;
a missing acknowledged range or a complete record with an invalid tag is an error.
The catalog is authoritative when rebuilding derived search/sharing after restart.

Decoding and playback decrypt in memory. No plaintext AAC derivative or WAV cache
is created by the application pipeline. This does not protect a compromised
unlocked process, promise forensic erasure from storage hardware, or encrypt research
originals outside the application library. Exported files and phone copies have
separate owners and lifetimes. Losing the Keychain key makes its vault unreadable;
backups need both encrypted data and an owner-controlled Keychain recovery plan.

## Retention and backup coverage

`days:null` and `audio_days:null` disable automatic expiry. Raw AAC journals retain
the exact received bytes, including undecodable fragments and partial tails; clean
decode views are derived in memory. Final transcripts, notes, model provenance,
tasks and saved context use the encrypted library objects. Failed processing does
not remove the original audio. Phone queue material is removed after durable Mac
acknowledgement, so the delivery queue is not an independent long-term backup.

Persistence currently holds the latest transcript/note/task state. Reprocessing or
correction can replace it, and source invalidation can purge dependent context.
Intermediate captions and every prior analysis revision are not a durable archive.
Preserving all generated versions therefore needs a separate versioned-history
contract alongside owner deletion, source validity and share permissions.

An encrypted snapshot on the same disk is a recovery checkpoint, not verified
off-device protection. Backups must cover the library objects and a separately
protected encryption-key recovery mechanism; Git excludes this private data.
Destination, backup freshness, restore verification and key recovery must be
recorded independently. Do not describe a successful same-key local restore as
proof of recovery after losing the Mac or its Keychain.

A November 4 owner-operated checkpoint includes the encrypted library, encrypted
runtime configuration, public settings and an independently encrypted recovery-key
capsule. A temporary restore authenticated all 26 retained audio journals using
keys recovered from the capsule, without consulting the live Keychain. A separate
recovery identity also decrypted that capsule. The archive was then stored on the
owner-selected external disk and read back into a separate temporary restore;
all file hashes and 26 audio journals verified again. The disk stays attached to
the receiver host: this protects against internal-disk loss, but provides no
offsite copy. Independent key recovery is verified; a complete restore on another
machine remains untested. No recurring schedule or general application backup
command is installed. Operational paths and receipts stay under ignored `private/`.

## Migration

Stop the old receiver before migration. `legacy_inventory(data)` reports candidate
application files. `migrate_legacy(data, vault)` stages them encrypted, verifies each
raw recording against the encrypted journal and verifies the target catalog before
removing originals. An interrupted migration resumes from its authenticated staging
object. Changed sources, unindexed original audio or an uncheckpointed SQLite WAL
fail without deleting original files. The normal receiver refuses a library that
still contains legacy plaintext application files. Research captures are separate.
No real library was migrated by the isolated backend implementation tests.

Runtime owner authentication values are migrated unchanged into a separate
Keychain-backed config vault. The new collector credential permits only streaming
and ingest. It cannot read the library, create shares or mint browser sessions.
Generated credentials are enrolled as SHA-256 fingerprints in the common Git info
directory's `rtb-secret-fingerprints.json`, mode 0600. Records contain only a digest,
length and normalization kind. The scanner still detects raw, case-folded, split/
separator-normalized and decoded-hex binary forms without persisting the credential.
The pinned upstream format detector remains unchanged.

Scanning accepts old plaintext metadata read-only. Enrollment, including an explicit
`secret_fingerprints.enroll(ROOT)` migration, commits and fsyncs every fingerprint
before removing legacy `rtb-denylist` files. Linked worktrees share a lock and common
metadata; malformed records and failed commits stop enrollment/scanning. Reload old
receiver code before declaring migration complete, because it can recreate plaintext
inputs. Migration does not rotate credentials or change their authority. It removes
the live scanner copy; it does not promise forensic erasure or removal of old backups.
Fingerprints are local detection metadata, not encryption for low-entropy values.

## Owner endpoints

All owner routes need the owner bearer token or an authenticated same-site cookie.

| Route | Contract |
|---|---|
| POST `/freebee/api/browser-session` | Mint a one-use ticket, valid 60 seconds. Login consumes `{ticket}` and sets HttpOnly/SameSite cookie. Never put the owner token in a URL. |
| GET `/freebee/api/privacy` | Vault state/provider/count, retention settings, active share count, legacy-file count and copy boundaries |
| PUT `/freebee/api/privacy/retention` | `{days:null|int,audio_days:null|int}` with values 1–36,500 |
| POST `/freebee/api/privacy/retention/preview` | Exact record/audio ID lists, counts, `preview_digest`, 60-second review window |
| POST `/freebee/api/privacy/retention/apply` | Echo `{preview_digest}`. Policy/source changes reject the preview; only reviewed IDs are affected. |
| POST `/freebee/api/shares/preview` | `recording_ids`, explicitly selected `fields`, `max_characters` (1–16,000), optional `segment_indexes` map |
| POST `/freebee/api/shares` | Same selection plus `reviewed:true`, exact `preview_digest`, optional name/expiry. Returns public share and one-time credential. |
| GET `/freebee/api/shares` | Public scope metadata, expiry/revocation state; never credential or saved excerpts |
| DELETE `/freebee/api/shares/{id}` | Revoke and purge the saved shared excerpt |

Shareable fields are title, summary and transcript. A partial transcript selection
requires explicit indices for each selected recording and permits title/transcript
only. Indices must be unique, in range and integers. Audio is never part of a grant.
The preview is the exact tool-visible snapshot, not a sample of a larger disclosure.
Changing/deleting a source invalidates and purges its shared snapshot. Removing a
record never enlarges the remaining records' excerpts. Expiry is 60 seconds to
30 days; `expires_at` and `created_at` are Unix seconds.

The private grant file schema is `{id,token,base_url}`, mode 0600. The MCP launcher
requires that explicit file (argument or `FREEBEE_SHARE_FILE`). It calls only
`/freebee/share/search` and `/freebee/share/entries/{id}` with the scoped credential.
No owner-token fallback or automatic assistant registration exists.

Task review exposes source/current revisions and invalidates export approval when
the source changed. Approval PATCHes echo `source_revision` for stale-screen
protection. Dismissal uses `{dismissed:true}` and can be undone with false.

## Durable ingest

POST `/freebee/api/ingest` accepts owner or collector authentication. The request
is bounded to 128 KiB; it contains at most 128 frames and 65,536 audio bytes:

```json
{"session":{"id":"synthetic-session","started_at":1,"kind":"summary","parent":null},
 "offset":0,"frames":[{"seq":1,"captured_at_ms":1,"data":"YXVkaW8="}],"final":false}
```

`offset` counts concatenated AAC payload bytes. Each frame is 1–8,192 bytes. Matching
retries are acknowledged without appending or feeding ASR twice. A conflicting or
missing range returns 409 with the receiver's next offset. A successful retry
acknowledges exactly that request's end, rather than skipping to a later range.
A final batch is processed once; its matching replay does not restart processing.
A zero-frame nonfinal start does not consume the first audio offset.

The response is `{next_offset,deleted,finalized}`. `finalized` is true only for a
final request with a durable final marker. A final `discard:true` creates a durable
tombstone and returns `{next_offset:0,deleted:true,finalized:true}`. A deleted session
can never be resurrected by old outbox data. Phone software must process that
acknowledgement by discarding the corresponding queued copy.


## Audio-only retention tombstones

Audio expiry persists `audio_expired:true` in the encrypted catalog before unlinking
its journal. The historical acknowledged offset stays as provenance. Startup treats
that combination as intentional removal, completes an interrupted unlink, and keeps
the transcript, search entry, reviewed tasks and unchanged text-sharing grants.
Playback and audio reprocessing are unavailable. Existing audio upload retries
receive `{next_offset:0,deleted:true,finalized:true,audio_expired:true}` so the phone
can discard its queued source without resurrecting bytes. This acknowledgement
applies to audio delivery; it does not delete the retained server note. Legacy
WebSocket replay is dropped too. Full-record deletion separately removes text,
tasks and shared snapshots and persists the full recording tombstone.
