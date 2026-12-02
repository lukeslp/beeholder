# Android companion adaptation

I apply `freebee-debug-bridge.patch` only to Release the Bee revision
`2cf054485c2b59e735cf82bb79ca6b54ee65047a`. `tools/build_android.py` obtains that source
under ignored `private/worktrees/rtb`, verifies complete patched file contents,
runs unit tests and Android lint, and builds the legacy `0.4.3-freebee.10` / code 16 source candidate.
`--verify-source` checks provenance without building. `--install` uses in-place
`adb -d install -r`; it never uninstalls or clears data. The previous adaptations
are retained as the numbered `freebee-debug-bridge-v1.patch` through
`freebee-debug-bridge-v9.patch` files, so the tool can upgrade an exact old checkout
without overwriting unrelated work.

[The v9 contract](collector-v9.md) describes explicit native capture controls,
sanitized diagnostics and the pre-persistence local wake gate. The prepared v9
build keeps wake activation disabled because its held-out model benchmark failed;
manual capture and diagnostics remain available. Building requires an explicitly
verified external model/runtime bundle or pinned runtime AAR.

This adaptation keeps the existing BLE protocol, provisioning and bond. It adds:

- An authenticated metadata/control connection with versioned, fresh hardware
  evidence. A socket handshake establishes receiver reachability, separately
  from confirmed microphone state and acknowledged audio bytes.
- An encrypted, bounded phone outbox using Android Keystore AES-GCM. Each frame
  and its timing/counter metadata are committed before delivery. Full storage
  stops capture instead of silently dropping older unacknowledged audio.
- HTTP delivery with stable recording IDs and byte offsets. Each exact request
  is encrypted and committed before its first send; retries remain identical when
  capture grows or the process restarts. Only a matching durable local/receiver
  acknowledgement retires that request and removes queued audio. Receiver deletion
  and completion tombstones survive restart and interrupted unlink operations.
- Permanent, encrypted per-recording parking for the receiver's allowlisted
  `session_conflict` and `offset_conflict` responses. Other recordings continue;
  the exact frozen request and its audio remain until explicit retry or owner
  deletion. Reconnect and process restart never automatically release these parks.
  A rebuildable ordered frame index replaces frame-directory scanning and sorting
  for each upload batch. [The v8 contract](collector-v8.md) documents retry,
  compatibility, failure distinctions and synthetic acceptance checks.
- Authenticated ordinary Connect, Disconnect, Record and Mute commands. A matching
  receipt waits for a settled state-write ACK matching the latest wanted state;
  periodic reads and command delivery cannot confirm a transition. Mute can
  supersede a pending Record without allowing its delayed ACK to confirm Mute.
  Pending state writes survive early audio/stream start; audio never substitutes
  for their ACK, and a second state write waits for the first outcome.
  Disconnect preserves the foreground delivery channel; the native Stop button ends the service and requires a native Start to resume.
- Connection-intent cancellation with active and retiring link ownership. Late
  Connect continuations cannot restart a cancelled link. Disconnect waits for
  confirmed local closure; native Stop and service destruction use the same path.
  Recorder finality precedes listener retirement. Handshake Mute remains unsupported.
- Encrypted migration of the old phone library cache and legacy AAC copies, with
  verification before removing their plaintext originals.
- Receiver recovery that clears an earlier error even when no audio is queued.
  Retired socket callbacks cannot overwrite a newer connection. A reachable
  receiver with unacknowledged audio is shown separately from an unreachable one.

The debug-only Android DUMP-protected bridge remains for explicit bench setup.
Setup consumes and deletes an app-private file, stores the restricted collector
credential using Keystore encryption, starts cold-muted and disables boot restart.
Ordinary application controls do not use ADB. Receiver setup accepts authenticated
WSS or loopback WS; it rejects credentials in URLs and cleartext remote WS.
The collector credential cannot read the owner's library or create sharing grants.
I use the separate authenticated dashboard for private notebook access. Collector-only
mode suppresses owner-library fetches, so an intentional scope denial is not
presented as an unreachable receiver.

No firmware-management action is added. Builds and synthetic tests do not establish
all-day, screen-off, physical microphone or actual device recovery behavior; those
need a separate hardware check. The encrypted library, delivery queue, legacy phone
archives and exported files have separate lifetimes. Deleting a receiver record
cannot erase a phone that is offline until it next receives the tombstone.

The adaptation is Copyright 2026 Luke Steuber, MIT. Release the Bee's MIT license
and Pablo Collantes' attribution remain. The tracked upstream snapshot is
unmodified. No APK, signing key or credential is distributed.
