# Amazon/Bee independence

Updated November 7, 2026; the bounded source audit below was performed on v7 on
November 3. The current deployment is Beeholder code29 with private HTTPS delivery
to the host Mac and Thunderbolt-only inference on the inference Mac. That deployment is not a
repeat of the original dependency or network audit. The target is ordinary capture, transcription and notes without
Amazon/Bee service traffic. Phone-local inference is one way to reach it. Choosing
a local model alone does not establish the whole boundary.

## What the November 3 source audit established

The exact pinned Release the Bee source plus the v7 adaptation passed
`tools/build_android.py --verify-source` during this audit. Its inspected Android
main source and Gradle dependencies contain no Amazon/Bee account client, backend
key-fetch implementation, AWS/Firebase analytics SDK or hardcoded vendor-service
destination. The app's declared network dependency is OkHttp for the selected
receiver. The active sink is constructed from the configured receiver URL and the
separate capture credential. Its status telemetry goes to that receiver.

The app declares Android `INTERNET`: the historical USB route needs loopback
HTTP/WebSocket networking, and the current private HTTPS route also needs networking.
That permission does not mean it contacts Amazon, and it
also means source inspection is not a network-enforced guarantee of isolation.
The receiver's own inference profiles and optional integrations have separate,
explicit destinations. There is no automatic Amazon/Bee fallback in that path.

This audit also removed an implicit model-loading network path. Ordinary MLX speech
initialization now resolves only cached/local weights and passes an absolute directory
to the library. An explicit `inference prepare speech` operation handles downloads
separately. The existing cached base model resolved with socket connections blocked,
without running inference. This is a model-loading check, not whole-process egress
or firmware acceptance.

The reference capture and muted reconnect previously worked with the official Bee
app stopped and an imported key. See [Android capture](ANDROID_CAPTURE.md). This
establishes a working independent runtime path on the tested provisioned unit. It
does not establish indefinite token validity or behavior after reset/reprovisioning.

## Boundaries that remain

| Boundary | Current evidence and limit |
|---|---|
| Initial provisioning | The reference unit obtained a legitimate vendor-issued token during official first pairing. A new-device provisioning flow independent of Amazon/Bee is not established. |
| Cached runtime key | RTB uses the imported token/key and device nonce locally. No online key refresh exists in the inspected collector. Expiry or other policy in the opaque token trailer remains unknown. |
| Official app | An installed `com.bee.android` is a separate process with its own account/network path. Verify it is stopped and preferably disabled for an independence test; collector source says nothing about that process's current traffic. |
| Firmware and recovery | Stock firmware and bootloader trust remain. Exact installed images and a complete recovery route are still missing. No reset, bond replacement, upload or update is justified by this audit. |
| Inference/model delivery | Google-managed model setup, model downloads or an explicitly selected API can use outside infrastructure. A gateway or third-party provider may itself use AWS. Vendor-service independence does not prove absence of every Amazon-hosted network hop. |
| Radio behavior | BLE advertisements remain observable. A host network audit does not prove every firmware/radio behavior; no direct-IP route from Bee is part of this application design. |

The provisioning analysis and its corrected trace describe
the inspected official app's conditional account-header path to `/ble/secure-key`
and the token's unproven policy fields. Client headers do not prove server ownership checks.
A preserved token is not proof that vendor bootstrap can be removed.

## Acceptance for an independent runtime

1. Preserve the legitimate token, existing bond, app data and both firmware slots.
   Inventory the official app's installed/enabled/stopped/process state using
   content-free metadata. Do not uninstall, clear data, revoke the account or reset
   Bee merely to make the app disappear. Disabling the official package can retain
   its data; it is still a separate deliberate device change.
2. Configure only the intended local processing path. Prepare model weights
   deliberately, then make model absence an explicit unavailable state. Avoid
   implicit downloads, account login, token refresh, telemetry or cloud fallback
   during the acceptance interval.
3. With Bee freshly muted, establish the network boundary for the selected
   transport. For private HTTPS, allow the intended receiver route and required
   transport dependencies while restricting vendor-service access; document those
   exceptions. For the explicit USB fallback, allow only the required local
   receiver route. Internet-off capture/playback is a different test from online
   delivery with vendor destinations restricted. For a future phone-only build,
   prefer a flavor without `INTERNET` if its chosen runtime can function that way.
   An SDK using a separate system service requires its own network analysis.
4. Inject synthetic Bee-format audio and verify source identity, timestamps,
   captions/final notes, restart and reconnect with external networking blocked.
   A deliberate physical capture test remains separate. Do not start ambient
   recording to fill this checklist.
5. Observe app-scoped connection metadata during the test and verify the official
   app remains inactive. A quiet traffic sample covers its duration only; enforced
   egress restrictions provide the stronger ongoing boundary. Do not collect broad
   phone/network logs or unrelated application traffic.

Passing this would support: **the provisioned unit's normal workflow works without
Amazon/Bee services under the tested network restrictions**. It would not support
"Amazon-free from purchase onward," independent firmware/recovery, or proof about
all third-party infrastructure.

## Next construction

Keep execution location separate from engine: phone-native STT/notes, local computer,
or a deliberately chosen remote profile. For phone-native work, evaluate supplied
Bee audio and offline/background behavior before selecting an SDK. Require the
same source and network boundaries from built-in models and downloaded models.
The current [BYOK layer](INFERENCE.md) does not itself implement phone-local inference
or quarantine the official app.

Primary upstream context:
[Release the Bee](https://github.com/pablo-collantes/Release-the-Bee),
[FreeBee](https://github.com/lucataco/beefree).
Their independence claims are prior art; the source checks and physical results
above are the narrower evidence reproduced for this project.
