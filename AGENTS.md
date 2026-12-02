# Bee research workspace

Read README.md, CONTRIBUTING.md and docs/README.md before continuing.
The public record is technical and reproducible. Owner-specific operational
continuity belongs under ignored `private/`, not in release documentation.

Preserve the running firmware and inactive slot. Keep queries separate from
firmware upload/erase/test/confirm/reset. Establish exact hardware, trustworthy
image provenance, and recovery before proposing a firmware write.

Use `adb -d` for the physical phone; emulators may be attached. Never emit raw
phone UI XML, credential-screen screenshots, tokens, keys, raw logs or transcripts.
Use tools/phone_ui_state.py for inspection and owner-only handling of secret screens.
Do not copy APKs, disassembly or firmware binaries into tracked paths.

Keep upstream snapshots unmodified and verify their source manifests. New work
must distinguish verified Frontier behavior from legacy observations and inference.
Run the relevant offline checks and `tools/release_check.py` before committing.
Do not add unrelated parent-project files or change its Git state.

For interface work, use docs/ACCESSIBILITY.md and docs/ACCESS_ACCEPTANCE.md.
The web console and native Gadget/collector UI are separate test surfaces. Source
checks and model reviews do not establish zoom or assistive-input acceptance.
