package com.lukesteuber.beeholder.nativehost

import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import org.json.JSONObject
import org.json.JSONArray
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.nio.file.StandardOpenOption
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class NativeReadUnavailable(message:String):IOException(message)
class NativeReadDenied:IOException("Native read access was denied or revoked; no collector or owner fallback")
class HostSourceChanged:IOException("The Mac source changed; the previous download is unavailable")

enum class NativeAuthorityProfile(val kind:String) {
    READER("beeholder-native-reader"), REVIEWER("beeholder-native-reviewer")
}
class ReaderEnrollment internal constructor(val id:String,val serverEpoch:String,internal val token:String,
    val origin:String,val expiresAtMs:Long,val fields:Set<String>,val audio:Boolean,
    val profile:NativeAuthorityProfile=NativeAuthorityProfile.READER,val capabilities:Set<String> = emptySet()) {
    override fun toString()="Native reader enrollment (credential redacted)"
}
data class AuthorityBinding(val localEpoch:Long,val readerId:String,val readerEpoch:String,val origin:String,
    val kind:String=NativeAuthorityProfile.READER.kind)
class AuthoritySnapshot internal constructor(val binding:AuthorityBinding,val expiresAtMs:Long,val fields:Set<String>,val audio:Boolean,internal val token:String,
    val capabilities:Set<String> = emptySet()) {
    override fun toString()="Native reader authority (credential redacted)"
}
object NativeEnrollment {
    const val MAX_BYTES=16384
    fun parse(input:InputStream,allowLoopbackUsb:Boolean=false):ReaderEnrollment = try {
        decode(NativeHostJson.read(input,MAX_BYTES),allowLoopbackUsb)
    } catch(_:Exception) {
        // JSONObject/UUID type errors can include their input. Never echo a credential file.
        throw IllegalArgumentException("Invalid or oversized native reader file; no credential imported")
    }
    internal fun decode(value:JSONObject,allowLoopbackUsb:Boolean,profile:NativeAuthorityProfile=NativeAuthorityProfile.READER):ReaderEnrollment {
        val expected=setOf("version","kind","id","epoch","token","base_url","expires_at","fields","audio")+
            if(profile==NativeAuthorityProfile.REVIEWER)setOf("capabilities") else emptySet()
        require(value.keys().asSequence().toSet()==expected) {"Unexpected native reader enrollment fields"}
        require(value.integer("version")==1L && value.text("kind")==profile.kind)
        fun uuid(name:String)=value.text(name,36).also {require(UUID.fromString(it).toString()==it)}
        val id=uuid("id");val epoch=uuid("epoch");val token=value.text("token",4096)
        require(token.matches(Regex("[A-Za-z0-9._~+/=-]{32,4096}"))) {"Invalid native reader credential"}
        val origin=normalizeOrigin(value.text("base_url",2048),allowLoopbackUsb)
        val expires=(value.get("expires_at") as? Number ?: error("Invalid expiry")).toDouble()
        require(expires.isFinite() && expires>0 && expires<=4102444800.0)
        val fields=value.getJSONArray("fields");require(fields.length()<=3)
        val selected=(0 until fields.length()).map {fields.get(it) as? String ?: error("Invalid read fields")}.toSet()
        require(selected.size==fields.length() && selected.all {it in setOf("title","summary","transcript")})
        val audio=value.flag("audio");require(selected.isNotEmpty() || audio) {"Reader selection has no read authority"}
        val capabilities=if(profile==NativeAuthorityProfile.REVIEWER) {
            require(!audio) {"Reviewer enrollment cannot grant audio"}
            require(selected==setOf("title","summary","transcript")) {"Reviewer enrollment requires the complete text review profile"}
            val array=value.getJSONArray("capabilities");require(array.length() in 1..5)
            (0 until array.length()).map {array.get(it) as? String ?: error("Invalid review capability")}.toSet().also {
                require(it.size==array.length() && it.all {capability ->capability in setOf("corrections","tasks","history","context","watch")})
            }
        } else emptySet()
        return ReaderEnrollment(id,epoch,token,origin,(expires*1000).toLong(),selected,audio,profile,capabilities)
    }
    fun normalizeOrigin(raw:String,allowLoopbackUsb:Boolean=false):String {
        require(raw==raw.trim() && raw.length<=2048 && raw.none {it<' '})
        val url=raw.toHttpUrl()
        require(url.username.isEmpty() && url.password.isEmpty() && url.encodedPath=="/" && url.encodedQuery==null && url.encodedFragment==null)
        require(url.scheme=="https" || allowLoopbackUsb && url.scheme=="http" && url.host in setOf("127.0.0.1","localhost","::1")) {"Reader origin requires HTTPS or explicitly selected loopback USB"}
        return url.toString()
    }
}

/** AES-GCM+path AAD, file fsync, atomic replacement and directory fsync. No plaintext temp. */
internal class NativeHostDisk(val root:File,private val key:SecretKey,private val sync:(File)->Unit={dir ->FileChannel.open(dir.toPath(),StandardOpenOption.READ).use {it.force(true)}}) {
    init {require(!Files.isSymbolicLink(root.toPath()));check(root.isDirectory || root.mkdirs())}
    fun write(file:File,aad:String,bytes:ByteArray,limit:Int) {
        require(bytes.size<=limit && !Files.isSymbolicLink(file.toPath()))
        val c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.ENCRYPT_MODE,key);c.updateAAD("beeholder-native-v1/$aad".toByteArray())
        val temp=File(file.parentFile,"${UUID.randomUUID()}.tmp")
        try {
            FileOutputStream(temp).use {it.write(c.iv+c.doFinal(bytes));it.flush();it.fd.sync()}
            Files.move(temp.toPath(),file.toPath(),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);sync(file.parentFile!!)
        } finally {temp.delete()}
    }
    fun read(file:File,aad:String,limit:Int):ByteArray {
        require(!Files.isSymbolicLink(file.toPath()))
        val bytes=file.inputStream().use {it.readNBytes(limit+29)};require(bytes.size in 28..limit+28)
        val c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.DECRYPT_MODE,key,GCMParameterSpec(128,bytes,0,12));c.updateAAD("beeholder-native-v1/$aad".toByteArray())
        return c.doFinal(bytes,12,bytes.size-12)
    }
    fun directory(directory:File) {require(!Files.isSymbolicLink(directory.toPath()));check(directory.isDirectory || directory.mkdirs());sync(directory.parentFile!!)}
    fun sync(directory:File)=sync.invoke(directory)
}

/** Independent of collector provisioning. Local request epoch survives replacement/restart. */
class NativeAuthorityStore private constructor(root:File,key:SecretKey,private val clock:()->Long,
    syncDirectory:((File)->Unit)?,val profile:NativeAuthorityProfile) {
    constructor(root:File,key:SecretKey,clock:()->Long={System.currentTimeMillis()},syncDirectory:((File)->Unit)?=null):
        this(root,key,clock,syncDirectory,NativeAuthorityProfile.READER)
    companion object {
        /** Use a separate review-only root. Reader files cannot be decrypted/imported here. */
        fun reviewer(root:File,key:SecretKey,clock:()->Long={System.currentTimeMillis()},syncDirectory:((File)->Unit)?=null)=
            NativeAuthorityStore(root,key,clock,syncDirectory,NativeAuthorityProfile.REVIEWER)
    }
    private val disk=if(syncDirectory==null)NativeHostDisk(root,key) else NativeHostDisk(root,key,syncDirectory)
    private val authorityAad=if(profile==NativeAuthorityProfile.READER)"authority" else "authority/${profile.kind}"
    private data class Memory(val epoch:Long=0,val enrollment:ReaderEnrollment?=null,val changing:Boolean=false,val poisoned:Boolean=false)
    private val writes=Any()
    @Volatile private var memory=Memory()
    private val pending=File(root,"authority-changing")
    init {
        val file=File(root,"authority.enc")
        if(pending.exists())memory=Memory(poisoned=true)
        else if(file.exists())try {
            val value=NativeHostJson.parse(disk.read(file,authorityAad,NativeEnrollment.MAX_BYTES+1024).toString(Charsets.UTF_8))
            require(value.integer("version")==1L);val epoch=value.integer("epoch");require(epoch>0)
            val enrollment=if(value.isNull("enrollment"))null else NativeEnrollment.decode(value.getJSONObject("enrollment"),true,profile)
            memory=Memory(epoch,enrollment)
        } catch(_:Exception) {memory=Memory(poisoned=true)}
    }
    val epoch:Long get()=memory.epoch
    /** No lock, disk IO or decryption; safe for a playback permit/main-thread display check. */
    fun snapshot():AuthoritySnapshot? {
        val current=memory;readable(current)
        if(current.changing)return null
        val e=current.enrollment ?: return null
        if(e.expiresAtMs<=clock())return null
        return AuthoritySnapshot(AuthorityBinding(current.epoch,e.id,e.serverEpoch,e.origin,profile.kind),e.expiresAtMs,e.fields,e.audio,e.token,e.capabilities)
    }
    fun enroll(value:ReaderEnrollment):AuthoritySnapshot=synchronized(writes) {
        readable(memory);require(value.profile==profile) {"Enrollment belongs to a different native authority profile"}
        require(value.expiresAtMs>clock()) {"Reader enrollment has expired"}
        persist(value);requireNotNull(snapshot())
    }
    fun revoke()=synchronized(writes) {readable(memory);persist(null)}
    fun denyIfCurrent(binding:AuthorityBinding)=synchronized(writes) {
        if(!memory.poisoned && snapshot()?.binding==binding)persist(null)
    }
    fun requireCurrent(snapshot:AuthoritySnapshot)=requireCurrent(snapshot.binding)
    /** Read-only memory fence; never waits behind an encrypted write/fsync. */
    fun requireCurrent(binding:AuthorityBinding) {
        val current=memory;readable(current)
        val e=current.enrollment
        if(current.changing || e==null || e.expiresAtMs<=clock() || current.epoch!=binding.localEpoch ||
            e.id!=binding.readerId || e.serverEpoch!=binding.readerEpoch || e.origin!=binding.origin || binding.kind!=profile.kind)
            throw NativeReadUnavailable("Native read authority changed, expired or was removed")
    }
    private fun readable(current:Memory) {if(current.poisoned)throw NativeReadUnavailable("Encrypted reader authority needs recovery; no credential fallback")}
    private fun persist(next:ReaderEnrollment?) {
        val previous=memory;check(previous.epoch<Long.MAX_VALUE);val generation=previous.epoch+1
        // Fence every old permit before any file open/crypto/fsync can block.
        memory=Memory(generation,changing=true)
        try {
            // Content-free intent marker. Leave it after any uncertain commit so a
            // process restart cannot revive the preceding credential/epoch.
            require(!Files.isSymbolicLink(pending.toPath()))
            FileOutputStream(pending).use {it.fd.sync()};disk.sync(disk.root)
            val value=JSONObject().put("version",1).put("epoch",generation).put("enrollment",next?.let {e ->
                JSONObject().put("version",1).put("kind",e.profile.kind).put("id",e.id).put("epoch",e.serverEpoch).put("token",e.token)
                    .put("base_url",e.origin).put("expires_at",e.expiresAtMs/1000.0).put("fields",JSONArray(e.fields.sorted())).put("audio",e.audio)
                    .also {if(e.profile==NativeAuthorityProfile.REVIEWER)it.put("capabilities",JSONArray(e.capabilities.sorted()))}
            } ?: JSONObject.NULL)
            disk.write(File(disk.root,"authority.enc"),authorityAad,value.toString().toByteArray(),NativeEnrollment.MAX_BYTES+1024)
            check(pending.delete());disk.sync(disk.root)
            memory=Memory(generation,next)
        } catch(_:Exception) {
            memory=Memory(generation,poisoned=true)
            // A failed directory sync after unlinking the intent must not make
            // the newly written enrollment usable on an ordinary restart.
            // Keep the RAM denial even if restoring this disk fence also fails.
            runCatching {require(!Files.isSymbolicLink(pending.toPath()));FileOutputStream(pending).use {it.fd.sync()};disk.sync(disk.root)}
            throw NativeReadUnavailable("Reader authority commit failed; access remains fenced")
        }
    }
}
