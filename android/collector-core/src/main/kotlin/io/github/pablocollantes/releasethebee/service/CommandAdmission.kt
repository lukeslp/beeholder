package io.github.pablocollantes.releasethebee.service

/** The same request proof is checked after both asynchronous command-file operations. */
class CommandAdmission(private val action:String,private val generation:Long,
    private val captureTicket:Long,private val requestedAt:Long) {
    companion object {
        private val activation=setOf("record","connect","arm_wake")
        fun earlySafetyMute(action:String,knownCommandId:Boolean)=
            !knownCommandId && action in setOf("mute","disarm_wake","stop")
    }
    fun rejection(currentGeneration:Long,currentCaptureTicket:Long,now:Long,
        sameQueue:Boolean,serviceOpen:Boolean):String?=when {
        !sameQueue || !serviceOpen || generation!=currentGeneration -> "hardware_unknown"
        action in activation && captureTicket!=currentCaptureTicket -> "superseded"
        action in activation && now-requestedAt>=20_000 -> "timeout"
        else -> null
    }
}
