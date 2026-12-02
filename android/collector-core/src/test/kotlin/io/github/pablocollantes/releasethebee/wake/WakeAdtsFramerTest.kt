package io.github.pablocollantes.releasethebee.wake

import io.github.pablocollantes.releasethebee.sink.AudioFrame
import org.junit.Assert.*
import org.junit.Test

class WakeAdtsFramerTest {
    private fun aac(size:Int=17):ByteArray=ByteArray(size) {0x42}.apply {
        this[0]=0xff.toByte();this[1]=0xf1.toByte();this[2]=0x60;this[3]=(0x40 or (size ushr 11)).toByte()
        this[4]=(size ushr 3).toByte();this[5]=((size and 7) shl 5 or 0x1f).toByte();this[6]=0xfc.toByte()
    }
    @Test fun `split frames retain origin counter and sample clock`() {
        val f=WakeAdtsFramer();val source=aac()+aac()
        assertTrue(f.feed(AudioFrame(32,1000,source.copyOfRange(0,8))).isEmpty())
        val frames=f.feed(AudioFrame(33,1200,source.copyOfRange(8,source.size)))
        assertEquals(2,frames.size);assertEquals(32L,frames[0].seq);assertEquals(33L,frames[1].seq)
        assertEquals(1000L,frames[0].capturedAtMs);assertEquals(1064L,frames[1].capturedAtMs)
        frames.forEach {assertArrayEquals(aac(),it.adts)};assertArrayEquals(aac()+aac(),source)
    }
    @Test fun `multiple source frames can share one original notification counter`() {
        val frames=WakeAdtsFramer().feed(AudioFrame(42,1000,aac()+aac()+aac()))
        assertEquals(listOf(42L,42L,42L),frames.map {it.seq});assertEquals(listOf(1000L,1064L,1128L),frames.map {it.capturedAtMs})
    }
    @Test fun `initial partial tail is discarded without inventing duration`() {
        val frames=WakeAdtsFramer().feed(AudioFrame(0,1000,byteArrayOf(1,2,3)+aac()))
        assertEquals(1,frames.size);assertEquals(1000L,frames[0].capturedAtMs)
    }
    @Test fun `framing or counter discontinuity is explicit and never spliced`() {
        val f=WakeAdtsFramer();f.feed(AudioFrame(0,1000,aac()))
        assertThrows(IllegalArgumentException::class.java) {f.feed(AudioFrame(9,1064,aac()))}
        f.clear();f.feed(AudioFrame(0,1000,aac()))
        assertThrows(IllegalStateException::class.java) {f.feed(AudioFrame(2,1064,byteArrayOf(1)+aac()))}
    }
    @Test fun `non mono or non sixteen k audio is refused`() {
        val wrong=aac().apply {this[2]=0x50}
        assertThrows(IllegalArgumentException::class.java) {WakeAdtsFramer().feed(AudioFrame(0,1000,wrong))}
    }
    @Test fun `counter wrap is accepted and malformed lengths remain bounded`() {
        val f=WakeAdtsFramer();f.feed(AudioFrame(0xfffffffeL,1000,aac()));assertEquals(1,f.feed(AudioFrame(0,1064,aac())).size)
        assertThrows(IllegalArgumentException::class.java) {f.feed(AudioFrame(2,1128,ByteArray(8193)))}
    }
}
