# Inference and my own keys

Speech and summaries have separate backends. I can keep either one local, use a server
I run, or point it at an OpenAI-compatible provider with my own key. Speech defaults to
local MLX. (Written November 3, 2026; the deployment notes below are current to
November 7.)

Since November 7 all model inference runs on the inference Mac. The summary default is Ollama
`qwen3:8b` through the inference tunnel at `127.0.0.1:11435`, never an Ollama on
The host Mac. If the tunnel is down, summaries fail and transcripts are kept; nothing falls
back to this Mac.

[Amazon/Bee independence](VENDOR_INDEPENDENCE.md) is a separate acceptance boundary:
local inference removes a processing destination, while the official app, initial
vendor provisioning, selected gateway and network restrictions still need attention.

| Purpose | Backends | Required API capability |
|---|---|---|
| Speech | `mlx`, `openai` | Multipart `POST <base>/audio/transcriptions`, WAV input, `verbose_json` with segment timestamps |
| Summaries | `ollama`, `openai`, `none` | Native Ollama `POST <base>/api/chat`, or OpenAI-compatible `POST <base>/chat/completions` with JSON-object output |

`openai` names the wire format; the base URL can point to another compatible server.
Chat compatibility alone does not establish timestamped audio support. The first
speech adapter requires actual segment times. It rejects text-only responses and
invalid alignment while preserving the captured audio.

## Current private deployment

The November 4 deployment routes both speech and summaries to the inference Mac through a
Thunderbolt-only SSH tunnel, using the same Whisper base and Qwen3 8B models.
The host Mac remains the receiver and encrypted library. See [Remote inference](REMOTE_INFERENCE.md)
for measured scope, explicit paths/ports and rollback. Local MLX speech remains
available for a deliberate rollback; summaries have no host Mac default. No automatic
fallback is configured.

## Prepare local speech weights

Ordinary MLX initialization resolves an existing local directory or a cached Hub
snapshot with `local_files_only=True`. It passes an absolute directory to MLX, so
routine warm-up/inference does not refresh Hub metadata or download missing weights.
A missing/incomplete model is an unavailable state; raw audio is preserved.

Downloading is a separate, explicit setup operation:

```sh
uv run --frozen freebee inference prepare speech
```

This command uses the network to obtain the configured MLX model from Hugging Face
and can involve its storage/CDN infrastructure. It performs no inference. Prepare
weights deliberately before an offline acceptance test. API speech uses the selected
server's models and has no local prepare operation.

## Configure a backend

Profile/key commands save settings; they do not contact a provider or restart the receiver.
Use `freebee inference status` to inspect saved settings. The dashboard status API
reports the profiles loaded by the running receiver. Apply a change with a deliberate
stop/start while Bee is muted; a saved profile is not a live configuration change.

For a server on this machine:

```sh
uv run --frozen freebee inference set speech --backend openai \
  --base-url http://127.0.0.1:8000/v1 --model my-whisper-model
uv run --frozen freebee inference set summary --backend openai \
  --base-url http://127.0.0.1:11434/v1 --model qwen3:8b
```

Those example servers/models must already exist. No discovery, model download or
automatic service setup happens here. A loopback gateway can itself forward requests
elsewhere; choosing it means trusting that gateway's routing. Loopback is not proof
that a model runs on this machine. A model identifier containing `cloud` requires
remote permission even through a loopback daemon.

For a remote speech provider that supports timestamped Whisper output:

```sh
uv run --frozen freebee inference set speech --backend openai \
  --base-url https://api.openai.com/v1 --model whisper-1 --allow-remote
uv run --frozen freebee inference key speech
```

The second command reads a hidden key from an interactive terminal. It refuses to
fall back to echoed input. For a pipe from a password manager, use the explicit
`key speech --stdin` option. Keys are never command-line arguments. A summary key
uses `key summary`; it can belong to a different provider or account.

For remote summaries, select their destination separately:

```sh
uv run --frozen freebee inference set summary --backend openai \
  --base-url https://your-provider.example/v1 --model your-chat-model --allow-remote
uv run --frozen freebee inference key summary
```

Replace the example hostname/model before using it. The summary service must accept
Chat Completions JSON-object mode and return the requested title, summary and task
array. There is no automatic provider/model fallback or automatic HTTP retry.

## Keys and destinations

Provider keys are sealed in a separate object in the existing Keychain-backed config
vault. Public configuration contains only backend/model/endpoint/policy and an optional
environment-variable name. Stored keys are bound to the normalized base URL; changing
the destination does not forward a previous provider's key.

To use an environment variable instead, pass `--key-env BEE_SPEECH_KEY` or
`--key-env BEE_SUMMARY_KEY` when setting that profile. Set it privately before starting
the receiver. Only that exact named variable is read; a general `OPENAI_API_KEY` is
not discovered automatically. An explicitly named environment source takes precedence
over a stored key. To return to the vault, set the profile again without `--key-env`.

```sh
uv run --frozen freebee inference status
uv run --frozen freebee inference remove-key speech
uv run --frozen freebee inference remove-key summary
```

Status reports key availability/source, never its value. Removing a stored key does
not remove an environment variable or change the credentials already held by a
running receiver. Restart deliberately to apply removal or rotation. Keyless loopback
servers need no placeholder key. A signed-in local Ollama daemon can supply its own
cloud authentication; external HTTPS endpoints require a key here.

The HTTP client validates TLS, refuses redirects, ignores inherited proxy settings,
limits response size and omits raw provider errors. HTTP off loopback is refused.
Keep credentials out of URLs, model names and public settings.

## What remote permission covers

`--allow-remote` is per purpose, destination and model. It establishes a configuration
start date. New entries are stamped only when their reported recording start is after
that date and no more than five minutes in the future. This cutoff uses the collector's
reported clock; it is a conservative backlog guard, not authenticated capture time.
A wrong phone clock can leave audio retained without remote processing.

Existing Mac entries keep their original permission. Delayed phone outbox recordings
that report an earlier start receive none. Changing destination, model, live policy
or remote configuration date requires a new matching permission; restart does not
silently authorize the retained library. A source rejected by this policy remains
stored and shows a processing error. Retrospective remote authorization is not part
of this first slice.

An explicit owner import is a deliberate choice of material for the active profiles,
including when the selected file has an older modification date. The CLI import and
owner import API follow that rule; the collector cannot claim the owner exception.

Every subsequent HTTP audio window checks source existence, processing generation,
receiver shutdown and the profile permission again. Deleting or changing a source
stops later windows; an already-running request cannot be recalled. Provider copies,
retention and charges have their own lifecycle.

## Live captions, costs and recovery

API speech defaults to **final-only** processing. Add `--live` to its `inference set`
command to send provisional four/six-second windows as well. Final transcription then
sends the recording again in up-to-30-second windows. These are separate requests and
can incur duplicate processing costs. The current two-job caption cap is capacity
control, not a spending limit. No quota or billing guarantee is implemented.

API warm-up validates configuration/key availability without a request. The console
says **configured**; this does not establish provider reachability or model support.
Requested backend/model/destination are retained with results. A requested model name
does not establish the provider's served model identity.

Short notes still use source wording. `summary --backend none` uses extractive notes
and task-intent rules without calling a generation service. Existing task grounding,
explicit review, corrections, search and scoped-reader boundaries stay in place.

On a provider failure, raw audio or the completed transcript remains available.
Correct the saved profile/key, restart while muted, then explicitly retry a retained
recording with `freebee reprocess RECORDING_ID`. Reprocessing uses the active receiver
profile and retains its existing remote-permission boundary. To process an older
unpermitted recording, restore local inference first. A deliberate retry or a lifecycle
restart may repeat work already received by the provider; there is no exactly-once
billing promise.

Restore the defaults with:

```sh
uv run --frozen freebee inference set speech --backend mlx
uv run --frozen freebee inference set summary --backend ollama
```

Settings/keys are frozen for each receiver process; no running service or device was
changed during the inference implementation. Both firmware slots, phone provisioning
and bond remain outside this work.

## Evidence and remaining portability

The test suite uses synthetic PCM/notes, temporary encrypted vaults and an in-process
loopback HTTP server. It checks multipart WAV, offsets, source changes/shutdown between
windows, old queues, key rotation/removal, URL/proxy/redirect boundaries and malformed
responses. No real provider request, key, speech or model is used in these tests.
The latest verified source checkpoint passes 416 Python tests. The earlier inference/
offline-loading checkpoint passed 332, including 45 added inference and five offline-model
checks. Independent review of that layer found no remaining blocker and separately ran
four cancellation/key-input regressions. Its 32-member wheel built offline with the
adapter and conditional MLX dependency. Browser observation confirmed the synthetic
**ASR configured** state:

![Configured API status with synthetic source material](images/inference-configured.jpg)

Compatibility and latency with a particular hosted model remain untested until a
deliberately selected sample is sent to it.

MLX is now a dependency only on Apple Silicon macOS; the API adapters and AAC decoder
do not import it. The locked Linux dependency tree has no MLX requirement. The app
still uses macOS Keychain, its Mac launcher and pinned checkout paths. This change
generalizes inference; it does not establish a standalone Windows/Linux package.
Portable OS key storage, launcher/setup and distribution are the next separate layer.

Primary contracts checked November 3, 2026:
[OpenAI transcription](https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create),
[Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create),
and [Ollama compatibility](https://docs.ollama.com/api/openai-compatibility).
For example, the documented Whisper path supports segment timestamps; some other
transcription models return text JSON only and do not meet this adapter's contract.
