package com.lukesteuber.beeholder.collector

import android.content.Context
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import io.github.pablocollantes.releasethebee.sink.PhoneArchive
import io.github.pablocollantes.releasethebee.service.AppStatus
import io.github.pablocollantes.releasethebee.store.CacheRedaction
import io.github.pablocollantes.releasethebee.store.SecretStore
import org.json.JSONObject
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.concurrent.Executors

/** Keeps v10 deletion side effects without importing its UI/library global. */
object LegacyDeletion {
    private val disk = Executors.newSingleThreadExecutor { Thread(it,"beeholder-legacy-delete").apply { isDaemon=true } }
    fun apply(context: Context, id: String) {
        val app = context.applicationContext
        disk.execute {
            runCatching {
                val secrets = SecretStore(app)
                val snapshots = listOfNotNull(secrets.libraryCache,secrets.legacyLibrarySnapshot,secrets.legacyLibraryDraft)
                val startedAt = snapshots.firstNotNullOfOrNull { text ->
                    val entries = JSONObject(text).optJSONArray("entries") ?: return@firstNotNullOfOrNull null
                    (0 until entries.length()).mapNotNull { entries.optJSONObject(it) }
                        .firstOrNull { it.optString("id")==id }?.optLong("started_at")
                }
                PhoneArchive(File(app.filesDir,"encrypted-legacy-audio"),AndroidOutbox.key(),AndroidOutbox::sync)
                    .deleteMatching(app.getExternalFilesDir("recordings")) { path,_ -> matches(id,startedAt,path) }
                secrets.libraryCache = secrets.libraryCache?.let { CacheRedaction.remove(it,listOf(id)) }
                secrets.removeCached(listOf(id))
            }.onFailure { AppStatus.log("Legacy recording deletion needs attention; remaining originals retained") }
        }
    }
    internal fun matches(id: String, startedAt: Long?, path: String, zone: ZoneId=ZoneId.systemDefault()): Boolean {
        val match = Regex("^(\\d{4}-\\d{2}-\\d{2})/(\\d{6})_([0-9A-Za-z-]{1,8})\\.aac$").matchEntire(path) ?: return false
        val (day,time,tag)=match.destructured
        if(id.startsWith(tag)) return true
        if(startedAt==null) return false
        val at=Instant.ofEpochMilli(startedAt).atZone(zone)
        return DateTimeFormatter.ofPattern("yyyy-MM-dd").format(at)==day && DateTimeFormatter.ofPattern("HHmmss").format(at)==time
    }
}
