# Bee on a second phone (November 6–7, 2026)

Luke asked to use Bee with the Samsung Galaxy Z Flip8 (SM-F776U1) instead of the
Pixel 10. This records what happened. It also covers code28, the build that made
the attempt possible.

## Code28: importing the key on a fresh install

Beeholder had no way to enroll Bee's seal token on a phone that never ran the
earlier collector. The Pixel 10 kept its key through in-place upgrades from that
app, and Beeholder's diagnostics said a key "requires the prior installation".

Code28 (`0.5.8-beeholder.1`) adds **Settings → Bee audio key → Import Bee audio key
file…**:

- It works only when the key slot is empty, and only while the collector is stopped.
  Any stored blob blocks it, even one this phone can no longer decrypt, so a
  Keystore failure can't let a file replace a key.
- It accepts only the full 108-byte seal token, whose deviceId lets the link confirm
  it reached the right Bee. A bare 16-byte audio key is refused.
- It reads at most 4 KiB, zeroes its buffers, checks that the stored key reads back
  (clearing the slot if it doesn't), and reports fixed-text errors without file
  contents.
- On success it shows the same 12-character fingerprint `tools/import_pairing.py`
  prints, to compare before Connect.

An independent read-only review found no leak and no race that matters. Its main
finding was the unreadable-blob case above, which is fixed in `ac619e7`. Its re-review
listed three low items, fixed in code29 (`0.5.9-beeholder.1`, `c17b211`):

- **Startup flash:** Settings now says "Checking the stored key…" until the slot has
  been read. Before, it briefly called a good key unreadable at launch. Key status is
  one `DeviceKeyState` (checking, enrolled, unreadable, empty), and import requires
  empty.
- **Failed write:** a failed commit or read-back now clears the slot, so Connect
  never runs on a key that exists only in memory. The stored-key state is re-read in
  a `finally` block.
- **Stale `service_enabled`:** the flag no longer blocks import. A running or live
  collector still does. With an empty slot the collector can't prepare anyway
  (`MissingDeviceKey`).

Builds, both with debug signer `e1faa235…`:

- **Code28:** 438 JVM tests, 0 lint errors (18 warnings; one new `UseKtx` style
  suggestion), APK `5a77b323…`. It is installed on the Flip8 only, through the usual
  manifest, UID-preservation and retained-file gates (27 → 28, UID kept, no retained
  recordings). Pixel 10 and Pixel 9a remain on code27.
- **Code29:** 443 JVM tests, 0 lint errors. The branch build was APK `9bb2ff00…`.
  The installed build was rebuilt from `main` `d7e4b00` as APK `85c9f682…`. It runs on
  all three phones; see the handoff for the Pixel10 install and its button check.

The build receipts name the commits from before sign-off (`1b2c8c8` and `cfeb7b7`).
Sign-off changed only the commit messages; the trees match `ac619e7` and `c17b211`.

## The attempt

The Flip8 was set up from three temporary files pushed over USB and deleted
afterwards:

- the raw seal token;
- the receiver's private HTTPS address;
- the collector credential.

Luke imported the key and pasted the receiver settings himself. The secret store then
held `seal_token` and `beeholder_receiver_v1`, and the Flip8's receiver connection came
up. Luke didn't report the fingerprint, so a key match wasn't confirmed on screen.

**Observed:**

- The Flip8 tapped Connect while the Pixel 10 still held Bee. Luke then removed Bee's
  pairing in the Pixel 10's Android Bluetooth settings. At 23:45:11 PT the Pixel 10's
  link dropped and its collector stopped. Nothing was queued or recording.
- Luke reported Bee's light blinking after that.
- Beeholder on the Flip8 found Bee's advertisement by scan, but every LE connection
  attempt failed to establish: GATT status 133, logged by the stack as
  `GATT_CONN_FAILED_ESTABLISHMENT` after a timeout. There were 16 attempts in the first
  minutes and 25 in the following ten. None reached pairing, and the Flip8 never bonded.
- Bee didn't appear in the Flip8's Samsung Bluetooth settings list.
- Luke re-paired the Pixel 10. Its link came back at 00:07:17 PT, with Bee in its
  bonded list, muted, an empty queue and a passing mute/drain/idle gate.

**Inferred:**

- Bee accepts connections only from its bonded central, like a peripheral advertising
  with a filter accept list.
- Removing the pairing on the phone clears only the phone's keys. Bee keeps its side,
  so it still refuses other phones.
- The bonded phone can pair again after forgetting Bee.
- A second phone therefore needs Bee's own pairing cleared. The only known way is the
  five-press reset, which previous notes say can also clear Bee's seal. A full seal
  token is designed to reseal after a reset, but neither step has been tried on this
  unit. If resealing failed, recovery would be a fresh pairing in the official Bee
  app, last used on November 2.

The blinking pattern's meaning remains unknown.

## State left

As of 01:42 PT on November 7, after code29 reached all three phones:

- **Pixel 10:** code29, bonded, connected and muted, holding Bee. The first press on
  the new link worked.
- **Flip8:**
  - code29, with Bee's key and the receiver stored and the collector stopped;
  - no Bee bond;
  - Bluetooth and notification permissions as Luke granted them during Connect.
- **Pixel 9a:** code29 standby, no Bee bond.
- **Firmware:** both slots unchanged.
- No reset was performed.
