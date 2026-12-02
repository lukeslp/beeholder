package io.github.pablocollantes.releasethebee.rtb

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.IOException
import java.io.InputStream
import java.security.MessageDigest
import java.util.Base64
import kotlin.random.Random

class DeviceKeyImportTest {

    // Made-up keys: right shapes, random contents. Not any real device's.
    private val deviceId = Random(21).nextBytes(8)
    private val token = "SKV1".toByteArray() + deviceId + Random(22).nextBytes(16) + Random(23).nextBytes(80)
    private val notAKey = "That file isn't a Bee audio key. Nothing was enrolled."
    private val bareKey = "Import the full Bee seal token. A bare audio key can't confirm which Bee it belongs to."

    private fun rejection(occupied: Boolean = false, content: ByteArray) =
        assertThrows(DeviceKeyImport.Rejected::class.java) { DeviceKeyImport.accept(occupied, content) }.message

    @Test fun `a raw 108-byte seal token fills an empty slot`() {
        val key = DeviceKeyImport.accept(false, token)
        assertArrayEquals(deviceId, key.deviceId)
        assertArrayEquals(token, key.encode())
    }

    @Test fun `a hex seal token file is accepted too`() {
        val key = DeviceKeyImport.accept(false, (token.toHex() + "\n").toByteArray())
        assertArrayEquals(token, key.encode())
    }

    @Test fun `an occupied slot is never replaced, even by the same token`() {
        // Occupied covers a stored key this phone can't decrypt or decode any more.
        assertEquals("A Bee audio key is already stored on this phone. It was not replaced.", rejection(true, token))
    }

    @Test fun `a bare ctrKey is refused because it can't name its Bee`() {
        var raw = Random(24).nextBytes(16)
        while (raw.all { it.toInt().toChar().let { c -> c in '0'..'9' || c in 'a'..'f' || c in 'A'..'F' } }) raw = Random.nextBytes(16)
        assertEquals(bareKey, rejection(content = raw))
        assertEquals(bareKey, rejection(content = raw.toHex().toByteArray()))
        assertEquals(bareKey, rejection(content = Base64.getEncoder().encode(raw)))
    }

    @Test fun `files that aren't keys are refused without echoing their contents`() {
        val secretLooking = "not-a-key-but-private-text"
        val stored = "RTBK".toByteArray() + Random(25).nextBytes(16)   // an app-internal stored form, not an import format
        for (content in listOf(ByteArray(0), secretLooking.toByteArray(), ByteArray(108), stored,
                ByteArray(DeviceKeyImport.MAX_FILE_BYTES + 1) { 0x41 })) {
            val message = rejection(content = content)
            assertFalse(message!!.contains(secretLooking))
            assertEquals(notAKey, message)
        }
    }

    @Test fun `the fingerprint matches import_pairing's first 12 hex characters`() {
        val expected = MessageDigest.getInstance("SHA-256").digest(token).toHex().take(12)
        assertEquals(expected, DeviceKeyImport.fingerprint(DeviceKeyImport.accept(false, token)))
    }

    @Test fun `bounded reads stop one byte past the limit`() {
        val big = ByteArray(DeviceKeyImport.MAX_FILE_BYTES * 3) { 1 }
        assertEquals(DeviceKeyImport.MAX_FILE_BYTES + 1, DeviceKeyImport.readBounded(ByteArrayInputStream(big)).size)
        assertArrayEquals(token, DeviceKeyImport.readBounded(ByteArrayInputStream(token)))
    }

    @Test fun `a failing read propagates`() {
        val failing = object : InputStream() {
            var sent = 0
            override fun read(): Int = throw IOException("provider failed")
            override fun read(b: ByteArray, off: Int, len: Int): Int {
                if (sent > 0) throw IOException("provider failed")
                sent = 10; b.fill(7, off, off + 10); return 10
            }
        }
        assertThrows(IOException::class.java) { DeviceKeyImport.readBounded(failing) }
        assertTrue(failing.sent == 10)
    }
}
