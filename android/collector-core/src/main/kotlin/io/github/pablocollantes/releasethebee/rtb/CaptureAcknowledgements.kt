package io.github.pablocollantes.releasethebee.rtb

/** Device reads/events are hardware truth, but cannot prove a newly requested
 * transition completed. Only the driver's settled state-write ACK path can do that. */
class CaptureAcknowledgements(
    private val observed:(Int)->Unit,
    private val settled:(Int)->Unit,
) {
    fun observation(value:Int)=observed(value)

    fun settledWrite(value:Int,recordingWanted:Boolean,restingState:Int) {
        val expected=if(recordingWanted)RtbProtocol.STATE_RECORDING else restingState
        if(value==expected && value in setOf(RtbProtocol.STATE_MUTE,RtbProtocol.STATE_RECORDING))settled(value)
    }
}
