package com.lukesteuber.beeholder.playback

import android.media.AudioFormat
import android.media.MediaCodec
import android.media.MediaFormat
import java.nio.ByteBuffer

/** Bounded queued platform decoder. AAC may withhold output until another input/EOS.
 * Every output is associated with its input PTS; missing output keeps its source slot. */
internal class AndroidAacDecoder:QueuedPacketDecoder {
    companion object {
        fun platformIdentity():String {
            val codec=MediaCodec.createDecoderByType("audio/mp4a-latm")
            return try {DECODER_VERSION+"/queued-v2/"+codec.canonicalName+"/"+android.os.Build.FINGERPRINT} finally {codec.release()}
        }
    }
    private class CallbackFailure(val original:Exception):RuntimeException(original)
    private fun safe(output:(Long,ByteArray?)->Unit):(Long,ByteArray?)->Unit={at,pcm ->try {output(at,pcm)} catch(error:Exception) {throw CallbackFailure(error)}}
    private var codec:MediaCodec?=null
    private val pending=linkedMapOf<Long,Long>()
    private var lastSample=0L
    private var ended=false
    private fun configured():MediaCodec=codec ?: MediaCodec.createDecoderByType("audio/mp4a-latm").also {
        val format=MediaFormat.createAudioFormat("audio/mp4a-latm",PCM_RATE,1)
        format.setByteBuffer("csd-0",ByteBuffer.wrap(byteArrayOf(0x14,0x08)))
        format.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE,8192)
        format.setInteger(MediaFormat.KEY_PCM_ENCODING,AudioFormat.ENCODING_PCM_16BIT)
        it.configure(format,null,null,0);it.start();codec=it;ended=false
    }
    override fun queue(packet:AdtsPacket,sampleOffset:Long,output:(Long,ByteArray?)->Unit) {
        val receive=safe(output)
        // A mono AAC-LC channel element needs3 type bits,4 tag bits and8 gain bits
        // before ICS data. A payload shorter than2 bytes cannot carry that syntax.
        // Reject this structural impossibility even if a platform codec conceals it.
        if(packet.bytes.size-packet.headerSize<2) {receive(sampleOffset,null);return}
        try {
            val c=configured();var input=-1
            repeat(50) {if(input<0) {drain(c,receive,0);input=c.dequeueInputBuffer(10_000)}}
            if(input<0) {rejectPending(receive);reset();receive(sampleOffset,null);return}
            val buffer=c.getInputBuffer(input) ?: error("AAC input unavailable")
            buffer.clear();buffer.put(packet.bytes,packet.headerSize,packet.bytes.size-packet.headerSize)
            val pts=sampleOffset*1_000_000/PCM_RATE
            pending[pts]=sampleOffset;lastSample=sampleOffset+1024
            c.queueInputBuffer(input,0,packet.bytes.size-packet.headerSize,pts,0)
            drain(c,receive,0)
            // Backpressure gives asynchronous codecs time without retaining unbounded PCM slots.
            if(pending.size>=16) {
                val deadline=System.nanoTime()+500_000_000L
                while(pending.size>=16 && System.nanoTime()<deadline)drain(c,receive,10_000)
                if(pending.size>=16) {rejectPending(receive);reset()}
            }
        } catch(error:Exception) {if(error is CallbackFailure)throw error.original;rejectPending(receive);reset();receive(sampleOffset,null)}
    }
    private fun drain(c:MediaCodec,output:(Long,ByteArray?)->Unit,timeoutUs:Long):Boolean {
        val info=MediaCodec.BufferInfo();var received=false;var wait=timeoutUs
        while(true) {
            val index=c.dequeueOutputBuffer(info,wait);wait=0
            if(index==MediaCodec.INFO_TRY_AGAIN_LATER)return received
            if(index==MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                val format=c.outputFormat
                check(format.getInteger(MediaFormat.KEY_SAMPLE_RATE)==PCM_RATE && format.getInteger(MediaFormat.KEY_CHANNEL_COUNT)==1)
                check(!format.containsKey(MediaFormat.KEY_PCM_ENCODING) || format.getInteger(MediaFormat.KEY_PCM_ENCODING)==AudioFormat.ENCODING_PCM_16BIT)
                continue
            }
            if(index<0)continue
            received=true
            try {
                if(info.size>0) {
                    val buffer=c.getOutputBuffer(index) ?: error("AAC output unavailable")
                    buffer.position(info.offset);buffer.limit(info.offset+info.size)
                    if(info.size%2048==0 && info.size<=32*2048) {
                        repeat(info.size/2048) {part ->
                            val pts=info.presentationTimeUs+part*64_000L
                            val at=pending.remove(pts)
                            val pcm=ByteArray(2048);buffer.get(pcm)
                            if(at!=null)output(at,pcm) else pcm.fill(0)
                        }
                    } else {pending.remove(info.presentationTimeUs)?.let {output(it,null)}}
                }
                if(info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM!=0)ended=true
            } finally {c.releaseOutputBuffer(index,false)}
            if(ended)return received
        }
    }
    override fun finish(output:(Long,ByteArray?)->Unit) {
        val receive=safe(output)
        val c=codec ?: return
        try {
            var input=-1
            repeat(50) {if(input<0) {drain(c,receive,10_000);input=c.dequeueInputBuffer(10_000)}}
            if(input>=0)c.queueInputBuffer(input,0,0,lastSample*1_000_000/PCM_RATE,MediaCodec.BUFFER_FLAG_END_OF_STREAM)
            val deadline=System.nanoTime()+3_000_000_000L
            while(!ended && System.nanoTime()<deadline)drain(c,receive,10_000)
        } catch(error:Exception) {if(error is CallbackFailure)throw error.original /* Remaining exact source slots become rejected packets. */ }
        finally {rejectPending(receive);reset()}
    }
    private fun rejectPending(output:(Long,ByteArray?)->Unit) {val missing=pending.values.toList();pending.clear();missing.forEach {output(it,null)}}
    private fun reset() {codec?.let {runCatching {it.stop()};runCatching {it.release()}};codec=null;ended=false}
    override fun close() {pending.clear();reset()}
}
