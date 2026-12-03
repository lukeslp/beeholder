# Private inference on a second Mac

The host Mac remains the receiver, encrypted library and backup coordinator. The inference Mac
performs speech and summary inference. The phone reaches the host Mac through its
configured private HTTPS origin; it need not share the host Mac's LAN. Without that
network path, the phone retains its encrypted outbox for later delivery. This
requires the phone's BLE connection to Bee: an illuminated wearable disconnected
from the phone is not proof of retained audio.

The speech service reuses `freebee.audio.Speech` and the same pinned Whisper base
weights. It accepts only one configured model/language, 16 kHz mono PCM WAV windows
of at most 30 seconds, and returns validated segment times. HTTP admission is
bounded to four clients with an absolute ten-second input deadline and a total
input-byte limit; excess clients receive 503. Model execution stays on one worker
thread, with at most the admitted clients waiting. Incoming audio and
transcripts remain in process memory; request and inference output logging is
suppressed. It binds only `127.0.0.1:18452` on the inference Mac. Its health response follows
model warm-up; it is not a recognition-quality score.

The dedicated tunnel exposes speech at the host Mac `127.0.0.1:18451` and the inference Mac's
existing Ollama at the host Mac `127.0.0.1:11435`. It resolves the configured peer name,
selects only link-local IPv4 addresses routed through the active `bridge0`, binds
the connection to that bridge's source address, and checks the existing SSH host
key. It refuses LAN/tailnet fallback. Link-local addresses are resolved again on
restart rather than assuming a permanent DHCP address. No interface, firewall,
existing Ollama listener or unrelated SSH configuration is changed.

Example commands, from a verified deployed source environment:

```sh
# The inference Mac: use a verified local model directory; no runtime model downloads.
python -m freebee.speech_service --model mlx-community/whisper-base-mlx \
  --model-path /absolute/path/to/verified/whisper-base --language en

# The host Mac: only the dedicated tunnel's two loopback ports are exposed.
python -m freebee.inference_tunnel --peer inference-mac.local --user <user> \
  --identity ~/.ssh/id_ed25519 --interface bridge0
```

The installed launch agents use explicit release/environment paths, bounded
restart intervals and offline model resolution. Private deployment receipts hold
source/model hashes and exact paths. Synthetic adapter tests precede activation;
recording audio is not used for setup tests. The receiver must be freshly muted,
drained and idle before applying its saved profiles with a deliberate restart.

```sh
freebee --config ABS_CONFIG --data-dir ABS_LIBRARY inference set speech \
  --backend openai --model mlx-community/whisper-base-mlx \
  --base-url http://127.0.0.1:18451/v1 --live
freebee --config ABS_CONFIG --data-dir ABS_LIBRARY inference set summary \
  --backend ollama --model qwen3:8b --base-url http://127.0.0.1:11435
```

Since November 7 the summary base URL above is also the code default, shared by
`tools/benchmark_context.py`, so a profile without an explicit base URL reaches the inference Mac
through the tunnel rather than any Ollama on the host Mac.

The tunnel's `--route` option chooses the path. `direct`, the default, is the
Thunderbolt-only behavior above. `lan` uses only private IPv4 LAN addresses whose
route stays off tunnel interfaces, so it never picks a tailnet, VPN or public
address. `prefer-direct` tries Thunderbolt first and the LAN second. Every route
keeps strict host-key checking against the peer's known name, and the speech and
summary traffic stays inside SSH. The LAN route is the same pattern the Home kiosk
voice path uses to reach this speech service. An established LAN tunnel stays on the
LAN until it restarts, even if the cable comes back.

Since December 2, the host Mac runs the tunnel with `--route prefer-direct`. The inference Mac was
recabled to the host Mac's Thunderbolt port that evening, and after a restart the tunnel
uses the direct link again. If the cable is missing when the tunnel restarts, it uses
the LAN instead.

Here `openai` is the speech wire format, not a cloud provider. These loopback
endpoints intentionally forward to the owner's inference Mac; loopback alone does not
establish processing location. Existing recordings are not selected for historical
reprocessing by this deployment. Generated recall and wake remain disabled by
their independent quality gates.

Loss of the inference Mac or Thunderbolt must leave originals on the host Mac and surface a
processing failure. There is no automatic model/provider fallback. After recovery,
explicitly retry selected failed recordings; an uncertain request may have already
run on the inference Mac. This does not promise exactly-once inference or unattended recovery.

Rollback: first confirm mute and a drained queue, retain a verified checkpoint and
all subsequent journals, stop the receiver, restore the saved prior public inference
configuration and restart with the same explicit library/configuration paths.
Then unload only the two Bee inference launch agents if no longer needed. Keep the
verified source/model release for diagnosis; never remove the live library, phone
queue, OS keys, bond or provisioning.

The adapter follows [MLX Whisper's waveform and local-model interface](https://github.com/ml-explore/mlx-examples/blob/main/whisper/mlx_whisper/transcribe.py).
Physical network-loss, host-sleep and sustained-load acceptance remain separate
from synthetic service checks. Current measured deployment is in my build ledger.
The security reviewer report also records the separate
shared Ollama daemon's confirmed LAN exposure and coordinated remediation needs.
Bee's loopback tunnel does not by itself close another listener on that daemon.
