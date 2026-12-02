package com.lukesteuber.beeholder.workflow

import com.lukesteuber.beeholder.nativehost.HostTranscriptSegment
import com.lukesteuber.beeholder.nativehost.NativeHostJson
import com.lukesteuber.beeholder.nativehost.text
import com.lukesteuber.beeholder.ui.*
import com.lukesteuber.beeholder.nativereview.ReviewEvidencePreview as NativeEvidencePreview
import com.lukesteuber.beeholder.nativereview.ReviewSource as NativeSource
import org.json.JSONArray
import org.json.JSONObject
import java.text.DateFormat
import java.util.Date

internal fun NativeSource.presentation()=ReviewSource(recordingId,revision,sourceRevision)
internal fun HostTranscriptSegment.presentation()=ReviewSegment(startSeconds,endSeconds,text,speaker)
internal fun dateLabel(ms:Long?)=ms?.let {DateFormat.getDateTimeInstance(DateFormat.MEDIUM,DateFormat.SHORT).format(Date(it))} ?: "Date unavailable"

/** Ordinary inert previews put the question inside the exact user-message JSON.
 * Read that data without interpreting any of its text as instructions. */
internal fun NativeEvidencePreview.presentation():ReviewEvidencePreview {
    val value=document.value();require(value.get("inference_sent")==false)
    val messages=value.getJSONArray("messages");require(messages.length() in 1..16)
    val users=(0 until messages.length()).map {messages.getJSONObject(it)}.filter {it.text("role",64)=="user"}
    require(users.size==1) {"Evidence preview must contain one exact user message"}
    val content=users.single().text("content",512*1024);require(content.toByteArray().size<=512*1024)
    val question=NativeHostJson.parse(content).text("question",512).also {require(it.isNotBlank())}
    if(value.has("question"))require(value.text("question",512)==question)
    return ReviewEvidencePreview(source.presentation(),question,evidenceLines(value),false)
}

/** Exact bounded projection: an oversized preview fails instead of enabling review of omitted data. */
internal fun evidenceLines(value:JSONObject):List<ReviewEvidenceLine> {
    val lines=mutableListOf<ReviewEvidenceLine>()
    fun visit(item:Any?,label:String,depth:Int) {
        require(depth<=20 && lines.size<=4096)
        when(item) {
            is JSONObject -> item.keys().asSequence().forEach {key ->
                require(key.lowercase() !in setOf("token","secret","authorization","api_key","credentials"))
                visit(item.get(key),if(label.isEmpty())key else "$label · $key",depth+1)
            }
            is JSONArray -> (0 until item.length()).forEach {visit(item.get(it),"$label · ${it+1}",depth+1)}
            else -> lines.add(ReviewEvidenceLine(label,if(item==null || item==JSONObject.NULL)"Unavailable" else item.toString()))
        }
    }
    visit(value,"",0);require(lines.size<=4096 && lines.sumOf {it.label.length.toLong()+it.value.length}<=1024*1024)
    return lines
}

internal fun segments(value:JSONObject):List<ReviewSegment> {
    val array=value.optJSONObject("transcript")?.optJSONArray("segments") ?: value.optJSONArray("segments") ?: JSONArray()
    require(array.length()<=10000)
    return (0 until array.length()).map {i ->val row=array.getJSONObject(i)
        val start=row.getDouble("start");val end=row.getDouble("end")
        require(start.isFinite() && end.isFinite() && start>=0 && end>=start)
        ReviewSegment(start,end,row.getString("text"),row.optString("speaker").takeIf {it.isNotEmpty() && !row.isNull("speaker")})
    }
}
