# Pixel10 offline recording, playback and sync

November 7, 2026. Beeholder code29 on the identity-verified Pixel10; stock Bee
firmware and existing bond retained. Documentation baseline is commit `2a67713`
on the host Mac. Private metadata receipts are under
`private/offline-pixel10-20261107/`; audio, transcripts and device identifiers are
excluded from this note.

## Observations

The initial receiver state was fresh known mute, an empty queue and no active
recording. The private baseline recorded 60 host entries and hashes of 5,422
retained encrypted phone source files.

The owner unplugged USB, disabled phone networking while keeping Bluetooth on,
recorded with Bee's physical button, muted and played the new clip on the phone.
The owner reported successful operation and expected full audio, with a timing
warning. Before delivery resumed, USB inspection found airplane mode on,
cellular disconnected, exactly one new finalized phone recording, no receipt for
it and no new host recording. All earlier phone source hashes were unchanged.
Wi-Fi being off is owner-reported: the initial command-output label match did not
accept both Android spellings, so it is not independent proof of Wi-Fi state.

The coordinator restored airplane mode off and Wi-Fi on; mobile data retained its
original enabled setting. Delivery created one host entry with the same recording
identity, two contiguous encrypted journal batches and a durable final marker.
The entry reached `done`; fresh known mute, zero queue and no active session
returned. All 54 new encrypted source files remained byte-identical after delivery,
and the phone retained a final received-receipt file. This is source-retention and
receipt evidence, not an independent comparison of decrypted phone and host hashes.

The owner then confirmed the displayed complete receipt and successful playback
of the same phone recording after sync. The bounded offline capture → local
playback → same-source delivery → retained playback trial passes.

## Timing warning

In-memory inspection of the received 25,532 raw bytes found 98 complete AAC frames.
All 98 decoded: 6.272 seconds, no rejected packets, no resynchronization discard
and no known internal damaged intervals. The raw stream retains 236 bytes of an
incomplete final frame. The source parser marks such a tail as unknown timing,
which is sufficient to trigger the warning. It cannot assign that fragment a
missing duration or establish radio-level losslessness. Raw bytes were preserved;
no repair or new inference request was issued for this inspection.

## Scope and continuation

This is one bounded short-recording trial. App/process restart, sustained offline
capture, storage pressure, power/thermal measurements and assistive-input tests
remain separate. No firmware, bond, key, retention or collector-version change was
needed. Original networking was restored and Bee ended freshly muted. No data
rollback is needed; retain the clip and receipts for subsequent review.
