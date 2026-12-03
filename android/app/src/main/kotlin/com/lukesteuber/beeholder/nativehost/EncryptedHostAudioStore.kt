package com.lukesteuber.beeholder.nativehost

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicLong
import javax.crypto.SecretKey

data class HostAudioReady(val manifest:HostAudioManifest,val wavSha256:String)
fun interface HostAudioPermit { fun requireCurrent() }
interface HostAudioReader:AutoCloseable {
    val byteLength:Long
    /** Captured memory-only authority/source fence. No file stat, decryption or IO-held lock. */
    val permit:HostAudioPermit
    fun readAt(position:Long,buffer:ByteArray,offset:Int,length:Int):Int
}

/** Derived HOST WAV only. This directory never contains phone capture or transport receipts. */
class EncryptedHostAudioStore(root:File,key:SecretKey,private val authority:NativeAuthorityStore,
    val maxRecordingBytes:Long=1024L*1024*1024,private val maxCacheBytes:Long=2L*1024*1024*1024,
    private val reserveFreeBytes:Long=64L*1024*1024,private val availableBytes:()->Long={root.usableSpace},syncDirectory:((File)->Unit)?=null) {
    companion object {const val CHUNK_BYTES=256*1024;private const val MANIFEST_LIMIT=1024*1024;private const val MAX_SOURCES=4096}
    private data class Chunk(val offset:Long,val size:Int,val hash:String)
    private data class Saved(val manifest:HostAudioManifest,val chunks:List<Chunk>,val complete:Boolean,val wavHash:String?) {
        val bytes get()=chunks.sumOf {it.size.toLong()}
    }
    private val disk=if(syncDirectory==null)NativeHostDisk(root,key) else NativeHostDisk(root,key,syncDirectory)
    private val metadataLock=Any()
    private val builders=ConcurrentHashMap<String,Any>()
    private val generations=ConcurrentHashMap<String,AtomicLong>()
    private val invalid=ConcurrentHashMap.newKeySet<String>()
    private val durableInvalid=ConcurrentHashMap.newKeySet<String>()
    private val known=ConcurrentHashMap<String,HostSourceRef>()
    private val invalidRoot=File(root,"invalid").also {disk.directory(it)}
    private var storedBytes=measureStoredBytes()
    init {
        require(maxRecordingBytes in 44..(0xffff_ff00L) && maxCacheBytes>=maxRecordingBytes && reserveFreeBytes>=0)
        val folders=root.listFiles().orEmpty().filter {it.isDirectory && it.name.matches(Regex("[0-9a-f]{64}"))}
        require(folders.size<=MAX_SOURCES)
        // Marker existence is loaded once on IO. Corrupt markers remain a denial.
        invalidRoot.listFiles().orEmpty().filter {it.name.endsWith(".enc") && validHash(it.name.removeSuffix(".enc"))}.forEach {invalid.add(it.name.removeSuffix(".enc"))}
        folders.forEach {folder ->
            // An unreadable derived manifest is retained for explicit repair, never published.
            runCatching {decode(disk.read(File(folder,"manifest.enc"),"${folder.name}/manifest",MANIFEST_LIMIT))}
                .getOrNull()?.manifest?.source?.let {ref ->if(cacheKey(ref)==folder.name)known[folder.name]=ref}
        }
    }
    private fun measureStoredBytes():Long {
        var total=0L
        disk.root.listFiles().orEmpty().forEach {child ->
            require(!java.nio.file.Files.isSymbolicLink(child.toPath())) {"Unexpected host cache link"}
            if(child.isFile)total+=child.length() else child.listFiles().orEmpty().forEach {file ->
                require(file.isFile && !java.nio.file.Files.isSymbolicLink(file.toPath())) {"Unexpected host cache layout"};total+=file.length()
            }
        }
        return total
    }
    private fun key(ref:HostSourceRef)=cacheKey(ref)
    private fun directory(ref:HostSourceRef)=File(disk.root,key(ref))
    private fun epoch(ref:HostSourceRef)=generations.getOrPut(key(ref)){AtomicLong()}.get()
    private fun checkMemory(ref:HostSourceRef,expected:Long?=null,sourceKey:String=key(ref)) {
        authority.requireCurrent(ref.binding)
        if(sourceKey in invalid)throw HostSourceChanged()
        if(expected!=null && (generations[sourceKey]?.get() ?: 0L)!=expected)throw NativeReadUnavailable("Host cache operation was interrupted; same-source retry remains available")
    }
    private fun check(ref:HostSourceRef,expected:Long?=null) {
        checkMemory(ref,expected)
        val key=key(ref)
        if(File(invalidRoot,"$key.enc").exists()) {invalid.add(key);throw HostSourceChanged()}
    }
    fun observeRevision(binding:AuthorityBinding,recordingId:String,revision:String) {
        authority.requireCurrent(binding)
        known.values.filter {it.binding==binding && it.recordingId==recordingId && it.revision!=revision}.forEach {invalidate(it)}
    }
    fun observeAudioSource(ref:HostSourceRef) {
        check(ref)
        known.values.filter {it.binding==ref.binding && it.recordingId==ref.recordingId && it!=ref}.forEach {invalidate(it)}
        require(known.size<MAX_SOURCES || known.containsKey(key(ref))) {"Host source cache index is full"}
        known[key(ref)]=ref
    }
    fun invalidateRecording(binding:AuthorityBinding,recordingId:String) {
        known.values.filter {it.binding==binding && it.recordingId==recordingId}.forEach {invalidate(it)}
    }
    fun invalidate(ref:HostSourceRef) {
        val key=key(ref)
        if(!invalid.add(key) && key in durableInvalid)return
        generations.getOrPut(key){AtomicLong()}.incrementAndGet()
        synchronized(metadataLock) {
            val marker=File(invalidRoot,"$key.enc")
            writeCounted(marker,"$key/invalid",JSONObject().put("version",1).put("invalid",true).toString().toByteArray(),1024)
            deleteDirectory(directory(ref));disk.sync(disk.root)
            durableInvalid.add(key);known.remove(key)
        }
    }
    /** Explicit owner retry can discard corrupt/incomplete cache without changing source identity. */
    fun discardPartial(ref:HostSourceRef) {
        check(ref);generations.getOrPut(key(ref)){AtomicLong()}.incrementAndGet()
        synchronized(metadataLock) {
            deleteDirectory(directory(ref));disk.sync(disk.root)
        }
    }
    /** Discover only committed current-authority descriptors after process restart.
     * Chunk authentication remains incremental on read; this never fetches or decodes audio. */
    fun completed():List<HostAudioReady> {
        val snapshot=authority.snapshot() ?: return emptyList()
        val candidates=known.values.filter {it.binding==snapshot.binding}.sortedBy {it.recordingId}
        require(candidates.size<=MAX_SOURCES)
        val result=candidates.mapNotNull {ref ->runCatching {ready(ref)}.getOrNull()}
        authority.requireCurrent(snapshot);return result
    }
    fun ready(ref:HostSourceRef):HostAudioReady? {
        check(ref)
        val saved=load(ref) ?: return null
        return if(saved.complete)HostAudioReady(saved.manifest,requireNotNull(saved.wavHash)) else null
    }
    fun progress(ref:HostSourceRef):HostDownloadProgress? {
        check(ref);val saved=load(ref) ?: return null
        return HostDownloadProgress(ref,saved.bytes,saved.complete,saved.wavHash)
    }
    private fun load(ref:HostSourceRef):Saved? {
        val file=File(directory(ref),"manifest.enc");if(!file.exists())return null
        check(ref)
        val saved=try {decode(disk.read(file,"${key(ref)}/manifest",MANIFEST_LIMIT))} catch(_:Exception) {throw NativeReadUnavailable("Encrypted host cache needs explicit repair")}
        require(saved.manifest.source==ref) {"Cached host source identity differs"}
        saved.chunks.forEachIndexed {index,chunk ->
            val path=File(directory(ref),"$index.enc")
            if(!path.isFile || path.length()!=chunk.size+28L)throw NativeReadUnavailable("Encrypted host audio chunk is missing or changed")
        }
        check(ref);return saved
    }
    /** Caller supplies authenticated bounded ranges; only encrypted full chunks become resumable. */
    fun download(manifest:HostAudioManifest,fetch:(Long,Int)->ByteArray,progress:(HostDownloadProgress)->Unit={}):HostDownloadProgress {
        val ref=manifest.source;require(ref.byteLength in 44..maxRecordingBytes && manifest.sampleRate==16000 && manifest.channels==1 && manifest.totalSamples>0 && ref.byteLength==44+manifest.totalSamples*2 && manifest.durationMs==manifest.totalSamples*1000/16000)
        observeAudioSource(ref)
        return synchronized(builders.getOrPut(key(ref)){Any()}) {
            check(ref);val generation=epoch(ref)
            val saved=load(ref)
            if(saved!=null)require(saved.manifest==manifest) {"Download manifest changed"}
            val chunks=(saved?.chunks ?: emptyList()).toMutableList()
            val digest=MessageDigest.getInstance("SHA-256");var header=ByteArray(0)
            for(index in chunks.indices) {
                val bytes=readChunk(ref,chunks,index,generation)
                try {digest.update(bytes);if(index==0)header=bytes.copyOfRange(0,minOf(44,bytes.size))} finally {bytes.fill(0)}
            }
            var offset=chunks.sumOf {it.size.toLong()}
            if(saved?.complete==true) {
                require(hex(digest.digest())==saved.wavHash && (manifest.expectedWavSha256==null || saved.wavHash==manifest.expectedWavSha256));verifyWav(header,manifest)
                check(ref,generation)
                return@synchronized HostDownloadProgress(ref,offset,true,saved.wavHash)
            }
            capacity(ref.byteLength-offset)
            while(offset<ref.byteLength) {
                check(ref,generation);capacity(ref.byteLength-offset)
                val count=minOf(CHUNK_BYTES.toLong(),ref.byteLength-offset).toInt()
                val bytes=fetch(offset,count)
                try {
                    require(bytes.size==count) {"Host range size differs"};check(ref,generation)
                    if(offset==0L) {header=bytes.copyOfRange(0,minOf(44,bytes.size));verifyWav(header,manifest)}
                    val chunk=Chunk(offset,count,sha256(bytes))
                    synchronized(metadataLock) {
                        check(ref,generation);capacity(ref.byteLength-offset)
                        val folder=directory(ref);disk.directory(folder)
                        writeCounted(File(folder,"${chunks.size}.enc"),"${key(ref)}/chunk/${chunks.size}",bytes,CHUNK_BYTES)
                        chunks+=chunk
                        writeManifest(Saved(manifest,chunks.toList(),false,null))
                    }
                    digest.update(bytes);offset+=count
                    check(ref,generation);progress(HostDownloadProgress(ref,offset,false))
                } finally {bytes.fill(0)}
            }
            verifyWav(header,manifest);val hash=hex(digest.digest())
            require(manifest.expectedWavSha256==null || hash==manifest.expectedWavSha256) {"Host WAV payload digest differs"}
            synchronized(metadataLock) {check(ref,generation);writeManifest(Saved(manifest,chunks.toList(),true,hash))}
            check(ref,generation)
            HostDownloadProgress(ref,offset,true,hash).also(progress)
        }
    }
    fun openReader(ref:HostSourceRef):HostAudioReader {
        check(ref);val generation=epoch(ref)
        val saved=load(ref) ?: throw NativeReadUnavailable("Host audio has not been downloaded")
        require(saved.complete) {"Host audio download is incomplete"};check(ref,generation)
        val permitKey=key(ref)
        return object:HostAudioReader {
            override val byteLength=ref.byteLength
            override val permit=HostAudioPermit {checkMemory(ref,generation,permitKey)}
            private var loaded=-1;private var bytes=ByteArray(0);private var closed=false
            @Synchronized override fun readAt(position:Long,buffer:ByteArray,offset:Int,length:Int):Int {
                check(!closed);require(position>=0 && offset>=0 && length>=0 && offset<=buffer.size-length)
                this@EncryptedHostAudioStore.check(ref,generation)
                if(length==0)return 0
                if(position>=byteLength)return -1
                var copied=0;var current=position
                while(copied<length && current<byteLength) {
                    this@EncryptedHostAudioStore.check(ref,generation)
                    val index=(current/CHUNK_BYTES).toInt()
                    if(loaded!=index) {bytes.fill(0);bytes=readChunk(ref,saved.chunks,index,generation);loaded=index}
                    val within=(current-saved.chunks[index].offset).toInt();val n=minOf(length-copied,bytes.size-within)
                    bytes.copyInto(buffer,offset+copied,within,within+n);copied+=n;current+=n
                }
                this@EncryptedHostAudioStore.check(ref,generation);return copied
            }
            @Synchronized override fun close() {closed=true;bytes.fill(0);bytes=ByteArray(0)}
        }
    }
    private fun readChunk(ref:HostSourceRef,chunks:List<Chunk>,index:Int,generation:Long):ByteArray {
        check(ref,generation)
        val chunk=chunks[index]
        val bytes=try {disk.read(File(directory(ref),"$index.enc"),"${key(ref)}/chunk/$index",CHUNK_BYTES)} catch(_:Exception) {throw NativeReadUnavailable("Encrypted host audio failed authentication")}
        if(bytes.size!=chunk.size || sha256(bytes)!=chunk.hash) {bytes.fill(0);throw NativeReadUnavailable("Encrypted host audio failed integrity verification")}
        check(ref,generation);return bytes
    }
    private fun capacity(remaining:Long) {
        val overhead=1024*1024L+(remaining/CHUNK_BYTES+1)*28
        if(remaining<0 || remaining>maxRecordingBytes || availableBytes()<remaining+reserveFreeBytes+overhead || synchronized(metadataLock){storedBytes+remaining+overhead>maxCacheBytes})
            throw NativeReadUnavailable("Host download deferred: free space is reserved for phone capture")
    }
    private fun writeCounted(file:File,aad:String,bytes:ByteArray,limit:Int) {
        val before=if(file.exists())file.length() else 0
        try {disk.write(file,aad,bytes,limit)} finally {storedBytes+=(if(file.exists())file.length() else 0)-before}
    }
    private fun deleteDirectory(folder:File) {
        if(java.nio.file.Files.isSymbolicLink(folder.toPath())) {check(folder.delete());return}
        folder.listFiles().orEmpty().forEach {file ->
            require(!file.isDirectory || java.nio.file.Files.isSymbolicLink(file.toPath())) {"Unexpected host cache directory"}
            val bytes=if(file.isFile)file.length() else 0
            if(!file.delete())throw IOException("Host cache deletion needs recovery")
            storedBytes-=bytes
        }
        if(folder.exists() && !folder.delete())throw IOException("Host cache deletion needs recovery")
    }
    private fun writeManifest(saved:Saved) {
        val ref=saved.manifest.source
        writeCounted(File(directory(ref),"manifest.enc"),"${key(ref)}/manifest",encode(saved).toString().toByteArray(),MANIFEST_LIMIT)
    }
    private fun verifyWav(bytes:ByteArray,manifest:HostAudioManifest) {
        require(bytes.size==44) {"Host WAV header is incomplete"}
        val header=ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        fun text(at:Int,count:Int)=String(bytes,at,count,Charsets.US_ASCII)
        require(text(0,4)=="RIFF" && header.getInt(4).toLong() and 0xffffffffL==manifest.source.byteLength-8 && text(8,8)=="WAVEfmt " && header.getInt(16)==16 && header.getShort(20).toInt()==1 && header.getShort(22).toInt()==1 && header.getInt(24)==16000 && header.getInt(28)==32000 && header.getShort(32).toInt()==2 && header.getShort(34).toInt()==16 && text(36,4)=="data" && header.getInt(40).toLong() and 0xffffffffL==manifest.totalSamples*2) {"Host WAV differs from its source manifest"}
    }
    private fun encode(saved:Saved):JSONObject {
        val m=saved.manifest;val r=m.source;val d=m.diagnostics
        return JSONObject().put("version",1).put("source",sourceJson(r)).put("samples",m.totalSamples).put("duration_ms",m.durationMs).put("download_path",m.downloadPath)
            .put("unknown",d.unknownLoss).put("resync",d.resyncBytes).put("tail",d.partialTailBytes).put("rejected",d.rejectedPackets).put("truncated",d.gapDetailsTruncated)
            .put("gaps",JSONArray().apply {d.gaps.forEach {put(JSONObject().put("start",it.startSeconds).put("end",it.endSeconds).put("reason",it.reason))}})
            .put("expected_wav_sha256",m.expectedWavSha256 ?: JSONObject.NULL).put("complete",saved.complete).put("wav_sha256",saved.wavHash ?: JSONObject.NULL)
            .put("chunks",JSONArray().apply {saved.chunks.forEach {put(JSONObject().put("offset",it.offset).put("size",it.size).put("sha256",it.hash))}})
    }
    private fun decode(bytes:ByteArray):Saved {
        val v=NativeHostJson.parse(bytes.toString(Charsets.UTF_8));require(v.integer("version")==1L)
        val s=v.getJSONObject("source");val binding=AuthorityBinding(s.integer("local_epoch"),s.text("reader_id",36),s.text("reader_epoch",36),s.text("origin",2048))
        val ref=HostSourceRef(binding,s.text("recording_id",64),s.text("revision",64),s.text("source_revision",64),s.text("audio_source",64),s.text("etag",66),s.integer("bytes"),s.text("raw_sha256",64),s.text("decoder",512))
        require(listOf(ref.revision,ref.sourceRevision,ref.audioSource,ref.rawSourceSha256).all(::validHash) && ref.byteLength in 44..maxRecordingBytes)
        val gaps=v.getJSONArray("gaps");require(gaps.length()<=4096)
        val diagnostics=HostAudioDiagnostics(v.flag("unknown"),v.integer("resync"),v.integer("tail"),v.integer("rejected"),(0 until gaps.length()).map {i ->val g=gaps.getJSONObject(i);HostAudioGap(g.getDouble("start"),g.getDouble("end"),g.text("reason",128))},v.flag("truncated"))
        val samples=v.integer("samples");val duration=v.integer("duration_ms");require(samples>0 && 44+samples*2==ref.byteLength && duration==samples*1000/16000)
        val expected=v.optionalText("expected_wav_sha256",64)?.also {require(validHash(it))}
        val manifest=HostAudioManifest(ref,16000,1,samples,duration,diagnostics,v.text("download_path",2048),expected)
        val array=v.getJSONArray("chunks");require(array.length()<=maxRecordingBytes/CHUNK_BYTES+1)
        var offset=0L
        val chunks=(0 until array.length()).map {i ->val c=array.getJSONObject(i);val start=c.integer("offset");val size=c.integer("size");val hash=c.text("sha256",64)
            require(start==offset && size in 1..CHUNK_BYTES.toLong() && validHash(hash));offset+=size
            require(offset<=ref.byteLength && (offset==ref.byteLength || size==CHUNK_BYTES.toLong()));Chunk(start,size.toInt(),hash)}
        val complete=v.flag("complete");val wav=v.optionalText("wav_sha256",64)
        require(!complete || offset==ref.byteLength && wav!=null && validHash(wav))
        require(complete || wav==null)
        return Saved(manifest,chunks,complete,wav)
    }
    private fun sourceJson(r:HostSourceRef)=JSONObject().put("local_epoch",r.binding.localEpoch).put("reader_id",r.binding.readerId).put("reader_epoch",r.binding.readerEpoch).put("origin",r.binding.origin)
        .put("recording_id",r.recordingId).put("revision",r.revision).put("source_revision",r.sourceRevision).put("audio_source",r.audioSource).put("etag",r.etag).put("bytes",r.byteLength).put("raw_sha256",r.rawSourceSha256).put("decoder",r.decoderVersion)
    private fun cacheKey(ref:HostSourceRef)=sha256(sourceJson(ref).toString().toByteArray())
    private fun sha256(bytes:ByteArray)=hex(MessageDigest.getInstance("SHA-256").digest(bytes))
    private fun hex(bytes:ByteArray)=bytes.joinToString(""){"%02x".format(it)}
}
