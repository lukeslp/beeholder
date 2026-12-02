# Private host access

**Deployment record, November 7:** private HTTPS was activated on November 4 and
retained through the November 5 receiver upgrade. It is the current phone route;
bounded USB-free delivery passed. My build ledger keeps that evidence
separate from sustained connectivity. The later [short offline trial](technical/2026-11-07-offline-capture.md)
passes same-source sync and retained playback; restart/repeatability remain open.
The setup instructions below describe deliberate configuration, not a pending
requirement to activate the already deployed path again.

The receiver retains its localhost owner interface and optionally runs a second
loopback listener for Tailscale Serve. Configure an exact HTTPS origin; forwarded
headers never establish local authority. Tailscale access rules supplement the
application's separate owner, collector and scoped-reader credentials.

Configuration is explicit and does not activate Serve or restart a receiver:

```sh
uv run freebee --config /absolute/private/app-config.json --data-dir /absolute/private/library private-access configure --origin https://host.your-tailnet.ts.net --ingress-port 8741
uv run freebee --config /absolute/private/app-config.json --data-dir /absolute/private/library private-access status
```

Before activation, save the complete current `tailscale serve status --json` under
ignored private storage and verify enrollment, HTTPS certificate domain, available
ports and tailnet access rules. Add only the HTTPS proxy to `http://127.0.0.1:8741`;
preserve other existing Serve listeners. Do not use Funnel. The November 4 read-only
inspection found the host Mac online with its MagicDNS certificate domain and an
existing TCP listener on 11434. The HTTPS proxy was not activated by that inspection.

Use `freebee open --private` to mint a local one-use ticket for the configured
private origin and open it. Tickets expire after 60 seconds and are consumed once;
a ticket minted for localhost cannot be redeemed at the private origin. HTTPS
sessions use Secure, HttpOnly, host-only, SameSite=Strict cookies. Browser mutations
require the exact configured Origin. Ticket minting, import, shutdown, configuration
and backup/restore remain on localhost. Remote Storage displays status but does not
change local settings.

After a verified checkpoint and compatible in-place collector installation,
`freebee phone setup --private` explicitly configures the selected USB phone's
collector destination to the private WSS origin. It preserves provisioning but
stops the collector during setup; use it during the assisted window. The owner
credential is never the collector credential. `freebee phone dashboard --private`
opens the matching private browser origin through the selected phone. These setup
commands need USB; subsequent ordinary capture and browser/watch use does not.

Grant exports use the configured canonical origin. Scoped clients load only their
explicit grant file, follow no redirects and do not inherit proxy settings or owner
credentials. The localhost MCP origin remains supported. Source links and Gadget
handoffs use the same canonical origin and recording IDs.

For an explicit USB fallback, configure `freebee phone setup` without `--private`
and restore its reverse tunnel with `freebee phone tunnel`. Changing transport does
not change recording identities or inference providers. Do not retry uncertain
inference requests automatically when a host wakes or a network reconnects.

Rollback: restore the saved Serve configuration and prior public application
settings, then restart deliberately with explicit configuration/library paths.
`private-access disable` removes the optional listener configuration for the next
start; it does not erase or reset unrelated Serve settings. Retain the encrypted
outbox and all data received since the checkpoint.

Reference: [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve).

## Development inspection without USB

An explicitly selected phone may also have an independently authenticated TLS
ADB connection. This is development access, separate from Bee's Bluetooth link,
the collector's HTTPS delivery and owner/scoped-reader authority. Existing USB
target selection remains USB-only; do not make that helper silently select a
network endpoint. A wireless operation must verify the selected phone's identity
before inspection or replacement and retain the normal signed-APK/UID guards.

Wireless ADB endpoints can change when debugging or networking restarts. Resolve
the selected service again and verify it instead of scanning ports or trusting
an old address. Discovery, a connected debug transport and a working Bee capture
are three different results. The current private operational handoff records
the host-specific discovery workaround and per-device receipts.

Primary setup reference: [Android wireless ADB](https://developer.android.com/tools/adb#wireless).
