package com.lukesteuber.beeholder.workflow

import com.lukesteuber.beeholder.nativehost.AuthorityBinding
import com.lukesteuber.beeholder.nativehost.NativeAuthorityProfile
import org.junit.Assert.*
import org.junit.Test
import java.util.UUID

class GadgetReviewLinkTest {
    private val grant=UUID.randomUUID().toString();private val request=UUID.randomUUID().toString()
    private val revision="a".repeat(64)
    private val binding=AuthorityBinding(1,UUID.randomUUID().toString(),UUID.randomUUID().toString(),"https://synthetic.invalid/",NativeAuthorityProfile.REVIEWER.kind)
    private val link="https://synthetic.invalid/freebee/#recording=legacy-source&at=6.0&watch_review=1&grant=$grant&revision=$revision&request=$request&watch_request=42"
    @Test fun existingWatchUrlKeepsIdentitiesAndSourceClock() {
        val intent=GadgetReviewLink.parse(link,binding)
        assertEquals("legacy-source",intent.recordingId);assertEquals(6.0,intent.startSeconds,0.0)
        assertEquals(grant,intent.grantId);assertEquals(request,intent.requestId);assertEquals(42,intent.watchRequestId)
    }
    @Test fun wrongOriginCredentialsQueriesAndDuplicateFieldsCannotLaunchReview() {
        listOf(link.replace("synthetic.invalid","other.invalid"),link.replace("https://","https://user:secret@"),
            link.replace("/#","/?ticket=unexpected#"),link+"&at=7",link+"&ticket=unexpected",link.replace("/freebee/","/%66reebee/"),
            link.replace("at=6.0","at=NaN"),link.replace("watch_request=42","watch_request=0"),link.replace("watch_request=42","watch_request=2147483648"))
            .forEach {value ->assertThrows(IllegalArgumentException::class.java) {GadgetReviewLink.parse(value,binding)}}
    }
    @Test fun ordinaryReaderIsNeverNativeWatchReviewAuthority() {
        assertThrows(IllegalArgumentException::class.java) {GadgetReviewLink.parse(link,binding.copy(kind=NativeAuthorityProfile.READER.kind))}
    }
    @Test fun diagnosticNeverEchoesAnUntrustedUrl() {
        val error=assertThrows(IllegalArgumentException::class.java) {GadgetReviewLink.parse("https://untrusted.invalid/private-token-fixture",binding)}
        assertFalse(error.message!!.contains("private-token-fixture"))
    }
}
