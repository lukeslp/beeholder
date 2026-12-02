package io.github.pablocollantes.releasethebee.sink

import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject

/** Legacy plaintext copies are encrypted, fully verified and only then removed.
 * Archives retain the exact AAC bytes separately from the acknowledged delivery queue. */
class PhoneArchive(private val root:File,private val key:SecretKey,private val sync:(File)->Unit) {
    companion object {
        // App startup migration and Library deletion create different instances.
        // Their source/archive operation must still be serialized in this process.
        private val operations=Any()
        fun <T> locked(block:()->T):T=synchronized(operations,block)
        private val sourceName=Regex("\\d{4}-\\d{2}-\\d{2}/\\d{6}_[A-Za-z0-9-]{1,8}\\.aac")
    }
    private val magic="FBPA2".toByteArray()
    init {root.mkdirs()}
    fun migrate(sourceRoot:File):Int = locked {
        if(!sourceRoot.exists())return@locked 0
        var count=0
        sourceRoot.walkTopDown().filter { it.isFile && it.extension=="aac" }.forEach { source ->
            val relative=source.relativeTo(sourceRoot).invariantSeparatorsPath
            if(!relative.matches(sourceName)) return@forEach
            val id=hex(MessageDigest.getInstance("SHA-256").digest(relative.toByteArray()))
            val dest=File(root,"$id.enc")
            val size=source.length();val stamp=source.lastModified()
            val hash=digest(source)
            if(!dest.exists()) {
                val temp=File(root,"$id.tmp")
                FileOutputStream(temp).use { file ->
                    val out=DataOutputStream(file);out.write(magic);var index=0
                    fun block(bytes:ByteArray) {val sealed=encrypt(bytes,"$id/${index++}");out.writeInt(sealed.size);out.write(sealed)}
                    block(byteArrayOf(0)+JSONObject().put("path",relative).put("modified",stamp).toString().toByteArray())
                    source.inputStream().use { input ->
                        val buffer=ByteArray(1024*1024)
                        while(true) {val n=input.read(buffer);if(n<0)break;block(byteArrayOf(1)+buffer.copyOf(n))}
                    }
                    block(byteArrayOf(2)+JSONObject().put("bytes",size).put("sha256",hash).toString().toByteArray())
                    out.flush();file.fd.sync()
                }
                verify(temp,id)
                Files.move(temp.toPath(),dest.toPath(),StandardCopyOption.ATOMIC_MOVE);sync(root)
            }
            val verified=verify(dest,id)
            check(verified.getLong("bytes")==size && verified.getString("sha256")==hash)
            check(source.length()==size && source.lastModified()==stamp && digest(source)==hash)
            check(source.delete());sync(source.parentFile!!);count++
        }
        count
    }
    fun deleteMatching(sourceRoot:File?=null,matches:(String,Long)->Boolean):Int = locked {
        var count=0
        root.listFiles().orEmpty().filter {it.name.matches(Regex("[0-9a-f]{64}\\.enc"))}.forEach { file ->
            val meta=verify(file,file.name.removeSuffix(".enc"))
            if(matches(meta.getString("path"),meta.getLong("modified"))) {check(file.delete());sync(root);count++}
        }
        // Keep plaintext deletion in the same operation as archive deletion. If
        // migration wins the lock first, remove its committed archive; if deletion
        // wins, migration can no longer find a source to copy afterward.
        sourceRoot?.takeIf {it.exists()}?.walkTopDown()?.filter {it.isFile && it.extension=="aac"}?.forEach { file ->
            val path=file.relativeTo(sourceRoot).invariantSeparatorsPath
            if(path.matches(sourceName) && matches(path,file.lastModified())) {
                check(file.delete());sync(file.parentFile!!);count++
            }
        }
        count
    }
    fun verify(file:File,id:String):JSONObject {
        DataInputStream(FileInputStream(file)).use { input ->
            val header=ByteArray(magic.size);input.readFully(header);require(header.contentEquals(magic))
            var index=0;var bytes=0L;val digest=MessageDigest.getInstance("SHA-256");var meta:JSONObject?=null
            while(true) {
                val size=input.readInt();require(size in 29..1_048_640)
                val sealed=ByteArray(size);input.readFully(sealed)
                val clear=decrypt(sealed,"$id/${index++}")
                when(clear[0].toInt()) {
                    0 -> {require(meta==null && index==1);meta=JSONObject(clear.copyOfRange(1,clear.size).toString(Charsets.UTF_8))}
                    1 -> {require(meta!=null);bytes+=clear.size-1;digest.update(clear,1,clear.size-1)}
                    2 -> {
                        require(meta!=null)
                        val end=JSONObject(clear.copyOfRange(1,clear.size).toString(Charsets.UTF_8))
                        require(end.getLong("bytes")==bytes && end.getString("sha256")==hex(digest.digest()) && input.read()==-1)
                        return meta!!.put("bytes",bytes).put("sha256",end.getString("sha256"))
                    }
                    else -> error("Invalid encrypted phone archive")
                }
            }
        }
    }
    private fun digest(file:File):String {val hash=MessageDigest.getInstance("SHA-256");file.inputStream().use { input ->val buffer=ByteArray(65536);while(true){val n=input.read(buffer);if(n<0)break;hash.update(buffer,0,n)}};return hex(hash.digest())}
    private fun hex(bytes:ByteArray)=bytes.joinToString(""){"%02x".format(it)}
    private fun encrypt(bytes:ByteArray,aad:String):ByteArray {val c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.ENCRYPT_MODE,key);c.updateAAD(("freebee-archive-v2:"+aad).toByteArray());return c.iv+c.doFinal(bytes)}
    private fun decrypt(bytes:ByteArray,aad:String):ByteArray {val c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.DECRYPT_MODE,key,GCMParameterSpec(128,bytes,0,12));c.updateAAD(("freebee-archive-v2:"+aad).toByteArray());return c.doFinal(bytes,12,bytes.size-12)}
}
