package io.github.pablocollantes.releasethebee.wake

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class WakeModelReceiptTest {
    private fun fixture():Pair<JSONObject,JSONObject> {
        val m=JSONObject().put("schema",1).put("model_id","synthetic").put("runtime_version","2.0.1").put("detector",JSONObject().put("threshold",0.25))
        m.put("profile_sha256",WakeModelReceipt.sha(WakeModelReceipt.canonical(m).toByteArray()))
        val r=JSONObject().put("schema",1).put("model_id","synthetic").put("runtime_version","2.0.1").put("parameters",m.getJSONObject("detector"))
            .put("profile_sha256",m.getString("profile_sha256")).put("bench_gate_passed",true).put("split","held_out")
            .put("positive_cases",30).put("positive_detection_rate",0.9).put("negative_speech_hours",2.0)
            .put("distinct_negative_speech_seconds",7200).put("false_activations_per_hour",0.0).put("qualification_false_activations_per_hour",0.0)
        m.put("activation_approved",true)
        return m to r
    }
    private fun bind(m:JSONObject,r:JSONObject):ByteArray=r.toString().toByteArray().also {m.put("evaluation_sha256",WakeModelReceipt.sha(it))}
    @Test fun `exact profile and qualifying bound receipt are required`() {
        val (m,r)=fixture();WakeModelReceipt.verify(m,bind(m,r))
        m.getJSONObject("detector").put("threshold",0.5)
        assertThrows(IllegalArgumentException::class.java) {WakeModelReceipt.verify(m,bind(m,r))}
    }
    @Test fun `an enable flag without a receipt cannot activate`() {
        val (m,_)=fixture()
        assertThrows(IllegalArgumentException::class.java) {WakeModelReceipt.verify(m,ByteArray(0))}
    }
    @Test fun `failed held out receipt blocks even if activation flag is flipped`() {
        val (m,r)=fixture();r.put("positive_detection_rate",0.667).put("bench_gate_passed",false)
        assertThrows(IllegalArgumentException::class.java) {WakeModelReceipt.verify(m,bind(m,r))}
    }
    @Test fun `unapproved benchmark does not load model`() {
        val (m,r)=fixture();m.put("activation_approved",false)
        assertThrows(IllegalArgumentException::class.java) {WakeModelReceipt.verify(m,bind(m,r))}
    }
    @Test fun `repeated negative speech does not substitute for distinct coverage`() {
        val (m,r)=fixture();r.put("negative_speech_hours",100).put("distinct_negative_speech_seconds",150)
        assertThrows(IllegalArgumentException::class.java) {WakeModelReceipt.verify(m,bind(m,r))}
    }
    @Test fun `receipt bytes and model identity cannot be replaced`() {
        val (m,r)=fixture();val bytes=bind(m,r);bytes[bytes.lastIndex]=0
        assertThrows(IllegalArgumentException::class.java) {WakeModelReceipt.verify(m,bytes)}
        r.put("model_id","another")
        assertThrows(IllegalArgumentException::class.java) {WakeModelReceipt.verify(m,bind(m,r))}
    }
}
