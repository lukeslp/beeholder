package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicLong

/** Current presentation cache. Drafts are kept independently and never overwritten by reads. */
data class NativeReviewEntry(val recording:HostRecording,val detailLoaded:Boolean=false,
    val transcript:List<HostTranscriptSegment> = emptyList(),val nextTranscript:Long?=null,val transcriptLoaded:Boolean=false,
    val tasks:List<ReviewTask> = emptyList(),val nextTasks:Long?=null,val tasksLoaded:Boolean=false,
    val history:List<ReviewHistoryEntry> = emptyList(),val nextHistory:Long?=null,val historyLoaded:Boolean=false,
    val historyVersion:ReviewHistoryVersion?=null,val episodes:ReviewEpisodeDocument?=null,
    val contexts:List<ReviewContextAttachment> = emptyList(),val nextContexts:Long?=null,val contextsLoaded:Boolean=false,
    val contextPreview:ReviewContextPreview?=null,val evidencePreview:ReviewEvidencePreview?=null,val watchPreview:ReviewWatchPreview?=null) {
    val source get()=ReviewSource(recording.binding,recording.id,recording.revision,recording.sourceRevision)
}

/** All entry/network/disk methods run on IO. entries/displayEpoch/current are memory-only.
 * No network or durable write holds the presentation lock. */
class NativeReviewRepository(val authority:NativeAuthorityStore,val local:ReviewLocalStore,
    private val client:ReviewClient=ReviewClient(authority),
    private val onSourceChanged:(old:ReviewSource,new:ReviewSource?)->Unit={_,_->}) {
    private val lock=Any()
    private val rows=linkedMapOf<String,NativeReviewEntry>()
    private var catalogueTicket=0L
    private val previews=mutableMapOf<String,Long>()
    private val denied=mutableSetOf<Pair<AuthorityBinding,String>>()
    private val uncertain=mutableSetOf<Pair<AuthorityBinding,String>>()
    private val mutations=ConcurrentHashMap<String,String>()
    private val display=AtomicLong()
    val displayEpoch:Long get()=display.get()
    init {require(authority.profile==NativeAuthorityProfile.REVIEWER)}
    fun entries():List<NativeReviewEntry> = synchronized(lock) {
        val binding=authority.snapshot()?.binding
        rows.values.filter {it.recording.binding==binding && (it.recording.binding to it.recording.id) !in denied && (it.recording.binding to it.recording.id) !in uncertain}.toList()
    }
    fun entry(id:String)=entries().firstOrNull {it.recording.id==id}
    fun requireCurrent(source:ReviewSource) {
        authority.requireCurrent(source.binding)
        synchronized(lock) {requireCurrentLocked(source)}
    }
    private fun requireCurrentLocked(source:ReviewSource):NativeReviewEntry {
        authority.requireCurrent(source.binding)
        return rows[source.recordingId]?.takeIf {it.source==source && (source.binding to source.recordingId) !in denied && (source.binding to source.recordingId) !in uncertain}
            ?: throw ReviewSourceUnavailable()
    }
    private fun update(source:ReviewSource,change:(NativeReviewEntry)->NativeReviewEntry) {
        synchronized(lock) {rows[source.recordingId]=change(requireCurrentLocked(source))}
    }
    private fun clearMemory()=synchronized(lock) {display.incrementAndGet();catalogueTicket++;rows.clear();previews.clear();denied.clear();uncertain.clear()}
    fun enroll(enrollment:ReaderEnrollment) {
        clearMemory();authority.enroll(enrollment);local.clearReviewData()
    }
    fun removeAccess() {
        clearMemory()
        try {authority.revoke()} finally {local.clearReviewData()}
    }
    fun refresh() {
        val s=authority.snapshot() ?: throw NativeReadUnavailable("Native reviewer enrollment required")
        // A crash after SENT cannot turn into permission to issue a new UUID.
        val pending=local.receipts().filter {it.outcome in setOf(ReviewOutcome.SENT,ReviewOutcome.UNCERTAIN)}
        val ticket=synchronized(lock) {
            pending.forEach {uncertain.add(it.source.binding to it.source.recordingId)}
            ++catalogueTicket
        }
        val collected=linkedMapOf<String,HostRecording>();val cursors=mutableSetOf<String>();var cursor:String?=null
        do {
            val page=client.catalogue(cursor,25);require(page.binding==s.binding)
            page.recordings.forEach {require(collected.put(it.id,it)==null && collected.size<=100)}
            cursor=page.nextCursor;if(cursor!=null)require(cursors.add(cursor) && cursors.size<5)
        } while(cursor!=null)
        val removed=mutableListOf<ReviewSource>()
        synchronized(lock) {
            authority.requireCurrent(s);if(ticket!=catalogueTicket)return
            rows.values.filter {old ->collected[old.recording.id]?.let {it.binding==old.recording.binding && it.revision==old.recording.revision && it.sourceRevision==old.recording.sourceRevision}!=true}
                .forEach {removed.add(it.source)}
            if(removed.isNotEmpty())display.incrementAndGet()
            val next=linkedMapOf<String,NativeReviewEntry>()
            collected.forEach {(id,row) ->if((s.binding to id) !in denied && (s.binding to id) !in uncertain) {
                val previous=rows[id]?.takeIf {it.source==ReviewSource(row.binding,id,row.revision,row.sourceRevision)}
                next[id]=previous?.copy(recording=if(previous.detailLoaded)row.copy(summary=previous.recording.summary,transcriptSegments=previous.recording.transcriptSegments,transcriptLanguage=previous.recording.transcriptLanguage) else row) ?: NativeReviewEntry(row)
            }}
            rows.clear();rows.putAll(next)
        }
        removed.forEach {onSourceChanged(it,null)}
    }
    private fun drop(source:ReviewSource,deny:Boolean=false,pending:Boolean=false) {
        var changed=false
        synchronized(lock) {
            if(deny)denied.add(source.binding to source.recordingId)
            if(pending)uncertain.add(source.binding to source.recordingId)
            if(rows[source.recordingId]?.source==source) {rows.remove(source.recordingId);changed=true}
            catalogueTicket++;display.incrementAndGet()
            previews.keys.filter {it.startsWith(source.recordingId+"/")}.forEach {previews[it]=(previews[it] ?: 0L)+1}
        }
        if(changed)onSourceChanged(source,null)
    }
    private fun <T> read(source:ReviewSource,action:()->T):T {
        requireCurrent(source)
        try {return action().also {requireCurrent(source)}}
        catch(e:ReviewSourceUnavailable) {drop(source,true);throw e}
        catch(e:ReviewConflict) {drop(source);throw e}
        catch(e:ReviewMutationUncertain) {drop(source,pending=true);throw e}
        catch(e:NativeReadDenied) {clearMemory();throw e}
    }
    fun open(id:String) {
        val expected=entry(id)?.source ?: throw ReviewSourceUnavailable()
        read(expected) {
            val detail=client.detail(id,expected.revision);require(detail.sourceRevision==expected.sourceRevision)
            update(expected) {it.copy(recording=detail,detailLoaded=true)}
        }
    }
    fun loadTranscript(id:String,first:Boolean=false) {
        val selected=entry(id) ?: throw ReviewSourceUnavailable();val source=selected.source
        val cursor=if(first || !selected.transcriptLoaded)0 else selected.nextTranscript ?: return
        read(source) {val page=client.transcript(source,cursor)
            update(source) {old ->
                if(old.transcriptLoaded && (cursor==0L || old.nextTranscript!=cursor))old else {
                    val combined=if(cursor==0L)page.segments else old.transcript+page.segments
                    require(combined.size<=10000 && combined.sumOf {it.text.length.toLong()}<=2*1024*1024)
                    old.copy(transcript=combined,nextTranscript=page.nextCursor,transcriptLoaded=true)
                }
            }
        }
    }
    fun loadTasks(id:String,first:Boolean=false) {
        val selected=entry(id) ?: throw ReviewSourceUnavailable();val source=selected.source
        val cursor=if(first || !selected.tasksLoaded)0 else selected.nextTasks ?: return
        val ticket=previewTicket(source,"tasks")
        read(source) {val page=client.tasks(source,cursor)
            publishPreview(source,ticket) {old ->if(!first && old.tasksLoaded && old.nextTasks!=cursor)old else {
                val combined=if(cursor==0L)page.tasks else old.tasks+page.tasks
                require(combined.size<=500 && combined.map {it.id}.distinct().size==combined.size)
                old.copy(tasks=combined,nextTasks=page.nextCursor,tasksLoaded=true)
            }}
        }
    }
    fun loadHistory(id:String,first:Boolean=false,kind:String?=null) {
        val selected=entry(id) ?: throw ReviewSourceUnavailable();val source=selected.source
        val cursor=if(first || !selected.historyLoaded)0 else selected.nextHistory ?: return
        val ticket=previewTicket(source,"history")
        read(source) {val page=client.history(source,cursor,kind=kind)
            publishPreview(source,ticket) {old ->if(!first && old.historyLoaded && old.nextHistory!=cursor)old else {
                val combined=if(cursor==0L)page.versions else old.history+page.versions
                require(combined.size<=500 && combined.map {it.versionId}.distinct().size==combined.size)
                old.copy(history=combined,nextHistory=page.nextCursor,historyLoaded=true)
            }}
        }
    }
    fun openHistory(id:String,versionId:String) {
        val source=entry(id)?.source ?: throw ReviewSourceUnavailable()
        val ticket=previewTicket(source,"history-detail")
        read(source) {val version=client.historyVersion(source,versionId);publishPreview(source,ticket) {it.copy(historyVersion=version)}}
    }
    fun loadEpisodes(id:String) {
        val source=entry(id)?.source ?: throw ReviewSourceUnavailable()
        val ticket=previewTicket(source,"episodes")
        read(source) {val document=client.episodes(source);publishPreview(source,ticket) {it.copy(episodes=document)}}
    }
    fun loadContexts(id:String,first:Boolean=false) {
        val selected=entry(id) ?: throw ReviewSourceUnavailable();val source=selected.source
        val cursor=if(first || !selected.contextsLoaded)0 else selected.nextContexts ?: return
        val ticket=previewTicket(source,"contexts")
        read(source) {val page=client.contexts(source,cursor)
            publishPreview(source,ticket) {old ->if(!first && old.contextsLoaded && old.nextContexts!=cursor)old else {
                val combined=if(cursor==0L)page.contexts else old.contexts+page.contexts
                require(combined.size<=100 && combined.map {it.id}.distinct().size==combined.size)
                old.copy(contexts=combined,nextContexts=page.nextCursor,contextsLoaded=true)
            }}
        }
    }
    private fun previewTicket(source:ReviewSource,type:String):Pair<String,Long> = synchronized(lock) {
        val entry=requireCurrentLocked(source);val key=source.recordingId+"/"+type
        rows[source.recordingId]=when(type) {
            "context" ->entry.copy(contextPreview=null)
            "watch" ->entry.copy(watchPreview=null)
            "evidence" ->entry.copy(evidencePreview=null)
            "history-detail" ->entry.copy(historyVersion=null)
            else ->entry
        }
        key to ((previews[key] ?: 0L)+1).also {previews[key]=it}
    }
    private fun publishPreview(source:ReviewSource,ticket:Pair<String,Long>,change:(NativeReviewEntry)->NativeReviewEntry) {
        synchronized(lock) {
            if(previews[ticket.first]!=ticket.second)throw NativeReadUnavailable("A newer review selection replaced this result")
            rows[source.recordingId]=change(requireCurrentLocked(source))
        }
    }
    fun contextPreview(source:ReviewSource,document:ReviewDocument,indices:List<Int>):ReviewContextPreview {
        val ticket=previewTicket(source,"context")
        return read(source) {client.contextPreview(source,document,indices).also {value ->publishPreview(source,ticket) {it.copy(contextPreview=value)}}}
    }
    fun evidencePreview(source:ReviewSource,selection:ReviewEvidenceSelection):ReviewEvidencePreview {
        val ticket=previewTicket(source,"evidence")
        return read(source) {client.evidencePreview(source,selection).also {value ->publishPreview(source,ticket) {it.copy(evidencePreview=value)}}}
    }
    fun watchPreview(source:ReviewSource,intent:ReviewWatchIntent):ReviewWatchPreview {
        val ticket=previewTicket(source,"watch")
        return read(source) {client.watchPreview(source,intent).also {value ->publishPreview(source,ticket) {it.copy(watchPreview=value)}}}
    }
    /** Old-revision drafts remain explicit conflicts only while this recording is still authorized. */
    fun drafts():List<ReviewDraft> {
        val saved=local.drafts();return synchronized(lock) {val binding=authority.snapshot()?.binding
            saved.filter {it.source.binding==binding && rows[it.source.recordingId]?.recording?.binding==binding && (binding to it.source.recordingId) !in denied && (binding to it.source.recordingId) !in uncertain}}
    }
    fun saveDraft(draft:ReviewDraft) {requireCurrent(draft.source);local.saveDraft(draft);requireCurrent(draft.source)}
    /** Explicit current task loading precedes discovery; never search historical tasks/drafts. */
    fun taskDrafts(recordingId:String):List<StoredTaskDraft> {
        val selected=entry(recordingId) ?: throw ReviewSourceUnavailable();require(selected.tasksLoaded)
        val loaded=selected.tasks.map {it.id}.toSet()
        val result=drafts().filter {it.operation==ReviewOperation.TASK && it.source.recordingId==recordingId}
            .map {StoredTaskDraft.decode(it)}.filter {it.taskId in loaded}
        requireCurrent(selected.source);return result
    }
    fun saveTaskDraft(draft:StoredTaskDraft)=saveDraft(ReviewDraft(draft.id,draft.source,ReviewOperation.TASK,draft.document(),System.currentTimeMillis()))
    fun discardDraft(id:String)=local.removeDraft(id)
    /** Metadata remains available for status reconciliation even when source text is fenced. */
    fun receipts():List<ReviewOutcomeReceipt> = local.receipts()
    private fun receiptDocument(result:ReviewMutationResult)=JSONObject().put("request_id",result.operation.requestId).put("state",result.operation.state)
        .put("revision",result.currentSource.revision).put("source_revision",result.currentSource.sourceRevision).put("replayed",result.replayed).toString()
    private fun mutate(source:ReviewSource,operation:ReviewOperation,requestId:String,body:JSONObject,capability:String,path:List<String>,method:String="POST"):ReviewMutationResult {
        requireCurrent(source);require(body.toString().toByteArray().size<=ReviewClient.MAX_JSON_BYTES)
        require(mutations.putIfAbsent(source.recordingId,requestId)==null) {"A review mutation is already pending for this recording"}
        try {
            local.beginRequest(requestId,source,operation,body.toString());requireCurrent(source)
            val result=try {client.mutate(source,capability,path,body,method)} catch(e:Exception) {
                val definite=e is ReviewRejected && e.status in 400..499 || e is ReviewConflict || e is ReviewSourceUnavailable || e is NativeReadDenied
                runCatching {local.finishRequest(requestId,if(definite)ReviewOutcome.REJECTED else ReviewOutcome.UNCERTAIN)}
                if(e is ReviewSourceUnavailable)drop(source,true)
                else if(!definite)drop(source,pending=true)
                else if(e is ReviewConflict)drop(source)
                else if(e is NativeReadDenied)clearMemory()
                throw e
            }
            // Publish the source fence before receipt durability can block. Drafts
            // stay separate; no late response may install old text under a new revision.
            var advanced=false
            synchronized(lock) {
                val old=requireCurrentLocked(source)
                if(result.currentSource!=source) {
                    display.incrementAndGet();catalogueTicket++
                    rows[source.recordingId]=NativeReviewEntry(old.recording.copy(revision=result.currentSource.revision,sourceRevision=result.currentSource.sourceRevision,
                        title=null,summary=null,summaryStale=null,transcriptSegments=null,transcriptLanguage=null))
                    advanced=true
                } else {
                    rows[source.recordingId]=old.copy(tasks=emptyList(),tasksLoaded=false,nextTasks=null,history=emptyList(),historyLoaded=false,nextHistory=null,
                        historyVersion=null,episodes=null,contexts=emptyList(),contextsLoaded=false,nextContexts=null,contextPreview=null,evidencePreview=null,watchPreview=null)
                }
            }
            if(advanced)onSourceChanged(source,result.currentSource)
            // Return a claimed success only after the local outcome is durable.
            try {local.finishRequest(requestId,ReviewOutcome.CONFIRMED,receiptDocument(result))}
            catch(error:Exception) {drop(result.currentSource,pending=true);throw error}
            return result
        } finally {mutations.remove(source.recordingId,requestId)}
    }
    fun submitCorrection(source:ReviewSource,changes:ReviewCorrectionChanges,requestId:String,reviewed:Boolean)=
        mutate(source,ReviewOperation.CORRECTION,requestId,client.correctionBody(source,changes,requestId,reviewed),"corrections",listOf("corrections"))
    fun reviewTask(source:ReviewSource,taskId:String,taskRevision:String,changes:ReviewTaskChanges,requestId:String,reviewed:Boolean):ReviewMutationResult {
        require(entry(source.recordingId)?.tasks?.any {it.id==taskId && it.taskRevision==taskRevision}==true) {"Load and review the current task first"}
        return mutate(source,ReviewOperation.TASK,requestId,client.taskBody(source,taskRevision,changes,requestId,reviewed),"tasks",listOf("tasks",taskId))
    }
    fun saveEpisodes(source:ReviewSource,document:ReviewEpisodeDocument,requestId:String,reviewed:Boolean,reviewedSource:Boolean=false)=
        mutate(source,ReviewOperation.EPISODES,requestId,client.episodesBody(source,document,requestId,reviewed,reviewedSource),"context",listOf("episodes"))
    fun saveContext(preview:ReviewContextPreview,requestId:String,reviewed:Boolean):ReviewMutationResult {
        require(entry(preview.source.recordingId)?.contextPreview==preview) {"Preview the exact selected context again"}
        return mutate(preview.source,ReviewOperation.CONTEXT,requestId,client.previewBody(preview.source,preview.previewDigest,requestId,reviewed),"context",listOf("contexts"))
    }
    fun deleteContext(source:ReviewSource,contextId:String,requestId:String,reviewed:Boolean):ReviewMutationResult {
        require(validHash(contextId));return mutate(source,ReviewOperation.CONTEXT,requestId,client.envelope(source,requestId,reviewed),"context",listOf("contexts",contextId),"DELETE")
    }
    fun confirmWatch(preview:ReviewWatchPreview,action:ReviewWatchAction,requestId:String,reviewed:Boolean):ReviewMutationResult {
        require(entry(preview.source.recordingId)?.watchPreview==preview) {"Preview the exact watch source again"}
        return mutate(preview.source,ReviewOperation.WATCH,requestId,client.previewBody(preview.source,preview.previewDigest,requestId,reviewed).put("action",action.wire),"watch",listOf("watch","confirm"))
    }
    /** Explicit visible-source presentation is owned by the application workflow. */
    fun markWatchOpened(source:ReviewSource,receiptId:String,requestId:String,reviewed:Boolean):ReviewMutationResult {
        require(java.util.UUID.fromString(receiptId).toString()==receiptId)
        return mutate(source,ReviewOperation.WATCH,requestId,client.envelope(source,requestId,reviewed).put("receipt_id",receiptId),"watch",listOf("watch","opened"))
    }
    fun inspectOperation(requestId:String):ReviewOperationStatus {
        val result=client.operation(requestId)
        val saved=local.receipts().firstOrNull {it.requestId==requestId}
        if(saved!=null) {
            require(saved.source.binding==result.binding && saved.source.recordingId==result.operation.recordingId)
            if(saved.outcome in setOf(ReviewOutcome.SENT,ReviewOutcome.UNCERTAIN)) {
                if(result.operation.state=="complete") {
                    local.finishRequest(requestId,ReviewOutcome.CONFIRMED,result.document.json)
                    val stillPending=local.receipts().any {it.source.binding==result.binding && it.source.recordingId==saved.source.recordingId && it.outcome in setOf(ReviewOutcome.SENT,ReviewOutcome.UNCERTAIN)}
                    if(!stillPending)synchronized(lock) {uncertain.remove(result.binding to saved.source.recordingId)}
                } else if(result.operation.state in setOf("pending","uncertain")) {
                    local.finishRequest(requestId,ReviewOutcome.UNCERTAIN)
                    drop(saved.source,pending=true)
                }
            }
        }
        // Metadata-only inspection never installs an operation revision or repeats a mutation.
        authority.requireCurrent(result.binding);return result
    }
}
