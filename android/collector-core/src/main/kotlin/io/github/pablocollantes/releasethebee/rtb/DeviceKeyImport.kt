package io.github.pablocollantes.releasethebee.rtb

import java.io.InputStream
import java.security.MessageDigest

/**
 * First-time enrollment of Bee's audio key from a file the owner picks on this phone.
 *
 * It only fills an empty slot: anything already stored, even a key this phone can no
 * longer decrypt, blocks it. It accepts only the full 108-byte seal token, whose deviceId
 * lets the link confirm it reached the right Bee; a bare ctrKey would bind to whichever
 * RTB answers first, so it is refused here. Rejection messages are fixed text and never
 * include file contents.
 */
object DeviceKeyImport {
    /** A key file is 108 raw bytes or a few hundred characters of hex or base64. */
    const val MAX_FILE_BYTES = 4096

    class Rejected(message: String) : Exception(message)

    fun accept(slotOccupied: Boolean, content: ByteArray): RtbKey.Full {
        if (slotOccupied) throw Rejected("A Bee audio key is already stored on this phone. It was not replaced.")
        if (content.isEmpty() || content.size > MAX_FILE_BYTES) throw Rejected(NOT_A_KEY)
        val key = runCatching { RtbKey.fromFile(content) }.getOrNull() ?: throw Rejected(NOT_A_KEY)
        return key as? RtbKey.Full
            ?: throw Rejected("Import the full Bee seal token. A bare audio key can't confirm which Bee it belongs to.")
    }

    /** The same short fingerprint tools/import_pairing.py prints, so the owner can compare before Connect. */
    fun fingerprint(key: RtbKey.Full): String {
        val raw = key.encode()
        try {
            return MessageDigest.getInstance("SHA-256").digest(raw).toHex().take(12)
        } finally {
            raw.fill(0)
        }
    }

    /** Reads at most [MAX_FILE_BYTES] + 1 bytes, so an oversized file is rejected without reading it all. */
    fun readBounded(input: InputStream): ByteArray {
        val buffer = ByteArray(MAX_FILE_BYTES + 1)
        try {
            var total = 0
            while (total < buffer.size) {
                val n = input.read(buffer, total, buffer.size - total)
                if (n < 0) break
                total += n
            }
            return buffer.copyOf(total)
        } finally {
            buffer.fill(0)
        }
    }

    private const val NOT_A_KEY = "That file isn't a Bee audio key. Nothing was enrolled."
}
