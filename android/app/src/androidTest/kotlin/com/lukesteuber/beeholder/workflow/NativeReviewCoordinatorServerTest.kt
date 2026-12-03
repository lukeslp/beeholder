package com.lukesteuber.beeholder.workflow

import android.content.Context
import android.os.Looper
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.lukesteuber.beeholder.nativereview.NativeReviewerEnrollment
import com.lukesteuber.beeholder.ui.*
import kotlinx.coroutines.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference
import javax.crypto.SecretKey
import javax.crypto.spec.SecretKeySpec

/** Explicit fixture only: the parent supplies a synthetic Python server, emulator
 * adb-reverse, and these exact cache files. No device/server discovery or process
 * is started here. Storage, key, input and IO hooks isolate this coordinator from
 * collector/controller/Keystore state. Present/Acknowledge below prove workflow
 * DTO publication and client-reported receipts, not Activity visibility or watch delivery. */
@RunWith(AndroidJUnit4::class)
class NativeReviewCoordinatorServerTest {
    private fun uuid()=UUID.randomUUID().toString()
    private class Harness(private val context:Context,private val storage:File,private val inputs:Map<String,File>,
        private val worker:CoroutineDispatcher,private val key:SecretKey):AutoCloseable {
        private val latest=AtomicReference(ReviewUiState(loading=true,canImport=false))
        private val published=AtomicLong()
        val keyLoads=AtomicInteger();val syncs=AtomicInteger();val failNextDraftSync=AtomicBoolean()
        val opened=ConcurrentHashMap.newKeySet<String>()
        val sourceChanges=CopyOnWriteArrayList<Pair<String,String?>>()
        private var job:Job?=null
        private lateinit var coordinator:NativeReviewCoordinator
        private fun offMain() {check(Looper.myLooper()!=Looper.getMainLooper());check(Thread.currentThread().name.startsWith("beeholder-review-fixture-io"))}
        fun start() {
            latest.set(ReviewUiState(loading=true,canImport=false))
            InstrumentationRegistry.getInstrumentation().runOnMainSync {
                val next=SupervisorJob();job=next
                coordinator=NativeReviewCoordinator(context,CoroutineScope(next+Dispatchers.Main.immediate),
                    sourceChanged={id,revision ->sourceChanges.add(id to revision)},
                    publish={state ->check(Looper.myLooper()==Looper.getMainLooper());latest.set(state);published.incrementAndGet()},
                    storageRoot=storage,
                    openInput={uri ->offMain();opened.add(uri);requireNotNull(inputs[uri]).inputStream()},
                    syncDirectory={directory ->offMain();syncs.incrementAndGet();if(directory.name=="drafts" && failNextDraftSync.compareAndSet(true,false))throw java.io.IOException("Synthetic task durability failure");FileChannel.open(directory.toPath(),StandardOpenOption.READ).use {it.force(true)}},
                    ioDispatcher=worker,keyProvider={offMain();keyLoads.incrementAndGet();key})
            }
        }
        fun state():ReviewUiState=latest.get()
        private fun await(label:String,after:Long,allowError:Boolean=false,predicate:(ReviewUiState)->Boolean):ReviewUiState {
            val deadline=System.nanoTime()+15_000_000_000L
            do {
                val state=latest.get()
                if(published.get()>after && predicate(state)) {if(!allowError)assertNull("Unexpected workflow error at $label",state.error);return state}
                if(!allowError && published.get()>after && state.error!=null)fail("Workflow $label failed: ${state.error}; operation=${state.operation?.state}")
                Thread.sleep(10)
            } while(System.nanoTime()<deadline)
            val state=latest.get()
            fail("Workflow $label timed out: access=${state.access}, loading=${state.loading}, operation=${state.operation?.state}, error=${state.error}")
            error("Unreachable")
        }
        fun initialized()=await("initialization",-1) {!it.loading && it.canImport}
        fun act(action:ReviewAction,label:String,predicate:(ReviewUiState)->Boolean):ReviewUiState {
            val before=published.get()
            InstrumentationRegistry.getInstrumentation().runOnMainSync {coordinator.dispatch(action)}
            return await(label,before,predicate=predicate)
        }
        fun rejected(action:ReviewAction,label:String):ReviewUiState {
            val before=published.get()
            InstrumentationRegistry.getInstrumentation().runOnMainSync {coordinator.dispatch(action)}
            return await(label,before,true) {it.error!=null}
        }
        fun operation(action:ReviewAction,request:String,label:String,predicate:(ReviewUiState)->Boolean={true})=
            act(action,label) {it.operation?.requestId==request && it.operation?.state==ReviewOperationState.COMPLETE && it.canMutate && predicate(it)}
        fun restart() {close();start();initialized()}
        override fun close() {
            val previous=job ?: return;job=null
            InstrumentationRegistry.getInstrumentation().runOnMainSync {previous.cancel()}
            runBlocking {withTimeout(5000) {previous.join()}}
        }
    }
    private fun source(state:ReviewUiState,id:String)=state.recordings.single {it.source.recordingId==id}.source
    private fun signalFile(root:File):File=File(root,"synthetic-selected-context.json").apply {
        writeText(JSONObject().put("id","synthetic-workflow-signal").put("createdAt",1000)
            .put("question","Synthetic unselected source question").put("answer","Synthetic unselected source answer")
            .put("observations",JSONArray()
                .put(JSONObject().put("key","weather.conditions").put("source","Synthetic weather fixture").put("value","Selected synthetic rain")
                    .put("collectedAt",1000).put("measuredAt",JSONObject.NULL).put("status","unknown"))
                .put(JSONObject().put("key","device.mode").put("source","Synthetic device fixture").put("value","Unselected synthetic private value")
                    .put("collectedAt",1000).put("measuredAt",JSONObject.NULL).put("status","unknown")))
            .put("coverage",JSONArray().put(JSONObject().put("key","weather.conditions").put("status","partial"))).toString())
    }
    private fun loopbackEnrollment(file:File)=file.inputStream().use {NativeReviewerEnrollment.parse(it,true)}.also {
        val origin=it.origin.toHttpUrl()
        require(it.origin.startsWith("http://127.0.0.1:") && origin.scheme=="http" && origin.host=="127.0.0.1" && origin.encodedPath=="/")
        require(!it.audio && it.capabilities==setOf("corrections","tasks","history","context","watch"))
    }
    @Test fun inertEvidenceProjectionReadsTheQuestionFromTheExactUserMessage() {
        val binding=com.lukesteuber.beeholder.nativehost.AuthorityBinding(1,uuid(),uuid(),"http://127.0.0.1:64210/","beeholder-native-reviewer")
        val source=com.lukesteuber.beeholder.nativereview.ReviewSource(binding,"workflow-context","1".repeat(64),"2".repeat(64))
        val content=JSONObject().put("question","What was said?").put("transcript",JSONArray()).toString()
        val value=JSONObject().put("messages",JSONArray()
            .put(JSONObject().put("role","system").put("content","Synthetic evidence rules"))
            .put(JSONObject().put("role","user").put("content",content)))
            .put("manifest",JSONObject()).put("coverage",JSONObject()).put("omissions",JSONObject())
            .put("profile",JSONObject().put("backend","none")).put("inference_sent",false)
        assertFalse(value.has("question"))
        fun preview(value:JSONObject)=com.lukesteuber.beeholder.nativereview.ReviewEvidencePreview(source,
            com.lukesteuber.beeholder.nativereview.ReviewDocument.parse(value.toString()))
        val projected=preview(value).presentation()
        assertEquals("What was said?",projected.question);assertEquals(source.presentation(),projected.source)
        assertFalse(projected.inferenceSent);assertTrue(projected.evidence.any {it.value==content})
        val duplicate=JSONObject(value.toString()).also {it.getJSONArray("messages").getJSONObject(1).put("content","{\"question\":\"first\",\"question\":\"second\"}")}
        assertThrows(IllegalArgumentException::class.java){preview(duplicate).presentation()}
        assertThrows(IllegalArgumentException::class.java){preview(JSONObject(value.toString()).put("inference_sent",true)).presentation()}
        assertThrows(IllegalArgumentException::class.java){preview(JSONObject(value.toString()).put("question","Different question")).presentation()}
    }
    @Test fun coordinatorOwnsReviewedDraftHistoryTasksContextAndExplicitWatchPresentation() {
        val context=ApplicationProvider.getApplicationContext<Context>()
        val first=File(context.cacheDir,"synthetic-workflow-reviewer.json")
        val second=File(context.cacheDir,"synthetic-workflow-second-reviewer.json")
        val watch=File(context.cacheDir,"synthetic-workflow-watch.json")
        assumeTrue("Explicit synthetic workflow fixtures not supplied",listOf(first,second,watch).all {it.isFile})
        val firstEnrollment=loopbackEnrollment(first);val secondEnrollment=loopbackEnrollment(second)
        assertEquals(firstEnrollment.origin,secondEnrollment.origin);assertNotEquals(firstEnrollment.id,secondEnrollment.id)
        val root=File(context.cacheDir,"synthetic-review-coordinator-${uuid()}").apply {check(mkdirs())}
        val storage=File(root,"encrypted-workflow")
        val dispatcher=Executors.newSingleThreadExecutor {Thread(it,"beeholder-review-fixture-io").apply {isDaemon=true}}.asCoroutineDispatcher()
        val key=SecretKeySpec(ByteArray(32){93},"AES")
        val harness=Harness(context,storage,mapOf("fixture:primary" to first,"fixture:replacement" to second,"fixture:watch" to watch,"fixture:context" to signalFile(root)),dispatcher,key)
        try {
            harness.start();harness.initialized()
            var state=harness.act(ReviewAction.ImportAccess("fixture:primary",true),"import") {it.access==AccessState.READY && it.canRefresh && it.recordings.size==3}
            val authorityKey=state.authorityKey;assertTrue(authorityKey!!.contains(firstEnrollment.id))
            assertEquals(setOf("workflow-correct","workflow-context","workflow-watch"),state.recordings.map {it.source.recordingId}.toSet())
            state=harness.act(ReviewAction.Refresh,"refresh") {it.access==AccessState.READY && it.canRefresh && it.recordings.size==3}
            state=harness.act(ReviewAction.SelectRecording("workflow-correct"),"select correction") {it.selectedId=="workflow-correct" && it.canMutate}
            state=harness.act(ReviewAction.BeginEdit("workflow-correct"),"complete editor") {it.draft?.persisted==true && it.draft?.segments?.size==3}
            val initialDraft=state.draft!!;val original=initialDraft.segments
            assertEquals(listOf(0.0,2.0,4.0),original.map {it.startSeconds});assertEquals(listOf(2.0,4.0,6.0),original.map {it.endSeconds})
            assertEquals("Bring seeds.",original[0].text)
            val edited="Synthetic coordinator edited sentence."
            state=harness.act(ReviewAction.EditDraftSegment(initialDraft.id,0,edited),"persist edited segment") {
                it.draft?.id==initialDraft.id && it.draft?.segments?.firstOrNull()?.text==edited && it.draft?.persisted==true && it.draft?.changed==true
            }
            val wordsVersion=state.draft!!.editVersion
            val reviewedSpeaker="Synthetic Speaker A"
            state=harness.act(ReviewAction.EditDraftSpeaker(initialDraft.id,0,"  $reviewedSpeaker  "),"persist explicitly reviewed speaker") {
                it.draft?.id==initialDraft.id && it.draft?.segments?.firstOrNull()?.speaker==reviewedSpeaker && it.draft?.persisted==true
            }
            val editVersion=state.draft!!.editVersion
            assertEquals(wordsVersion+1,editVersion)
            assertEquals(initialDraft.source,state.draft!!.source)
            assertEquals(original.map {it.startSeconds to it.endSeconds},state.draft!!.segments.map {it.startSeconds to it.endSeconds})
            assertEquals(original.drop(1),state.draft!!.segments.drop(1))
            assertTrue(storage.walkTopDown().filter {it.isFile}.all {!it.readBytes().toString(Charsets.ISO_8859_1).contains(edited)})
            assertTrue(storage.walkTopDown().filter {it.isFile}.all {!it.readBytes().toString(Charsets.ISO_8859_1).contains(reviewedSpeaker)})
            val supersededWordsRequest=uuid()
            state=harness.rejected(ReviewAction.SaveCorrection(ReviewMutation(initialDraft.source,supersededWordsRequest,true),initialDraft.id,wordsVersion),"reject correction reviewed before speaker edit")
            assertNotEquals(supersededWordsRequest,state.operation?.requestId)
            assertEquals(editVersion,state.draft!!.editVersion);assertEquals(reviewedSpeaker,state.draft!!.segments[0].speaker)
            harness.restart()
            harness.act(ReviewAction.Refresh,"restart refresh") {it.access==AccessState.READY && it.recordings.size==3}
            state=harness.act(ReviewAction.SelectRecording("workflow-correct"),"restore encrypted draft") {it.selectedId=="workflow-correct" && it.canMutate && it.draft?.persisted==true && it.draft?.id==initialDraft.id}
            val restored=state.draft!!;assertEquals(editVersion,restored.editVersion);assertEquals(edited,restored.segments[0].text);assertNull(restored.conflict)
            assertEquals(reviewedSpeaker,restored.segments[0].speaker)
            assertEquals(original.map {it.startSeconds to it.endSeconds},restored.segments.map {it.startSeconds to it.endSeconds})
            val correctionRequest=uuid()
            state=harness.operation(ReviewAction.SaveCorrection(ReviewMutation(restored.source,correctionRequest,true),restored.id,restored.editVersion),correctionRequest,"save edited correction") {
                it.draft==null && source(it,"workflow-correct").revision!=restored.source.revision
            }
            var correctedSource=source(state,"workflow-correct");assertNotEquals(restored.source.sourceRevision,correctedSource.sourceRevision)
            assertTrue(harness.sourceChanges.any {it.first=="workflow-correct" && it.second==correctedSource.revision})
            state=harness.act(ReviewAction.BeginEdit("workflow-correct"),"load saved words and speaker from server") {
                it.draft?.persisted==true && it.draft?.segments?.firstOrNull()?.speaker==reviewedSpeaker
            }
            val speakerDraft=state.draft!!
            assertEquals(correctedSource,speakerDraft.source);assertFalse(speakerDraft.changed)
            assertEquals(edited,speakerDraft.segments[0].text)
            state=harness.act(ReviewAction.EditDraftSpeaker(speakerDraft.id,0,""),"persist explicit unknown speaker") {
                it.draft?.id==speakerDraft.id && it.draft?.segments?.firstOrNull()?.speaker==null && it.draft?.changed==true && it.draft?.persisted==true
            }
            val unknownDraft=state.draft!!
            assertEquals(speakerDraft.editVersion+1,unknownDraft.editVersion)
            assertEquals(edited,unknownDraft.segments[0].text)
            assertEquals(speakerDraft.segments.map {it.startSeconds to it.endSeconds},unknownDraft.segments.map {it.startSeconds to it.endSeconds})
            assertEquals(speakerDraft.segments.drop(1),unknownDraft.segments.drop(1))
            val unknownRequest=uuid()
            state=harness.operation(ReviewAction.SaveCorrection(ReviewMutation(unknownDraft.source,unknownRequest,true),unknownDraft.id,unknownDraft.editVersion),unknownRequest,"save reviewed unknown speaker") {
                it.draft==null && source(it,"workflow-correct").revision!=unknownDraft.source.revision
            }
            correctedSource=source(state,"workflow-correct")
            assertNotEquals(unknownDraft.source.sourceRevision,correctedSource.sourceRevision)
            state=harness.act(ReviewAction.BeginEdit("workflow-correct"),"reload server-confirmed unknown speaker") {
                it.draft?.persisted==true && it.draft?.source==correctedSource
            }
            val unknownReloaded=state.draft!!
            assertNull(unknownReloaded.segments[0].speaker);assertEquals(edited,unknownReloaded.segments[0].text)
            assertEquals(original.map {it.startSeconds to it.endSeconds},unknownReloaded.segments.map {it.startSeconds to it.endSeconds})
            harness.act(ReviewAction.DiscardDraft(unknownReloaded.id),"close unchanged server-confirmed speaker draft") {it.draft==null && it.canMutate}
            state=harness.act(ReviewAction.LoadHistory("workflow-correct"),"load history") {it.historyLoaded && it.history.isNotEmpty()}
            var historyPages=1
            while(state.canLoadMoreHistory) {require(++historyPages<=10);state=harness.act(ReviewAction.LoadHistory("workflow-correct",true),"more history") {it.historyLoaded}}
            val candidates=state.history.filter {it.kind=="transcript"};assertTrue(candidates.isNotEmpty())
            var historicalId:String?=null
            for(version in candidates) {
                state=harness.act(ReviewAction.OpenHistory("workflow-correct",version.id),"historical detail") {it.historyDetail?.version?.id==version.id}
                if(state.historyDetail!!.segments==original) {historicalId=version.id;break}
            }
            val oldVersion=requireNotNull(historicalId) {"Original synthetic transcript missing from immutable history"}
            assertTrue(state.historyDetail!!.canCopyTranscript)
            state=harness.act(ReviewAction.CopyHistoryTranscript("workflow-correct",oldVersion),"copy history into current draft") {it.draft?.fromHistory==oldVersion && it.draft?.changed==true && it.draft?.persisted==true}
            val copy=state.draft!!;assertEquals(correctedSource,copy.source);assertEquals(original,copy.segments)
            val copyRequest=uuid()
            state=harness.operation(ReviewAction.SaveCorrection(ReviewMutation(copy.source,copyRequest,true),copy.id,copy.editVersion),copyRequest,"save copied transcript as new correction") {it.draft==null && source(it,"workflow-correct").revision!=copy.source.revision}
            val copiedSource=source(state,"workflow-correct");assertNotEquals(initialDraft.source.sourceRevision,copiedSource.sourceRevision)
            state=harness.act(ReviewAction.LoadTasks("workflow-correct"),"load tasks") {it.tasksLoaded && it.tasks.any {task ->task.text=="Bring seeds."}}
            var task=state.tasks.first {it.text=="Bring seeds."}
            val enteredTask="Bring seeds after encrypted task restart."
            harness.failNextDraftSync.set(true)
            state=harness.act(ReviewAction.EditTaskText(copiedSource,task.id,task.taskRevision,enteredTask),"surface task draft storage failure") {it.taskDrafts.any {d ->d.taskId==task.id && d.text==enteredTask && d.storageError!=null}}
            assertFalse(state.canMutate);val failedDraft=state.taskDrafts.single {it.taskId==task.id};assertFalse(failedDraft.persisted)
            val blockedRequest=uuid()
            state=harness.rejected(ReviewAction.SaveTask(ReviewMutation(copiedSource,blockedRequest,true),task.id,task.taskRevision,failedDraft.text,true,null,failedDraft.id,failedDraft.editVersion),"block task mutation after failed draft persistence")
            assertNotEquals(blockedRequest,state.operation?.requestId);assertFalse(state.canMutate)
            state=harness.act(ReviewAction.RetryTaskDraftSave(failedDraft.id,failedDraft.editVersion),"retry only encrypted task persistence") {it.canMutate && it.taskDrafts.any {d ->d.taskId==task.id && d.persisted && d.storageError==null}}
            state=harness.act(ReviewAction.EditTaskApproval(copiedSource,task.id,task.taskRevision,true),"persist task approval choice") {it.taskDrafts.any {d ->d.taskId==task.id && d.approved && d.persisted}}
            val taskDraft=state.taskDrafts.single {it.taskId==task.id}
            harness.restart();harness.act(ReviewAction.Refresh,"task restart refresh") {it.access==AccessState.READY && it.recordings.size==3}
            state=harness.act(ReviewAction.SelectRecording("workflow-correct"),"task restart select") {it.selectedId=="workflow-correct" && it.canMutate}
            assertTrue(state.taskDrafts.isEmpty());assertFalse(state.tasksLoaded);assertNull(state.operation)
            state=harness.act(ReviewAction.LoadTasks("workflow-correct"),"restore only explicitly loaded task") {it.tasksLoaded && it.taskDrafts.any {d ->d.id==taskDraft.id && d.persisted}}
            var restoredTask=state.taskDrafts.single {it.id==taskDraft.id}
            assertEquals(enteredTask,restoredTask.text);assertTrue(restoredTask.approved);assertEquals(taskDraft.editVersion,restoredTask.editVersion);assertNull(restoredTask.conflict)
            task=state.tasks.single {it.id==task.id}
            val omittedIdentityRequest=uuid()
            state=harness.rejected(ReviewAction.SaveTask(ReviewMutation(copiedSource,omittedIdentityRequest,true),task.id,task.taskRevision,restoredTask.text,restoredTask.approved,null),"reject omitted encrypted task draft identity")
            assertNotEquals(omittedIdentityRequest,state.operation?.requestId);assertEquals(restoredTask,state.taskDrafts.single {it.id==restoredTask.id})
            val taskRequest=uuid()
            state=harness.operation(ReviewAction.SaveTask(ReviewMutation(copiedSource,taskRequest,true),task.id,task.taskRevision,restoredTask.text,restoredTask.approved,null,restoredTask.id,restoredTask.editVersion),taskRequest,"approve restored task") {it.tasksLoaded && it.tasks.any {row ->row.id==task.id && row.text==enteredTask && row.approved && !row.dismissed}}
            task=state.tasks.single {it.id==task.id}
            val retainedInput="Synthetic unsaved task before dismissal."
            state=harness.act(ReviewAction.EditTaskText(copiedSource,task.id,task.taskRevision,retainedInput),"retain inputs before task revision change") {it.taskDrafts.any {d ->d.text==retainedInput && d.persisted}}
            restoredTask=state.taskDrafts.single {it.taskId==task.id};val dismissRequest=uuid()
            state=harness.operation(ReviewAction.SetTaskDismissed(ReviewMutation(copiedSource,dismissRequest,true),task.id,task.taskRevision,true,restoredTask.id,restoredTask.editVersion),dismissRequest,"dismiss task without losing entered inputs") {it.tasksLoaded && it.tasks.any {row ->row.id==task.id && row.dismissed} && it.taskDrafts.any {d ->d.text==retainedInput && d.conflict!=null}}
            task=state.tasks.single {it.id==task.id}
            state=harness.act(ReviewAction.ResetTaskDraft("workflow-correct",task.id),"explicit task conflict reset") {it.taskDrafts.any {d ->d.taskId==task.id && d.text==enteredTask && d.conflict==null && d.persisted && !d.changed}}
            restoredTask=state.taskDrafts.single {it.taskId==task.id};assertEquals(task.taskRevision,restoredTask.taskRevision);assertEquals(task.approved,restoredTask.approved)
            val undoRequest=uuid()
            state=harness.operation(ReviewAction.SetTaskDismissed(ReviewMutation(copiedSource,undoRequest,true),task.id,task.taskRevision,false,restoredTask.id,restoredTask.editVersion),undoRequest,"undo task dismissal after reset") {it.tasksLoaded && it.tasks.any {row ->row.id==task.id && row.approved && !row.dismissed}}


            harness.act(ReviewAction.SelectRecording("workflow-context"),"select context") {it.selectedId=="workflow-context" && it.canMutate}
            state=harness.act(ReviewAction.LoadContext("workflow-context"),"load episode document") {it.contextsLoaded && it.episodes!=null}
            val episodeDraft=state.episodes!!
            harness.act(ReviewAction.EditTripLabel(episodeDraft.id,"Synthetic coordinator assertion"),"edit trip label") {it.episodes?.tripLabel=="Synthetic coordinator assertion" && it.episodes?.changed==true}
            state=harness.act(ReviewAction.PutEpisode(episodeDraft.id,ReviewEpisode("workflow-range",0.0,4.0,"Synthetic range","Synthetic purpose assertion","Synthetic companion assertion")),"edit virtual range") {it.episodes?.episodes?.any {range ->range.id=="workflow-range"}==true}
            val ranges=state.episodes!!;val episodeRequest=uuid()
            state=harness.operation(ReviewAction.SaveEpisodes(ReviewMutation(ranges.source,episodeRequest,true),ranges.id,ranges.editVersion),episodeRequest,"save episode document") {it.episodes?.changed==false && it.episodes?.tripLabel=="Synthetic coordinator assertion" && it.episodes?.episodes?.singleOrNull()?.endSeconds==4.0}
            val contextSource=source(state,"workflow-context")
            state=harness.act(ReviewAction.ImportContextFile("workflow-context","fixture:context"),"import supplied observations") {it.contextImport?.observations?.size==2}
            val imported=state.contextImport!!;assertTrue(imported.selectedIndices.isEmpty());assertNull(imported.preview)
            harness.act(ReviewAction.SelectObservation(imported.id,0,true),"explicitly select observation") {it.contextImport?.selectedIndices==setOf(0) && it.contextImport?.preview==null}
            state=harness.act(ReviewAction.PreviewContextImport(imported.id),"preview exact selected context") {it.contextImport?.preview!=null}
            val preview=state.contextImport!!.preview!!;val previewText=preview.evidence.joinToString(" ") {it.value}
            assertTrue(previewText.contains("Selected synthetic rain"));assertFalse(previewText.contains("Unselected synthetic private value"));assertFalse(previewText.contains("Synthetic unselected source answer"))
            val contextRequest=uuid()
            state=harness.operation(ReviewAction.SaveContextImport(ReviewMutation(contextSource,contextRequest,true),imported.id,preview.digest),contextRequest,"save selected context") {it.contextImport==null && it.contextsLoaded && it.contexts.size==1}
            val contextId=state.contexts.single().id
            state=harness.act(ReviewAction.PreviewEvidence(contextSource,"What was said?",listOf("workflow-range"),listOf(contextId),true),"inert evidence preview") {it.evidence?.question=="What was said?"}
            assertFalse(state.evidence!!.inferenceSent);assertTrue(state.evidence!!.evidence.isNotEmpty())
            val deleteRequest=uuid()
            harness.operation(ReviewAction.DeleteContext(ReviewMutation(contextSource,deleteRequest,true),contextId),deleteRequest,"delete selected context") {it.contextsLoaded && it.contexts.none {saved ->saved.id==contextId}}

            harness.act(ReviewAction.SelectRecording("workflow-watch"),"select watch source") {it.selectedId=="workflow-watch" && it.canMutate}
            state=harness.act(ReviewAction.ImportWatchFile("workflow-watch","fixture:watch"),"review scoped watch file") {it.watch.preview?.canConfirm==true}
            val watched=state.watch.preview!!;assertEquals(2.0,watched.startSeconds,0.0);assertEquals(4.0,watched.endSeconds,0.0);assertEquals("Selected synthetic excerpt.",watched.text)
            assertNull(state.watch.preparedRecordingId);assertNull(state.presentedSource)
            val openRequest=uuid()
            state=harness.operation(ReviewAction.ConfirmWatch(ReviewMutation(watched.source,openRequest,true),watched.digest,ReviewWatchEffect.OPEN),openRequest,"confirm prepared watch handoff") {it.watch.preparedRecordingId=="workflow-watch" && it.presentedSource==null}
            assertEquals(2000L,state.watch.preparedPositionMs)
            state=harness.act(ReviewAction.PresentWatchSource("workflow-watch"),"publish prepared source explicitly") {it.presentedSource?.source==watched.source && it.presentedSource?.receiptId!=null}
            val displayed=state.presentedSource!!;assertEquals(2000L,displayed.positionMs);assertTrue(displayed.segments.any {it.startSeconds==2.0 && it.text==watched.text})
            assertEquals(openRequest,state.operation!!.requestId)
            state=harness.act(ReviewAction.AcknowledgeWatchPresentation("workflow-watch",displayed.receiptId!!),"acknowledge published source DTO") {
                it.operation?.state==ReviewOperationState.COMPLETE && it.operation?.requestId!=openRequest && it.canMutate && it.presentedSource?.receiptId==null
            }
            val acknowledgement=state.operation!!.requestId
            harness.act(ReviewAction.InspectOperation(acknowledgement),"inspect metadata receipt") {it.operation?.requestId==acknowledgement && it.operation?.state==ReviewOperationState.COMPLETE}

            harness.act(ReviewAction.SelectRecording("workflow-context"),"prepare replacement draft") {it.selectedId=="workflow-context" && it.canMutate}
            state=harness.act(ReviewAction.BeginEdit("workflow-context"),"open replacement editor") {it.draft?.persisted==true}
            val superseded=state.draft!!;val supersededText="Synthetic superseded reviewer draft"
            harness.act(ReviewAction.EditDraftSegment(superseded.id,0,supersededText),"persist old-authority draft") {it.draft?.segments?.firstOrNull()?.text==supersededText && it.draft?.persisted==true}
            state=harness.act(ReviewAction.ImportAccess("fixture:replacement",true),"replace reviewer authority") {it.access==AccessState.READY && it.canRefresh && it.authorityKey!=authorityKey && it.authorityKey?.contains(secondEnrollment.id)==true}
            assertNull(state.selectedId);assertNull(state.draft);assertNull(state.episodes);assertTrue(state.contexts.isEmpty());assertNull(state.watch.preview);assertNull(state.presentedSource)
            harness.act(ReviewAction.SelectRecording("workflow-context"),"select replacement-authorized source") {it.selectedId=="workflow-context" && it.canMutate}
            state=harness.act(ReviewAction.BeginEdit("workflow-context"),"fresh editor after replacement") {it.draft?.persisted==true}
            assertNotEquals(superseded.id,state.draft!!.id);assertFalse(state.draft!!.changed);assertFalse(state.draft!!.segments.any {it.text==supersededText})
            assertEquals(3,harness.keyLoads.get());assertTrue(harness.syncs.get()>0)
            assertEquals(setOf("fixture:primary","fixture:replacement","fixture:context","fixture:watch"),harness.opened.toSet())
        } finally {
            try {harness.close()} finally {dispatcher.close();root.walkBottomUp().forEach {it.delete()}}
        }
    }
}
