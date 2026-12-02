package com.lukesteuber.beeholder.nativehost

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class NativeAuthorityTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun strictOriginAndDuplicateDocumentKeysCannotChangeAuthority() {
        assertThrows(IllegalArgumentException::class.java) {NativeEnrollment.normalizeOrigin("http://napoleon.invalid/")}
        assertThrows(IllegalArgumentException::class.java) {NativeEnrollment.normalizeOrigin("http://127.0.0.1:8765/")}
        assertEquals("http://127.0.0.1:8765/",NativeEnrollment.normalizeOrigin("http://127.0.0.1:8765/",true))
        listOf("https://owner:secret@example.invalid/","https://example.invalid/path","https://example.invalid/?query=x","https://example.invalid/#fragment").forEach {origin ->assertThrows(IllegalArgumentException::class.java) {NativeEnrollment.normalizeOrigin(origin)}}
        assertThrows(IllegalArgumentException::class.java) {NativeHostJson.parse("{\"base_url\":\"https://one.invalid\",\"base_url\":\"https://two.invalid\"}")}
        assertThrows(IllegalArgumentException::class.java) {NativeHostJson.parse("{\"base_url\":\"one\",\"\\u0062ase_url\":\"two\"}")}
        assertThrows(IllegalArgumentException::class.java) {NativeHostJson.parse("{'unquoted':true}")}
    }
    @Test fun replacementAndRevocationPersistIndependentEpochAndEncryptCredential() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val first=f.authority.snapshot()!!
            f.authority.enroll(f.enrollment("synthetic-native-reader-token-for-tests-0002"))
            assertThrows(NativeReadUnavailable::class.java) {f.authority.requireCurrent(first)}
            val second=f.authority.snapshot()!!;assertTrue(second.binding.localEpoch>first.binding.localEpoch)
            val restart=NativeAuthorityStore(f.authRoot,f.key,{f.now});assertEquals(second.binding,restart.snapshot()!!.binding)
            restart.revoke();assertNull(restart.snapshot());assertNull(NativeAuthorityStore(f.authRoot,f.key,{f.now}).snapshot())
            assertFalse(File(f.authRoot,"authority.enc").readBytes().toString(Charsets.ISO_8859_1).contains("synthetic-native-reader"))
            assertFalse(second.toString().contains("token-for-tests"));assertFalse(f.enrollment.toString().contains("token-for-tests"))
        }
    }
    @Test fun expiredAndTamperedAuthorityNeverFallsBackToCollector() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val current=f.authority.snapshot()!!;f.now+=601000
            assertNull(f.authority.snapshot());assertThrows(NativeReadUnavailable::class.java) {f.authority.requireCurrent(current)}
            val file=File(f.authRoot,"authority.enc");file.writeBytes(file.readBytes().also {it[it.lastIndex]=(it.last().toInt() xor 1).toByte()})
            val broken=NativeAuthorityStore(f.authRoot,f.key,{f.now});assertThrows(NativeReadUnavailable::class.java) {broken.snapshot()}
        }
    }
    @Test fun malformedUtf8AndOversizedEnrollmentAreRejectedBeforeUse() {
        assertThrows(Exception::class.java) {NativeEnrollment.parse(byteArrayOf(0xc3.toByte(),0x28).inputStream())}
        assertThrows(IllegalArgumentException::class.java) {NativeEnrollment.parse(ByteArray(NativeEnrollment.MAX_BYTES+1){32}.inputStream())}
    }
}
