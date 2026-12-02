package io.github.pablocollantes.releasethebee.wake

import io.github.pablocollantes.releasethebee.sink.AudioFrame

/** Bounded complete AAC-LC/16k/mono frames; counters identify original notification origins. */
class WakeAdtsFramer {
    private data class Span(var length:Int,val seq:Long,val at:Long)
    private var pending=ByteArray(0)
    private val spans=ArrayDeque<Span>()
    private var started=false
    private var firstAt:Long?=null
    private var samples=0L
    private var expectedCounter:Long?=null
    fun clear() {pending.fill(0);pending=ByteArray(0);spans.clear();started=false;firstAt=null;samples=0;expectedCounter=null}
    fun feed(frame:AudioFrame):List<AudioFrame> {
        require(frame.adts.size<=8192 && pending.size+frame.adts.size<=16384) {"buffer_overflow"}
        if(frame.adts.isEmpty())return emptyList()
        require(expectedCounter==null || frame.seq==expectedCounter) {"audio_gap"}
        expectedCounter=(frame.seq+(frame.adts.size+15)/16) and 0xffffffffL
        val previous=pending;pending=previous+frame.adts;previous.fill(0);spans.addLast(Span(frame.adts.size,frame.seq,frame.capturedAtMs))
        val result=ArrayList<AudioFrame>()
        try {while(pending.size>=7) {
            val sync=(pending[0].toInt() and 255)==255 && (pending[1].toInt() and 0xf6)==0xf0
            if(!sync) {if(started)error("audio_gap");consume(1);continue}
            val rate=(pending[2].toInt() ushr 2) and 15
            val profile=(pending[2].toInt() ushr 6) and 3
            val channels=((pending[2].toInt() and 1) shl 2) or ((pending[3].toInt() ushr 6) and 3)
            val size=((pending[3].toInt() and 3) shl 11) or ((pending[4].toInt() and 255) shl 3) or ((pending[5].toInt() ushr 5) and 7)
            val header=if((pending[1].toInt() and 1)==1)7 else 9
            require(rate==8 && profile==1 && channels==1 && (pending[6].toInt() and 3)==0 && size in header..8192) {"audio_gap"}
            if(pending.size<size)break
            if(firstAt==null)firstAt=spans.first().at
            result+=AudioFrame(spans.first().seq,firstAt!!+samples*1000/16000,pending.copyOfRange(0,size))
            samples+=1024;started=true;consume(size)
        }
        return result
        } catch(e:Exception) {result.forEach {it.adts.fill(0)};clear();throw e}
    }
    private fun consume(n:Int) {
        val old=pending;pending=old.copyOfRange(n,old.size);old.fill(0)
        var left=n
        while(left>0) {val span=spans.first();val take=minOf(left,span.length);span.length-=take;left-=take;if(span.length==0)spans.removeFirst()}
    }
}
