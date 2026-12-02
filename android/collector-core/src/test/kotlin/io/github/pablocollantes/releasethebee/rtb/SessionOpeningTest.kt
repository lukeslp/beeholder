package io.github.pablocollantes.releasethebee.rtb

import io.github.pablocollantes.releasethebee.rtb.SessionOpening.Next
import org.junit.Assert.*
import org.junit.Test

class SessionOpeningTest {
    @Test fun `a fresh muted link opens its session after the first mute`() {
        assertTrue(SessionOpening.opensAfterMute(paused=false,sessionOpen=false,attempted=false))
    }

    @Test fun `the session opens once per link, including after a failed try`() {
        assertFalse(SessionOpening.opensAfterMute(paused=false,sessionOpen=true,attempted=true))
        assertFalse(SessionOpening.opensAfterMute(paused=false,sessionOpen=false,attempted=true))
    }

    @Test fun `a link with a nonce or a live stream does not reopen`() {
        // Pause clears the decryptor while a stream may still be live; the mute must not wait on a nonce.
        assertFalse(SessionOpening.opensAfterMute(paused=false,sessionOpen=true,attempted=false))
    }

    @Test fun `a paused link mutes without opening a session`() {
        assertFalse(SessionOpening.opensAfterMute(paused=true,sessionOpen=false,attempted=false))
    }

    @Test fun `a button unmute while paused is muted again once the link is idle`() {
        assertTrue(SessionOpening.remuteWhilePaused(RtbProtocol.STATE_RECORDING,idle=true))
        assertTrue(SessionOpening.remuteWhilePaused(RtbProtocol.STATE_SLEEP_SW_VAD,idle=true))
        assertFalse(SessionOpening.remuteWhilePaused(RtbProtocol.STATE_MUTE,idle=true))
        // Mid-handshake or with a write pending, the pending step's own mute applies.
        assertFalse(SessionOpening.remuteWhilePaused(RtbProtocol.STATE_RECORDING,idle=false))
    }

    @Test fun `the nonce reply records only if recording is still wanted`() {
        assertEquals(Next.MUTE,SessionOpening.afterNonce(wanted=false))
        assertEquals(Next.RECORD,SessionOpening.afterNonce(wanted=true))
    }

    @Test fun `a failed nonce on a muted link mutes again but a wanted recording retries the link`() {
        assertEquals(Next.MUTE,SessionOpening.nonceFailed(wanted=false))
        assertNull(SessionOpening.nonceFailed(wanted=true))
    }

    /** Replays the link's muted decisions and returns every control request it would write. */
    private fun mutedConnect(nonceAnswers:Boolean):List<ByteArray> {
        val sent=mutableListOf<ByteArray>()
        var sessionOpen=false;var attempted=false
        sent+=RtbProtocol.setDeviceState(RtbProtocol.STATE_MUTE)        // afterSealed, not wanted
        repeat(4) {                                                         // each iteration: one mute ACK
            if(!SessionOpening.opensAfterMute(paused=false,sessionOpen=sessionOpen,attempted=attempted))return sent
            attempted=true;sent+=RtbProtocol.getSessionNonce()
            val next=if(nonceAnswers) {sessionOpen=true;SessionOpening.afterNonce(wanted=false)} else SessionOpening.nonceFailed(wanted=false)
            assertEquals("a muted link must never request recording",Next.MUTE,next)
            sent+=RtbProtocol.setDeviceState(RtbProtocol.STATE_MUTE)
        }
        fail("the muted sequence did not settle")
        return sent
    }

    @Test fun `a muted connect writes mute, nonce, mute and nothing else`() {
        val sent=mutedConnect(nonceAnswers=true)
        assertEquals(3,sent.size)
        assertArrayEquals(RtbProtocol.setDeviceState(RtbProtocol.STATE_MUTE),sent[0])
        assertArrayEquals(RtbProtocol.getSessionNonce(),sent[1])
        assertArrayEquals(RtbProtocol.setDeviceState(RtbProtocol.STATE_MUTE),sent[2])
    }

    @Test fun `an ignored nonce still settles muted with one try`() {
        val sent=mutedConnect(nonceAnswers=false)
        assertEquals(3,sent.size)
        assertEquals(1,sent.count {it.contentEquals(RtbProtocol.getSessionNonce())})
    }
}
