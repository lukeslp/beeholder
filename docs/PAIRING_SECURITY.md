# What the first pairing establishes

I inspected the existing first-pairing HCI capture offline. I did not scan, connect,
reset, unpair or try another device. These findings apply to the reference Frontier
D, revision 4, firmware 1.0.12 during that recorded pairing.

## Observed metadata

The capture contains one Bluetooth Security Manager Pairing Request and Response
on the connection that later carries the legitimate Bee application provisioning
write. I correlated its LE connection-complete event to avoid confusing a reused
connection handle with another session.

| Feature | Android request | Bee response |
|---|---|---|
| I/O capability | KeyboardDisplay | NoInputNoOutput |
| Authentication requirements | `0x2d` | `0x09` |
| Bonding requested | Yes | Yes |
| MITM protection requested | Yes | No |
| LE Secure Connections supported | Yes | Yes |
| Out-of-band authentication data present | No | No |
| Maximum encryption key size | 16 bytes | 16 bytes |
| Initiator key distribution flags | `0x0f` | `0x02` |
| Responder key distribution flags | `0x0f` | `0x00` |

Public Key and DHKey Check PDUs appear in both directions. No Pairing Failed PDU
appears before the application provisioning write. The controller reports successful
encryption enabled with a 16-byte key before that write. The inspector never prints
key material, addresses, connection handles, packet bodies or application data.

Bluetooth Security Manager, the protocol inspected here, is separate from the
MCUmgr Simple Management Protocol used for firmware queries elsewhere in this repo.

## Interpretation and limits

The feature exchange selects **LE Secure Connections Just Works**: both peers support
Secure Connections, neither supplies out-of-band data, and Bee reports no input or
output capability. This is an encrypted but unauthenticated pairing association;
the phone's requested MITM bit does not create a passkey or numeric comparison that
Bee cannot perform. The Bluetooth specification calls this association unprotected
against active MITM during pairing. This interpretation follows its association
tables and authentication flag definitions. [Bluetooth Core, Security Manager](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core_v6.3/out/en/host/security-manager-specification.html)

That does **not** establish that someone can replace an existing bond, take over an
account, bypass Bee's application provisioning checks, recover audio, or reset a
nearby Bee without physical interaction. Those are separate policies and attack
surfaces. This capture records an allowed initial pairing; it does not test a hostile
second pairing or another owner's device. A successful encrypted reconnect using
the existing bond is also different evidence from authenticating a new peer.

The 16-byte link key and Secure Connections exchange establish transport details.
They do not by themselves establish ownership enforcement or firmware-management
authorization. I have left the existing bond, provisioning and firmware intact.

## Takeover questions that remain open

The most relevant hypothesis is an active attack during initial pairing that exposes
the audio provisioning token. The legitimate token contains audio key material, so
its confidentiality matters even when a server signs it. Whether another peer can
obtain and reuse it depends on additional firmware, bond and ownership checks that
this capture does not establish. A plausible path is not a demonstrated exploit.

I would distinguish these acceptance questions on a disposable, owned test unit:

| Boundary | Evidence still needed |
|---|---|
| Existing Bluetooth bond | A new peer cannot replace it outside an intentional pairing window |
| Initial enrollment | Peer impersonation cannot disclose usable provisioning material |
| Audio authorization | A token cannot be reused outside its intended device/owner/session scope |
| Ownership transfer | Old credentials lose access after a legitimate transfer |
| Management interface | Firmware-changing operations enforce their own authorization and image policy |

These are research questions, not tests performed here. The current reference unit
has no verified recovery image; I have not changed its bond or issued reset/write
operations to answer them. Hardware ownership transfer also does not by itself
establish access to the previous owner's cloud history.

There is relevant historical evidence: Trail of Bits found insufficient ownership
checks around BLE key release, then marked that finding resolved after reviewing
an owner-and-active-device check. The same report excludes wearable firmware and
most Bluetooth security from its scope. Its fix review is evidence about reviewed
code, not independent verification of today's deployment or Frontier takeover
resistance. [Audit, pages 19, 46 and 87](https://assets.aboutamazon.com/1a/90/702935c1490dbc001b39ce86f334/2026-09-amazonbeeprivatecompute-securityreview.pdf)

## Reproduce without contacting a device

Provide a private Android BTSnoop file that includes the initial connection and
the legitimate Bee application provisioning write:

```sh
uv run --frozen python tools/inspect_ble_pairing.py /path/to/private.btsnoop
uv run --frozen pytest -q tests/test_ble_pairing_metadata.py
```

The tool reuses the pinned FreeBee ACL/L2CAP/ATT parser. It rejects ambiguous
application connections, missing lifecycle evidence and truncated records. Tests
use synthetic packets and cover unrelated connections, handle reuse, missing
evidence and OOB/I/O combinations that must not be called Just Works. No capture
or secret is included with the tool.
