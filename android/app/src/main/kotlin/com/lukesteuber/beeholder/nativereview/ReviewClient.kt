package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.net.Proxy
import java.util.UUID
import java.util.concurrent.TimeUnit

class ReviewSourceUnavailable:java.io.IOException("The selected reviewer source is unavailable; other enrolled sources are unchanged")
class ReviewRejected(val status:Int,val code:String?):java.io.IOException("Review request was rejected ($status); draft remains available")

/** Synchronous IO-only reviewer routes. No retry, owner fallback, redirects or implicit mutation. */
class ReviewClient(val authority:NativeAuthorityStore,http:OkHttpClient=OkHttpClient()) {
    private val client=http.newBuilder().apply {interceptors().clear();networkInterceptors().clear()}
        .eventListener(EventListener.NONE).followRedirects(false).followSslRedirects(false).proxy(Proxy.NO_PROXY)
        .authenticator(Authenticator.NONE).proxyAuthenticator(Authenticator.NONE).cookieJar(CookieJar.NO_COOKIES).cache(null)
        .retryOnConnectionFailure(false).connectTimeout(10,TimeUnit.SECONDS).readTimeout(20,TimeUnit.SECONDS).callTimeout(30,TimeUnit.SECONDS).build()
    init {require(authority.profile==NativeAuthorityProfile.REVIEWER)}
    private fun snapshot(capability:String?=null)= (authority.snapshot() ?: throw NativeReadUnavailable("Import native reviewer enrollment first")).also {
        require(it.binding.kind==NativeAuthorityProfile.REVIEWER.kind && !it.audio)
        if(capability!=null)require(capability in it.capabilities) {"Reviewer capability is not enrolled"}
    }
    private fun id(value:String)=value.also {require(it.matches(Regex("[A-Za-z0-9_-]{1,64}")))}
    private fun hash(value:String)=value.also {require(validHash(it))}
    private fun uuid(value:String)=value.also {require(UUID.fromString(it).toString()==it)}
    private fun requestUuid(value:String)=uuid(value).also {require(UUID.fromString(it).version()==4)}
    private fun number(value:JSONObject,name:String)=(value.get(name) as? Number ?: error("Invalid $name")).toDouble().also {require(it.isFinite())}
    private fun url(s:AuthoritySnapshot,parts:List<String>,query:Map<String,String> = emptyMap()):HttpUrl {
        val origin=s.binding.origin.toHttpUrl();val builder=origin.newBuilder().addPathSegments("freebee/native/review/v1")
        parts.forEach {builder.addPathSegment(it)};query.forEach {(k,v)->builder.addQueryParameter(k,v)}
        return builder.build().also {require(it.scheme==origin.scheme && it.host==origin.host && it.port==origin.port)}
    }
    private fun source(s:AuthoritySnapshot,value:ReviewSource):List<String> {
        require(s.binding==value.binding);authority.requireCurrent(value.binding);hash(value.revision);hash(requireNotNull(value.sourceRevision))
        return listOf("recordings",id(value.recordingId))
    }
    private fun query(value:ReviewSource)=mapOf("revision" to value.revision,"source_revision" to requireNotNull(value.sourceRevision))
    private fun base(value:ReviewSource)=JSONObject().put("revision",value.revision).put("source_revision",requireNotNull(value.sourceRevision))
    internal fun envelope(value:ReviewSource,requestId:String,reviewed:Boolean):JSONObject {
        require(reviewed) {"Explicit review is required before saving"};requestUuid(requestId)
        return base(value).put("request_id",requestId).put("reviewed",true)
    }
    private fun reject(response:Response,s:AuthoritySnapshot,requestId:String?) {
        if(response.isSuccessful)return
        val error=runCatching {response.body?.byteStream()?.use {NativeHostJson.read(it,16384)}}.getOrNull()
        val code=error?.optionalText("code",128)
        if(response.code==403 && code=="native_review_source_unavailable")throw ReviewSourceUnavailable()
        if(response.code in setOf(401,403)) {authority.denyIfCurrent(s.binding);throw NativeReadDenied()}
        if(response.code==409 && code=="native_review_uncertain")throw ReviewMutationUncertain(requestId ?: error?.optJSONObject("operation")?.optionalText("request_id",36)?.let {requestUuid(it)} ?: "unknown")
        if(response.code==409)throw ReviewConflict(code ?: "native_review_conflict")
        throw ReviewRejected(response.code,code)
    }
    private fun json(s:AuthoritySnapshot,path:List<String>,query:Map<String,String> = emptyMap(),body:JSONObject?=null,method:String="GET",requestId:String?=null):JSONObject {
        authority.requireCurrent(s)
        val request=Request.Builder().url(url(s,path,query)).header("Authorization","Bearer ${s.token}")
            .header("Cache-Control","no-store").header("Accept","application/json")
        if(body!=null) {
            val bytes=body.toString().toByteArray();require(bytes.size<=MAX_JSON_BYTES) {"Review request exceeds its bound; draft is retained"}
            request.method(method,bytes.toRequestBody("application/json; charset=utf-8".toMediaType()))
        } else request.get()
        val result=client.newCall(request.build()).execute().use {response ->
            reject(response,s,requestId)
            require(response.headers.values("Content-Type").size==1 && response.header("Content-Type")?.substringBefore(';')?.trim()=="application/json")
            val content=response.body ?: error("Missing review response");require(content.contentLength()<=MAX_JSON_BYTES || content.contentLength()==-1L)
            val value=content.byteStream().use {NativeHostJson.read(it,MAX_JSON_BYTES)}
            authority.requireCurrent(s);val scope=value.getJSONObject("scope")
            require(scope.text("id",36)==s.binding.readerId && scope.text("epoch",36)==s.binding.readerEpoch) {"Review response belongs to a different scope"}
            value
        }
        authority.requireCurrent(s);return result
    }
    private fun checked(value:JSONObject,expected:ReviewSource) {
        require(value.text("recording_id",64)==expected.recordingId && value.text("revision",64)==expected.revision && value.text("source_revision",64)==expected.sourceRevision)
        authority.requireCurrent(expected.binding)
    }
    private fun next(value:JSONObject,cursor:Long):Long? {
        require(value.has("next_cursor"));return if(value.isNull("next_cursor"))null else value.integer("next_cursor").also {require(it>cursor)}
    }
    private fun recording(value:JSONObject,s:AuthoritySnapshot):HostRecording {
        require(!value.flag("audio_available")) {"Reviewer protocol does not grant audio"}
        val summary=value.optionalText("summary",128*1024)?.let {HostSummary(it,value.text("summary_method",64).also {method ->require(method in setOf("extractive","inference-model","unknown"))},value.optionalText("summary_source_revision",64)?.also {hash(it)})}
        val transcript=value.optJSONObject("transcript")
        return HostRecording(s.binding,id(value.text("id",64)),hash(value.text("revision",64)),hash(value.text("source_revision",64)),
            if(value.isNull("started_at"))null else value.integer("started_at").also {require(it>=0)},
            if(value.isNull("duration_s"))null else number(value,"duration_s").also {require(it>=0)},value.text("status",64),false,
            value.optionalText("title",4096),value.optionalFlag("summary_stale"),value.optionalText("transcript_state",64),value.optionalText("summary_state",64),summary,
            transcript?.integer("segment_count")?.also {require(it>=0)},transcript?.optionalText("language",128))
    }
    fun catalogue(cursor:String?=null,limit:Int=25):ReviewCataloguePage {
        require(limit in 1..100 && (cursor==null || cursor.length in 1..4096))
        val s=snapshot();val q=linkedMapOf("limit" to limit.toString());if(cursor!=null)q["cursor"]=cursor
        val v=json(s,listOf("catalog"),q);val array=v.getJSONArray("recordings");require(array.length()<=limit)
        val rows=(0 until array.length()).map {recording(array.getJSONObject(it),s)}
        require(v.has("next_cursor"));return ReviewCataloguePage(s.binding,rows,v.optionalText("next_cursor",4096)?.also {require(it.isNotEmpty())}).also {authority.requireCurrent(s)}
    }
    fun detail(recordingId:String,revision:String):HostRecording {
        val s=snapshot();val v=json(s,listOf("recordings",id(recordingId)),mapOf("revision" to hash(revision)))
        val row=recording(v.getJSONObject("recording"),s);require(row.id==recordingId && row.revision==revision)
        val caps=v.getJSONArray("capabilities");require(caps.length()==s.capabilities.size && (0 until caps.length()).map {caps.getString(it)}.toSet()==s.capabilities)
        authority.requireCurrent(s);return row
    }
    fun transcript(expected:ReviewSource,cursor:Long=0,limit:Int=100):HostTranscriptPage {
        require(cursor>=0 && limit in 1..100);val s=snapshot();val path=source(s,expected)
        val v=json(s,path+"transcript",mapOf("revision" to expected.revision,"cursor" to cursor.toString(),"limit" to limit.toString()));checked(v,expected)
        val rows=v.getJSONArray("segments");require(rows.length()<=limit)
        val segments=(0 until rows.length()).map {i ->val row=rows.getJSONObject(i);val start=number(row,"start");val end=number(row,"end");require(start>=0 && end>=start && end<=604800)
            HostTranscriptSegment(start,end,row.text("text",128*1024),row.optionalText("speaker",128))}
        return HostTranscriptPage(s.binding,expected.recordingId,expected.revision,requireNotNull(expected.sourceRevision),segments,next(v,cursor)).also {authority.requireCurrent(s)}
    }
    fun tasks(expected:ReviewSource,cursor:Long=0,limit:Int=25):ReviewTaskPage {
        require(cursor>=0 && limit in 1..25);val s=snapshot("tasks")
        val v=json(s,source(s,expected)+"tasks",query(expected)+mapOf("cursor" to cursor.toString(),"limit" to limit.toString()));checked(v,expected)
        val rows=v.getJSONArray("tasks");require(rows.length()<=limit)
        val tasks=(0 until rows.length()).map {i ->val row=rows.getJSONObject(i);require(row.text("entry_id",64)==expected.recordingId)
            ReviewTask(id(row.text("id",64)),expected.recordingId,row.text("text",2000),hash(row.text("task_revision",64)),row.text("source_revision",64),row.flag("approved"),row.flag("dismissed"),row.optionalText("due",128),
                if(row.isNull("source_start"))null else number(row,"source_start").also {require(it>=0)},row.flag("source_changed"),row.flag("source_timing_available"),ReviewDocument.parse(row.toString()))}
        return ReviewTaskPage(expected,tasks,next(v,cursor)).also {authority.requireCurrent(s)}
    }
    private fun history(value:JSONObject,expected:ReviewSource):ReviewHistoryEntry {
        require(value.text("recording_id",64)==expected.recordingId)
        val caps=snapshot("history").capabilities;val kind=value.text("kind",64)
        require(kind in setOf("transcript","analysis","task","episodes","context"))
        require(kind!="task" || "tasks" in caps);require(kind !in setOf("episodes","context") || "context" in caps)
        return ReviewHistoryEntry(uuid(value.text("version_id",36)),expected.recordingId,value.text("kind",64),value.text("subject_id",128),value.integer("created_at").also {require(it>=0)},
            value.text("actor",256),value.text("reason",256),value.text("source_revision",128),value.optionalText("parent_version_id",36)?.also {uuid(it)},hash(value.text("payload_digest",64)),ReviewDocument.parse(value.toString()))
    }
    fun history(expected:ReviewSource,cursor:Long=0,limit:Int=25,kind:String?=null):ReviewHistoryPage {
        require(cursor>=0 && limit in 1..25 && (kind==null || kind in setOf("transcript","analysis","task","episodes","context")))
        val s=snapshot("history");val q=query(expected)+mapOf("cursor" to cursor.toString(),"limit" to limit.toString())+(kind?.let {mapOf("kind" to it)} ?: emptyMap())
        require(kind!="task" || "tasks" in s.capabilities);require(kind !in setOf("episodes","context") || "context" in s.capabilities)
        val v=json(s,source(s,expected)+"history",q);checked(v,expected);val rows=v.getJSONArray("versions");require(rows.length()<=limit)
        return ReviewHistoryPage(expected,(0 until rows.length()).map {history(rows.getJSONObject(it),expected)},next(v,cursor)).also {authority.requireCurrent(s)}
    }
    fun historyVersion(expected:ReviewSource,versionId:String):ReviewHistoryVersion {
        val s=snapshot("history");val v=json(s,source(s,expected)+listOf("history",uuid(versionId)),query(expected));checked(v,expected)
        val version=v.getJSONObject("version");val metadata=history(version,expected);require(metadata.versionId==versionId)
        return ReviewHistoryVersion(expected,metadata,ReviewDocument.parse(version.getJSONObject("payload").toString())).also {authority.requireCurrent(s)}
    }
    fun episodes(expected:ReviewSource):ReviewEpisodeDocument {
        val s=snapshot("context");val v=json(s,source(s,expected)+"episodes",query(expected));checked(v,expected)
        val doc=v.getJSONObject("document");require(doc.text("recording_id",64)==expected.recordingId && doc.text("source_revision",64)==expected.sourceRevision)
        val rows=doc.getJSONArray("episodes");require(rows.length()<=64)
        val ranges=(0 until rows.length()).map {i ->val row=rows.getJSONObject(i);val start=number(row,"start_s");val end=number(row,"end_s");require(start>=0 && end>start)
            ReviewEpisodeRange(id(row.text("id",64)),start,end,row.text("label",160),row.text("purpose",500),row.text("companions",240))}
        return ReviewEpisodeDocument(expected,hash(doc.text("revision",64)),hash(doc.text("stored_source_revision",64)),doc.flag("stale"),doc.text("trip_label",160),ranges).also {authority.requireCurrent(s)}
    }
    fun contexts(expected:ReviewSource,cursor:Long=0,limit:Int=25):ReviewContextPage {
        require(cursor>=0 && limit in 1..25);val s=snapshot("context")
        val v=json(s,source(s,expected)+"contexts",query(expected)+mapOf("cursor" to cursor.toString(),"limit" to limit.toString()));checked(v,expected)
        val rows=v.getJSONArray("contexts");require(rows.length()<=limit)
        return ReviewContextPage(expected,(0 until rows.length()).map {i ->val row=rows.getJSONObject(i)
            require(row.text("recording_id",64)==expected.recordingId && row.text("revision",64)==expected.revision)
            ReviewContextAttachment(hash(row.text("id",64)),expected,ReviewDocument.parse(row.toString()))},next(v,cursor)).also {authority.requireCurrent(s)}
    }
    private fun preview(s:AuthoritySnapshot,expected:ReviewSource,path:List<String>,body:JSONObject):JSONObject {
        val v=json(s,source(s,expected)+path,body=body,method="POST");checked(v,expected)
        if(path==listOf("evidence-preview"))require(!v.flag("inference_sent"))
        return v.getJSONObject("preview")
    }
    fun contextPreview(expected:ReviewSource,sourceRecord:ReviewDocument,selectedObservations:List<Int>):ReviewContextPreview {
        require(selectedObservations.size in 1..1000 && selectedObservations.distinct().size==selectedObservations.size && selectedObservations.all {it>=0})
        val s=snapshot("context");val v=preview(s,expected,listOf("context","preview"),base(expected).put("source_record",sourceRecord.value()).put("selected_observations",JSONArray(selectedObservations)))
        return ReviewContextPreview(expected,hash(v.text("preview_digest",64)),number(v,"expires_in_seconds").also {require(it in 0.0..600.0)},ReviewDocument.parse(v.toString())).also {authority.requireCurrent(s)}
    }
    fun evidencePreview(expected:ReviewSource,selection:ReviewEvidenceSelection):ReviewEvidencePreview {
        require(selection.question.isNotBlank() && selection.question.length<=512 && selection.episodeIds.size<=64 && selection.contextIds.size<=50)
        require(selection.episodeIds.distinct()==selection.episodeIds && selection.contextIds.distinct()==selection.contextIds)
        selection.episodeIds.forEach {id(it)};selection.contextIds.forEach {hash(it)}
        val body=base(expected).put("question",selection.question).put("episode_ids",JSONArray(selection.episodeIds)).put("context_ids",JSONArray(selection.contextIds)).put("include_labels",selection.includeLabels)
        selection.transcriptBudgetChars?.let {require(it in 1..16000);body.put("transcript_budget_chars",it)}
        selection.contextBudgetChars?.let {require(it in 1..16000);body.put("context_budget_chars",it)}
        val s=snapshot("context");val v=preview(s,expected,listOf("evidence-preview"),body)
        require(!v.flag("inference_sent")) {"Native evidence preview cannot send inference"}
        return ReviewEvidencePreview(expected,ReviewDocument.parse(v.toString())).also {authority.requireCurrent(s)}
    }
    fun watchPreview(expected:ReviewSource,binding:ReviewWatchIntent):ReviewWatchPreview {
        require(binding.recordingId==expected.recordingId && binding.revision==expected.revision && binding.startSeconds.isFinite() && binding.startSeconds>=0 && binding.watchRequestId>0)
        val b=JSONObject().put("grant_id",requestUuid(binding.grantId)).put("recording_id",binding.recordingId).put("revision",binding.revision).put("start",binding.startSeconds)
            .put("request_id",requestUuid(binding.requestId)).put("watch_request_id",binding.watchRequestId)
        val s=snapshot("watch");val v=preview(s,expected,listOf("watch","preview"),base(expected).put("binding",b))
        require(v.text("recording_id",64)==expected.recordingId && v.text("revision",64)==expected.revision)
        val start=number(v,"start");val end=number(v,"end");require(start==binding.startSeconds && end>=start)
        return ReviewWatchPreview(expected,hash(v.text("preview_digest",64)),number(v,"expires_in_seconds").also {require(it in 0.0..600.0)},v.text("title",4096),v.text("text",128*1024),start,end,v.optionalText("grant_name",4096),ReviewDocument.parse(v.toString())).also {authority.requireCurrent(s)}
    }
    private fun operation(v:JSONObject)=ReviewRemoteOperation(requestUuid(v.text("request_id",36)),id(v.text("recording_id",64)),v.text("kind",64).also {
        require(it in setOf("corrections","tasks","episodes","context-import","context-delete","watch-confirm","watch-opened"))
    },v.text("state",64).also {require(it in setOf("pending","uncertain","complete"))},hash(v.text("revision",64)),hash(v.text("source_revision",64)))
    internal fun mutate(expected:ReviewSource,capability:String,path:List<String>,body:JSONObject,method:String="POST"):ReviewMutationResult {
        val s=snapshot(capability);val requestId=uuid(body.text("request_id",36))
        val v=json(s,source(s,expected)+path,body=body,method=method,requestId=requestId)
        val operation=operation(v.getJSONObject("operation"));require(operation.requestId==requestId && operation.recordingId==expected.recordingId && operation.state=="complete")
        val kind=when(path.first()) {
            "corrections" ->"corrections";"tasks" ->"tasks";"episodes" ->"episodes"
            "contexts" ->if(method=="DELETE")"context-delete" else "context-import"
            "watch" ->if(path.last()=="opened")"watch-opened" else "watch-confirm"
            else ->error("Unsupported review mutation family")
        }
        require(operation.kind==kind) {"Review receipt belongs to a different operation family"}
        val current=v.getJSONObject("recording");require(current.text("id",64)==expected.recordingId)
        val currentSource=ReviewSource(s.binding,expected.recordingId,hash(current.text("revision",64)),hash(current.text("source_revision",64)))
        val replayed=v.flag("replayed");require(v.has("result"));val result=if(v.isNull("result"))null else ReviewDocument.parse(v.getJSONObject("result").toString())
        require(!replayed || result==null)
        require(replayed || operation.revision==currentSource.revision && operation.sourceRevision==currentSource.sourceRevision)
        return ReviewMutationResult(s.binding,operation,currentSource,result,replayed).also {authority.requireCurrent(s)}
    }
    internal fun correctionBody(expected:ReviewSource,changes:ReviewCorrectionChanges,requestId:String,reviewed:Boolean):JSONObject {
        val c=JSONObject();changes.title?.let {require(it.toByteArray().size<=1000);c.put("title",it)};changes.summary?.let {require(it.toByteArray().size<=128*1024);c.put("summary",it)}
        changes.segments?.let {segments ->require(segments.size<=10000);c.put("segments",JSONArray(segments.map {row ->
            require(row.startSeconds.isFinite() && row.endSeconds.isFinite() && row.startSeconds>=0 && row.endSeconds>=row.startSeconds && row.text.length<=10000)
            JSONObject().put("start",row.startSeconds).put("end",row.endSeconds).put("text",row.text).also {v ->row.speaker?.let {require(it.length<=100);v.put("speaker",it)}}
        }))};require(c.length()>0)
        return envelope(expected,requestId,reviewed).put("changes",c)
    }
    fun submitCorrection(expected:ReviewSource,changes:ReviewCorrectionChanges,requestId:String,reviewed:Boolean)=mutate(expected,"corrections",listOf("corrections"),correctionBody(expected,changes,requestId,reviewed))
    internal fun taskBody(expected:ReviewSource,taskRevision:String,changes:ReviewTaskChanges,requestId:String,reviewed:Boolean):JSONObject {
        val c=when(changes) {
            is ReviewTaskChanges.Dismiss ->JSONObject().put("dismissed",changes.dismissed)
            is ReviewTaskChanges.Review -> {require(changes.text.isNotBlank() && changes.text.length<=2000);JSONObject().put("text",changes.text).put("approved",changes.approved).put("due",changes.due ?: JSONObject.NULL)}
        }
        return envelope(expected,requestId,reviewed).put("task_revision",hash(taskRevision)).put("changes",c)
    }
    fun reviewTask(expected:ReviewSource,taskId:String,taskRevision:String,changes:ReviewTaskChanges,requestId:String,reviewed:Boolean)=
        mutate(expected,"tasks",listOf("tasks",id(taskId)),taskBody(expected,taskRevision,changes,requestId,reviewed))
    internal fun episodesBody(expected:ReviewSource,document:ReviewEpisodeDocument,requestId:String,reviewed:Boolean,reviewedSource:Boolean):JSONObject {
        require(document.source==expected && document.episodes.size<=64 && document.tripLabel.length<=160)
        val ranges=JSONArray(document.episodes.map {r ->require(r.startSeconds.isFinite() && r.endSeconds.isFinite() && r.startSeconds>=0 && r.endSeconds>r.startSeconds && r.label.length<=160 && r.purpose.length<=500 && r.companions.length<=240)
            JSONObject().put("id",id(r.id)).put("start_s",r.startSeconds).put("end_s",r.endSeconds).put("label",r.label).put("purpose",r.purpose).put("companions",r.companions)})
        val doc=JSONObject().put("source_revision",expected.sourceRevision).put("expected_revision",hash(document.revision)).put("trip_label",document.tripLabel).put("episodes",ranges).put("reviewed_source",reviewedSource)
        return envelope(expected,requestId,reviewed).put("document",doc)
    }
    fun saveEpisodes(expected:ReviewSource,document:ReviewEpisodeDocument,requestId:String,reviewed:Boolean,reviewedSource:Boolean=false)=
        mutate(expected,"context",listOf("episodes"),episodesBody(expected,document,requestId,reviewed,reviewedSource))
    internal fun previewBody(expected:ReviewSource,previewDigest:String,requestId:String,reviewed:Boolean)=envelope(expected,requestId,reviewed).put("preview_digest",hash(previewDigest))
    fun saveContext(preview:ReviewContextPreview,requestId:String,reviewed:Boolean)=mutate(preview.source,"context",listOf("contexts"),previewBody(preview.source,preview.previewDigest,requestId,reviewed))
    fun deleteContext(expected:ReviewSource,contextId:String,requestId:String,reviewed:Boolean)=mutate(expected,"context",listOf("contexts",hash(contextId)),envelope(expected,requestId,reviewed),"DELETE")
    fun confirmWatch(preview:ReviewWatchPreview,action:ReviewWatchAction,requestId:String,reviewed:Boolean)=mutate(preview.source,"watch",listOf("watch","confirm"),previewBody(preview.source,preview.previewDigest,requestId,reviewed).put("action",action.wire))
    /** Caller must visibly present the exact prepared source first; this reports client evidence. */
    fun markWatchOpened(expected:ReviewSource,receiptId:String,requestId:String,reviewed:Boolean)=mutate(expected,"watch",listOf("watch","opened"),
        envelope(expected,requestId,reviewed).put("receipt_id",uuid(receiptId)))
    fun operation(requestId:String):ReviewOperationStatus {
        val s=snapshot();val v=json(s,listOf("operations",uuid(requestId)));val op=operation(v.getJSONObject("operation"));require(op.requestId==requestId)
        return ReviewOperationStatus(s.binding,op,ReviewDocument.parse(v.toString())).also {authority.requireCurrent(s)}
    }
    companion object {const val MAX_JSON_BYTES=512*1024}
}
