package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.UUID
import javax.crypto.spec.SecretKeySpec

class NativeReviewerAuthorityTest {
    @get:Rule val temporary=TemporaryFolder()
    private val key=SecretKeySpec(ByteArray(32){69},"AES")
    private val now=1_800_000_000_000L
    private fun document()=JSONObject().put("version",1).put("kind","beeholder-native-reviewer")
        .put("id",UUID.randomUUID().toString()).put("epoch",UUID.randomUUID().toString())
        .put("token","synthetic-reviewer-credential-for-tests-0001").put("base_url","https://review.invalid/")
        .put("expires_at",now/1000+600).put("fields",JSONArray(listOf("title","summary","transcript")))
        .put("audio",false).put("capabilities",JSONArray(listOf("corrections","tasks","history","context","watch")))
    @Test fun explicitParserAndStoreProfileRefuseReaderReviewerInterchange() {
        val json=document()
        val reviewer=NativeReviewerEnrollment.parse(json.toString().byteInputStream())
        assertThrows(IllegalArgumentException::class.java){NativeEnrollment.parse(json.toString().byteInputStream())}
        val readerDoc=JSONObject(json.toString()).put("kind","beeholder-native-reader").also {it.remove("capabilities")}
        val reader=NativeEnrollment.parse(readerDoc.toString().byteInputStream())
        assertThrows(IllegalArgumentException::class.java){NativeReviewerEnrollment.parse(readerDoc.toString().byteInputStream())}
        val readerStore=NativeAuthorityStore(temporary.newFolder(),key,{now})
        val reviewerStore=NativeAuthorityStore.reviewer(temporary.newFolder(),key,{now})
        assertThrows(IllegalArgumentException::class.java){readerStore.enroll(reviewer)}
        assertThrows(IllegalArgumentException::class.java){reviewerStore.enroll(reader)}
        val snapshot=reviewerStore.enroll(reviewer)
        assertEquals(NativeAuthorityProfile.REVIEWER.kind,snapshot.binding.kind)
        assertEquals(setOf("corrections","tasks","history","context","watch"),snapshot.capabilities)
        assertFalse(snapshot.audio)
    }
    @Test fun persistedReviewerHasSeparateAadAndReplacementNeverRevivesOldEpoch() {
        val root=temporary.newFolder();val json=document();val enrollment=NativeReviewerEnrollment.parse(json.toString().byteInputStream())
        val authority=NativeAuthorityStore.reviewer(root,key,{now});val old=authority.enroll(enrollment)
        authority.enroll(enrollment)
        assertThrows(NativeReadUnavailable::class.java){authority.requireCurrent(old)}
        val current=authority.snapshot()!!
        assertEquals(current.binding,NativeAuthorityStore.reviewer(root,key,{now}).snapshot()!!.binding)
        assertThrows(NativeReadUnavailable::class.java){NativeAuthorityStore(root,key,{now}).snapshot()}
        authority.revoke()
        assertNull(NativeAuthorityStore.reviewer(root,key,{now}).snapshot())
        assertFalse(File(root,"authority.enc").readText(Charsets.ISO_8859_1).contains("synthetic-reviewer"))
    }
    @Test fun reviewerRejectsAudioUnknownOrDuplicateCapabilitiesAndExtraFields() {
        listOf(document().put("audio",true),document().put("capabilities",JSONArray(listOf("collector"))),
            document().put("capabilities",JSONArray(listOf("history","history"))),document().put("owner",true),
            document().put("fields",JSONArray(listOf("title")))).forEach {
            assertThrows(IllegalArgumentException::class.java){NativeReviewerEnrollment.parse(it.toString().byteInputStream())}
        }
        assertThrows(IllegalArgumentException::class.java){NativeReviewerEnrollment.parse(document().toString().replace("\"audio\":false","\"audio\":false,\"audio\":true").byteInputStream())}
    }
}
