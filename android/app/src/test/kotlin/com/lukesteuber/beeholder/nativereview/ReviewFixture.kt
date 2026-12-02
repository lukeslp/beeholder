package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID
import javax.crypto.spec.SecretKeySpec

internal class ReviewFixture(val root:File):AutoCloseable {
    val server=MockWebServer().apply {start()}
    val key=SecretKeySpec(ByteArray(32){83},"AES")
    var now=1_800_000_000_000L
    val scopeId=UUID.randomUUID().toString();val scopeEpoch=UUID.randomUUID().toString()
    val token="synthetic-native-reviewer-token-for-tests-0001"
    val authRoot=File(root,"review-authority");val localRoot=File(root,"review-drafts")
    val authority=NativeAuthorityStore.reviewer(authRoot,key,{now})
    val caps=setOf("corrections","tasks","history","context","watch")
    fun enrollment(capabilities:Set<String> = caps,credential:String=token)=NativeReviewerEnrollment.parse(JSONObject().put("version",1).put("kind","beeholder-native-reviewer")
        .put("id",scopeId).put("epoch",scopeEpoch).put("token",credential).put("base_url",server.url("/").toString()).put("expires_at",now/1000+600)
        .put("fields",JSONArray(listOf("title","summary","transcript"))).put("audio",false).put("capabilities",JSONArray(capabilities)).toString().byteInputStream(),true)
    init {authority.enroll(enrollment())}
    val recordId="synthetic-review-record";val revision="1".repeat(64);val rawRevision="2".repeat(64)
    val source get()=ReviewSource(authority.snapshot()!!.binding,recordId,revision,rawRevision)
    fun local(auth:NativeAuthorityStore=authority,sync:((File)->Unit)?=null)=ReviewLocalStore(localRoot,key,auth,{now},sync)
    fun scope()=JSONObject().put("id",scopeId).put("epoch",scopeEpoch)
    fun row(id:String=recordId,r:String=revision,s:String=rawRevision)=JSONObject().put("id",id).put("revision",r).put("source_revision",s)
        .put("started_at",JSONObject.NULL).put("duration_s",10.0).put("status","done").put("audio_available",false).put("title","Synthetic review title")
        .put("summary_stale",false).put("transcript_state","ready").put("summary_state","ready")
    fun catalogue()=JSONObject().put("scope",scope()).put("recordings",JSONArray().put(row())).put("next_cursor",JSONObject.NULL)
    fun detail()=JSONObject().put("scope",scope()).put("recording",row().put("summary","Synthetic saved summary").put("summary_method","extractive").put("summary_source_revision",rawRevision)
        .put("transcript",JSONObject().put("segment_count",1).put("language","en"))).put("capabilities",JSONArray(caps))
    fun envelope()=JSONObject().put("scope",scope()).put("recording_id",recordId).put("revision",revision).put("source_revision",rawRevision)
    fun transcript()=envelope().put("segments",JSONArray().put(JSONObject().put("start",0).put("end",1).put("text","Synthetic original words").put("speaker","Speaker 1"))).put("next_cursor",JSONObject.NULL)
    fun task(taskId:String="synthetic-task")=JSONObject().put("id",taskId).put("entry_id",recordId).put("text","Synthetic action").put("task_revision","3".repeat(64))
        .put("source_revision",rawRevision).put("current_source_revision",rawRevision).put("approved",false).put("dismissed",false).put("due",JSONObject.NULL)
        .put("source_start",0).put("source_changed",false).put("source_timing_available",true).put("source_time_revision",rawRevision)
    fun tasks()=envelope().put("tasks",JSONArray().put(task())).put("next_cursor",JSONObject.NULL)
    fun mutation(requestId:String,newRevision:String=revision,newSource:String=rawRevision,replayed:Boolean=false,kind:String="corrections")=JSONObject().put("scope",scope())
        .put("operation",JSONObject().put("request_id",requestId).put("recording_id",recordId).put("kind",kind).put("state","complete").put("revision",newRevision).put("source_revision",newSource))
        .put("recording",JSONObject().put("id",recordId).put("revision",newRevision).put("source_revision",newSource))
        .put("result",if(replayed)JSONObject.NULL else JSONObject().put("saved",true)).put("replayed",replayed)
    fun json(value:JSONObject)=MockResponse().addHeader("Content-Type","application/json").setBody(value.toString())
    fun error(status:Int,code:String)=json(JSONObject().put("scope",scope()).put("code",code)).setResponseCode(status)
    fun repo(local:ReviewLocalStore=local(),changed:(ReviewSource,ReviewSource?)->Unit={_,_->})=NativeReviewRepository(authority,local,onSourceChanged=changed)
    override fun close()=server.shutdown()
}
