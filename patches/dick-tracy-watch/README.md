# Dick Tracy Bee owner-review adapter

I apply `current-upstream.patch`, then `bee-owner-review.patch`, to the published Dick Tracy `06d5502` source kit,
SHA-256 `42e0c48658f5d172a12a8a9034b59b26d561b4369fefcdc035833da859a62c71`.
The original archive stays private and unchanged. This builds Android
`0.11.1-bee.2` / code 17, retaining package `com.lukesteuber.gadgetwatch` and its
existing encrypted store. The Pebble 1.9.0 binary and wire protocol are unchanged.
The hash-pinned upstream overlay preserves the productivity app category from
current Gadget `9b936da` / `0.11.1-agent-dev` / code 15. Its runtime Kotlin, watch
and host code match the original kit. The [current-upstream record](CURRENT_UPSTREAM.md)
documents the precise lineage, assembled APK identity and remaining device checks.

## Path

1. In a ready reply from the currently selected watch, choose **Bee source…**.
   Import an explicitly reviewed Bee client file, search its permitted excerpts,
   and select one exact recording/revision/segment start. The file contains a
   scoped credential; import is owner-only. It is saved through ProtectedStore,
   never displayed or passed to a model.
2. Hold Select on that watch reply, or use its existing Reply on phone action.
   The unchanged `continue-phone` handler sets the existing `Screen.handoff` state.
   It does not start a browser from a background service.
3. Open the phone app and choose **Review Bee source**. This foreground gesture
   prefers the explicit owned Beeholder activity when available. Otherwise it uses
   the existing browser source review. The original full-reply button remains.
4. Beeholder requires its separately enrolled reviewer authority; the browser
   requires owner login. Both validate the live excerpt grant and frozen source
   again before review. No owner mutation occurs from merely opening the URL,
   and no owner or native reviewer credential is held by the Gadget adapter.

The preferred component is exactly package
`io.github.pablocollantes.releasethebee`, class
`com.lukesteuber.beeholder.MainActivity`. A narrow manifest package query permits
its availability check. Resolution must return that same package/class with an
enabled application, enabled activity and exported activity. The old interim
collector shares the package but lacks this activity, so it follows the existing
browser path. No package listing, device probe or installation is performed by
the builder.

Native launch uses an explicit `ACTION_VIEW` intent with the unchanged URL as its
data URI and no extras. Missing or security-rejected native launch falls back to
the existing URI/browser handler. An unexpected launch failure is uncertain: it
retains the foreground handoff and does not automatically resend it to a browser.
Every click rechecks the still-current turn/binding; a successful launch consumes
that foreground handoff once. Launch acceptance is never an opened receipt or a
new watch ACK. Actual native presentation reporting remains a separate reviewed
Beeholder operation.

An imported client can perform only scoped GET retrieval. Model/host answer text,
Markdown links and server-supplied `source_url` strings never establish a binding.
The explicit quote choice is tied to its ready turn and exact selected watch peer.
Switching destination, changing the grant or removing the turn prevents use of that
binding. Repeated watch handoff retains its saved UUID; deliberate rebinding creates
a new one. Removing phone history clears bindings but retains setup credentials.

The credential stays in `Saved.keys` under its separate Bee namespace, encrypted by
the existing Android Keystore store. Screen state and browser intents contain no
credential. Queries/replies are bounded; redirects and remote cleartext are refused.
The manifest adds a narrow loopback cleartext exception for the existing USB tunnel;
all other cleartext remains disabled. No service, tunnel or client is registered.

## Interface

The native review URL is:

```text
<grant.base_url>/freebee/#recording=ID&at=SECONDS&watch_review=1&grant=GRANT_ID&revision=REVISION&request=UUID&watch_request=ANSWER_ID
```

The source time is exactly a permitted transcript segment's start. The revision is
the returned 64-character SHA-256, request is a canonical UUIDv4, and ANSWER_ID is
the current positive signed-32-bit watch answer identity. There is no transcript,
token or hardware identifier in the fragment.

The updated Bee receiver supplies `scope:GRANT_ID` with `/freebee/share/quotes`;
native retrieval rejects a mismatched scope and omits quotes whose audio timing is
unavailable. Legacy text remains readable on the host; explicitly reprocess a
retained recording to obtain source-aligned watch links. Its owner-only
`/freebee/api/integrations/watch/preview` and `/watch/confirm` routes recheck scope
and revision under the source lock. The browser derives distinct request identities
`UUID-handoff` and `UUID-bookmark`, separated by grant. Open uses the existing
visible-owner-client receipt; Bookmark commits only after explicit owner review.
The watch's generic handoff status describes preparation, not a saved bookmark or
proof that a browser opened.

## Reproduce

The original kit requires JDK 21, Android SDK API 37, Gradle 9.6.1, AGP 9.3.1 and
Kotlin 2.4.10. The official Android CLI names the base platform package
`platforms/android-37.0`; its metadata reports API `37.0`. No fake SDK, phone framework
extraction or compileSdk reduction is used.

```sh
uv run --frozen python tools/build_watch_adapter.py --source-kit /path/to/source-kit.zip --verify-source
uv run --frozen python tools/build_watch_adapter.py --source-kit /path/to/source-kit.zip
```

The helper verifies every source file against the exact archive plus both patches. It
refuses unrelated source changes, keeps build artifacts/logs under ignored
`private/watch-adapter/`, runs JVM unit tests, lint and APK assembly, and reports
artifact metadata without credentials. It reads version, package and category from
the assembled APK and refuses an old version or lost category. It requires the
already retained Gradle 9.6.1 distribution and dependencies, invokes that cached
binary with `--offline`, and fails if they are unavailable. It never bootstraps a
wrapper or downloads a missing dependency. It has no install option. `--refresh-patch`
is an explicit maintainer operation limited to the declared adapter paths.

Tests exercise the actual pure Kotlin binding policy, scoped HTTP controller and
production Station `continue-phone` path with synthetic data and fake watch transport.
They cover untrusted answer/URL rejection, exact source and peer identity, no owner
HTTP requests from native code, stale query callbacks, revocation/redirect refusal,
saved UUID replay and history removal. Launch-policy tests cover native preference,
the old collector's missing component, disabled/unexported/wrong targets, browser
fallback, known launch rejection, uncertain launch without automatic resend, and
failed browser launch. The production Station test verifies current-source and
one-use foreground consumption without new HTTP or watch ACKs. These are not
physical watch, file-picker,
browser-rendering or Android Keystore instrumentation passes.

The prior code16 check passed **304 JVM tests**, with zero failures/errors/skips
and lint **0 errors / 20 warnings**. Code17's independent build result is recorded
in [CURRENT_UPSTREAM.md](CURRENT_UPSTREAM.md). All 245 expected source files match
the archive plus patch; the watch subtree is unchanged. No phone or watch has been
installed or tested by this adaptation check.

## Stored-data compatibility

The package, `conversations.enc` path, AtomicFile writes, AES-GCM format, Keystore
alias and AAD `gadget-watch-v1` are unchanged. `Saved.bee` has an empty default, so
the existing version-13 and version-15 formats load without a grant or bindings. A synthetic
legacy-format regression verifies that import/removal preserves original provider
and host keys, tasks and turns. New credentials use only `bee:grant:ID` in the existing
encrypted keys map; grant removal does not touch other credentials or tasks.
The existing 7 MiB `SavedSizeLimit` still applies: normal saves can trim old
nonworking turns to fit. This adaptation does not change that retention policy.

By inspection, the unchanged unadapted versions 13 and 15 `ignoreUnknownKeys=true`
loader can read a Bee-adapted blob. A later unadapted save drops the unknown Bee reference/bindings field while
retaining the keys map, including a possible orphan Bee grant credential, and the
unchanged task/turn fields. That is not lossless Bee-feature rollback. Actual device
upgrade/downgrade and recovery have not been tested. Keep an owner-controlled encrypted
snapshot and verify signer compatibility before any in-place update; uninstalling
can destroy the Keystore key, which an encrypted blob alone cannot replace.

The builder verifies the APK and reports only its public signer certificate SHA-256,
APK hash and other build metadata. It never reads or prints a signing private key or
raw certificate. Compare the signer with the installed app rather than assume that
two locally built debug APKs share a key. Version code 16 is retained as the prior
Bee adapter candidate; code17 advances it monotonically. Version code 15 is already occupied by
the independently verified current Gadget build; the former Bee code-15 artifact
is superseded and must not replace that installation.

Physical acceptance needs the updated Mac receiver/web review, an authorized Android
phone (Gadget min API 26; combined Bee collector setup Android 13+), the patched Gadget
APK, its existing Pebble phone host and paired Pebble 1.9.0 app, a ready watch reply,
an explicitly selected Bee client grant and an authenticated owner browser. An
existing valid reply suffices; this adapter itself calls no model provider. A new
model question, when chosen, retains that profile's own consent and provider boundary.
Installation must preserve signing compatibility and app data; do not uninstall or
clear a configured app to resolve a mismatch. No APK or device installation is
performed by this helper.

## Source and license

The original Dick Tracy source is MIT. Its [license](LICENSE) is preserved, and the
patch adds the same notice as an APK asset. Original third-party dependencies retain
their licenses. The kit's `docs/provenance.md` distinguishes its MIT original Signal
Station contributions from inherited GPL application code; this adaptation copies
no additional Signal Station implementation. No archive, APK, signing material or
private recording is tracked here.
