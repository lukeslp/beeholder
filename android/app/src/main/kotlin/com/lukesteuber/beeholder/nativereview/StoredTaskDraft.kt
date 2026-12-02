package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import org.json.JSONObject
import java.util.UUID

/** Entered inputs only. Neither this document nor its former approval grants mutation authority. */
data class StoredTaskDraft(val id:String,val source:ReviewSource,val taskId:String,val taskRevision:String,
    val editVersion:Long,val text:String,val due:String,val approved:Boolean,val changed:Boolean) {
    init {
        require(UUID.fromString(id).toString()==id && taskId.matches(Regex("[A-Za-z0-9_-]{1,64}")))
        require(validHash(taskRevision) && editVersion>0 && text.length<=2000 && due.length<=128)
    }
    fun matches(current:ReviewSource,revision:String)=source==current && taskRevision==revision
    fun document():String=JSONObject().put("kind","task").put("task_id",taskId).put("task_revision",taskRevision)
        .put("edit_version",editVersion).put("text",text).put("due",due).put("approved",approved).put("changed",changed)
        .toString().also {require(it.toByteArray().size<=MAX_BYTES)}
    override fun toString()="Encrypted task draft (inputs redacted)"
    companion object {
        const val MAX_BYTES=16384
        fun id(source:ReviewSource,taskId:String)=UUID.nameUUIDFromBytes("task/${source.binding}/${source.recordingId}/$taskId".toByteArray()).toString()
        fun decode(draft:ReviewDraft):StoredTaskDraft {
            require(draft.operation==ReviewOperation.TASK && draft.document.toByteArray().size<=MAX_BYTES)
            val value=NativeHostJson.parse(draft.document)
            require(value.keys().asSequence().toSet()==setOf("kind","task_id","task_revision","edit_version","text","due","approved","changed") && value.text("kind")=="task")
            return StoredTaskDraft(draft.id,draft.source,value.text("task_id",64),value.text("task_revision",64),value.integer("edit_version"),
                value.text("text",2000),value.text("due",128),value.flag("approved"),value.flag("changed"))
        }
    }
}
