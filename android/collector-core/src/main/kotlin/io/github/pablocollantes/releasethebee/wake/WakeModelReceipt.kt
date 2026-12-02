package io.github.pablocollantes.releasethebee.wake

import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest

/** Runtime admission needs the exact profile's bounded benchmark receipt, not an enable flag alone. */
object WakeModelReceipt {
    fun verify(manifest:JSONObject,evaluation:ByteArray) {
        require(manifest.optBoolean("activation_approved",false)) {"quality_gate"}
        require(evaluation.size in 1..2_000_000) {"model_invalid"}
        require(sha(evaluation)==manifest.getString("evaluation_sha256")) {"model_invalid"}
        val profile=JSONObject(manifest.toString())
        listOf("profile_sha256","activation_approved","evaluation_sha256").forEach {profile.remove(it)}
        require(sha(canonical(profile).toByteArray(Charsets.UTF_8))==manifest.getString("profile_sha256")) {"model_invalid"}
        val report=JSONObject(String(evaluation,Charsets.UTF_8))
        require(report.getInt("schema")==1 && report.getString("profile_sha256")==manifest.getString("profile_sha256") &&
            report.getString("model_id")==manifest.getString("model_id") && report.getString("runtime_version")==manifest.getString("runtime_version") &&
            canonical(report.getJSONObject("parameters"))==canonical(manifest.getJSONObject("detector"))) {"model_invalid"}
        require(report.optBoolean("bench_gate_passed",false) && report.getString("split")=="held_out" &&
            report.getInt("positive_cases")>=30 && report.getDouble("positive_detection_rate")>=0.9 &&
            report.getDouble("negative_speech_hours")>=2 && report.getDouble("distinct_negative_speech_seconds")>=7200 && report.getDouble("false_activations_per_hour")<=1 && report.getDouble("qualification_false_activations_per_hour")<=1) {"quality_gate"}
    }
    fun sha(data:ByteArray)=MessageDigest.getInstance("SHA-256").digest(data).joinToString("") {"%02x".format(it)}
    internal fun canonical(value:Any?):String=when(value) {
        null,JSONObject.NULL -> "null"
        is JSONObject -> value.keys().asSequence().toList().sorted().joinToString(",","{","}") {canonical(it)+":"+canonical(value.get(it))}
        is JSONArray -> (0 until value.length()).joinToString(",","[","]") {canonical(value.get(it))}
        is String -> buildString {
            append('"')
            value.forEach {c -> when(c) {'"' -> append("\\\"");'\\' -> append("\\\\");'\b' -> append("\\b");'\u000c' -> append("\\f");'\n' -> append("\\n");'\r' -> append("\\r");'\t' -> append("\\t");else -> if(c.code<32 || c.code>126)append("\\u%04x".format(c.code)) else append(c)}}
            append('"')
        }
        else -> value.toString()
    }
}
