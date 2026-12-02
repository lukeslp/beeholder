package com.lukesteuber.beeholder.nativehost

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.Buffer
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.UUID
import javax.crypto.spec.SecretKeySpec

internal class NativeHostFixture(private val root:File):AutoCloseable {
    val server=MockWebServer().apply {start()}
    val key=SecretKeySpec(ByteArray(32){39},"AES")
    var now=1_800_000_000_000L
    val id=UUID.randomUUID().toString();val scopeEpoch=UUID.randomUUID().toString()
    val token="synthetic-native-reader-token-for-tests-0001"
    val authRoot=File(root,"authority");val cacheRoot=File(root,"host-audio")
    val authority=NativeAuthorityStore(authRoot,key,{now})
    val enrollment get()=enrollment(token)
    init {authority.enroll(enrollment)}
    fun enrollment(tokenValue:String=token,idValue:String=id,epochValue:String=scopeEpoch)=NativeEnrollment.parse(JSONObject()
        .put("version",1).put("kind","beeholder-native-reader").put("id",idValue).put("epoch",epochValue).put("token",tokenValue)
        .put("base_url",server.url("/").toString()).put("expires_at",now/1000+600).put("fields",JSONArray(listOf("title","summary","transcript"))).put("audio",true)
        .toString().byteInputStream(),true)
    fun store(auth:NativeAuthorityStore=authority,free:()->Long={Long.MAX_VALUE/4})=EncryptedHostAudioStore(cacheRoot,key,auth,availableBytes=free)
    val recordId="synthetic-recording"
    val revision="1".repeat(64);val sourceRevision="2".repeat(64);val audioSource="3".repeat(64);val rawDigest="4".repeat(64)
    fun scope()=JSONObject().put("id",id).put("epoch",scopeEpoch)
    fun recording()=JSONObject().put("id",recordId).put("revision",revision).put("source_revision",sourceRevision).put("started_at",1000)
        .put("duration_s",12.5).put("status","done").put("audio_available",true).put("title","Synthetic title").put("transcript_state","ready").put("summary_state","ready").put("summary_stale",false)
    fun catalogue()=JSONObject().put("scope",scope()).put("recordings",JSONArray().put(recording())).put("next_cursor",JSONObject.NULL)
    fun json(value:JSONObject)=MockResponse().addHeader("Content-Type","application/json").setBody(value.toString())
    fun wav(samples:Int=200000):ByteArray {
        val bytes=samples*2
        val header=ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN).put("RIFF".toByteArray()).putInt(bytes+36).put("WAVEfmt ".toByteArray()).putInt(16).putShort(1).putShort(1)
            .putInt(16000).putInt(32000).putShort(2).putShort(16).put("data".toByteArray()).putInt(bytes).array()
        return header+ByteArray(bytes){(it%97).toByte()}
    }
    fun manifest(wav:ByteArray=wav()):HostAudioManifest {
        val binding=authority.snapshot()!!.binding;val samples=(wav.size-44)/2
        val ref=HostSourceRef(binding,recordId,revision,sourceRevision,audioSource,"\"$audioSource\"",wav.size.toLong(),rawDigest,"synthetic-decoder-v1")
        return HostAudioManifest(ref,16000,1,samples.toLong(),samples*1000L/16000,HostAudioDiagnostics(false,0,0,0,emptyList(),false),
            "/freebee/native/v1/recordings/$recordId/playback.wav?revision=$revision&audio_source=$audioSource")
    }
    fun manifestJson(wav:ByteArray=wav()):JSONObject {
        val m=manifest(wav)
        return JSONObject().put("scope",scope()).put("recording_id",recordId).put("revision",revision).put("source_revision",sourceRevision).put("audio_source",audioSource)
            .put("etag",m.source.etag).put("format","wav-pcm-s16le-16000-mono").put("content_type","audio/wav").put("byte_length",wav.size)
            .put("raw_sha256",rawDigest).put("wav_sha256",JSONObject.NULL).put("decoder_version",m.source.decoderVersion).put("sample_rate",16000).put("channels",1).put("total_samples",m.totalSamples).put("duration_ms",m.durationMs)
            .put("info",JSONObject().put("unknown_loss",false).put("resync_discarded_bytes",0).put("partial_tail_bytes",0).put("skipped_packets",0).put("gaps",JSONArray()))
            .put("download_path",m.downloadPath)
    }
    fun range(wav:ByteArray,start:Long,end:Long)=MockResponse().setResponseCode(206).addHeader("Content-Type","audio/wav")
        .addHeader("ETag","\"$audioSource\"").addHeader("Content-Range","bytes $start-$end/${wav.size}")
        .addHeader("X-Freebee-Scope",id).addHeader("X-Freebee-Scope-Epoch",scopeEpoch).addHeader("X-Freebee-Recording",recordId)
        .addHeader("X-Freebee-Revision",revision).addHeader("X-Freebee-Audio-Source",audioSource)
        .setBody(Buffer().write(wav,start.toInt(),(end-start+1).toInt()))
    fun sha(bytes:ByteArray)=MessageDigest.getInstance("SHA-256").digest(bytes).joinToString(""){"%02x".format(it)}
    override fun close()=server.shutdown()
}
