package com.lukesteuber.beeholder.nativehost

import java.util.concurrent.atomic.AtomicLong

/** In-memory text/catalogue only. Committed encrypted audio survives restart separately.
 * Entry/network/disk methods run on IO; displayEpoch is a memory-only UI fence.
 * Network calls never hold the presentation lock or authority lock. */
data class NativeLibraryEntry(val recording:HostRecording,val ready:HostAudioReady?=null,
    val progress:HostDownloadProgress?=null,val transcript:List<HostTranscriptSegment> = emptyList(),
    val nextTranscript:Long?=null,val detailLoaded:Boolean=false,val downloading:Boolean=false)

class NativeLibrary(val authority:NativeAuthorityStore,val audio:EncryptedHostAudioStore,
    private val client:HostReaderClient=HostReaderClient(authority,audio)) {
    private val lock=Any()
    private val rows=linkedMapOf<String,NativeLibraryEntry>()
    private var catalogueTicket=0L
    private val downloads=mutableMapOf<String,Long>()
    private val sourceDisplayEpoch=AtomicLong()
    val displayEpoch:Long get()=sourceDisplayEpoch.get()
    init { restoreDownloads() }
    fun restoreDownloads() {
        val saved=audio.completed()
        synchronized(lock) { saved.forEach {ready ->
            val m=ready.manifest;val r=m.source
            authority.requireCurrent(r.binding)
            rows.putIfAbsent(r.recordingId,NativeLibraryEntry(HostRecording(r.binding,r.recordingId,r.revision,r.sourceRevision,
                null,m.durationMs/1000.0,"downloaded",true,null,null,null,null),ready))
        } }
    }
    fun entries():List<NativeLibraryEntry> = synchronized(lock) {
        val current=authority.snapshot()?.binding
        rows.values.filter {it.recording.binding==current}.toList()
    }
    fun entry(id:String):NativeLibraryEntry?=entries().firstOrNull {it.recording.id==id}
    /** A successful separate reviewer edit proves this old HOST representation stale. */
    fun observedCurrentRevision(id:String,revision:String) {
        require(validHash(revision))
        val old=entry(id)?.recording ?: return
        if(old.revision!=revision)drop(old)
    }
    fun enroll(enrollment:ReaderEnrollment) {
        authority.enroll(enrollment)
        synchronized(lock) {sourceDisplayEpoch.incrementAndGet();catalogueTicket++;rows.clear();downloads.clear()}
    }
    fun removeAccess() {
        // Durable epoch changes before text disappears. Failure remains fenced by the authority.
        try {authority.revoke()} finally {synchronized(lock) {sourceDisplayEpoch.incrementAndGet();catalogueTicket++;rows.clear();downloads.clear()}}
    }
    fun refresh() {
        val binding=authority.snapshot()?.binding ?: throw NativeReadUnavailable("Native read enrollment required")
        val ticket=synchronized(lock) {++catalogueTicket}
        val collected=linkedMapOf<String,HostRecording>();val seen=mutableSetOf<String>()
        var cursor:String?=null
        do {
            val page=client.catalogue(cursor,25)
            require(page.binding==binding && page.recordings.size<=25)
            page.recordings.forEach {row ->require(collected.put(row.id,row)==null && collected.size<=100) {"Invalid or oversized selected catalogue"}}
            cursor=page.nextCursor
            if(cursor!=null)require(seen.add(cursor) && seen.size<5) {"Repeated or oversized catalogue cursor"}
        } while(cursor!=null)
        authority.requireCurrent(binding)
        synchronized(lock) {
            authority.requireCurrent(binding)
            if(ticket!=catalogueTicket)return
            // A partial/stale list never invalidates recordings missing from just that page.
            val removed=rows.values.filter {old ->old.recording.binding==binding && collected[old.recording.id]?.let {
                it.revision==old.recording.revision && it.sourceRevision==old.recording.sourceRevision
            }!=true}.map {it.recording.id}
            val audioGone=rows.values.filter {old ->collected[old.recording.id]?.audioAvailable==false &&
                (old.ready!=null || old.progress!=null || old.downloading)}.map {it.recording.id}
            if(removed.isNotEmpty() || audioGone.isNotEmpty())sourceDisplayEpoch.incrementAndGet()
            removed.forEach {rows.remove(it)}
            audioGone.forEach {id ->rows[id]?.let {rows[id]=it.copy(ready=null,progress=null,downloading=false)};downloads[id]=(downloads[id] ?: 0L)+1}
            // All known-denied presentation is gone before the first disk commit.
            (removed+audioGone).distinct().forEach {id ->
                audio.invalidateRecording(binding,id)
            }
            val next=linkedMapOf<String,NativeLibraryEntry>()
            collected.forEach {(id,row) ->
                val old=rows[id]?.takeIf {it.recording.binding==binding && it.recording.revision==row.revision && it.recording.sourceRevision==row.sourceRevision}
                audio.observeRevision(binding,id,row.revision)
                val fresh=if(old?.detailLoaded==true)row.copy(summary=old.recording.summary,
                    transcriptSegments=old.recording.transcriptSegments,transcriptLanguage=old.recording.transcriptLanguage) else row
                next[id]=old?.copy(recording=fresh,ready=old.ready.takeIf {row.audioAvailable},progress=old.progress.takeIf {row.audioAvailable},
                    downloading=old.downloading && row.audioAvailable) ?: NativeLibraryEntry(row)
            }
            rows.clear();rows.putAll(next)
        }
    }
    private fun current(expected:HostRecording):NativeLibraryEntry {
        authority.requireCurrent(expected.binding)
        return synchronized(lock) {rows[expected.id]?.takeIf {it.recording.binding==expected.binding && it.recording.revision==expected.revision}
            ?: throw HostSourceChanged()}
    }
    private fun update(expected:HostRecording,change:(NativeLibraryEntry)->NativeLibraryEntry) {
        synchronized(lock) {val value=current(expected);rows[expected.id]=change(value)}
    }
    fun open(id:String) {
        val expected=entry(id)?.recording ?: throw HostSourceChanged()
        try {
            val detail=client.detail(id,expected.revision)
            require(detail.sourceRevision==expected.sourceRevision)
            update(expected) {it.copy(recording=detail,detailLoaded=true)}
            if("transcript" in (authority.snapshot()?.fields ?: emptySet()) && entry(id)?.transcript?.isEmpty()==true)loadTranscript(id,true)
        } catch(error:HostSourceChanged) {drop(expected);throw error}
    }
    fun loadTranscript(id:String,first:Boolean=false) {
        val selected=entry(id) ?: throw HostSourceChanged();val expected=selected.recording
        val offset=if(first)0 else selected.nextTranscript ?: return
        try {
            val page=client.transcript(id,expected.revision,offset,100)
            require(page.binding==expected.binding && page.sourceRevision==expected.sourceRevision)
            update(expected) {old ->
                // Duplicate/delayed next-page responses cannot append twice or replace a newer page.
                if(!first && old.nextTranscript!=offset)return@update old
                if(first && old.transcript.isNotEmpty())return@update old
                val combined=if(first)page.segments else old.transcript+page.segments
                require(combined.size<=10000 && combined.sumOf {it.text.length.toLong()}<=2*1024*1024) {"Transcript view limit reached"}
                old.copy(transcript=combined,nextTranscript=page.nextCursor)
            }
        } catch(error:HostSourceChanged) {drop(expected);throw error}
    }
    fun download(id:String,changed:()->Unit={}) {
        val expected=entry(id)?.recording ?: throw HostSourceChanged()
        require(expected.audioAvailable)
        val ticket=synchronized(lock) {
            require(current(expected).downloading.not())
            (downloads[id] ?: 0L).plus(1).also {downloads[id]=it}
        }
        fun publish(change:(NativeLibraryEntry)->NativeLibraryEntry) {
            synchronized(lock) {if(downloads[id]!=ticket)throw NativeReadUnavailable("Download was interrupted; explicit retry remains available");update(expected,change)}
        }
        publish {require(!it.downloading);it.copy(downloading=true)};changed()
        try {
            val manifest=client.audioManifest(id,expected.revision)
            if(manifest.source.sourceRevision!=expected.sourceRevision)throw HostSourceChanged()
            current(expected)
            if(entry(id)?.ready!=null) {
                // The button is explicitly Repair for a committed copy. Fetch
                // its current descriptor first, then replace only that derivation.
                sourceDisplayEpoch.incrementAndGet()
                publish {it.copy(ready=null,progress=null)};changed()
                audio.discardPartial(manifest.source)
            }
            // This explicit Download/Repair action may discard a corrupt derivation only.
            runCatching {audio.progress(manifest.source)}.onFailure {audio.discardPartial(manifest.source)}
            client.downloadAudio(manifest) {progress ->publish {it.copy(progress=progress)};changed()}
            val ready=requireNotNull(audio.ready(manifest.source))
            publish {it.copy(ready=ready,downloading=false)};changed()
        } catch(error:HostSourceChanged) {drop(expected);throw error}
        finally {runCatching {publish {it.copy(downloading=false)}};changed()}
    }
    fun removeCopy(id:String) {
        val selected=entry(id) ?: throw HostSourceChanged()
        val source=selected.ready?.manifest?.source ?: selected.progress?.source ?: return
        synchronized(lock) {downloads[id]=(downloads[id] ?: 0L)+1}
        sourceDisplayEpoch.incrementAndGet()
        update(selected.recording) {it.copy(ready=null,progress=null,downloading=false)}
        audio.discardPartial(source)
    }
    private fun drop(row:HostRecording) {
        synchronized(lock) {if(rows[row.id]?.recording?.let {it.binding==row.binding && it.revision==row.revision}==true) {
            sourceDisplayEpoch.incrementAndGet();rows.remove(row.id)
        }}
        audio.invalidateRecording(row.binding,row.id)
    }
}
