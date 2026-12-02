# Native the host Mac reader and encrypted downloads

This module adds only independently enrolled read access. It never substitutes a
collector credential, owner browser cookie or owner token. Existing phone capture,
raw recordings and exact phone delivery receipts are separate from HOST-derived
metadata/audio. No constructor or enrollment operation sends a request. The app
must deliberately invoke reads or a download after the owner selects a private
credential file through SAF.

The host protocol is [native-readers.md](../../docs/contracts/native-readers.md).
It grants an explicit set of existing recordings and selected title, summary,
transcript and/or audio fields. It grants no future recordings, write actions,
sharing, inference, administration, history or collector authority.

Reviewer authority is a separate profile. Import it only through
`nativereview.NativeReviewerEnrollment.parse`; construct its store with
`NativeAuthorityStore.reviewer` in a distinct `native-reviewer-authority-v1`
directory. Its exact kind is `beeholder-native-reviewer`, audio is false, and
capabilities explicitly select corrections, tasks, history, context and/or watch.
The reviewer fields are exactly title, summary and transcript.
The default reader parser/store refuse reviewer credentials; reviewer stores
refuse reader credentials. Profile-specific authenticated encryption prevents
using an authority file copied between profiles. Snapshot capabilities and
`binding.kind` accompany the existing volatile epoch/expiry fence. Neither
profile substitutes collector or owner authority.

## Reviewer integration ports

The frozen review protocol is [native-review.md](../../docs/contracts/native-review.md).
`nativereview.ReviewClient` uses only `/freebee/native/review/v1` with the exact
enrolled origin and scope/epoch checks before and after bounded JSON requests.
It strips inherited interceptors/listeners, refuses redirects and has no
connection retry. All calls run on IO. Its typed methods cover catalogue/detail,
paged transcript/tasks/history/contexts, historical detail, episode documents,
corrections, task review/dismissal, exact context/evidence previews, context saves
and deletion, watch previews/confirmation, and metadata-only operation inspection.
`markWatchOpened(source,receiptId,requestId,reviewed)` is a separate explicit
request after the application visibly presents the prepared source; the server
requires the same reviewer's handoff receipt and still-valid original share.
`ReviewDocument.json` explicitly exposes an immutable bounded extensible payload;
its `toString` is redacted. No preview invokes inference or grants new scope.

`NativeReviewRepository(authority,local,client,onSourceChanged)` holds current
reviewer presentation only. `entries`, `entry`, `requireCurrent` and `displayEpoch`
are memory-only. Reads never overwrite encrypted drafts. A complete catalogue
snapshot retires removed/revised rows, while late page/preview answers cannot
restore a removed source. The source callback receives `(old,new)` after an own
source mutation or `(old,null)` after removal, outside the presentation lock and
before receipt durability can block. The application can use it to invalidate a
separately derived host read/audio display; it must never delete capture/outbox.

`ReviewLocalStore` uses a distinct review-derived directory and the existing
atomic AES-GCM disk writer. Drafts survive process refresh; at most128 encrypted
records use8MiB total. Complete correction drafts must include every transcript
page because segment saves replace the full source transcript. Old-revision
drafts are shown only as conflicts while the same recording remains authorized;
known source denial hides them. Removing authority fences access and clears only
the injected review-derived directory.

Every business mutation needs an explicit `reviewed=true`, canonical request UUID
and current authority/source revisions. The repository durably saves `SENT` before
sending; duplicate UUIDs never silently resend. Definite rejection preserves the
draft. Interrupted/uncertain writes fence that source, including after restart.
Receipts remain metadata-visible for explicit status inspection; a completed
historical operation never installs an old revision. Status can clear only an
uncertainty fence, followed by a fresh explicit catalogue read. No network or
encrypted write holds the presentation lock.

## Integration ports

All disk, parser, HTTP and download calls run on IO. Root application code owns
SAF selection, screen state and Media3 integration. Keys are injected and never
exported by this module.

- `NativeEnrollment.parse(input, allowLoopbackUsb=false)` reads at most16KiB of
  strict UTF-8 JSON, rejects duplicate fields and validates the exact origin.
  HTTPS is required; HTTP loopback needs the explicit USB argument. No path,
  query, userinfo or fragment can become an enrollment origin.
- `NativeAuthorityStore(root,key,clock,syncDirectory)` atomically encrypts the
  origin, credential, server scope ID/epoch, permissions, expiry and monotonically
  persisted local request epoch. `enroll`, `revoke`, `snapshot`, `requireCurrent`
  are independent of collector preferences. Credential-bearing objects redact
  `toString`. An unreadable/failed authority commit fails closed.
  `snapshot` and `requireCurrent` read an immutable volatile authority state;
  they never wait for disk durability. Replacement/removal fences old permits
  in RAM before the first write. An interrupted or failed commit retains a
  content-free intent marker so restart cannot silently revive a credential.
- `HostReaderClient(authority, audioStore, http=OkHttpClient())` implements
  `catalogue`, `detail`, `transcript`, `audioManifest`, `downloadAudio` only.
  Its OkHttp copy clears inherited logging/rewriting interceptors and listeners,
  and disables redirects, proxy/authenticator/cookie fallback, cache and automatic retry. Every fixed URL stays under the exact origin and every
  response must match both server scope fields and the local request epoch.
- `EncryptedHostAudioStore(root,key,authority,...)` exposes `ready(ref)` returning
  `HostAudioReady(manifest,wavSha256)`, `completed()` for bounded current-authority
  discovery after restart, `progress(ref)`, `openReader(ref)`,
  `invalidate(ref)`, `discardPartial(ref)` and revision observation methods.
  `HostAudioReader` has `byteLength`, `readAt(position,buffer,offset,length)` and
  `close`. The reader exposes the downloaded WAV including its 44-byte header;
  it retains at most one256KiB plaintext chunk and checks authority/source
  generation before and after every read. Its captured `permit.requireCurrent()`
  checks only RAM authority/expiry, invalidation and source generation for Main
  playback ticks. File markers and encrypted chunks remain checked on IO reads.

`HostSourceRef` binds the exact origin, local authority epoch, server reader ID
and epoch, original host recording ID, recording/source revisions, representation
identity, quoted ETag, byte length, AAC source digest and decoder identity. Legacy
non-UUID host IDs stay unchanged; they are never coerced into capture UUIDs.

Catalogue/detail observations invalidate older revisions for the same host
recording. A stale-source 409, source-specific403 (`native_source_unavailable`),
or representation412 invalidates only the matching HOST derivation and preserves
read access to the other enrolled recordings. Local enrollment replacement/removal/expiry fences old readers
and downloads; an observed401/403 fences the current reader locally. A delayed
old denial cannot revoke a replacement enrollment. The phone cannot discover
remote revocation while offline. Revocation does not erase copies already
received elsewhere; this app stops using its current HOST cache once denial is
known. None of these actions affects independently captured phone audio.

## Download and capacity contract

A deliberate download requests bounded256KiB ranges with exact `If-Match` on
every request, including the first range. Each206 must match Content-Range,
Content-Length, WAV type, ETag and all scoped source headers. Only full,
authenticated ranges become resumable encrypted chunks. A strict44-byte
PCM16/16kHz/mono WAV header and exact sample-derived length are checked. The
complete encrypted manifest appears atomically after every byte has arrived.
Interrupted downloads retain only completed chunks; resume verifies their hashes
and requests the exact next range. Changed authority or source cannot publish a
late result. No plaintext audio file or temporary is written.

`audio_source`/ETag is a representation identity, and `rawSourceSha256` is the
retained AAC hash. Neither is labeled as a WAV digest. `wavSha256` is computed
locally over the complete downloaded WAV after authenticated transport, source
preconditions and header/length checks. A future non-null server WAV digest is
also checked; the initial backend explicitly returns null.

Defaults cap one recording at 512MiB and the HOST cache at 2GiB, with 64MiB free
space reserved for phone capture plus encrypted metadata/chunk overhead. The
injected `availableBytes` callback can use Android StatFs; JVM tests inject it.
Capacity is checked before the first fetch and before each chunk. Refusal or
storage failure affects the HOST download only. No capture/outbox file is
selected, pruned or evicted. Corrupt derived cache requires an explicit repair;
`discardPartial` permits a deliberate same-source retry.

## Evidence and limits

Synthetic MockWebServer/JVM cases cover typed projections, exact origin/no
redirects, scope mismatch, credential replacement during a request, delayed old
403, observed revocation, source 409/412, interrupted range/resume across restart,
chunk tampering, expiry/replacement/revision reader fences, capacity refusal and
atomic completion. They use synthetic credentials, metadata and WAV bytes only.
They establish client contracts; native SAF/Media3 integration and a real private
The host Mac round trip remain separate acceptance work. No owner data, real server,
model, phone or service operation occurs in this module's implementation tests.
