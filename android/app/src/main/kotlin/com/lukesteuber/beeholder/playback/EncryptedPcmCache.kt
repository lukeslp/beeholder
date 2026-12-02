package com.lukesteuber.beeholder.playback

import com.lukesteuber.beeholder.recordings.EncryptedRecordingStore
import com.lukesteuber.beeholder.recordings.RecordingCursor
import com.lukesteuber.beeholder.recordings.RecordingIssue
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal fun sha256(bytes:ByteArray)=MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") {"%02x".format(it)}
internal data class PcmChunk(val offset:Long,val samples:Int,val sha256:String)
internal data class CachedPcm(val id:String,val cursor:RecordingCursor,val rawDigest:String,val build:String,
    val chunks:List<PcmChunk>,val info:DecodeInfo,val source:RawRecordingSource) {
    val durationMs get()=info.totalSamples*1000/PCM_RATE
}
/** Purgeable derived data. Only the encrypted atomic manifest publishes a complete build. */
internal class EncryptedPcmCache(private val root:File,private val source:EncryptedRecordingStore,
    private val key:SecretKey,private val decoder:()->PacketDecoder={AndroidAacDecoder()},
    private val syncDirectory:(File)->Unit=AndroidOutbox::sync,
    identityProvider:()->String={AndroidAacDecoder.platformIdentity()}) {
    private val decoderIdentity by lazy(identityProvider)
    private val generations=java.util.concurrent.ConcurrentHashMap<String,RawCacheGeneration>()
    init {check(root.isDirectory || root.mkdirs())}
    private fun directory(id:String)=File(root,sha256(id.toByteArray()))
    private fun generation(id:String)=generations.computeIfAbsent(id) {RawCacheGeneration()}
    private fun builder(id:String)=builders.computeIfAbsent(id) {Any()}
    fun invalidate(id:String) {
        val generation=generation(id);val ticket=generation.retire()
        synchronized(builder(id)) {
            directory(id).walkBottomUp().forEach {check(!it.exists() || it.delete()) {"Derived audio cleanup failed"}}
            generation.purged(ticket)
        }
    }
    private fun check(cache:CachedPcm) {
        requireCurrent(cache)
        source.requireCurrent(cache.cursor)
        val meta=source.metadata(cache.id)
        if(meta.end?.contentSha256!=cache.rawDigest || meta.generation!=cache.cursor.generation)throw PlaybackUnavailable("Recording source changed")
        requireCurrent(cache)
    }
    fun ready(id:String):CachedPcm?=synchronized(builder(id)) {runCatching {
        val generation=generation(id)
        val value=JSONObject(unseal(File(directory(id),"manifest.box"),"$id/manifest",16*1024*1024).toString(Charsets.UTF_8))
        require(value.getInt("version")==1 && value.getString("decoder")==decoderIdentity)
        val cursor=source.openCursor(id)
        require(cursor.generation==value.getLong("generation"))
        val chunks=value.getJSONArray("chunks");require(chunks.length() in 1..65536)
        var offset=0L
        val rows=(0 until chunks.length()).map {i ->
            val c=chunks.getJSONObject(i);val samples=c.getInt("samples")
            require(c.getLong("offset")==offset && samples in 1..PCM_WINDOW_SAMPLES && (i==chunks.length()-1 || samples==PCM_WINDOW_SAMPLES))
            offset+=samples;PcmChunk(c.getLong("offset"),samples,c.getString("sha256").also {require(it.matches(Regex("[0-9a-f]{64}")))})
        }
        val gaps=value.getJSONArray("gaps");require(gaps.length()<=4096)
        val info=DecodeInfo(value.getLong("samples"),value.getLong("decoded"),value.getLong("rejected"),value.getLong("resync"),value.getLong("tail"),value.getLong("unsupported"),
            (0 until gaps.length()).map {i ->val g=gaps.getJSONObject(i);AudioGap(g.getLong("start"),g.getLong("end"),g.getString("reason"))},value.getBoolean("unknown"))
        require(info.totalSamples==offset && info.decodedPackets>0 && info.totalSamples*2<0xffff_ff00L)
        val digest=value.getString("raw_sha256")
        CachedPcm(id,cursor,digest,value.getString("build").also {require(it.matches(Regex("[0-9a-f-]{36}")))},rows,info,
            generation.capture(source.playbackPermit(cursor,digest))).also {check(it)}
    }.getOrNull()}
    private val builders=java.util.concurrent.ConcurrentHashMap<String,Any>()
    fun prepare(id:String):CachedPcm = synchronized(builder(id)) { prepareLocked(id) }
    private fun prepareLocked(id:String):CachedPcm {
        // Explicit playback may verify an older source on this worker. Library
        // refresh and capture admission never trigger that full historical scan.
        source.verifyRecording(id)
        ready(id)?.let {cached ->
            try {cached.chunks.indices.forEach {readChunk(cached,it).fill(0)};return cached} catch(_:Exception) { /* Rebuild from retained source. */ }
        }
        val meta=source.metadata(id)
        val end=meta.end ?: throw PlaybackUnavailable("Recording is still being saved on phone")
        if(meta.issues.isNotEmpty())throw PlaybackUnavailable("Retained source needs storage recovery")
        val cursor=source.openCursor(id)
        val permit=generation(id).capture(source.playbackPermit(cursor,end.contentSha256))
        val folder=directory(id).apply {check(isDirectory || mkdirs())}
        val build=UUID.randomUUID().toString();val staging=File(folder,build).apply {check(mkdir())}
        val chunks=ArrayList<PcmChunk>();var committed=false
        val identity=CachedPcm(id,cursor,end.contentSha256,build,emptyList(),DecodeInfo(0,0,0,0,0,0,emptyList(),false),permit)
        val digest=MessageDigest.getInstance("SHA-256")
        try {
            val blocks=sequence {
                var current=cursor
                while(true) {
                    check(identity)
                    val page=source.readFrames(current,maxFrames=8,maxBytes=49152)
                    if(page.issues.isNotEmpty())throw PlaybackUnavailable("Encrypted source could not be read")
                    try {for(frame in page.frames) {digest.update(frame.bytes);yield(frame.bytes)}}
                    finally {page.frames.forEach {it.bytes.fill(0)}}
                    current=page.nextCursor
                    if(page.atEnd)break
                    if(page.frames.isEmpty())throw PlaybackUnavailable("Retained source stopped before its final marker")
                }
            }
            val decoded=SourcePcmTimeline(decoder()).decode(blocks,{check(identity)}) {offset,pcm ->
                require(chunks.size<65536 && (offset+pcm.size/2)*2<0xffff_ff00L) {"Recording exceeds WAV/cache limits"}
                val index=chunks.size
                seal(File(staging,"$index.box"),"$id/${cursor.generation}/$build/$index",pcm)
                chunks+=PcmChunk(offset,pcm.size/2,sha256(pcm))
            }
            val actual=digest.digest().joinToString("") {"%02x".format(it)}
            require(actual==end.contentSha256) {"Retained source digest differs"}
            val info=decoded.copy(unknownLoss=decoded.unknownLoss || meta.missingLegacyPrefixBytes>0 || meta.interrupted)
            val cache=identity.copy(chunks=chunks,info=info)
            check(cache);syncDirectory(staging)
            val value=JSONObject().put("version",1).put("decoder",decoderIdentity).put("generation",cursor.generation).put("build",build).put("raw_sha256",actual)
                .put("samples",info.totalSamples).put("decoded",info.decodedPackets).put("rejected",info.rejectedPackets).put("resync",info.resyncBytes).put("tail",info.partialTailBytes).put("unsupported",info.unsupportedPackets).put("unknown",info.unknownLoss)
                .put("chunks",JSONArray().apply {chunks.forEach {put(JSONObject().put("offset",it.offset).put("samples",it.samples).put("sha256",it.sha256))}})
                .put("gaps",JSONArray().apply {info.gaps.forEach {put(JSONObject().put("start",it.startSample).put("end",it.endSample).put("reason",it.reason))}})
            val temp=File(folder,"$build.manifest.tmp")
            seal(temp,"$id/manifest",value.toString().toByteArray())
            check(cache)
            Files.move(temp.toPath(),File(folder,"manifest.box").toPath(),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING)
            syncDirectory(folder);committed=true
            File(folder,"failure.box").delete()
            folder.listFiles().orEmpty().filter {it.isDirectory && it.name!=build}.forEach {old ->old.walkBottomUp().forEach {it.delete()}}
            return cache
        } catch(error:Exception) {
            if(error is PlaybackUnavailable && error.diagnostic!=null) {
                check(identity)
                val info=error.diagnostic
                val code=if(info.unsupportedPackets>0)"unsupported_source_format" else "no_decodable_audio"
                val value=JSONObject().put("version",1).put("generation",cursor.generation).put("raw_sha256",end.contentSha256)
                    .put("decoder",decoderIdentity).put("code",code).put("samples",info.totalSamples).put("decoded",info.decodedPackets)
                    .put("rejected",info.rejectedPackets).put("resync",info.resyncBytes).put("tail",info.partialTailBytes)
                    .put("unsupported",info.unsupportedPackets).put("unknown",info.unknownLoss)
                    .put("gaps",JSONArray().apply {info.gaps.take(64).forEach {put(JSONObject().put("start",it.startSample).put("end",it.endSample).put("reason",it.reason))}})
                val temp=File(folder,"failure.tmp")
                seal(temp,"$id/failure",value.toString().toByteArray());check(identity)
                Files.move(temp.toPath(),File(folder,"failure.box").toPath(),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING)
                File(folder,"manifest.box").delete();syncDirectory(folder)
            }
            throw error
        } finally {
            if(!committed) {staging.walkBottomUp().forEach {it.delete()};File(folder,"$build.manifest.tmp").delete()}
        }
    }
    fun failure(id:String):PlaybackFailureDiagnostic?=runCatching {
        if(RecordingIssue.VERIFICATION_PENDING in source.metadata(id).issues)return@runCatching null
        val cursor=source.openCursor(id);val meta=source.metadata(id)
        val value=JSONObject(unseal(File(directory(id),"failure.box"),"$id/failure",16384).toString(Charsets.UTF_8))
        require(value.getInt("version")==1 && value.getLong("generation")==cursor.generation && value.getString("raw_sha256")==meta.end?.contentSha256 && value.getString("decoder")==decoderIdentity)
        source.requireCurrent(cursor)
        val code=value.getString("code");require(code in setOf("unsupported_source_format","no_decodable_audio"))
        val gaps=value.getJSONArray("gaps");require(gaps.length()<=64)
        PlaybackFailureDiagnostic(code,if(code=="unsupported_source_format")"Unsupported AAC source format; retained source is preserved" else "No decodable AAC audio; retained source is preserved",
            DecodeInfo(value.getLong("samples"),value.getLong("decoded"),value.getLong("rejected"),value.getLong("resync"),value.getLong("tail"),value.getLong("unsupported"),
                (0 until gaps.length()).map {i ->val g=gaps.getJSONObject(i);AudioGap(g.getLong("start"),g.getLong("end"),g.getString("reason"))},value.getBoolean("unknown")))
    }.getOrNull()
    fun readChunk(cache:CachedPcm,index:Int):ByteArray {
        check(cache)
        val chunk=cache.chunks[index]
        val bytes=unseal(File(File(directory(cache.id),cache.build),"$index.box"),"${cache.id}/${cache.cursor.generation}/${cache.build}/$index",PCM_WINDOW_SAMPLES*2)
        if(bytes.size!=chunk.samples*2 || sha256(bytes)!=chunk.sha256) {bytes.fill(0);throw PlaybackUnavailable("Cached audio failed integrity verification")}
        check(cache);return bytes
    }
    /** No file access or store/cache/builder monitor: used by Main and buffered reads. */
    fun requireCurrent(cache:CachedPcm)=cache.source.requireCurrent()
    fun position(id:String):Long=runCatching {
        if(RecordingIssue.VERIFICATION_PENDING in source.metadata(id).issues)return@runCatching 0L
        val cursor=source.openCursor(id)
        val p=JSONObject(unseal(File(directory(id),"resume.box"),"$id/resume",1024).toString(Charsets.UTF_8))
        require(p.getLong("generation")==cursor.generation);source.requireCurrent(cursor);p.getLong("position_ms").coerceAtLeast(0)
    }.getOrDefault(0)
    fun savePosition(id:String,positionMs:Long) {
        val cursor=source.openCursor(id);val folder=directory(id)
        if(!folder.exists())return
        val temp=File(folder,"resume.tmp")
        seal(temp,"$id/resume",JSONObject().put("generation",cursor.generation).put("position_ms",positionMs.coerceAtLeast(0)).toString().toByteArray())
        source.requireCurrent(cursor)
        Files.move(temp.toPath(),File(folder,"resume.box").toPath(),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);syncDirectory(folder)
    }
    private fun seal(file:File,aad:String,bytes:ByteArray) {
        val c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.ENCRYPT_MODE,key);c.updateAAD("beeholder-pcm-v1/$aad".toByteArray())
        val encrypted=c.iv+c.doFinal(bytes)
        FileOutputStream(file).use {it.write(encrypted);it.flush();it.fd.sync()}
    }
    private fun unseal(file:File,aad:String,limit:Int):ByteArray {
        require(file.length() in 29..(limit+28L));val bytes=file.readBytes()
        val c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.DECRYPT_MODE,key,GCMParameterSpec(128,bytes,0,12));c.updateAAD("beeholder-pcm-v1/$aad".toByteArray())
        return c.doFinal(bytes,12,bytes.size-12)
    }
}
