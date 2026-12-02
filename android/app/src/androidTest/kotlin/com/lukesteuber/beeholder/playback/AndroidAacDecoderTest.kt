package com.lukesteuber.beeholder.playback

import android.media.AudioFormat
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import kotlin.math.PI
import kotlin.math.sin

/** Produces only a synthetic sine in RAM. No microphone, file, owner source or network. */
@RunWith(AndroidJUnit4::class)
class AndroidAacDecoderTest {
    private fun adts(payload:ByteArray):ByteArray {
        val size=payload.size+7
        return byteArrayOf(0xff.toByte(),0xf1.toByte(),0x60,((1 shl 6) or (size ushr 11)).toByte(),
            (size ushr 3).toByte(),(((size and 7) shl 5) or 0x1f).toByte(),0xfc.toByte())+payload
    }
    internal fun encodedSine(frameCount:Int=12,maxPackets:Int=6):List<ByteArray> {
        val encoder=MediaCodec.createEncoderByType("audio/mp4a-latm")
        val format=MediaFormat.createAudioFormat("audio/mp4a-latm",PCM_RATE,1)
        format.setInteger(MediaFormat.KEY_AAC_PROFILE,MediaCodecInfo.CodecProfileLevel.AACObjectLC)
        format.setInteger(MediaFormat.KEY_BIT_RATE,32000)
        format.setInteger(MediaFormat.KEY_PCM_ENCODING,AudioFormat.ENCODING_PCM_16BIT)
        encoder.configure(format,null,null,MediaCodec.CONFIGURE_FLAG_ENCODE);encoder.start()
        val packets=ArrayList<ByteArray>();var inputFrames=0;var inputEnded=false;var ended=false
        val deadline=System.nanoTime()+10_000_000_000L
        try {
            while(!ended && System.nanoTime()<deadline) {
                if(!inputEnded) {
                    val index=encoder.dequeueInputBuffer(10_000)
                    if(index>=0) {
                        val buffer=encoder.getInputBuffer(index)!!;buffer.clear();buffer.order(java.nio.ByteOrder.LITTLE_ENDIAN)
                        if(inputFrames<frameCount) {
                            repeat(1024) {i ->buffer.putShort((sin(2*PI*440*(inputFrames*1024+i)/PCM_RATE)*9000).toInt().toShort())}
                            encoder.queueInputBuffer(index,0,2048,inputFrames*64_000L,0);inputFrames++
                        } else {encoder.queueInputBuffer(index,0,0,inputFrames*64_000L,MediaCodec.BUFFER_FLAG_END_OF_STREAM);inputEnded=true}
                    }
                }
                val info=MediaCodec.BufferInfo();val index=encoder.dequeueOutputBuffer(info,10_000)
                if(index>=0) {
                    try {
                        if(info.size>0 && info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG==0) {
                            val buffer=encoder.getOutputBuffer(index)!!;buffer.position(info.offset);buffer.limit(info.offset+info.size)
                            packets+=adts(ByteArray(info.size).also {buffer.get(it)})
                        }
                        ended=info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM!=0
                    } finally {encoder.releaseOutputBuffer(index,false)}
                }
            }
        } finally {encoder.stop();encoder.release()}
        assertTrue("Synthetic AAC encoder did not finish",ended);assertTrue(packets.size>=3)
        return packets.take(maxPackets)
    }
    @Test fun platformCodecDecodesSyntheticObservedFormatWithExactDuration() {
        val packets=encodedSine()
        val samples=ArrayList<Byte>()
        val info=SourcePcmTimeline(AndroidAacDecoder()).decode(packets.asSequence(),{}) {_,pcm ->samples.addAll(pcm.toList())}
        assertEquals(packets.size*1024L,info.totalSamples)
        assertEquals(packets.size.toLong(),info.decodedPackets)
        assertTrue(samples.any {it!=0.toByte()});assertTrue(info.gaps.isEmpty())
    }
    @Test fun malformedCompletePacketAtEachBoundaryKeepsExplicitClock() {
        for(bad in 0..2) {
            val valid=encodedSine().take(3)
            val packets=valid.mapIndexed {i,bytes ->if(i==bad)adts(byteArrayOf(0)) else bytes}
            val pcm=ArrayList<Byte>()
            val info=SourcePcmTimeline(AndroidAacDecoder()).decode(packets.asSequence(),{}) {_,bytes ->pcm.addAll(bytes.toList())}
            assertEquals(3072,info.totalSamples)
            assertEquals(1,info.rejectedPackets)
            assertEquals(AudioGap(bad*1024L,(bad+1)*1024L,"undecodable_packet"),info.gaps.single())
            assertTrue(pcm.subList(bad*2048,(bad+1)*2048).all {it==0.toByte()})
        }
    }
    @Test fun platformAllCorruptSourceRemainsUnavailable() {
        try {
            SourcePcmTimeline(AndroidAacDecoder()).decode(sequenceOf(adts(byteArrayOf(0)),adts(byteArrayOf(0))),{}) {_,_->}
            fail("All-corrupt source became playable")
        } catch(_:PlaybackUnavailable) {}
    }
}
