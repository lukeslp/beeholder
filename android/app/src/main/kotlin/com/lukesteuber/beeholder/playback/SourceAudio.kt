package com.lukesteuber.beeholder.playback

import java.io.IOException

const val PCM_RATE = 16000
const val PCM_WINDOW_SAMPLES = PCM_RATE * 30
const val DECODER_VERSION = "beeholder-source-pcm-v1/mediacodec-aac-lc-16000-mono"
data class AudioGap(val startSample: Long, val endSample: Long, val reason: String)
data class DecodeInfo(val totalSamples: Long, val decodedPackets: Long, val rejectedPackets: Long,
    val resyncBytes: Long, val partialTailBytes: Long, val unsupportedPackets: Long,
    val gaps: List<AudioGap>, val unknownLoss: Boolean)
class PlaybackUnavailable(message: String,val diagnostic: DecodeInfo?=null): IOException(message)
data class PlaybackFailureDiagnostic(val code:String,val message:String,val info:DecodeInfo)

internal data class AdtsPacket(val bytes: ByteArray, val headerSize: Int, val observedFormat: Boolean)
/** Bounded framing; bytes with unknown duration are counted without inventing silence. */
internal class SourceAdtsParser {
    private var pending = ByteArray(0)
    var resyncBytes = 0L; private set
    val partialTailBytes get() = pending.size.toLong()
    fun feed(block: ByteArray, packet: (AdtsPacket)->Unit) {
        require(block.size<=8192)
        val before=pending;pending=before+block;before.fill(0)
        while(pending.size>=7) {
            fun u(i:Int)=pending[i].toInt() and 255
            if(u(0)!=255 || u(1) and 0xf6 != 0xf0) {consume(1);resyncBytes++;continue}
            val size=((u(3) and 3) shl 11) or (u(4) shl 3) or (u(5) ushr 5)
            val header=if(u(1) and 1==1)7 else 9
            if(size !in (header+1)..8192) {consume(1);resyncBytes++;continue}
            if(pending.size<size)break
            val format=(u(2) ushr 6)==1 && ((u(2) ushr 2) and 15)==8 && (((u(2) and 1) shl 2) or (u(3) ushr 6))==1 && u(6) and 3==0
            val bytes=pending.copyOfRange(0,size)
            try {packet(AdtsPacket(bytes,header,format))} finally {bytes.fill(0)}
            consume(size)
        }
    }
    fun close() {pending.fill(0);pending=ByteArray(0)}
    private fun consume(n:Int) {val old=pending;pending=old.copyOfRange(n,old.size);old.fill(0)}
}

internal interface PacketDecoder: AutoCloseable {
    /** Exactly1024 mono PCM16 samples, or null when a complete packet was rejected. */
    fun decode(packet:AdtsPacket,sampleOffset:Long):ByteArray?
}
internal interface QueuedPacketDecoder:PacketDecoder {
    fun queue(packet:AdtsPacket,sampleOffset:Long,output:(Long,ByteArray?)->Unit)
    fun finish(output:(Long,ByteArray?)->Unit)
    override fun decode(packet:AdtsPacket,sampleOffset:Long):ByteArray?=error("Queued decoder requires EOS drain")
}
/** Source clock is assigned before asynchronous codec output. At most64 packet slots
 * and one30-second PCM window are resident; a rejected packet is explicit silence. */
internal class SourcePcmTimeline(private val decoder:PacketDecoder) {
    private data class Slot(var resolved:Boolean=false,var pcm:ByteArray?=null)
    fun decode(blocks:Sequence<ByteArray>,check:()->Unit,emit:(Long,ByteArray)->Unit):DecodeInfo {
        val parser=SourceAdtsParser();val pending=ByteArray(PCM_WINDOW_SAMPLES*2)
        val slots=linkedMapOf<Long,Slot>()
        var used=0;var samples=0L;var emitted=0L;var decoded=0L;var rejected=0L;var unsupported=0L
        val gaps=ArrayList<AudioGap>()
        fun flush() {
            while(slots.isNotEmpty() && slots.values.first().resolved) {
                check()
                val start=slots.keys.first();val slot=slots.remove(start)!!
                val pcm=slot.pcm
                if(pcm!=null && pcm.size==2048)decoded++ else {
                    rejected++
                    if(gaps.lastOrNull()?.endSample==start) {val old=gaps.removeAt(gaps.lastIndex);gaps+=old.copy(endSample=start+1024)}
                    else if(gaps.size<4096)gaps+=AudioGap(start,start+1024,"undecodable_packet")
                }
                val data=pcm?.takeIf {it.size==2048} ?: ByteArray(2048)
                var offset=0
                while(offset<data.size) {
                    val n=minOf(data.size-offset,pending.size-used);data.copyInto(pending,used,offset,offset+n);used+=n;offset+=n
                    if(used==pending.size) {check();emit(emitted,pending);emitted+=used/2;pending.fill(0);used=0}
                }
                data.fill(0)
            }
        }
        val complete:(Long,ByteArray?)->Unit={at,pcm ->
            val slot=slots[at]
            if(slot==null || slot.resolved)pcm?.fill(0)
            else {slot.resolved=true;slot.pcm=pcm;flush()}
        }
        try {
            blocks.forEach {block ->
                check()
                try {parser.feed(block) {packet ->
                    check()
                    if(!packet.observedFormat) {
                        unsupported++
                        throw PlaybackUnavailable("Unsupported AAC source format; retained source is preserved",
                            DecodeInfo(samples,decoded,rejected,parser.resyncBytes,parser.partialTailBytes,unsupported,gaps.toList(),true))
                    }
                    val at=samples;slots[at]=Slot();samples+=1024
                    if(decoder is QueuedPacketDecoder)decoder.queue(packet,at,complete)
                    else complete(at,decoder.decode(packet,at))
                    // A codec that never resolves output cannot accumulate the entire source.
                    while(slots.size>64)complete(slots.keys.first(),null)
                }} finally {block.fill(0)}
            }
            if(decoder is QueuedPacketDecoder)decoder.finish(complete)
            slots.keys.toList().forEach {complete(it,null)};flush()
            val info=DecodeInfo(samples,decoded,rejected,parser.resyncBytes,parser.partialTailBytes,unsupported,gaps.toList(),parser.resyncBytes>0 || parser.partialTailBytes>0)
            if(decoded==0L)throw PlaybackUnavailable("No decodable AAC audio; retained source is preserved",info)
            if(used>0) {check();val tail=pending.copyOf(used);try {emit(emitted,tail)} finally {tail.fill(0)}}
            return info
        } finally {slots.values.forEach {it.pcm?.fill(0)};pending.fill(0);parser.close();decoder.close()}
    }
}
