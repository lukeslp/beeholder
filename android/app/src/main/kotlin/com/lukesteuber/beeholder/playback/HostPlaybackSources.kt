package com.lukesteuber.beeholder.playback

import android.net.Uri
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.BaseDataSource
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DataSpec
import com.lukesteuber.beeholder.nativehost.EncryptedHostAudioStore
import com.lukesteuber.beeholder.nativehost.HostAudioReader
import com.lukesteuber.beeholder.nativehost.HostAudioReady
import com.lukesteuber.beeholder.nativehost.HostSourceRef
import java.security.MessageDigest

internal fun hostPlaybackKey(ref:HostSourceRef):String {
    val fields=listOf(ref.binding.localEpoch.toString(),ref.binding.readerId,ref.binding.readerEpoch,ref.binding.origin,
        ref.recordingId,ref.revision,ref.sourceRevision,ref.audioSource,ref.etag,ref.byteLength.toString(),ref.rawSourceSha256,ref.decoderVersion)
    // Length framing avoids ambiguity even when diagnostic/decoder names contain punctuation.
    val input=fields.joinToString("") {"${it.toByteArray().size}:$it"}.toByteArray()
    return MessageDigest.getInstance("SHA-256").digest(input).joinToString(""){"%02x".format(it)}
}
internal data class RegisteredHostAudio(val store:EncryptedHostAudioStore,val ready:HostAudioReady)
internal class HostPlaybackRegistry(private val currentStore:()->EncryptedHostAudioStore?) {
    private val entries=LinkedHashMap<String,RegisteredHostAudio>()
    @Synchronized fun register(store:EncryptedHostAudioStore,audio:HostAudioReady):String {
        check(currentStore()===store) {"Native host read store changed"}
        val key=MessageDigest.getInstance("SHA-256").digest((hostPlaybackKey(audio.manifest.source)+java.util.UUID.randomUUID()).toByteArray()).joinToString(""){"%02x".format(it)}
        entries[key]=RegisteredHostAudio(store,audio)
        while(entries.size>128)entries.remove(entries.keys.first())
        return key
    }
    @Synchronized fun resolve(key:String):RegisteredHostAudio {
        require(key.matches(Regex("[0-9a-f]{64}")))
        val entry=entries[key] ?: throw PlaybackUnavailable("Host audio reference is not registered")
        if(currentStore()!==entry.store)throw PlaybackUnavailable("Native host read access changed")
        return entry
    }
    @Synchronized fun remove(key:String){entries.remove(key)}
    @Synchronized fun clear(){entries.clear()}
}

/** No network fallback. HOST WAV already includes the44-byte header. */
@UnstableApi
internal class HostWavDataSource(private val registry:HostPlaybackRegistry):BaseDataSource(false) {
    private var reader:HostAudioReader?=null
    private var uri:Uri?=null
    private var position=0L
    private var remaining=0L
    private var opened=false
    override fun open(dataSpec:DataSpec):Long {
        transferInitializing(dataSpec)
        require(dataSpec.uri.scheme=="beeholder-host" && dataSpec.uri.host=="recording" && dataSpec.uri.pathSegments.size==1 && dataSpec.uri.query==null && dataSpec.uri.fragment==null)
        val entry=registry.resolve(requireNotNull(dataSpec.uri.lastPathSegment))
        // ExoPlayer invokes DataSource.open on its loader, never the Activity/main ticker.
        val source=entry.store.openReader(entry.ready.manifest.source)
        try {
            source.readAt(0,ByteArray(0),0,0)
            require(dataSpec.position in 0..source.byteLength && (dataSpec.length==C.LENGTH_UNSET.toLong() || dataSpec.length>=0))
            reader=source;uri=dataSpec.uri;position=dataSpec.position
            remaining=if(dataSpec.length==C.LENGTH_UNSET.toLong())source.byteLength-position else minOf(dataSpec.length,source.byteLength-position)
            opened=true;transferStarted(dataSpec);return remaining
        } catch(error:Exception) {source.close();throw error}
    }
    override fun read(buffer:ByteArray,offset:Int,length:Int):Int {
        val source=reader ?: throw PlaybackUnavailable("Host playback source is closed")
        if(length==0)return source.readAt(position,buffer,offset,0)
        if(remaining==0L) {source.readAt(position,buffer,offset,0);return C.RESULT_END_OF_INPUT}
        val count=minOf(length.toLong(),remaining).toInt()
        val read=source.readAt(position,buffer,offset,count)
        if(read<0)throw PlaybackUnavailable("Downloaded host WAV ended before its bound")
        position+=read;remaining-=read;bytesTransferred(read);return read
    }
    override fun getUri()=uri
    override fun close(){reader?.close();reader=null;uri=null;remaining=0;if(opened){opened=false;transferEnded()}}
}

@UnstableApi
internal class PlaybackDataSourceFactory(private val local:EncryptedPcmCache,private val hosts:HostPlaybackRegistry):DataSource.Factory {
    override fun createDataSource():DataSource=object:DataSource {
        private var delegate:DataSource?=null
        private val listeners=ArrayList<androidx.media3.datasource.TransferListener>()
        override fun addTransferListener(listener:androidx.media3.datasource.TransferListener){listeners+=listener;delegate?.addTransferListener(listener)}
        override fun open(dataSpec:DataSpec):Long {
            check(delegate==null)
            val source=when(dataSpec.uri.scheme) {
                "beeholder" -> EncryptedWavDataSource(local)
                "beeholder-host" -> HostWavDataSource(hosts)
                else -> throw PlaybackUnavailable("Only retained local or registered downloaded host audio is playable")
            }
            delegate=source;listeners.forEach {source.addTransferListener(it)}
            return try {source.open(dataSpec)} catch(error:Exception){source.close();delegate=null;throw error}
        }
        override fun read(buffer:ByteArray,offset:Int,length:Int)=requireNotNull(delegate).read(buffer,offset,length)
        override fun getUri()=delegate?.uri
        override fun getResponseHeaders():Map<String,List<String>> = delegate?.responseHeaders ?: emptyMap()
        override fun close(){delegate?.close();delegate=null}
    }
}
