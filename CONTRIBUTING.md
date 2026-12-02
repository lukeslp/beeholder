# Contributing

Report the hardware revision, wearable firmware, phone/app version, and exact
operation tested. Separate an observed response from an inference or a result
reported by another project. Preserve source URLs and pinned revisions. A working
Pioneer experiment is not automatically a Frontier result.

Reuse the existing companion projects before introducing another BLE stack.
Keep firmware reads separate from upload, erase, test, confirm, and reset actions.
An image-state listing is not a flash backup. Do not describe custom firmware as
supported until acceptance and recovery are demonstrated on the exact hardware.

Use synthetic test fixtures. Never submit raw Bluetooth logs, bugreports,
provisioning tokens, recovery phrases, API credentials, recordings or transcripts.
Publish redacted technical summaries. Inspect phone UI with the credential-screen
guard and leave secret screens to the device owner.

Enable the local checks after cloning:

```sh
git config core.hooksPath .githooks
uv sync --frozen
uv run --frozen pytest -q
PYTHONPATH=upstream/release-the-bee/receiver uv run --frozen python -m unittest discover -s upstream/release-the-bee/receiver/tests
python3 tools/release_check.py --all
```

The hooks check staged content and commit history before a push. They reuse
Release the Bee's token scanner and block this project's private/artifact paths.
Private fixed-value exclusions can live in `.git/info/rtb-denylist`, one per line;
that file is never committed. These checks supplement review and cannot recognize
every possible secret.

## Project prose

Write README and project narrative in first person. Describe what I’m making,
what works and what still needs checking. Leave out formal bylines and third-person
author introductions. Keep upstream attribution and copyright/license notices intact. Prefer concrete behavior over promotional language.
