package com.lukesteuber.beeholder.playback

import org.junit.Assert.*
import org.junit.Test

internal fun packet(marker:Int):ByteArray {
    val size=8
    return byteArrayOf(0xff.toByte(),0xf1.toByte(),0x60,0x40,1,0x1f,0xfc.toByte(),marker.toByte())
}
internal class FakePacketDecoder:PacketDecoder {
    override fun decode(packet:AdtsPacket,sampleOffset:Long)=if(packet.bytes.last()==0.toByte())null else ByteArray(2048){packet.bytes.last()}
    override fun close()=Unit
}
class SourceAudioTest {
    @Test fun rejectedPacketAtEveryPositionKeepsSourceClockAndExplicitSilence() {
        for(bad in 0..2) {
            val output=ArrayList<Byte>()
            val info=SourcePcmTimeline(FakePacketDecoder()).decode((0..2).map {packet(if(it==bad)0 else it+1)}.asSequence(),{}) {_,bytes ->output.addAll(bytes.toList())}
            assertEquals(3072,info.totalSamples);assertEquals(2,info.decodedPackets);assertEquals(1,info.rejectedPackets)
            assertEquals(AudioGap(bad*1024L,(bad+1)*1024L,"undecodable_packet"),info.gaps.single())
            val pcm=output.toByteArray();assertTrue(pcm.copyOfRange(bad*2048,(bad+1)*2048).all {it==0.toByte()})
            (0..2).filter {it!=bad}.forEach {i ->assertTrue(pcm.copyOfRange(i*2048,(i+1)*2048).all {it==(i+1).toByte()})}
        }
    }
    @Test fun arbitraryNotificationSplitsAndUnknownByteLossNeverInventDuration() {
        val raw=byteArrayOf(1,2,3)+packet(4)+byteArrayOf(5,6)+packet(7)+byteArrayOf(0xff.toByte(),0xf1.toByte())
        val info=SourcePcmTimeline(FakePacketDecoder()).decode(raw.toList().chunked(3).map {it.toByteArray()}.asSequence(),{}) {_,_->}
        assertEquals(2048,info.totalSamples);assertEquals(5,info.resyncBytes);assertEquals(2,info.partialTailBytes);assertTrue(info.unknownLoss)
    }
    @Test fun onlyCorruptPacketsAreUnavailable() {
        try {SourcePcmTimeline(FakePacketDecoder()).decode(sequenceOf(packet(0),packet(0)),{}) {_,_->};fail("corrupt audio became playable")} catch(_:PlaybackUnavailable) {}
    }
    @Test fun windowMemoryAndOffsetsStayBoundedAcrossLongSource() {
        val windows=ArrayList<Pair<Long,Int>>()
        val info=SourcePcmTimeline(FakePacketDecoder()).decode((0..999).asSequence().map {packet(1)}, {}) {offset,bytes ->windows+=offset to bytes.size}
        assertEquals(1024000,info.totalSamples)
        assertEquals(listOf(0L to 960000,480000L to 960000,960000L to 128000),windows)
    }
    @Test fun unsupportedSourceFormatMakesWholePlaybackUnavailable() {
        val unsupported=packet(1).also {it[2]=0x50}
        try {
            SourcePcmTimeline(FakePacketDecoder()).decode(sequenceOf(packet(2),unsupported,packet(3)),{}) {_,_->}
            fail("Unsupported header compressed a playable clock")
        } catch(error:PlaybackUnavailable) {assertEquals(1,error.diagnostic!!.unsupportedPackets);assertTrue(error.diagnostic!!.unknownLoss)}
    }
    @Test fun authorizationFailureStopsBeforePublishingMoreSamples() {
        var checks=0
        try {SourcePcmTimeline(FakePacketDecoder()).decode(sequenceOf(packet(2)),{if(++checks==2)throw PlaybackUnavailable("deleted")}) {_,_->fail("published after fence")};fail("fence ignored")} catch(_:PlaybackUnavailable) {}
    }
    @Test fun queuedDecoderCanDelayOutputUntilEosWithoutLosingSourceSlots() {
        val deferred=ArrayList<Pair<Long,ByteArray?>>()
        val decoder=object:QueuedPacketDecoder {
            override fun queue(packet:AdtsPacket,sampleOffset:Long,output:(Long,ByteArray?)->Unit) {
                deferred+=sampleOffset to if(packet.bytes.last()==0.toByte())null else ByteArray(2048){packet.bytes.last()}
            }
            override fun finish(output:(Long,ByteArray?)->Unit) {deferred.asReversed().forEach {(at,pcm)->output(at,pcm)}}
            override fun close()=Unit
        }
        val chunks=ArrayList<Byte>()
        val info=SourcePcmTimeline(decoder).decode(sequenceOf(packet(1),packet(0),packet(3)),{}) {_,pcm->chunks.addAll(pcm.toList())}
        assertEquals(3072,info.totalSamples);assertEquals(2,info.decodedPackets);assertEquals(1,info.rejectedPackets)
        assertTrue(chunks.take(2048).all {it==1.toByte()});assertTrue(chunks.drop(2048).take(2048).all {it==0.toByte()});assertTrue(chunks.drop(4096).all {it==3.toByte()})
    }
    @Test fun wavHeaderUsesSameSampleClock() {
        val header=java.nio.ByteBuffer.wrap(wavHeader(3072)).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        assertEquals(6180,header.getInt(4));assertEquals(16000,header.getInt(24));assertEquals(6144,header.getInt(40))
    }
}
