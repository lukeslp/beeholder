# Private Android candidates and compatible upgrades

The collector is the native Bluetooth capture/control/outbox application. Review,
history, recall and sharing use the private browser console. Gadget is the separate
watch/source adapter. Installing an APK does not establish acceptance of that
complete workflow or enable a failed wake/recall gate.

## One selected candidate manifest

`freebee artifacts` operates before owner configuration or Keychain access. It
does not build applications, fetch dependencies, start a receiver or select a
phone. It reuses the installed Android SDK's `aapt2` and `apksigner`, the existing
build receipts, and the application's existing selected-USB-phone policy.

Create a private JSON specification with one or both roles, `collector` and
`gadget`. Each entry requires the following explicit expected identity:

```json
{
  "candidates": {
    "gadget": {
      "path": "/absolute/private/recovery/gadget-code16.apk",
      "package": "com.lukesteuber.gadgetwatch",
      "version_code": 16,
      "version_name": "0.11.1-bee.1",
      "signers": ["REPLACE_WITH_RECORDED_64_CHARACTER_SIGNER_SHA256"],
      "debuggable": true,
      "source_commit": "REPLACE_WITH_RECORDED_40_CHARACTER_SOURCE_COMMIT",
      "evidence_path": "/absolute/private/current-gadget-build-evidence.json"
    }
  }
}
```

The collector package is `io.github.pablocollantes.releasethebee`. Choose its
version/name/signer from the current execution ledger and exact build receipt.
Do not infer the desired version from a plausible filename. `source_commit` is
an explicit provenance declaration: first run the existing builder's exact source
verification in the declared source tree. This command binds that revision and
receipt; it does not recompile or independently reconstruct the source commit.

```sh
freebee artifacts create --spec /absolute/private/spec.json \
  --output /absolute/private/android-candidates.json
freebee artifacts inspect --manifest /absolute/private/android-candidates.json
```

Creation refuses an existing output. Preserve an old manifest and create a new
named one for a changed candidate. The output is private mode0600 and records the
APK byte count/digest, actual package/version/signer/debug state, source revision,
receipt digest and APK feature gate state. Wake approval is taken from the bound
build receipt; inspection rejects an omitted or altered gate. Acceptance remains
`unverified`; record physical/input results separately in the execution ledger.

Inspect prints a `manifest_sha256` to bind the exact reviewed selection. Neither
create nor inspect contacts a phone. Explicit `--sdk` and `--java-home` options go
between `artifacts` and its action when the installed toolchain is elsewhere.
No SDK/JDK is downloaded automatically.

## Readiness and installation

First select the intended, uniquely authorized USB model with the existing
`freebee phone target --model MODEL` command. Credentials and the stable phone
identifier stay in its private selection file. A target-file override may name
that same existing private selection explicitly; the artifact command never
selects another phone or falls back to an emulator.

```sh
freebee artifacts check --manifest /absolute/private/android-candidates.json \
  --candidate gadget --target-file /absolute/private/phone-target.json

freebee artifacts install --manifest /absolute/private/android-candidates.json \
  --candidate gadget --target-file /absolute/private/phone-target.json \
  --reviewed-manifest EXACT_DIGEST_RETURNED_BY_INSPECT
```

`check` and `install` are explicit device actions. They obtain installed package
metadata and pull only the installed base APK into a temporary private directory
for signature/content verification. They never inspect application data, keys,
logs or transcripts. Missing packages require deliberate `--allow-new`; default
operation preserves an existing installation. Before replacing the collector,
coordinate a fresh muted/drained capture window and retain a verified checkpoint;
this command does not request mute or establish microphone state.

The workflow refuses a different signer, a newer installed version, or a different
APK with the same version code. An exact installed candidate is a no-op. A future
legitimate signing-key transition requires a separate migration plan, not an
uninstall, data clear, or downgrade option.

Before SDK verification, the selected APK is copied from one pinned regular-file
descriptor into a private temporary file. Its size/digest and actual signed
identity must match the manifest and unchanged build receipt. Installation uses
only this frozen copy. Replacing the original path cannot substitute a different
APK between inspection and installation. Symlinked inputs, duplicate JSON fields,
nonregular files and oversized metadata/APKs are refused.

Each device operation revalidates the selected target and refuses a changed
selection. Installation invokes only `install -r`; it adds no downgrade,
uninstall, data-clear or automatic retry behavior. The installed APK is checked
again afterward, including preserved application UID for an update. UID/serial,
raw SDK output and device diagnostics are not included in command results.
An uncertain or failed result requires another explicit check before retrying.

## Current candidate selection and rollback

The current v10 collector/code16 and Gadget/code16 are internal/debug candidates;
v9 is retained as an exact recognized predecessor. Current
paths and hashes belong in the private manifest and private build ledger, not
in a generic output-path assumption. The generic integration Gadget output was
found to be older code15; the correct code16 source/output and receipt were in its
separate current Gadget worktree. Exact candidate identity, installed state,
enabled features and physical acceptance must remain separate claims.

Keep signed prior candidates and all post-checkpoint journals/outbox data. An
older APK being retained does not mean Android permits a safe downgrade. Repair
or issue a compatible higher-version build when necessary; do not bypass version
checks or uninstall to make rollback succeed. Restore data into an isolated
directory first and preserve OS keys, phone provisioning, bond and firmware.

Broader distribution needs a deliberate release/signing/update-channel review.
Renaming the current debug APK does not make it a public release candidate.
