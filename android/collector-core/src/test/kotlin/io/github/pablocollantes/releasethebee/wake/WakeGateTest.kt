package io.github.pablocollantes.releasethebee.wake

import io.github.pablocollantes.releasethebee.sink.AudioFrame
import io.github.pablocollantes.releasethebee.sink.SessionInfo
import org.junit.Assert.*
import org.junit.Test

class WakeGateTest {
    private class Fixture : WakeGate.Output {
        var time=0L
        val starts=mutableListOf<SessionInfo>()
        val audio=mutableListOf<AudioFrame>()
        val ends=mutableListOf<Pair<String,Boolean>>()
        val feedback=mutableListOf<Boolean>()
        val gate=WakeGate(this,{time},{1000},{"request-${starts.size}"})
        var epoch=gate.arm("synthetic","model")
        var frame=0L
        override fun start(session:SessionInfo) {starts+=session}
        override fun audio(frame:AudioFrame) {audio+=AudioFrame(frame.seq,frame.capturedAtMs,frame.adts.copyOf())}
        override fun end(session:SessionInfo,reason:String,discard:Boolean) {ends+=reason to discard}
        override fun feedback(start:Boolean) {feedback+=start}
        override fun changed() {}
        fun feed(detect:Boolean=false,speech:Boolean=false,ticket:Long=epoch) {
            time+=64;gate.frame(ticket,AudioFrame(frame,1000+frame*64,byteArrayOf(1,2,3)),ShortArray(1024),detect,speech);frame++
        }
    }
    @Test fun `listening never creates persistence and buffer stays within three seconds`() {
        val f=Fixture();repeat(1000) {f.feed()}
        assertTrue(f.starts.isEmpty());assertTrue(f.audio.isEmpty());assertTrue(f.ends.isEmpty())
        assertEquals("listening",f.gate.state);assertEquals(2944,f.gate.snapshot().getInt("buffered_ms"))
    }
    @Test fun `trigger retains source aligned complete frames then commits incrementally`() {
        val f=Fixture();repeat(100) {f.feed()};f.feed(detect=true)
        assertEquals(1,f.starts.size);assertEquals(SessionInfo.Trigger.WAKE_WORD,f.starts.single().trigger)
        assertEquals(SessionInfo.Kind.COMMAND,f.starts.single().kind)
        assertEquals(46,f.audio.size);assertEquals(55L,f.audio.first().seq)
        assertEquals(f.audio.first().capturedAtMs,f.starts.single().startedAtMs)
        f.feed(speech=true);assertEquals(47,f.audio.size);assertArrayEquals(byteArrayOf(1,2,3),f.audio.first().adts)
    }
    @Test fun `mute closes active request and rejects delayed inference epoch`() {
        val f=Fixture();f.feed(detect=true);f.feed(speech=true);val size=f.audio.size
        f.gate.disarm();repeat(20) {f.feed(detect=true,speech=true)}
        assertEquals(size,f.audio.size);assertEquals(listOf("muted" to false),f.ends)
        assertEquals("disarmed",f.gate.state);assertEquals(0,f.gate.snapshot().getInt("buffered_ms"))
    }
    @Test fun `untriggered mute forgets everything without creating a recording`() {
        val f=Fixture();repeat(40) {f.feed()};f.gate.disarm()
        assertTrue(f.starts.isEmpty());assertTrue(f.ends.isEmpty());assertFalse(f.gate.snapshot().getBoolean("ready"))
    }
    @Test fun `rearming cannot revive old epoch or prebuffer`() {
        val f=Fixture();repeat(20) {f.feed()};val old=f.epoch
        f.gate.disarm();f.epoch=f.gate.arm("synthetic","model")
        f.feed(detect=true,ticket=old);assertTrue(f.starts.isEmpty())
        f.feed(detect=true);assertEquals(1,f.audio.size)
    }
    @Test fun `no post trigger energy after five seconds discards request`() {
        val f=Fixture();f.feed(detect=true);repeat(78) {f.feed()};assertTrue(f.ends.isEmpty())
        f.feed();assertEquals(listOf("no_speech" to true),f.ends);assertEquals("listening",f.gate.state)
    }
    @Test fun `two seconds of quiet after energy ends request`() {
        val f=Fixture();f.feed(detect=true);f.feed(speech=true);repeat(31) {f.feed()}
        assertTrue(f.ends.isEmpty());f.feed();assertEquals(listOf("silence" to false),f.ends)
    }
    @Test fun `continuous energy still hits thirty second cap`() {
        val f=Fixture();f.feed(detect=true);repeat(468) {f.feed(speech=true)};assertTrue(f.ends.isEmpty())
        f.feed(speech=true);assertEquals(listOf("limit" to false),f.ends)
    }
    @Test fun `cancel discards and disarms so queued audio never retriggers`() {
        val f=Fixture();f.feed(detect=true);f.gate.cancel();repeat(100) {f.feed(detect=true)}
        assertEquals(1,f.starts.size);assertEquals(listOf("cancelled" to true),f.ends);assertEquals("disarmed",f.gate.state)
        f.epoch=f.gate.arm("synthetic","model");f.feed(detect=true);assertEquals(2,f.starts.size)
    }
    @Test fun `normal completion returns to listening after one second cooldown`() {
        val f=Fixture();f.feed(detect=true);f.feed(speech=true);repeat(32) {f.feed()}
        repeat(15) {f.feed(detect=true)};assertEquals(1,f.starts.size)
        f.feed(detect=true);assertEquals(2,f.starts.size)
    }
    @Test fun `restart preserves wake preference with closed gate and no automatic recording`() {
        val f=Fixture();f.gate.restoreMode(true);repeat(30) {f.feed(detect=true)}
        assertEquals("wake_only",f.gate.mode);assertEquals("disarmed",f.gate.state);assertTrue(f.starts.isEmpty())
        f.gate.manual();assertEquals("manual",f.gate.mode);assertFalse(f.gate.accepting)
    }
    @Test fun `gap finalizes incomplete prefix and cannot span wake detection`() {
        val f=Fixture();f.feed(detect=true);f.feed(speech=true);f.gate.unavailable("audio_gap");val size=f.audio.size
        f.feed(detect=true);assertEquals(size,f.audio.size);assertEquals(listOf("audio_gap" to false),f.ends)
        assertFalse(f.gate.accepting);assertEquals(0,f.gate.snapshot().getInt("buffered_ms"))
    }
    @Test fun `stale audio and missing first audio never report listening`() {
        val f=Fixture();f.time=10001;f.gate.tick();assertEquals("unavailable",f.gate.state)
        f.epoch=f.gate.arm("synthetic","model");f.feed();f.time+=3001;f.gate.tick()
        assertEquals("audio_stale",f.gate.reason);assertFalse(f.gate.snapshot().getBoolean("ready"))
    }
    @Test fun `model preparation is wake only but never ready`() {
        val f=Fixture();f.gate.preparing();val s=f.gate.snapshot()
        assertEquals("wake_only",s.getString("mode"));assertFalse(s.getBoolean("ready"));assertTrue(s.isNull("model_id"))
        f.gate.unavailable("quality_gate");assertEquals("quality_gate",f.gate.snapshot().getString("reason"))
    }
}
