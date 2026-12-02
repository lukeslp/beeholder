package io.github.pablocollantes.releasethebee.wake

import android.media.AudioFormat
import android.media.MediaCodec
import android.media.MediaFormat
import io.github.pablocollantes.releasethebee.sink.AudioFrame
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** Android codec stays on one worker; PCM and AAC are never materialized in files. */
class WakeDecoder : AutoCloseable {
    private val codec=MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_AUDIO_AAC)
    private data class Pending(val audio:AudioFrame,val timeUs:Long)
    private val waiting=ArrayDeque<Pending>()
    private var sampleTime=0L
    init {
        val format=MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC,16000,1)
        format.setByteBuffer("csd-0",ByteBuffer.wrap(byteArrayOf(0x14,0x08)))
        format.setInteger(MediaFormat.KEY_PCM_ENCODING,AudioFormat.ENCODING_PCM_16BIT)
        try {codec.configure(format,null,null,0);codec.start()} catch(e:Exception) {codec.release();throw e}
    }
    fun feed(frame:AudioFrame,output:(AudioFrame,ShortArray)->Unit) {
        drain(output)
        require(waiting.size<32) {"buffer_overflow"}
        val index=codec.dequeueInputBuffer(10_000)
        require(index>=0) {"decoder_unavailable"}
        val header=if((frame.adts[1].toInt() and 1)==1)7 else 9
        val input=codec.getInputBuffer(index) ?: error("decoder_unavailable")
        input.clear();input.put(frame.adts,header,frame.adts.size-header)
        waiting.addLast(Pending(AudioFrame(frame.seq,frame.capturedAtMs,frame.adts.copyOf()),sampleTime*1_000_000/16000))
        codec.queueInputBuffer(index,0,frame.adts.size-header,sampleTime*1_000_000/16000,0)
        sampleTime+=1024;drain(output)
    }
    private fun drain(output:(AudioFrame,ShortArray)->Unit) {
        val info=MediaCodec.BufferInfo()
        repeat(64) {
            when(val index=codec.dequeueOutputBuffer(info,0)) {
                MediaCodec.INFO_TRY_AGAIN_LATER -> return
                MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                    val f=codec.outputFormat
                    require(f.getInteger(MediaFormat.KEY_SAMPLE_RATE)==16000 && f.getInteger(MediaFormat.KEY_CHANNEL_COUNT)==1) {"audio_gap"}
                    require(!f.containsKey(MediaFormat.KEY_PCM_ENCODING) || f.getInteger(MediaFormat.KEY_PCM_ENCODING)==AudioFormat.ENCODING_PCM_16BIT) {"decoder_unavailable"}
                }
                else -> if(index>=0) {
                    try {
                        if(info.size>0) {
                            require(info.size==2048 && waiting.isNotEmpty()) {"audio_gap"}
                            require(info.presentationTimeUs==waiting.first().timeUs) {"audio_gap"}
                            val frame=waiting.removeFirst().audio
                            val buffer=codec.getOutputBuffer(index) ?: error("decoder_unavailable")
                            buffer.position(info.offset);buffer.limit(info.offset+info.size)
                            val pcm=ShortArray(1024);buffer.order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(pcm)
                            try {output(frame,pcm)} finally {pcm.fill(0);frame.adts.fill(0)}
                        }
                    } finally {codec.releaseOutputBuffer(index,false)}
                }
            }
        }
        error("buffer_overflow")
    }
    override fun close() {waiting.forEach {it.audio.adts.fill(0)};waiting.clear();runCatching {codec.stop()};codec.release()}
}
