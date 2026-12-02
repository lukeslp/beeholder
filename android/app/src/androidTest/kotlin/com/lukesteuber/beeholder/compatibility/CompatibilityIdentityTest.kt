package com.lukesteuber.beeholder.compatibility

import android.content.Context
import android.os.Process
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec

/** Emulator-only compatible replacement probe; this never starts collection or changes its key. */
@RunWith(AndroidJUnit4::class)
class CompatibilityIdentityTest {
    @Test fun upgradeProbe() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        assertEquals("Probe must execute as the target application's UID", context.applicationInfo.uid, Process.myUid())
        assertEquals("io.github.pablocollantes.releasethebee", context.packageName)
        val phase = InstrumentationRegistry.getArguments().getString("phase") ?: "roundtrip"
        when (phase) {
            "write" -> writeProbe(context, File(context.filesDir, BASELINE))
            "verify" -> verifyProbe(context, File(context.filesDir, BASELINE))
            "roundtrip" -> {
                // Ordinary suite execution neither replaces nor accepts a missing upgrade baseline.
                val temporary = File(context.filesDir, "beeholder-compatibility-roundtrip-${UUID.randomUUID()}.probe")
                try {
                    assertTrue("Roundtrip fixture must not replace existing evidence", !temporary.exists())
                    writeProbe(context, temporary)
                    verifyProbe(context, temporary)
                } finally {
                    temporary.delete()
                    File(temporary.parentFile, "${temporary.name}.tmp").delete()
                }
            }
            else -> error("Compatibility phase must be write, verify, or roundtrip")
        }
    }

    private fun writeProbe(context: Context, file: File) {
        assertTrue("Explicit write must not overwrite an existing upgrade baseline", !file.exists())
        val info = context.packageManager.getPackageInfo(context.packageName, 0)
        val header = ByteArrayOutputStream().also { bytes -> DataOutputStream(bytes).use { out ->
            out.writeInt(FORMAT)
            out.writeUTF(context.packageName)
            out.writeInt(context.applicationInfo.uid)
            out.writeLong(info.longVersionCode)
            out.writeUTF(info.versionName ?: "")
        } }.toByteArray()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        // Calls the production AndroidKeyStore alias, never an injected software key.
        cipher.init(Cipher.ENCRYPT_MODE, AndroidOutbox.key())
        cipher.updateAAD(header)
        val ciphertext = cipher.doFinal(MARKER.toByteArray(Charsets.UTF_8))
        assertEquals(12, cipher.iv.size)
        val temporary = File(file.parentFile, "${file.name}.tmp")
        try {
            FileOutputStream(temporary).use { stream ->
                val out = DataOutputStream(stream)
                out.writeInt(header.size); out.write(header)
                out.writeInt(cipher.iv.size); out.write(cipher.iv)
                out.writeInt(ciphertext.size); out.write(ciphertext)
                out.flush(); stream.fd.sync()
            }
            Files.move(temporary.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE)
            AndroidOutbox.sync(context.filesDir)
        } finally { temporary.delete() }
    }

    private fun verifyProbe(context: Context, file: File) {
        assertTrue("Upgrade baseline is missing; verification must never create one", file.isFile)
        assertTrue("Upgrade probe has an unexpected size", file.length() in 64..4096)
        val original = file.readBytes()
        DataInputStream(ByteArrayInputStream(original)).use { input ->
            val headerSize = input.readInt()
            assertTrue("Bounded metadata required", headerSize in 16..1024)
            val header = ByteArray(headerSize).also(input::readFully)
            DataInputStream(ByteArrayInputStream(header)).use { metadata ->
                assertEquals(FORMAT, metadata.readInt())
                assertEquals(context.packageName, metadata.readUTF())
                assertEquals("Compatible replacement must retain the original UID", metadata.readInt(), context.applicationInfo.uid)
                val originalVersion = metadata.readLong()
                assertTrue("Original app version stamp must be present", originalVersion > 0)
                assertTrue("Original version name must be present", metadata.readUTF().isNotBlank())
                assertEquals("No unparsed metadata", 0, metadata.available())
            }
            assertEquals("AES-GCM IV length", 12, input.readInt())
            val iv = ByteArray(12).also(input::readFully)
            val size = input.readInt()
            assertTrue("Bounded synthetic ciphertext required", size in 17..512)
            val ciphertext = ByteArray(size).also(input::readFully)
            assertEquals("No unparsed probe bytes", 0, input.available())
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, AndroidOutbox.key(), GCMParameterSpec(128, iv))
            cipher.updateAAD(header)
            val plaintext = cipher.doFinal(ciphertext)
            try {
                assertTrue("Original synthetic marker must authenticate under the retained outbox key",
                    plaintext.contentEquals(MARKER.toByteArray(Charsets.UTF_8)))
            } finally { plaintext.fill(0) }
        }
        assertTrue("Verification must leave original ciphertext unchanged", original.contentEquals(file.readBytes()))
    }

    private companion object {
        const val BASELINE = "beeholder-compatible-replacement-v1.probe"
        const val FORMAT = 1
        const val MARKER = "Beeholder synthetic UID and AndroidKeyStore compatibility probe v1"
    }
}
