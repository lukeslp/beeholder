# Encrypted Bee recovery

Recovery includes encrypted original audio, the catalog, task/search state,
episodes, imported context, revision histories, frozen recall answers and public
configuration. Rebuildable PCM playback, models, phone Keystore/outbox data and
wearable provisioning are excluded. A Mac backup cannot restore the phone's
Keystore or establish device ownership.

`bee-vault-backup-v2` extends the existing `bee-vault-backup-v1` layout. Both have
an age-encrypted archive containing encrypted vault objects, public configuration,
a manifest and a separately age-encrypted `keys.age` capsule. Version 2 adds
registered logical object names, object sizes and exact committed journal bounds.
The reader also accepts version 1. Keys travel only in process memory and age
stdin; neither a plaintext key file nor decrypted audio/transcript file is made.
Transient verification directories hold encrypted vault objects and nonsecret
metadata, and are private. Historical envelopes and SQLite integrity are checked.

## Capture and publication

Pass explicit configuration and data paths. Schedule/volume/verifier settings are deliberately excluded; recovered scheduling
requires explicit re-establishment. A live receiver can call
`capture_live(app, config_path, ...)`: it takes Store → Index → participating
owner locks → Vault locks, opens committed immutable object file handles, and pins
each journal's committed byte/record bounds. It then releases the locks. Copying,
compression, encryption and verification happen afterward. Later capture appends
are excluded by those bounds; metadata replacements cannot change opened files.
Public configuration and configuration-vault file identities are compared before
and after pinning; concurrent configuration commits defer the snapshot. Additional
owner locks and logical object names must be registered. An unknown
object defers the backup rather than silently dropping it.

`capture_stopped(data_path, config_path, ...)` requires the existing ReceiverLease.
It never stops a process or changes microphone state, and never repairs/truncates
source journals. A busy receiver, unavailable Keychain, inconsistent journal or
missing original defers the operation. Neither path loads models or transcribes
old audio. The snapshot context manager closes pinned descriptors after use.

`recovery.create` accepts a `StoragePolicy` with an explicit destination namespace,
volume path/UUID, quota and free-space reserve. Optional `quota_root` accounts for
an existing shared namespace ancestor while all mutations stay inside the dedicated
Bee namespace; use it to preserve a shared fleet quota rather than allocate a
second allowance. Production volume checks use the
mounted volume UUID. Defaults follow the fleet policy: 500 GiB namespace cap and
200 GiB free reserve. A dedicated `.bee-backup-v2.json` namespace and exclusive
lock prevent collision with developer backups. Unknown or symlinked control paths
are rejected. Capacity failures never trigger deletion to make room.

The key capsule must decrypt using both the primary identity and an independent
recovery identity. Local identities are compared by public key; copied keys do
not qualify. An explicit `independent_verify(capsule)` callback can perform the
existing independent-host verification and return the decrypted capsule SHA-256.
It receives encrypted bytes, never raw keys. This module has no built-in SSH or
network policy and performs no automatic host contact.

A full decrypt/object/journal verification precedes promotion. Promoted ciphertext
is hashed again before `latest.json` advances. A receipt is retained in the required
`receipt_directory` outside the backup volume; an optional `receipt_sink(receipt)`
can copy and verify it independently and must return `True`. Failure does not
advance latest or prune. Failed ciphertext remains under its distinct incoming
run for inspection; it is never treated as a verified recovery point.

## Restore and enrollment

The recovery environment must include the pinned `upstream/release-the-bee/receiver`
modules as well as the application package and its locked dependencies. A minimal
speech-service deployment is not a complete recovery environment. Keep the restore
drill separate from the running inference service.

`backup kit-create` assembles that recovery-only environment from an explicit
application wheel, exact source snapshot and supplied locked dependency wheels.
Its independent entry point does not import the owner CLI or load runtime
configuration, models or a receiver. Preparation is described below.

Keep an independently retained receipt and recovery identity available on the
recovery machine. Call:

```python
from freebee.recovery import verify, restore, enroll

verify(payload, identity, retained_ciphertext_sha256)
result = restore(payload, identity, retained_ciphertext_sha256, new_directory)
# Inspect the new directory and content-free verification results first.
enroll(new_directory, identity)
```

Restore requires a new destination under an existing directory. It verifies the
retained ciphertext hash, safe archive inventory, all object hashes, authenticated
objects, histories and journal finality before publishing. An interrupted copy
leaves `INCOMPLETE.json`; enrollment refuses it. Existing directories are never
overwritten. Repeating restore uses another new directory.

Recovered configuration has `recovery_mode: true`. Serving it must remain disabled
until the owner deliberately re-establishes authority. Restored runtime credentials
are rotated; provider keys, recording inference permissions, shares, operation
receipts and preview grants are cleared. Source/task/episode authority epochs
change, task approvals reset, and pending capture/worker states become retained
recovery records. Original histories remain unchanged. Recall's former answers and
jobs move to an inert recovery archive for owner-history migration; active answers,
execution queues and quality gates are empty. Imported context and tombstones stay
available for deliberate review. No inference, device control or dispatch occurs.

Enrollment is a separate action. It checks the complete post-restore file inventory and reauthenticates every
restored object and journal before importing either key into the login Keychain under the **new
absolute vault path identities**. A different key already stored at either path
is refused; identical prior enrollment is retryable. Partial Keychain enrollment
can be retried. Enrollment does not leave recovery mode or start a service.
If macOS refuses enrollment over SSH with “User interaction is not allowed,”
leave the verified restore inactive. Sign in locally and unlock the login keychain,
then retry enrollment for the same restored directory. If SSH remains blocked,
run that enrollment command from the signed-in desktop. Never send a Keychain
password through chat or alter Keychain access policy to bypass the refusal.

## Measured complete-kit drill — November 5

The complete kit built from integrated source 6564134 was independently checked on
The inference Mac (60 files), installed into a fresh offline CPython3.12 environment with the
three exact locked dependency wheels, and used to restore38 entries,38
authenticated journals and 47 objects. Every object/ciphertext hash matched;52
post-restore files verified. The restore remains in recovery mode with inference
configuration cleared, keys unenrolled and no services started. Desktop Keychain
enrollment is still open; this successful restore does not imply enrollment.

The first real environment attempt exposed a macOS uv-managed interpreter issue:
copying only its executable lost relative libpython linkage. The installer now
uses POSIX executable symlinks to the explicit prerequisite interpreter. Focused
regressions execute the fresh interpreter, and a new full real kit/drill passed.
The failed environment, old kit and previous recovery points remain preserved.
Private receipts bind the exact kit, source, archive and restored inventory.

## Scheduling and retention

`backup_schedule.schedule` saves explicit settings; it does not install a job.
`launchd_job(command)` returns plist bytes for a separately authorized installation.
Its 03:00 calendar trigger and minute polling use `run_due` to evaluate 03:00 `America/Los_Angeles`, with
hourly retries after failure and a stale-backup warning after 24 hours. The timezone
calculation handles daylight-saving changes; only one callback owns scheduler state; retries still wait one hour after a failed attempt.
Missing storage/keys and inconsistent snapshots record `deferred` without forcing
mute or stopping capture. The integration callback chooses live cooperative capture
or stopped-library capture and must return a verified receipt.

Retention keeps the union of the newest snapshot in 14 daily buckets, 8 ISO weekly
buckets and 12 monthly buckets, plus the latest point and all pins. Buckets use
Pacific time. `pins.json` contains a `snapshots` list. `active_run=True` prevents
pruning from `create`; a namespace `active-run.json` with `{"active": true}` also
protects every point during a coordinated run. Incoming/foreign files are never
pruned. Only recognized, independently key-verified Bee points are candidates,
and pruning happens only after a new verified point and independent receipt exist.
Candidate hashes must match independently retained receipts outside the namespace
before any deletion. Missing receipts preserve old points. The last good point and pins
remain protected. Explicit full-backup retention is separate from application
recording retention; deleting live audio does not erase old encrypted snapshots.

## Integration API

- `snapshot.capture_live(app, config_path, config_key=None, extra_names=(), extra_locks=())`
- `snapshot.capture_stopped(data_path, config_path, injected_keys=None, extra_names=())`
- `recovery.StoragePolicy(root, volume, volume_uuid, quota_bytes=..., reserve_bytes=...)`
- `recovery.create(snapshot, destination_root, recipients_path, identity_path, storage_policy=..., recovery_identity=... OR independent_verify=..., receipt_directory=..., receipt_sink=None, active_run=False, prune=False, pins=())`
- `recovery.verify(payload, identity, expected_sha256)`
- `recovery.restore(payload, identity, expected_sha256, output)`
- `recovery.enroll(output, identity)`
- `backup_schedule.schedule(path, ..., config_path=..., data_path=...)`
- `backup_schedule.status(settings, state)` and `run_due(settings_path, state_path, callback)`

Synthetic tests use temporary age identities and injected vault keys. They cover
capture continuing after pinning, cross-identity recovery, v1 compatibility,
wrong keys/tampering, interrupted publication/restore, no-prune failures,
lease/torn-journal protection, missing disks/capacity limits, authority stripping,
retention boundaries and DST retries. Real-volume readback, independent-host
receipt/capsule checks and an assisted restore drill remain separate acceptance.

## Owner commands and receiver hooks

The backup CLI runs before loading active receiver credentials. `verify`, `restore`,
`enroll-keychain`, schedule configuration and schedule status do not open the active
owner configuration. Settings choose explicit source paths; preparing or installing
a schedule does not transcribe recordings or change capture controls.

The following example paths are placeholders for the selected source, volume,
identities and reviewed verifier. Use the supported project virtual environment:

```sh
BEE_PYTHON=/absolute/path/project/.venv/bin/python

"$BEE_PYTHON" -m freebee.cli \
  --config /absolute/path/private/app-config.json \
  --data-dir /absolute/path/private/library \
  backup schedule --settings /absolute/path/private/bee-backup.json \
  --destination /Volumes/SelectedDisk/Data/Backups/Bee \
  --volume /Volumes/SelectedDisk --volume-uuid EXPECTED_VOLUME_UUID \
  --quota-root /Volumes/SelectedDisk/Data/Backups \
  --recipients /absolute/path/recipients.txt \
  --identity /absolute/path/local-identity.agekey \
  --independent-verifier /absolute/path/reviewed-recovery-verifier \
  --receipts /absolute/path/local-receipts --active-run --enabled

"$BEE_PYTHON" -m freebee.cli backup create \
  --settings /absolute/path/private/bee-backup.json
"$BEE_PYTHON" -m freebee.cli backup status \
  --settings /absolute/path/private/bee-backup.json
```

Alternatively, select `--recovery-identity` for a distinct locally available
recovery identity. Exactly one independent verification method is required. The
reviewed verifier is invoked as a single executable path with the encrypted key
capsule on stdin. It must return only a lowercase SHA-256 digest and an optional
newline. It receives a fixed minimal environment, no shell and no inherited cloud
credentials. Changing its contents requires explicit reconfiguration with the
reviewed path. A timeout, invalid output or digest mismatch defers the backup.

### Independent receipt replication

Independent key verification and an independently retained receipt are separate
checks. Configure an explicitly reviewed transport for the latter:

```sh
"$BEE_PYTHON" -m freebee.cli backup schedule \
  --settings /absolute/path/private/bee-backup.json \
  --receipt-sink /absolute/path/reviewed-receipt-sink
```

Configuration pins the executable's SHA-256. It does not invoke it, create an SSH
connection or discover a destination. The owner-specific executable supplies the
authorized host, identity and private destination policy; the application has no
built-in network destination or fallback.

The sink receives a bounded, content-free, verified v2 receipt on stdin as
stable JSON matching the local receipt: sorted keys, standard separators, ASCII
escaping and no trailing newline. Only known receipt/verification fields are accepted. Retain **those
exact bytes** privately on the independent host, read them back, then return
exactly this acknowledgement:

```json
{"snapshot":"THE_SUPPLIED_SNAPSHOT","receipt_sha256":"SHA256_OF_EXACT_STDIN_BYTES","retained":true}
```

Create each snapshot exclusively. An existing copy is an idempotent success only
when its bytes match; never overwrite a mismatching receipt. Input is limited to
65,536 bytes and acknowledgement to 4,096 bytes. The selected executable runs
without a shell or inherited cloud credentials, with a private umask and absolute
120-second deadline. Failed/mismatching readback, changed code or extra output
defers the backup: the previous latest pointer and pruning remain untouched. A
lost acknowledgement can leave a retained but unpromoted point for inspection.

`backup status` exposes `receipt_replication_configured`. This is configuration
evidence, not a remote copy result. A new backup with the hook configured must
pass its readback gate before publication. Earlier backups gain no independent
copy retroactively. Explicit `--no-receipt-sink` removes the hook; an ordinary
schedule edit does not silently remove or repin it.

Upgrade the receiver to source supporting these fields **before** saving the new
settings or binding the scheduled job to it. Older receiver source refuses the
unknown settings, visibly deferring rather than bypassing its library lease.
Retain a verified checkpoint and the exact earlier settings for rollback.

If the selected library is active, `create` submits to its owner-authenticated
loopback endpoint and polls that job. A missing endpoint or refused request does
not fall back to opening the active vault. A stopped library requires ReceiverLease;
a concurrent startup makes the backup defer. No backup command stops or mutes it.
A missing source is reported without creating a replacement library.

Schedule settings and status have explicit absolute paths. By default, the status
file is adjacent to the selected settings, with `.state.json` replacing `.json`.
`--state` on `schedule` selects another status path and persists that choice.
The generated job binds the selected configuration, data, settings and status paths,
plus the current virtual-environment Python and application source directory.

Install/load a LaunchAgent only with the explicit action below. Its parent directory
must already exist. An unrelated plist is refused; an existing job for these exact
settings can be updated. Schedule configuration alone installs nothing.

```sh
"$BEE_PYTHON" -m freebee.cli backup schedule \
  --settings /absolute/path/private/bee-backup.json --enabled \
  --install /absolute/path/LaunchAgents/freebee-backup.plist

# After the coordinated run, enable normal retention for subsequent points:
"$BEE_PYTHON" -m freebee.cli backup schedule \
  --settings /absolute/path/private/bee-backup.json --no-active-run
```

A recovery machine can verify and restore using only the archive, independent
identity and retained ciphertext hash. Neither invocation needs the old source
configuration or old Keychain:

```sh
"$BEE_PYTHON" -m freebee.cli backup verify \
  --archive /absolute/path/payload.tar.age \
  --identity /absolute/path/recovery-identity \
  --sha256 RETAINED_CIPHERTEXT_SHA256
"$BEE_PYTHON" -m freebee.cli backup restore \
  --archive /absolute/path/payload.tar.age \
  --identity /absolute/path/recovery-identity \
  --sha256 RETAINED_CIPHERTEXT_SHA256 --output /absolute/path/NEW-recovery
"$BEE_PYTHON" -m freebee.cli backup enroll-keychain \
  --output /absolute/path/NEW-recovery --identity /absolute/path/recovery-identity
```

The receiver integration uses `BackupCoordinator(app)`. After owner authentication
and the immutable local-listener check, forward backup paths to
`route(method, path, data, listener=listener)`. POST `/freebee/api/backup/create`
accepts exactly `{"settings": "/absolute/selected/settings.json"}` and returns
202 plus a job ID. GET `/freebee/api/backup/jobs/ID` and `/status` return bounded,
content-free status. The coordinator rejects source paths that differ from the
receiver's actual `_config_path`, `_data_path` and `app.data`.

The executor is created lazily, with one active job and no accumulating queue.
Persisted pending/running jobs become interrupted on restart, with no dispatch.
`public_status()` supplies the UI's last verification and 24-hour stale warning.
`close()` waits for active work; the server must call it before releasing the
library lease. This hook is local-only and must remain behind the owner gate;
collector/scoped credentials and the private-ingress listener cannot reach it.

CLI integration is limited to registering `add_commands(subparsers)` and invoking
`backup_commands.run(args, config_path, data_path)` before `runtime.config()`.
It returns a JSON-safe result. Recovery errors should be reported as backup
errors/deferrals, without suggesting receiver shutdown or automatic migration.

## Complete offline recovery kit

Prepare on the development checkout after committing/building the selected code.
The builder downloads nothing and refuses an application wheel whose `freebee/`
contents or version differ from that source. The dependency directory must
contain exactly one compatible wheel each for `cryptography`, `cffi` and
`pycparser`, with versions and SHA-256 values present in `uv.lock`. Acquire these
during deliberate preparation for the recovery host's Python/OS/architecture;
the builder never silently fetches a missing dependency.

```sh
"$BEE_PYTHON" -m freebee.cli backup kit-create \
  --wheel /absolute/path/freebee_frontier-VERSION-py3-none-any.whl \
  --wheelhouse /absolute/path/selected-recovery-wheels \
  --output /absolute/path/NEW-offline-recovery-kit
"$BEE_PYTHON" -m freebee.cli backup kit-verify \
  --kit /absolute/path/NEW-offline-recovery-kit --sha256 RETAINED_KIT_MANIFEST_SHA256
```

Retain the returned `manifest_sha256` independently with source/dependency
evidence. The kit contains the application wheel/code, three hash-verified pinned
receiver modules, source manifest and MIT notice, application notices, `uv.lock`,
hashed recovery requirements and selected dependency wheels. It excludes models,
owner configuration, keys, recordings, archives and provisioning. It is
recovery-only and does not install all dependencies of the capture/inference app.

Transfer through the trusted private route and verify the full inventory against
the independently retained manifest digest before running it. Verification
rejects changed, extra or missing files, links/special files, unsafe paths and
interrupted construction. The digest is a trust input, not a value to accept from
an untrusted replacement manifest.

The host needs an existing Python 3.11+ interpreter and `age` executable; neither
is downloaded or substituted. Create a **new** isolated venv outside the immutable
kit:

```sh
RECOVERY_PYTHON=/absolute/path/existing-python3.12
KIT=/absolute/path/verified-offline-recovery-kit
"$RECOVERY_PYTHON" -I "$KIT/recover.py" --kit-sha256 RETAINED_KIT_MANIFEST_SHA256 \
  install --output /absolute/path/NEW-recovery-environment
/absolute/path/NEW-recovery-environment/bin/python -I "$KIT/recover.py" \
  --kit-sha256 RETAINED_KIT_MANIFEST_SHA256 check
```

Installation uses supplied wheels with `--no-index`, `--no-deps` and
`--require-hashes`. Failure leaves an `INCOMPLETE` marker and never claims success;
use another new path after resolving it. `check` verifies dependency versions
and imports the receiver modules from the kit without opening a library, loading
a model or executing `age`. This is not a decryption or Keychain enrollment result.
Every command checks the kit's full inventory/hashes first.

Run the existing recovery operations through the independent entry point:

```sh
/absolute/path/NEW-recovery-environment/bin/python -I "$KIT/recover.py" \
  --kit-sha256 RETAINED_KIT_MANIFEST_SHA256 restore \
  --archive /absolute/path/payload.tar.age --identity /absolute/path/independent-identity \
  --sha256 RETAINED_CIPHERTEXT_SHA256 --age /absolute/path/existing-age \
  --output /absolute/path/NEW-restored-library
```

`verify` takes archive/identity/hash/age without an output. `enroll-keychain` takes
restored output, identity and age paths. Enrollment remains an explicit desktop
step subject to macOS policy. No kit action disables recovery mode, starts a
worker, restores old authority or contacts Bee. An existing development environment
also exposes `backup kit-install --kit ... --sha256 ... --output ...` with the same
offline/new-path rules and no loading of active receiver credentials.
