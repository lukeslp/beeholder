package com.lukesteuber.beeholder.playback

import android.net.Uri
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.BaseDataSource
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSpec
import java.nio.ByteBuffer
import java.nio.ByteOrder

internal fun wavHeader(samples:Long):ByteArray {
    require(samples>=0 && samples*2<0xffff_ff00L)
    val bytes=samples*2
    return ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)
        .put("RIFF".toByteArray()).putInt((bytes+36).toInt()).put("WAVEfmt ".toByteArray())
        .putInt(16).putShort(1).putShort(1).putInt(PCM_RATE).putInt(PCM_RATE*2).putShort(2).putShort(16)
        .put("data".toByteArray()).putInt(bytes.toInt()).array()
}
/** Virtual source-aligned WAV. At most one 30-second plaintext chunk is resident. */
@UnstableApi
internal class EncryptedWavDataSource(private val cache:EncryptedPcmCache):BaseDataSource(false) {
    private var uri:Uri?=null;private var current:CachedPcm?=null;private var header=ByteArray(0)
    private var position=0L;private var remaining=0L;private var opened=false
    private var chunkIndex=-1;private var chunk=ByteArray(0)
    override fun open(dataSpec:DataSpec):Long {
        transferInitializing(dataSpec)
        require(dataSpec.uri.scheme=="beeholder" && dataSpec.uri.host=="recording") {"Only retained local recordings are playable"}
        val id=dataSpec.uri.lastPathSegment ?: throw PlaybackUnavailable("Missing recording")
        val ready=cache.ready(id) ?: throw PlaybackUnavailable("Audio has not been prepared")
        cache.requireCurrent(ready)
        val size=44+ready.info.totalSamples*2
        if(dataSpec.position>size)throw PlaybackUnavailable("Seek exceeds saved recording")
        current=ready;uri=dataSpec.uri;header=wavHeader(ready.info.totalSamples);position=dataSpec.position
        remaining=if(dataSpec.length==C.LENGTH_UNSET.toLong())size-position else minOf(dataSpec.length,size-position)
        opened=true;transferStarted(dataSpec);return remaining
    }
    override fun read(buffer:ByteArray,offset:Int,length:Int):Int {
        if(length==0)return 0
        if(remaining==0L)return C.RESULT_END_OF_INPUT
        val active=current ?: throw PlaybackUnavailable("Playback is closed")
        cache.requireCurrent(active)
        val n=if(position<44) {
            val size=minOf(length,(44-position).toInt(),remaining.coerceAtMost(Int.MAX_VALUE.toLong()).toInt())
            header.copyInto(buffer,offset,position.toInt(),position.toInt()+size);size
        } else {
            val pcmPosition=position-44
            val index=(pcmPosition/(PCM_WINDOW_SAMPLES*2L)).toInt()
            if(index!=chunkIndex) {chunk.fill(0);chunk=cache.readChunk(active,index);chunkIndex=index}
            val within=(pcmPosition-active.chunks[index].offset*2).toInt()
            val size=minOf(length,chunk.size-within,remaining.coerceAtMost(Int.MAX_VALUE.toLong()).toInt())
            chunk.copyInto(buffer,offset,within,within+size);size
        }
        try {cache.requireCurrent(active)} catch(error:Exception) {
            buffer.fill(0,offset,offset+n);chunk.fill(0);header.fill(0)
            throw error
        }
        position+=n;remaining-=n;bytesTransferred(n);return n
    }
    override fun getUri()=uri
    override fun close() {
        chunk.fill(0);chunk=ByteArray(0);chunkIndex=-1;header.fill(0);current=null;uri=null;remaining=0
        if(opened) {opened=false;transferEnded()}
    }
    class Factory(private val cache:EncryptedPcmCache):DataSource.Factory {
        override fun createDataSource():DataSource=EncryptedWavDataSource(cache)
    }
}
