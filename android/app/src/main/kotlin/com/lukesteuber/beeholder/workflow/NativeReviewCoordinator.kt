package com.lukesteuber.beeholder.workflow

import android.content.Context
import android.net.Uri
import com.lukesteuber.beeholder.nativehost.*
import com.lukesteuber.beeholder.nativereview.*
import com.lukesteuber.beeholder.ui.*
import com.lukesteuber.beeholder.nativereview.ReviewSource as NativeSource
import com.lukesteuber.beeholder.nativereview.ReviewOperation as NativeOperation
import com.lukesteuber.beeholder.nativereview.ReviewTaskChanges as TaskChanges
import com.lukesteuber.beeholder.nativereview.ReviewWatchPreview as NativeWatchPreview
import com.lukesteuber.beeholder.nativereview.ReviewContextPreview as NativeContextPreview
import com.lukesteuber.beeholder.ui.ReviewOperation as UiOperation
import com.lukesteuber.beeholder.ui.ReviewHistoryVersion as UiHistory
import com.lukesteuber.beeholder.ui.ReviewTask as UiTask
import com.lukesteuber.beeholder.ui.ReviewContextPreview as UiContextPreview
import com.lukesteuber.beeholder.ui.ReviewEvidencePreview as UiEvidencePreview
import com.lukesteuber.beeholder.ui.ReviewWatchPreview as UiWatchPreview
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import kotlinx.coroutines.*
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.util.UUID
import javax.crypto.SecretKey
import kotlin.coroutines.coroutineContext

/** Application-owned review state. Every network/crypto/file operation runs on IO.
 * The capture controller and its credentials are never used by this coordinator. */
class NativeReviewCoordinator(private val context:Context,private val scope:CoroutineScope,
    private val sourceChanged:(recordingId:String,newRevision:String?)->Unit,
    private val publish:(ReviewUiState)->Unit,
    private val storageRoot:File=File(context.filesDir,"beeholder-native-review-v1"),
    private val openInput:(String)->InputStream?={uri ->context.contentResolver.openInputStream(Uri.parse(uri))},
    private val syncDirectory:(File)->Unit=AndroidOutbox::sync,
    private val ioDispatcher:CoroutineDispatcher=Dispatchers.IO,
    private val keyProvider:()->SecretKey=AndroidOutbox::key) {
    private var repository:NativeReviewRepository?=null
    private var authorityChanging=false
    private var ui=ReviewUiState(loading=true,canImport=false)
    private val generation=ReviewAuthorityFence()
    private val draftWrites=ReviewDraftWrites()
    private val editorGate=ReviewEditorGate()
    private val draftJobs=mutableMapOf<String,Job>()
    private val mutationPending get()=editorGate.busy
    private val changedFields=mutableMapOf<String,Set<String>>()
    private val taskForms=linkedMapOf<String,ReviewTaskDraft>()
    private data class Import(val id:String,val source:NativeSource,val record:ReviewDocument,var selected:Set<Int> = emptySet())
    private var contextInput:Import?=null
    private var watchPreview:NativeWatchPreview?=null
    private var contextPreview:NativeContextPreview?=null
    private var preparedReceipt:Pair<NativeSource,String>?=null
    private var watchDeadline=0L
    private var contextDeadline=0L
    private var pendingLink:String?=null
    init {scope.launch {
        try {
            repository=withContext(ioDispatcher) {
                val key=keyProvider()
                val authority=NativeAuthorityStore.reviewer(File(storageRoot,"authority"),key,syncDirectory=syncDirectory)
                val local=ReviewLocalStore(File(storageRoot,"drafts"),key,authority,syncDirectory=syncDirectory)
                NativeReviewRepository(authority,local,onSourceChanged={old,new ->sourceChanged(old.recordingId,new?.revision)})
            }
            render()
            restorePendingStatus()
            pendingLink?.also {pendingLink=null;dispatch(ReviewAction.OpenWatchLink(it))}
        } catch(e:CancellationException) {throw e}
        catch(_:Exception) {set(ui.copy(loading=false,canImport=false,access=AccessState.UNAVAILABLE,accessDetail="Encrypted native review needs recovery. Phone capture and audio read access remain separate."))}
    }
        scope.launch {while(isActive) {
            delay(1000)
            val r=repository ?: continue
            val status=runCatching {r.authority.snapshot()}
            if(ui.authorityKey!=null && (status.isFailure || status.getOrNull()?.let {"${it.binding.localEpoch}/${it.binding.readerId}/${it.binding.readerEpoch}"}!=ui.authorityKey)) {
                resetAccess();set(ReviewUiState(access=if(status.isFailure)AccessState.UNAVAILABLE else AccessState.REVOKED,
                    accessDetail="Review access expired, changed or was removed. Capture and audio read access remain separate.",canImport=status.isSuccess))
            }
            val now=android.os.SystemClock.elapsedRealtime()
            if(contextPreview!=null && now>=contextDeadline) {contextPreview=null;set(ui.copy(contextImport=ui.contextImport?.copy(preview=null)))}
            if(ui.watch.preview?.canConfirm==true && now>=watchDeadline) {watchPreview=null;set(ui.copy(watch=ui.watch.copy(preview=ui.watch.preview?.copy(canConfirm=false,expiresLabel="Expired; reopen the Gadget review link"))))}
        }}
    }
    private fun set(value:ReviewUiState) {ui=value;publish(value)}
    private fun repo()=repository ?: throw NativeReadUnavailable("Native review storage is preparing")
    private fun source(id:String)=repo().entry(id)?.source ?: throw ReviewSourceUnavailable()
    private fun source(value:com.lukesteuber.beeholder.ui.ReviewSource)=source(value.recordingId).also {require(it.revision==value.revision && it.sourceRevision==value.sourceRevision)}
    private fun capability(value:ReviewCapability) {require(value.name.lowercase() in repo().authority.snapshot()?.capabilities.orEmpty())}
    private fun resetAccess() {generation.incrementAndGet();editorGate.reset();draftJobs.values.forEach {it.cancel()};draftJobs.clear();draftWrites.clear();contextInput=null;contextPreview=null;watchPreview=null;preparedReceipt=null;changedFields.clear();taskForms.clear();set(ReviewUiState(loading=true,access=AccessState.CHECKING))}
    private fun current(ticket:Long,binding:AuthorityBinding?)=ticket==generation.get() && runCatching {repo().authority.snapshot()?.binding==binding}.getOrDefault(false)
    private suspend fun ticket()=(coroutineContext[ReviewWorkTicket]?.generation ?: generation.get()).also {generation.requireCurrent(it)}
    private suspend fun <T> io(action:suspend ()->T):T {
        val ticket=ticket();val binding=repo().authority.snapshot()?.binding
        return withContext(ioDispatcher) {generation.requireCurrent(ticket);action()}.also {if(!current(ticket,binding))throw ReviewWorkReplaced()}
    }
    private suspend fun finishEditor(lease:ReviewEditorGate.Lease) {
        if(editorGate.end(lease) && lease.generation==generation.get())render()
    }
    private suspend fun discardStoredDraft(id:String) {
        draftWrites.invalidate(id);draftJobs.remove(id)?.cancel()
        io {draftWrites.remove {repo().discardDraft(id)}}
        changedFields.remove(id)
    }
    fun dispatch(action:ReviewAction) {
        if(action is ReviewAction.OpenWatchLink && repository==null) {pendingLink=action.url.takeIf {it.length<=4096};return}
        val authorityAction=action is ReviewAction.ImportAccess || action==ReviewAction.RemoveAccess
        val previousUi=ui.takeIf {action is ReviewAction.ImportAccess}
        val previousFields=if(previousUi!=null)changedFields.toMap() else emptyMap()
        val previousTasks=if(previousUi!=null)taskForms.toMap() else emptyMap()
        val previousBinding=if(previousUi!=null)runCatching {repository?.authority?.snapshot()?.binding}.getOrNull() else null
        if(authorityAction) {resetAccess();authorityChanging=true}
        else if(authorityChanging)return
        val actionGeneration=generation.get()
        scope.launch(ReviewWorkTicket(actionGeneration)) {
            var authorityCommitStarted=false
            try {
                generation.requireCurrent(actionGeneration)
                when(action) {
                    is ReviewAction.ImportAccess -> {
                        val enrollment=withContext(ioDispatcher) {openInput(action.uri).use {input ->
                            NativeReviewerEnrollment.parse(requireNotNull(input),action.allowLoopbackUsb)
                        }}
                        authorityCommitStarted=true
                        generation.commit(actionGeneration) {withContext(ioDispatcher) {generation.requireCurrent(actionGeneration);repo().enroll(enrollment)}}
                        authorityChanging=false
                        io {repo().refresh()};render()
                    }
                    ReviewAction.RemoveAccess -> {
                        generation.commit(actionGeneration) {withContext(ioDispatcher) {generation.requireCurrent(actionGeneration);repo().removeAccess()}}
                        authorityChanging=false;render()
                    }
                    ReviewAction.Refresh -> {io {repo().refresh()};render();restoreDraft();restorePendingStatus()}
                    is ReviewAction.SelectRecording -> select(action.recordingId)
                    is ReviewAction.LoadTasks -> loadTasks(action.recordingId,!action.more)
                    is ReviewAction.BeginEdit -> beginEdit(action.recordingId)
                    is ReviewAction.EditDraftSegment -> editDraft(action.draftId) {draft ->require(action.index in draft.segments.indices && action.text.length<=10000)
                        draft.copy(segments=draft.segments.mapIndexed {i,s ->if(i==action.index)s.copy(text=action.text) else s})}.also {changedFields[action.draftId]=changedFields[action.draftId].orEmpty()+"segments";persistDraft()}
                    is ReviewAction.EditDraftSpeaker -> {
                        val draft=requireNotNull(ui.draft);require(draft.id==action.draftId)
                        source(draft.source)
                        // Reject invalid input before editDraft advances the encrypted-write version.
                        val corrected=draft.withSpeakerCorrection(action.index,action.speaker)
                        editDraft(action.draftId) {corrected}
                        changedFields[action.draftId]=changedFields[action.draftId].orEmpty()+"segments";persistDraft()
                    }
                    is ReviewAction.EditDraftTitle -> {require(action.title.length<=4096);editDraft(action.draftId) {it.copy(title=action.title)};changedFields[action.draftId]=changedFields[action.draftId].orEmpty()+"title";persistDraft()}
                    is ReviewAction.EditDraftSummary -> {require(action.summary.length<=128*1024);editDraft(action.draftId) {it.copy(summary=action.summary)};changedFields[action.draftId]=changedFields[action.draftId].orEmpty()+"summary";persistDraft()}
                    is ReviewAction.DiscardDraft -> {
                        val draft=requireNotNull(ui.draft);require(draft.id==action.draftId)
                        val lease=editorGate.begin(ticket(),draft.source)
                        try {set(ui.copy(canMutate=false));discardStoredDraft(draft.id)
                            if(ui.draft?.id==draft.id && ui.draft?.editVersion==draft.editVersion)set(ui.copy(draft=null,error=null))
                        } finally {finishEditor(lease)}
                    }
                    is ReviewAction.ReloadDraft -> {
                        val draft=requireNotNull(ui.draft);require(draft.id==action.draftId)
                        val lease=editorGate.begin(ticket(),draft.source)
                        try {set(ui.copy(canMutate=false));discardStoredDraft(draft.id);io {repo().refresh()}
                            if(ui.draft?.id==draft.id)set(ui.copy(draft=null))
                        } finally {finishEditor(lease)}
                        beginEdit(draft.source.recordingId)
                    }
                    is ReviewAction.SaveCorrection -> saveCorrection(action)
                    is ReviewAction.EditTaskText -> editTask(action.source,action.taskId,action.taskRevision) {require(action.text.length<=2000);it.copy(text=action.text)}
                    is ReviewAction.EditTaskDue -> editTask(action.source,action.taskId,action.taskRevision) {require(action.due.length<=128);it.copy(due=action.due)}
                    is ReviewAction.EditTaskApproval -> editTask(action.source,action.taskId,action.taskRevision) {it.copy(approved=action.approved)}
                    is ReviewAction.ResetTaskDraft -> resetTask(action.recordingId,action.taskId)
                    is ReviewAction.RetryTaskDraftSave -> {
                        val form=requireNotNull(taskForms[action.draftId]);require(form.editVersion==action.editVersion && form.conflict==null && !mutationPending)
                        set(ui.copy(error=null))
                        check(saveTaskDraftNow(form));render()
                    }
                    is ReviewAction.SaveTask -> saveTask(action)
                    is ReviewAction.SetTaskDismissed -> dismissTask(action)
                    is ReviewAction.LoadHistory -> {capability(ReviewCapability.HISTORY);io {repo().loadHistory(action.recordingId,!action.more)};render()}
                    is ReviewAction.OpenHistory -> {capability(ReviewCapability.HISTORY);io {repo().openHistory(action.recordingId,action.versionId)};render()}
                    is ReviewAction.CopyHistoryTranscript -> copyHistory(action.recordingId,action.versionId)
                    is ReviewAction.LoadContext -> loadContext(action.recordingId,action.more)
                    is ReviewAction.EditTripLabel -> editEpisodes(action.draftId) {require(action.label.length<=160);it.copy(tripLabel=action.label)}
                    is ReviewAction.PutEpisode -> editEpisodes(action.draftId) {d ->d.copy(episodes=d.episodes.filterNot {it.id==action.episode.id}+action.episode)}
                    is ReviewAction.RemoveEpisode -> editEpisodes(action.draftId) {d ->d.copy(episodes=d.episodes.filterNot {it.id==action.episodeId})}
                    is ReviewAction.ReloadEpisodes -> {
                        val draft=ui.episodes;require(draft==null || draft.source.recordingId==action.recordingId)
                        val lease=editorGate.begin(ticket(),draft?.source)
                        try {set(ui.copy(canMutate=false));draft?.let {discardStoredDraft(it.id)}
                            if(ui.episodes?.id==draft?.id)set(ui.copy(episodes=null))
                            loadContext(action.recordingId,false,restore=false)
                        } finally {finishEditor(lease)}
                    }
                    is ReviewAction.SaveEpisodes -> saveEpisodes(action)
                    is ReviewAction.ImportContextFile -> importContext(action.recordingId,action.uri)
                    is ReviewAction.SelectObservation -> {
                        val input=requireNotNull(contextInput);require(input.id==action.importId && ui.contextImport?.observations?.any {it.index==action.index}==true)
                        val selected=if(action.selected)input.selected+action.index else input.selected-action.index;require(selected.size<=50);input.selected=selected
                        contextPreview=null;set(ui.copy(contextImport=ui.contextImport?.copy(selectedIndices=input.selected,preview=null),evidence=null))
                    }
                    is ReviewAction.PreviewContextImport -> previewContext(action.importId)
                    is ReviewAction.SaveContextImport -> {
                        val input=requireNotNull(contextInput);val preview=requireNotNull(contextPreview)
                        require(input.id==action.importId && preview.previewDigest==action.previewDigest && input.source==preview.source)
                        mutate(action.mutation) {s ->require(s==preview.source);repo().saveContext(preview,action.mutation.requestId,true)}
                        if(contextInput===input) {contextInput=null;contextPreview=null;set(ui.copy(contextImport=null))}
                        loadContext(action.mutation.source.recordingId,false)
                    }
                    is ReviewAction.DeleteContext -> {mutate(action.mutation) {s ->repo().deleteContext(s,action.contextId,action.mutation.requestId,true)};loadContext(action.mutation.source.recordingId,false)}
                    is ReviewAction.PreviewEvidence -> {
                        capability(ReviewCapability.CONTEXT);val s=source(action.source)
                        io {repo().evidencePreview(s,ReviewEvidenceSelection(action.question,action.episodeIds,action.contextIds,action.includeLabels))};render()
                    }
                    is ReviewAction.ImportWatchFile -> {
                        capability(ReviewCapability.WATCH);val s=source(action.recordingId)
                        val doc=io {readFile(action.uri,16384)}
                        require(doc.keys().asSequence().toSet()==setOf("grant_id","recording_id","revision","start","request_id","watch_request_id"))
                        showWatch(s,ReviewWatchIntent(doc.getString("grant_id"),doc.getString("recording_id"),doc.getString("revision"),doc.getDouble("start"),doc.getString("request_id"),doc.getInt("watch_request_id")))
                    }
                    is ReviewAction.OpenWatchLink -> {
                        capability(ReviewCapability.WATCH);val binding=requireNotNull(repo().authority.snapshot()).binding
                        val intent=GadgetReviewLink.parse(action.url,binding)
                        io {repo().refresh()};select(intent.recordingId);showWatch(source(intent.recordingId),intent)
                    }
                    is ReviewAction.ConfirmWatch -> confirmWatch(action)
                    is ReviewAction.PresentWatchSource -> presentWatch(action.recordingId)
                    is ReviewAction.LoadMoreSourceTranscript -> {
                        val displayed=requireNotNull(ui.presentedSource);require(displayed.source.recordingId==action.recordingId)
                        io {repo().loadTranscript(action.recordingId)};publishPresented(action.recordingId,displayed.positionMs,displayed.receiptId)
                    }
                    is ReviewAction.AcknowledgeWatchPresentation -> {
                        val prepared=requireNotNull(preparedReceipt);val displayed=requireNotNull(ui.presentedSource)
                        require(prepared.first.recordingId==action.recordingId && prepared.second==action.receiptId && displayed.receiptId==action.receiptId && displayed.source==prepared.first.presentation())
                        val request=UUID.randomUUID().toString()
                        mutate(ReviewMutation(prepared.first.presentation(),request,true)) {s ->repo().markWatchOpened(s,action.receiptId,request,true)}
                        preparedReceipt=null
                        set(ui.copy(presentedSource=ui.presentedSource?.copy(receiptId=null),watch=ui.watch.copy(detail="Native source presentation reported and saved. This is client evidence, not proof of physical watch delivery.")))
                    }
                    is ReviewAction.InspectOperation -> {
                        val result=io {repo().inspectOperation(action.requestId)}
                        set(ui.copy(operation=UiOperation(action.requestId,if(result.operation.state=="complete")ReviewOperationState.COMPLETE else ReviewOperationState.UNCERTAIN,"Request status: ${result.operation.state}. Source state must be reviewed; this check never repeats the write.")))
                    }
                }
            } catch(e:CancellationException) {throw e}
            catch(_:NativeReadDenied) {if(actionGeneration!=generation.get())return@launch;resetAccess();set(ui.copy(loading=false,access=AccessState.DENIED,error="Review access was denied. Capture and audio readers remain separate."))}
            catch(_:ReviewMutationUncertain) {if(actionGeneration!=generation.get())return@launch;set(ui.copy(loading=false,canMutate=false,operation=ui.operation?.copy(state=ReviewOperationState.UNCERTAIN,detail="Outcome uncertain. Check request status; do not repeat this write."),error="Reconcile the saved request and actual source using the owner workflow before re-enrollment."));render()}
            catch(_:ReviewConflict) {if(actionGeneration!=generation.get())return@launch;set(ui.copy(loading=false,canMutate=false,draft=ui.draft?.copy(conflict="Source changed. Draft retained; explicitly reload before saving."),error="Source or approval changed. Your encrypted draft is retained."));runCatching {io {repo().refresh()}};render()}
            catch(_:ReviewSourceUnavailable) {if(actionGeneration!=generation.get())return@launch;set(ui.copy(loading=false,canMutate=false,error="Selected review source is unavailable; refresh or re-enroll it."));render()}
            catch(_:Exception) {
                if(actionGeneration!=generation.get())return@launch
                authorityChanging=false
                if(previousUi!=null && !authorityCommitStarted && previousBinding!=null && runCatching {repo().authority.snapshot()?.binding==previousBinding}.getOrDefault(false)) {
                    changedFields.putAll(previousFields);taskForms.putAll(previousTasks)
                    previousTasks.values.forEach {draftWrites.track(it.id,it.editVersion)}
                    previousUi.draft?.let {draftWrites.track(it.id,it.editVersion)}
                    previousUi.episodes?.takeIf {it.changed}?.let {draftWrites.track(it.id,it.editVersion)}
                    val currentSource=previousUi.selectedId?.let {repo().entry(it)?.source?.presentation()}
                    // Reproject current repository fences before publishing any former cached view.
                    ui=previousUi.copy(contextImport=null,watch=ReviewWatchState(),presentedSource=null,
                        draft=previousUi.draft?.let {d ->if(d.source==currentSource)d else d.copy(conflict="Source changed; draft retained. Explicitly reload before saving.")},
                        episodes=previousUi.episodes?.let {d ->if(d.source==currentSource)d else d.copy(conflict="Source changed; assertions retained. Explicitly reload before saving.")},
                        error="Reviewer import failed before changing authority. Authorized editor drafts are retained.")
                    render()
                    ui.draft?.takeIf {!it.persisted && it.conflict==null}?.let {persistDraft()}
                    taskForms.values.filter {it.changed && !it.persisted && it.conflict==null}.forEach {persistTaskDraft(it)}
                    ui.episodes?.takeIf {it.changed && it.conflict==null}?.let {d ->scope.launch(ReviewWorkTicket(actionGeneration)) {runCatching {saveEpisodeDraftNow(d)}}}
                } else {set(ui.copy(loading=false,error="Review action could not complete. Draft retained; check access, request status and connection."));render()}
            }
        }
    }
    private suspend fun select(id:String) {
        val lease=editorGate.begin(ticket())
        try {
            set(ui.copy(canMutate=false))
            ui.draft?.takeIf {it.changed && !it.persisted}?.let {draftJobs.remove(it.id)?.cancel();check(saveDraftNow(it))}
            ui.episodes?.takeIf {it.changed}?.let {draftJobs.remove(it.id)?.cancel();check(saveEpisodeDraftNow(it))}
            flushTaskDrafts()
            contextInput=null;contextPreview=null;watchPreview=null;preparedReceipt=null
            set(ui.copy(selectedId=id,tasks=emptyList(),tasksLoaded=false,history=emptyList(),historyLoaded=false,historyDetail=null,
                draft=null,episodes=null,contexts=emptyList(),contextsLoaded=false,contextImport=null,evidence=null,watch=ReviewWatchState(),presentedSource=null,taskDrafts=emptyList(),error=null))
            io {repo().open(id)};if(ui.selectedId!=id)return;render()
        } finally {finishEditor(lease)}
        if(ui.selectedId==id)restoreDraft()
    }
    private suspend fun beginEdit(id:String) {
        capability(ReviewCapability.CORRECTIONS);require(!mutationPending)
        if(ui.draft?.source?.recordingId==id)return
        io {repo().open(id);var pages=0
            while(repo().entry(id)?.let {!it.transcriptLoaded || it.nextTranscript!=null}==true) {require(++pages<=100);repo().loadTranscript(id)}
        }
        if(ui.selectedId!=id || ui.draft!=null || mutationPending)return
        val entry=requireNotNull(repo().entry(id));val idDraft=UUID.randomUUID().toString()
        val draft=io {ReviewTranscriptDraft(idDraft,entry.source.presentation(),1,entry.recording.title.orEmpty(),entry.recording.summary?.text.orEmpty(),entry.transcript.map {it.presentation()})}
        if(ui.selectedId!=id || ui.draft!=null || mutationPending)return
        changedFields[idDraft]=emptySet();draftWrites.track(idDraft,1);set(ui.copy(draft=draft,error=null));saveDraftNow(draft)
    }
    private fun editDraft(id:String,change:(ReviewTranscriptDraft)->ReviewTranscriptDraft) {
        capability(ReviewCapability.CORRECTIONS);require(!mutationPending)
        val old=requireNotNull(ui.draft);require(old.id==id && old.conflict==null)
        draftWrites.track(id,old.editVersion+1)
        set(ui.copy(draft=change(old).copy(editVersion=old.editVersion+1,changed=true,persisted=false),error=null))
    }
    private fun encodeDraft(d:ReviewTranscriptDraft,fields:Set<String>)=JSONObject().put("kind","transcript").put("edit_version",d.editVersion).put("title",d.title).put("summary",d.summary)
        .put("changed",d.changed).put("from_history",d.fromHistory ?: JSONObject.NULL).put("changed_fields",JSONArray(fields.sorted()))
        .put("segments",JSONArray().also {array ->d.segments.forEach {array.put(JSONObject().put("start",it.startSeconds).put("end",it.endSeconds).put("text",it.text).put("speaker",it.speaker ?: JSONObject.NULL))}})
    private suspend fun saveDraftNow(draft:ReviewTranscriptDraft,fields:Set<String> = changedFields[draft.id].orEmpty().toSet()):Boolean {
        val version=draftWrites.current(draft.id,draft.editVersion) ?: return false
        val s=source(draft.source)
        val written=io {draftWrites.write(version) {
            repo().saveDraft(ReviewDraft(draft.id,s,NativeOperation.CORRECTION,encodeDraft(draft,fields).toString(),System.currentTimeMillis()))
        }}
        if(written && draftWrites.isCurrent(version) && ui.draft?.id==draft.id && ui.draft?.editVersion==draft.editVersion)set(ui.copy(draft=ui.draft?.copy(persisted=true)))
        return written
    }
    private fun persistDraft() {
        val draft=ui.draft ?: return;val fields=changedFields[draft.id].orEmpty().toSet()
        draftJobs.remove(draft.id)?.cancel()
        draftJobs[draft.id]=scope.launch(ReviewWorkTicket(generation.get())) {
            try {delay(150);saveDraftNow(draft,fields)} catch(e:CancellationException) {throw e} catch(_:Exception) {
                if(ui.draft?.id==draft.id && ui.draft?.editVersion==draft.editVersion)set(ui.copy(error="Draft has not been saved to encrypted storage. Keep the editor open and recover storage.",canMutate=false))
            }
        }
    }
    private suspend fun restoreDraft() {
        if(ui.draft!=null || mutationPending)return
        val id=ui.selectedId ?: return;val entry=repo().entry(id) ?: return
        val restored=io {
            repo().drafts().filter {it.source.recordingId==id && it.operation==NativeOperation.CORRECTION}.maxByOrNull {it.updatedAtMs}?.let {saved ->
                val value=JSONObject(saved.document);require(value.optString("kind")=="transcript")
                val fields=value.getJSONArray("changed_fields");val changed=(0 until fields.length()).map {fields.getString(it)}.toSet()
                ReviewTranscriptDraft(saved.id,saved.source.presentation(),value.getLong("edit_version"),value.getString("title"),value.getString("summary"),segments(value),
                    value.getBoolean("changed"),value.optString("from_history").takeIf {!value.isNull("from_history")},if(saved.source!=entry.source)"Source changed; encrypted draft retained. Explicitly reload before saving." else null,true) to changed
            }
        } ?: return
        if(ui.selectedId!=id || ui.draft!=null || mutationPending || source(id)!=entry.source)return
        val (draft,fields)=restored
        changedFields[draft.id]=fields;draftWrites.track(draft.id,draft.editVersion);set(ui.copy(draft=draft))
    }
    private fun loadedTask(id:String,taskId:String):Pair<NativeSource,com.lukesteuber.beeholder.nativereview.ReviewTask> {
        capability(ReviewCapability.TASKS);require(ui.selectedId==id)
        val entry=requireNotNull(repo().entry(id));require(entry.tasksLoaded)
        return entry.source to entry.tasks.single {it.id==taskId}
    }
    private fun freshTask(s:NativeSource,t:com.lukesteuber.beeholder.nativereview.ReviewTask,version:Long=1)=ReviewTaskDraft(
        StoredTaskDraft.id(s,t.id),s.presentation(),t.id,t.taskRevision,version,t.text,t.due.orEmpty(),t.approved)
    private fun conflicted(form:ReviewTaskDraft,s:NativeSource,t:com.lukesteuber.beeholder.nativereview.ReviewTask)=
        if(form.source!=s.presentation() || form.taskRevision!=t.taskRevision)form.copy(conflict="Task or source changed. Your encrypted inputs are retained; explicitly reset to the loaded task before a new approval.") else form
    private suspend fun loadTasks(id:String,first:Boolean) {
        capability(ReviewCapability.TASKS);io {repo().loadTasks(id,first)}
        if(ui.selectedId!=id)return
        val entry=requireNotNull(repo().entry(id));val saved=io {repo().taskDrafts(id)}
        if(ui.selectedId!=id || source(id)!=entry.source)return
        for(task in entry.tasks) {
            val key=StoredTaskDraft.id(entry.source,task.id);val existing=taskForms[key]
            val restored=saved.filter {it.taskId==task.id}.maxByOrNull {it.editVersion}?.let {d ->
                ReviewTaskDraft(d.id,d.source.presentation(),d.taskId,d.taskRevision,d.editVersion,d.text,d.due,d.approved,d.changed,true)
            }
            val form=existing ?: restored
            taskForms[key]=if(form==null || !form.changed && !form.persisted)freshTask(entry.source,task) else conflicted(form,entry.source,task)
            if(existing==null)draftWrites.track(key,taskForms.getValue(key).editVersion)
        }
        render()
    }
    private fun editTask(base:com.lukesteuber.beeholder.ui.ReviewSource,taskId:String,taskRevision:String,change:(ReviewTaskDraft)->ReviewTaskDraft) {
        require(!mutationPending);val (s,t)=loadedTask(base.recordingId,taskId)
        require(s.presentation()==base && t.taskRevision==taskRevision)
        val key=StoredTaskDraft.id(s,taskId);val old=taskForms[key] ?: freshTask(s,t)
        require(old.conflict==null && old.source==base && old.taskRevision==taskRevision)
        val next=change(old).copy(editVersion=old.editVersion+1,changed=true,persisted=false,storageError=null)
        taskForms[key]=next;draftWrites.track(key,next.editVersion)
        set(ui.copy(taskDrafts=ui.taskDrafts.filterNot {it.id==key}+next,error=null))
        persistTaskDraft(next)
    }
    private fun persistTaskDraft(form:ReviewTaskDraft) {
        draftJobs.remove(form.id)?.cancel()
        draftJobs[form.id]=scope.launch(ReviewWorkTicket(generation.get())) {
            delay(150);saveTaskDraftNow(form);render()
        }
    }
    private suspend fun saveTaskDraftNow(form:ReviewTaskDraft):Boolean {
        val version=draftWrites.current(form.id,form.editVersion) ?: return false
        return try {
            require(form.conflict==null);val s=source(form.source)
            val written=io {draftWrites.write(version) {
                repo().saveTaskDraft(StoredTaskDraft(form.id,s,form.taskId,form.taskRevision,form.editVersion,form.text,form.due,form.approved,form.changed))
            }}
            if(written && draftWrites.isCurrent(version) && taskForms[form.id]?.editVersion==form.editVersion) {
                taskForms[form.id]=taskForms.getValue(form.id).copy(persisted=true,storageError=null)
                set(ui.copy(taskDrafts=ui.taskDrafts.map {if(it.id==form.id)taskForms.getValue(form.id) else it}))
            }
            written
        } catch(e:CancellationException) {throw e} catch(_:Exception) {
            val current=runCatching {repo().entry(form.source.recordingId)}.getOrNull()
            val loaded=current?.tasks?.firstOrNull {it.id==form.taskId}
            if(draftWrites.isCurrent(version) && taskForms[form.id]?.editVersion==form.editVersion && current!=null && loaded!=null &&
                StoredTaskDraft.id(current.source,form.taskId)==form.id && current.source.presentation()==form.source && loaded.taskRevision==form.taskRevision) {
                taskForms[form.id]=taskForms.getValue(form.id).copy(persisted=false,storageError="Encrypted task draft was not saved. Keep these inputs open; retry storage before saving a task.")
                set(ui.copy(taskDrafts=ui.taskDrafts.map {if(it.id==form.id)taskForms.getValue(form.id) else it},canMutate=false))
            }
            false
        }
    }
    private suspend fun flushTaskDrafts() {
        val pending=taskForms.values.filter {it.source.recordingId==ui.selectedId && it.changed && !it.persisted && it.conflict==null}.toList()
        for(form in pending) {draftJobs.remove(form.id)?.cancel();check(saveTaskDraftNow(form))}
    }
    private suspend fun resetTask(id:String,taskId:String) {
        val (s,t)=loadedTask(id,taskId);val key=StoredTaskDraft.id(s,taskId);val old=taskForms[key]
        val lease=editorGate.begin(ticket(),s.presentation())
        try {
            discardStoredDraft(key)
            val next=freshTask(s,t,(old?.editVersion ?: 0)+1);taskForms[key]=next;draftWrites.track(key,next.editVersion)
            set(ui.copy(taskDrafts=ui.taskDrafts.filterNot {it.id==key}+next,error=null))
            check(saveTaskDraftNow(next))
        } finally {finishEditor(lease)}
    }
    private suspend fun validateTaskForm(s:NativeSource,t:com.lukesteuber.beeholder.nativereview.ReviewTask,draftId:String?,version:Long?):ReviewTaskDraft {
        val key=StoredTaskDraft.id(s,t.id);val form=taskForms[key] ?: freshTask(s,t).also {taskForms[key]=it;draftWrites.track(key,it.editVersion)}
        val encrypted=if(draftId==null && version==null)io {repo().taskDrafts(s.recordingId).any {it.taskId==t.id}} else form.persisted
        form.requireReviewedTask(s.presentation(),t.taskRevision,draftId,version,encrypted)
        return form
    }
    private suspend fun clearSavedTask(form:ReviewTaskDraft) {
        if(taskForms[form.id]?.editVersion==form.editVersion) {
            discardStoredDraft(form.id)
            if(taskForms[form.id]?.editVersion==form.editVersion)taskForms.remove(form.id)
        }
    }
    private suspend fun saveTask(action:ReviewAction.SaveTask) {
        val (s,t)=loadedTask(action.mutation.source.recordingId,action.taskId);require(s.presentation()==action.mutation.source && t.taskRevision==action.taskRevision)
        val lease=editorGate.begin(ticket(),s.presentation(),action.mutation.requestId)
        try {
            set(ui.copy(error=null,canMutate=false))
            var form=validateTaskForm(s,t,action.draftId,action.editVersion)
            if(action.draftId==null) {
                form=form.copy(text=action.text,due=action.due.orEmpty(),approved=action.approved,changed=true,editVersion=form.editVersion+1,persisted=false)
                taskForms[form.id]=form;draftWrites.track(form.id,form.editVersion)
            } else require(action.text==form.text && action.due.orEmpty()==form.due && action.approved==form.approved)
            require(form.text.isNotBlank());if(form.due.isNotBlank())java.time.OffsetDateTime.parse(form.due)
            check(saveTaskDraftNow(form));check(editorGate.owns(lease) && taskForms[form.id]?.editVersion==form.editVersion)
            mutate(action.mutation,lease) {repo().reviewTask(it,action.taskId,action.taskRevision,TaskChanges.Review(form.text,form.approved,form.due.takeIf {value ->value.isNotBlank()}),action.mutation.requestId,true)}
            clearSavedTask(form);loadTasks(s.recordingId,true)
        } finally {finishEditor(lease)}
    }
    private suspend fun dismissTask(action:ReviewAction.SetTaskDismissed) {
        val (s,t)=loadedTask(action.mutation.source.recordingId,action.taskId);require(s.presentation()==action.mutation.source && t.taskRevision==action.taskRevision)
        val lease=editorGate.begin(ticket(),s.presentation(),action.mutation.requestId)
        try {
            set(ui.copy(error=null,canMutate=false))
            val form=validateTaskForm(s,t,action.draftId,action.editVersion)
            if(form.changed)check(saveTaskDraftNow(form))
            mutate(action.mutation,lease) {repo().reviewTask(it,action.taskId,action.taskRevision,TaskChanges.Dismiss(action.dismissed),action.mutation.requestId,true)}
            if(!form.changed)clearSavedTask(form)
            loadTasks(s.recordingId,true)
        } finally {finishEditor(lease)}
    }
    private suspend fun restorePendingStatus() {
        if(repo().authority.snapshot()==null || ui.operation?.state==ReviewOperationState.PENDING)return
        val pending=io {repo().receipts().filter {it.outcome in setOf(ReviewOutcome.SENT,ReviewOutcome.UNCERTAIN)}.maxByOrNull {it.updatedAtMs}} ?: return
        set(ui.copy(operation=UiOperation(pending.requestId,ReviewOperationState.UNCERTAIN,"A saved request needs reconciliation for recording ${pending.source.recordingId}. Inspect status; it will not be sent again.")))
    }
    private suspend fun saveCorrection(action:ReviewAction.SaveCorrection) {
        val draft=requireNotNull(ui.draft);require(draft.id==action.draftId && draft.editVersion==action.editVersion && draft.conflict==null && draft.changed && draft.source==action.mutation.source)
        val fields=changedFields[draft.id].orEmpty().toSet();require(fields.isNotEmpty())
        val lease=editorGate.begin(ticket(),draft.source,action.mutation.requestId)
        try {
            set(ui.copy(canMutate=false));draftJobs.remove(draft.id)?.cancel()
            flushTaskDrafts()
            check(saveDraftNow(draft,fields));check(editorGate.owns(lease) && ui.draft?.id==draft.id && ui.draft?.editVersion==draft.editVersion)
            mutate(action.mutation,lease) {s ->repo().submitCorrection(s,ReviewCorrectionChanges(draft.title.takeIf {"title" in fields},draft.summary.takeIf {"summary" in fields},
                draft.segments.takeIf {"segments" in fields}?.map {HostTranscriptSegment(it.startSeconds,it.endSeconds,it.text,it.speaker)}),action.mutation.requestId,true)}
            discardStoredDraft(draft.id)
            if(ui.draft?.id==draft.id && ui.draft?.editVersion==draft.editVersion)set(ui.copy(draft=null))
            io {repo().open(action.mutation.source.recordingId)};render()
        } finally {finishEditor(lease)}
    }
    private suspend fun copyHistory(id:String,versionId:String) {
        capability(ReviewCapability.CORRECTIONS);capability(ReviewCapability.HISTORY)
        require(ui.draft?.changed!=true && !mutationPending)
        io {repo().openHistory(id,versionId)}
        val history=requireNotNull(repo().entry(id)?.historyVersion);val historical=io {segments(history.payload.value())};require(historical.isNotEmpty())
        require(ui.selectedId==id && ui.draft?.changed!=true && !mutationPending)
        beginEdit(id);val draft=requireNotNull(ui.draft);require(draft.source.recordingId==id && !draft.changed && !mutationPending)
        val duration=repo().entry(id)?.recording?.durationSeconds ?: 0.0;require(historical.all {it.endSeconds<=duration+5})
        changedFields[draft.id]=setOf("segments");draftWrites.track(draft.id,draft.editVersion+1)
        val copy=draft.copy(editVersion=draft.editVersion+1,segments=historical,fromHistory=versionId,changed=true,persisted=false)
        set(ui.copy(draft=copy));saveDraftNow(copy)
    }
    private suspend fun loadContext(id:String,more:Boolean,restore:Boolean=true) {
        capability(ReviewCapability.CONTEXT)
        io {repo().loadEpisodes(id);repo().loadContexts(id,!more)};if(ui.selectedId!=id)return;render();if(restore)restoreEpisodeDraft(id)
    }
    private fun editEpisodes(id:String,change:(ReviewEpisodeDraft)->ReviewEpisodeDraft) {
        capability(ReviewCapability.CONTEXT);require(!mutationPending);val old=requireNotNull(ui.episodes);require(old.id==id && old.conflict==null)
        set(ui.copy(episodes=change(old).copy(editVersion=old.editVersion+1,changed=true),evidence=null))
        val d=requireNotNull(ui.episodes);draftWrites.track(d.id,d.editVersion)
        draftJobs.remove(d.id)?.cancel()
        draftJobs[d.id]=scope.launch(ReviewWorkTicket(generation.get())) {
            try {delay(150);saveEpisodeDraftNow(d)} catch(e:CancellationException) {throw e} catch(_:Exception) {
                if(ui.episodes?.id==d.id && ui.episodes?.editVersion==d.editVersion)set(ui.copy(error="Episode draft could not be saved to encrypted storage.",canMutate=false))
            }
        }
    }
    private suspend fun saveEpisodeDraftNow(d:ReviewEpisodeDraft):Boolean {
        val version=draftWrites.current(d.id,d.editVersion) ?: return false;val s=source(d.source)
        return io {draftWrites.write(version) {
            val document=episodeJson(d).put("kind","episodes").put("edit_version",d.editVersion).put("draft_id",d.id).toString()
            repo().saveDraft(ReviewDraft(d.id,s,NativeOperation.EPISODES,document,System.currentTimeMillis()))
        }}
    }
    private fun episodeJson(d:ReviewEpisodeDraft)=JSONObject().put("trip_label",d.tripLabel).put("document_revision",d.documentRevision ?: JSONObject.NULL)
        .put("episodes",JSONArray().also {array ->d.episodes.forEach {array.put(JSONObject().put("id",it.id).put("start",it.startSeconds).put("end",it.endSeconds).put("label",it.label).put("purpose",it.purpose).put("companions",it.companions))}})
    private suspend fun saveEpisodes(action:ReviewAction.SaveEpisodes) {
        val d=requireNotNull(ui.episodes);require(d.id==action.draftId && d.editVersion==action.editVersion && d.changed && d.conflict==null && d.source==action.mutation.source)
        val lease=editorGate.begin(ticket(),d.source,action.mutation.requestId)
        try {
            set(ui.copy(canMutate=false));draftJobs.remove(d.id)?.cancel()
            check(saveEpisodeDraftNow(d));check(editorGate.owns(lease) && ui.episodes?.id==d.id && ui.episodes?.editVersion==d.editVersion)
            mutate(action.mutation,lease) {s ->repo().saveEpisodes(s,ReviewEpisodeDocument(s,requireNotNull(d.documentRevision),s.sourceRevision,d.staleSource,d.tripLabel,
                d.episodes.map {ReviewEpisodeRange(it.id,it.startSeconds,it.endSeconds,it.label,it.purpose,it.companions)}),action.mutation.requestId,true,action.reviewedSource)}
            discardStoredDraft(d.id)
            if(ui.episodes?.id==d.id && ui.episodes?.editVersion==d.editVersion)set(ui.copy(episodes=null))
            loadContext(action.mutation.source.recordingId,false,restore=false)
        } finally {finishEditor(lease)}
    }
    private suspend fun restoreEpisodeDraft(id:String) {
        if(ui.episodes?.changed==true || mutationPending)return
        val current=repo().entry(id) ?: return
        val restored=io {
            repo().drafts().filter {it.operation==NativeOperation.EPISODES && it.source.recordingId==id}.maxByOrNull {it.updatedAtMs}?.let {saved ->
                val value=JSONObject(saved.document);require(value.getString("kind")=="episodes")
                val array=value.getJSONArray("episodes");require(array.length()<=64)
                val rows=(0 until array.length()).map {i ->val e=array.getJSONObject(i);ReviewEpisode(e.getString("id"),e.getDouble("start"),e.getDouble("end"),e.getString("label"),e.getString("purpose"),e.getString("companions"))}
                val revision=value.getString("document_revision");val conflict=if(saved.source!=current.source || revision!=current.episodes?.revision)"Source or episode metadata changed. Draft retained; explicitly reload before saving." else null
                ReviewEpisodeDraft(saved.id,saved.source.presentation(),value.getLong("edit_version"),revision,value.getString("trip_label"),rows,true,current.episodes?.stale==true,conflict)
            }
        } ?: return
        if(ui.selectedId!=id || ui.episodes?.changed==true || mutationPending || source(id)!=current.source)return
        draftWrites.track(restored.id,restored.editVersion);set(ui.copy(episodes=restored))
    }
    private fun readFile(uri:String,limit:Int)=openInput(uri).use {input ->NativeHostJson.read(requireNotNull(input),limit)}
    private fun allowedObservation(row:JSONObject):Boolean {
        val key=row.optString("key");val excluded=setOf("health","vitals","medical","sleep","fitness","wellness","symptom","diagnosis","medication","mental","mood","sexual","reproductive","heart","blood","oxygen","glucose")
        return listOf("radio.","presence.","weather.","device.","environment.","home.","signal.").any {key.startsWith(it)} && key.split('.').none {part ->excluded.any {part.lowercase().contains(it)}}
    }
    private suspend fun importContext(id:String,uri:String) {
        capability(ReviewCapability.CONTEXT);val s=source(id)
        val (input,choices,label)=io {
            val value=readFile(uri,256*1024);val observations=value.getJSONArray("observations");require(observations.length()<=2048)
            val choices=(0 until observations.length()).mapNotNull {i ->(observations.opt(i) as? JSONObject)?.takeIf {allowedObservation(it)}?.let {row ->ReviewObservation(i,row.optString("key"),evidenceLines(row))}}
            Triple(Import(UUID.randomUUID().toString(),s,ReviewDocument.parse(value.toString())),choices,value.optString("id","Signal Station record"))
        }
        if(ui.selectedId!=id || source(id)!=s)return
        contextInput=input;contextPreview=null
        set(ui.copy(contextImport=ReviewContextImport(input.id,s.presentation(),label,choices),evidence=null,error=null))
    }
    private suspend fun previewContext(importId:String) {
        val input=requireNotNull(contextInput);require(input.id==importId && input.selected.isNotEmpty())
        val selected=input.selected.toList().sorted()
        val (preview,lines)=io {
            val value=input.record.value();val original=value.getJSONArray("observations")
            val rows=JSONArray();repeat(original.length()) {i ->rows.put(if(i in selected)original.getJSONObject(i) else JSONObject.NULL)}
            val keys=selected.map {original.getJSONObject(it).getString("key")}.toSet()
            val coverage=value.optJSONArray("coverage") ?: JSONArray()
            val safe=JSONObject().put("id",value.get("id")).put("createdAt",value.get("createdAt")).put("observations",rows)
                .put("coverage",JSONArray().also {array ->repeat(coverage.length()) {i ->coverage.optJSONObject(i)?.takeIf {it.optString("key") in keys}?.let {array.put(it)}}})
            val result=repo().contextPreview(input.source,ReviewDocument.parse(safe.toString()),selected)
            result to evidenceLines(result.document.value())
        }
        if(contextInput===input && input.selected==selected.toSet() && ui.selectedId==input.source.recordingId) {
            contextPreview=preview;contextDeadline=android.os.SystemClock.elapsedRealtime()+(preview.expiresInSeconds*1000).toLong()
            set(ui.copy(contextImport=ui.contextImport?.copy(preview=UiContextPreview(preview.previewDigest,"Expires in ${preview.expiresInSeconds.toInt()} seconds",lines))))
        }
    }
    private suspend fun showWatch(s:NativeSource,intent:ReviewWatchIntent) {
        require(intent.recordingId==s.recordingId && intent.revision==s.revision)
        val preview=io {repo().watchPreview(s,intent)};if(ui.selectedId!=s.recordingId)return
        watchPreview=preview;watchDeadline=android.os.SystemClock.elapsedRealtime()+((watchPreview?.expiresInSeconds ?: 0.0)*1000).toLong();preparedReceipt=null;render()
    }
    private suspend fun confirmWatch(action:ReviewAction.ConfirmWatch) {
        val preview=requireNotNull(watchPreview);require(preview.previewDigest==action.previewDigest)
        val result=mutate(action.mutation) {s ->require(s==preview.source);repo().confirmWatch(preview,if(action.effect==ReviewWatchEffect.OPEN)ReviewWatchAction.OPEN else ReviewWatchAction.BOOKMARK,action.mutation.requestId,true)}
        if(ui.selectedId!=preview.source.recordingId || source(preview.source.recordingId)!=result.currentSource)return
        if(action.effect==ReviewWatchEffect.OPEN) {
            val receipt=requireNotNull(result.result).value().getJSONObject("receipt")
            preparedReceipt=result.currentSource to receipt.getString("id")
            set(ui.copy(watch=ui.watch.copy(preparedRecordingId=result.currentSource.recordingId,preparedPositionMs=(preview.startSeconds*1000).toLong(),detail="Full recording prepared. Open the reviewed source explicitly; no audio plays automatically.")))
        } else set(ui.copy(watch=ui.watch.copy(detail="Source bookmark saved; no physical watch receipt is claimed.")))
    }
    private suspend fun presentWatch(id:String) {
        val prepared=requireNotNull(preparedReceipt);require(prepared.first.recordingId==id && prepared.first==source(id))
        val selectedAtStart=ui.selectedId
        val position=ui.watch.preparedPositionMs
        set(ui.copy(presentedSource=null,error=null))
        io {repo().open(id);repo().loadTranscript(id)
            var pages=1
            while(repo().entry(id)?.let {it.nextTranscript!=null && (it.transcript.lastOrNull()?.endSeconds ?: 0.0)<position/1000.0}==true) {
                require(++pages<=100);repo().loadTranscript(id)
            }
        }
        if(ui.selectedId!=selectedAtStart || preparedReceipt!=prepared || source(id)!=prepared.first)return
        set(ui.copy(selectedId=id,watch=ui.watch.copy(detail="Reviewed source loaded without autoplay. Presentation receipt awaits the visible source acknowledgement.")))
        render();publishPresented(id,position,prepared.second)
    }
    private suspend fun publishPresented(id:String,position:Long,receiptId:String?) {
        val ticket=ticket();val expected=source(id);val entry=requireNotNull(repo().entry(id))
        val dto=withContext(ioDispatcher) {ReviewSourcePresentation(expected.presentation(),entry.recording.title ?: "Reviewer source",entry.recording.summary?.text,
            entry.transcript.map {it.presentation()},entry.nextTranscript!=null,position,receiptId)}
        generation.requireCurrent(ticket);repo().requireCurrent(expected)
        if(ui.selectedId!=id)return
        val currentReceipt=receiptId.takeIf {preparedReceipt==(expected to it)}
        set(ui.copy(presentedSource=dto.copy(receiptId=currentReceipt)))
    }
    private suspend fun mutate(mutation:ReviewMutation,frozen:ReviewEditorGate.Lease?=null,action:(NativeSource)->ReviewMutationResult):ReviewMutationResult {
        require(taskForms.values.none {it.source.recordingId==mutation.source.recordingId && it.storageError!=null}) {"Recover encrypted task draft storage before a business mutation"}
        require(mutation.reviewed);UUID.fromString(mutation.requestId).also {require(it.toString()==mutation.requestId)}
        val ticket=ticket();val s=source(mutation.source)
        val lease=frozen ?: editorGate.begin(ticket,mutation.source,mutation.requestId)
        require(editorGate.owns(lease) && lease.generation==ticket && lease.source==mutation.source && lease.requestId==mutation.requestId)
        set(ui.copy(canMutate=false,operation=UiOperation(mutation.requestId,ReviewOperationState.PENDING,"Saving this reviewed request once…"),error=null))
        try {
            val result=io {action(s)}
            generation.requireCurrent(ticket)
            set(ui.copy(operation=UiOperation(mutation.requestId,ReviewOperationState.COMPLETE,"Verified durable request receipt; current source updated.")))
            render();return result
        } catch(e:Exception) {
            if(ticket==generation.get() && e !is CancellationException) {
                val definite=e is ReviewRejected || e is ReviewConflict || e is ReviewSourceUnavailable || e is NativeReadDenied
                set(ui.copy(operation=UiOperation(mutation.requestId,if(definite)ReviewOperationState.CONFLICT else ReviewOperationState.UNCERTAIN,
                    if(definite)"Request was rejected; draft retained. Reload current source before a new review." else "Outcome uncertain. Inspect this saved request; do not repeat it.")))
            }
            throw e
        } finally {if(frozen==null)finishEditor(lease)}
    }
    private suspend fun render() {
        val r=repository ?: return;if(authorityChanging)return;val ticket=coroutineContext[ReviewWorkTicket]?.generation ?: generation.get();if(ticket!=generation.get())return;val display=r.displayEpoch
        val snapshot=runCatching {r.authority.snapshot()}.getOrElse {
            generation.incrementAndGet();set(ReviewUiState(access=AccessState.UNAVAILABLE,accessDetail="Encrypted review access needs recovery; capture remains separate.",canImport=false));return
        }
        if(snapshot==null) {set(ReviewUiState(access=if(r.authority.epoch==0L)AccessState.UNCONFIGURED else AccessState.REVOKED));return}
        val selected=ui.selectedId;val uiSnapshot=ui;val previewSnapshot=watchPreview;val previewDeadline=watchDeadline
        val projection=withContext(ioDispatcher) {
            val entries=r.entries();val entry=entries.firstOrNull {it.recording.id==selected}
            val history=entry?.history.orEmpty().map {h ->UiHistory(h.versionId,h.kind,dateLabel(h.createdAtMs),h.actor,h.reason,h.sourceRevision,h.parentVersionId,h.payloadDigest)}
            val detail=entry?.historyVersion?.let {h ->
                val v=h.metadata;val payload=h.payload.value();val text=segments(payload)
                val other=JSONObject(payload.toString());other.remove("transcript");other.remove("segments")
                ReviewHistoryDetail(UiHistory(v.versionId,v.kind,dateLabel(v.createdAtMs),v.actor,v.reason,v.sourceRevision,v.parentVersionId,v.payloadDigest),evidenceLines(other),text,canCopyTranscript=text.isNotEmpty() && "corrections" in snapshot.capabilities)
            }
            val episode=entry?.episodes?.let {d ->ReviewEpisodeDraft(UUID.nameUUIDFromBytes("${d.source.binding}/${d.source.recordingId}/${d.revision}".toByteArray()).toString(),d.source.presentation(),1,d.revision,d.tripLabel,d.episodes.map {ReviewEpisode(it.id,it.startSeconds,it.endSeconds,it.label,it.purpose,it.companions)},staleSource=d.stale)}
            val evidence=entry?.evidencePreview?.presentation()
            val watched=entry?.watchPreview?.let {p ->UiWatchPreview(p.source.presentation(),p.previewDigest,p.title,p.text,p.startSeconds,p.endSeconds,"The existing excerpt grant is checked again at confirmation; Open includes the full selected recording.",p.grantName ?: "Selected excerpt grant","Expires in ${p.expiresInSeconds.toInt()} seconds",previewSnapshot==p && android.os.SystemClock.elapsedRealtime()<previewDeadline)}
            uiSnapshot.copy(access=AccessState.READY,accessDetail="Selected existing recordings · separate native review permission · expires ${dateLabel(snapshot.expiresAtMs)}",
                authorityKey="${snapshot.binding.localEpoch}/${snapshot.binding.readerId}/${snapshot.binding.readerEpoch}",origin=snapshot.binding.origin,
                capabilities=snapshot.capabilities.map {ReviewCapability.valueOf(it.uppercase())}.toSet(),canImport=true,canRefresh=true,loading=false,
                recordings=entries.map {e ->ReviewRecording(e.source.presentation(),e.recording.title ?: "Recording · ${e.recording.id.takeLast(6)}",dateLabel(e.recording.startedAtMs),e.recording.durationSeconds)},
                tasks=entry?.tasks.orEmpty().map {task ->UiTask(task.id,task.text,task.approved,task.dismissed,task.due,task.taskRevision,task.sourceChanged,if(task.sourceTimingAvailable)"Source ${task.sourceStart ?: 0.0} seconds" else "Source timing unavailable or changed")},
                tasksLoaded=entry?.tasksLoaded==true,canLoadMoreTasks=entry?.nextTasks!=null,history=history,historyLoaded=entry?.historyLoaded==true,canLoadMoreHistory=entry?.nextHistory!=null,historyDetail=detail,
                episodes=episode,contexts=entry?.contexts.orEmpty().map {c ->val doc=c.document.value();ReviewSavedContext(c.id,"Selected context",dateLabel((doc.optDouble("imported_at",0.0)*1000).toLong()),evidenceLines(doc))},
                contextsLoaded=entry?.contextsLoaded==true,canLoadMoreContexts=entry?.nextContexts!=null,evidence=evidence,watch=ui.watch.copy(preview=watched),canMutate=!mutationPending && entry!=null)
        }
        if(!current(ticket,snapshot.binding) || display!=r.displayEpoch || selected!=ui.selectedId)return
        // Dirty editable state is controller-owned; reads never replace it.
        val selectedAvailable=projection.recordings.any {it.source.recordingId==selected}
        set(projection.copy(draft=ui.draft.takeIf {selectedAvailable},episodes=ui.episodes?.takeIf {selectedAvailable && it.changed && it.source.recordingId==selected} ?: projection.episodes,
            contextImport=ui.contextImport.takeIf {selectedAvailable},operation=ui.operation,error=ui.error,
            taskDrafts=if(selectedAvailable)projection.tasks.mapNotNull {task ->taskForms.values.firstOrNull {it.taskId==task.id && it.source.recordingId==selected}} else emptyList(),
            canMutate=!mutationPending && selectedAvailable && taskForms.values.none {it.source.recordingId==selected && it.storageError!=null},
            presentedSource=ui.presentedSource?.takeIf {p ->projection.recordings.any {it.source==p.source}}))
    }
}
