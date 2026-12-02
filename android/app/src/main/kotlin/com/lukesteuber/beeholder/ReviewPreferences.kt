package com.lukesteuber.beeholder

import android.content.Context
import com.lukesteuber.beeholder.ui.BookmarkItem
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec

/** Small encrypted review preferences, fenced to the retained source generation. */
class ReviewPreferences(context: Context) {
    private val root=File(context.filesDir,"beeholder-review").apply { mkdirs() }
    data class Review(val positionMs:Long=0,val bookmarks:List<BookmarkItem> = emptyList())
    @Synchronized fun read(id:String,generation:Long):Review {
        val file=file(id)
        if(!file.exists())return Review()
        val bytes=file.readBytes();require(bytes.size in 28..32768)
        val c=Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE,AndroidOutbox.key(),GCMParameterSpec(128,bytes,0,12))
        c.updateAAD("beeholder-review-v1:$id:$generation".toByteArray())
        val value=JSONObject(c.doFinal(bytes,12,bytes.size-12).toString(Charsets.UTF_8))
        val marks=value.getJSONArray("bookmarks")
        require(marks.length()<=128)
        return Review(value.getLong("position_ms").coerceAtLeast(0),(0 until marks.length()).map { i ->
            marks.getJSONObject(i).let { BookmarkItem(it.getString("id"),it.getLong("position_ms"),it.getString("label")) }
        })
    }
    @Synchronized fun savePosition(id:String,generation:Long,position:Long) {
        write(id,generation,read(id,generation).copy(positionMs=position.coerceAtLeast(0)))
    }
    @Synchronized fun bookmark(id:String,generation:Long,position:Long) {
        val old=read(id,generation);require(old.bookmarks.size<128) {"Bookmark limit reached"}
        write(id,generation,old.copy(bookmarks=old.bookmarks+BookmarkItem(UUID.randomUUID().toString(),position.coerceAtLeast(0),"Bookmark")))
    }
    @Synchronized fun delete(id:String) { val f=file(id);if(f.exists())check(f.delete());AndroidOutbox.sync(root) }
    private fun file(id:String):File { require(UUID.fromString(id).toString()==id);return File(root,"$id.enc") }
    private fun write(id:String,generation:Long,review:Review) {
        val value=JSONObject().put("position_ms",review.positionMs).put("bookmarks",JSONArray().apply {
            review.bookmarks.forEach { put(JSONObject().put("id",it.id).put("position_ms",it.positionMs).put("label",it.label)) }
        }).toString().toByteArray()
        require(value.size<=32740)
        val c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.ENCRYPT_MODE,AndroidOutbox.key())
        c.updateAAD("beeholder-review-v1:$id:$generation".toByteArray())
        val target=file(id);val temp=File(root,"$id.tmp")
        FileOutputStream(temp).use {it.write(c.iv+c.doFinal(value));it.fd.sync()}
        Files.move(temp.toPath(),target.toPath(),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING)
        AndroidOutbox.sync(root)
    }
}
