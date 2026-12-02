package io.github.pablocollantes.releasethebee.rtb

/**
 * Opt-in experiment, not a device guarantee. This machine can request only Mute,
 * GetSessionNonce and GetDeviceState; it has no Record or stream output.
 *
 * Replies carry an opcode, NOT our local request serial. A duplicate first Mute
 * ACK can resemble the final Mute ACK on the same GATT. The final state read is
 * additional state evidence, never a claim of unique ACK correlation.
 */
class MutedInitialization(private val timeoutMs:Long=8_000,private val settleMs:Long=1_500) {
    enum class Phase { IDLE, PRE_MUTE, NONCE, POST_MUTE, STATE, SETTLE, READY, FAILED, CANCELLED }
    enum class Operation(val opcode:Int) { MUTE(RtbProtocol.OP_SET_DEVICE_STATE), NONCE(RtbProtocol.OP_GET_SESSION_NONCE), STATE(RtbProtocol.OP_GET_DEVICE_STATE) }
    enum class Failure { SUBSCRIPTION, WRITE, REJECTED, MALFORMED_ACK, MALFORMED_NONCE, MALFORMED_STATE, UNEXPECTED_STATE, UNSUPPORTED_CODEC, AUDIO, INPUT, TIMEOUT }
    /** Contains no reply values or nonce bytes; the first failure survives retirement. */
    data class FailureMetadata(val phase:Phase,val reason:String,val replyPayloadLength:Int?)
    @Volatile var failureMetadata:FailureMetadata?=null;private set
    /** A local ATT-write completion token. It is never attributed to an incoming reply. */
    data class Request(val generation:Long,val epoch:Long,val serial:Long,val operation:Operation)
    sealed interface Effect {
        data class Send(val request:Request):Effect
        data class Wait(val generation:Long,val epoch:Long,val untilMs:Long):Effect
        data class ObservedMuted(val generation:Long,val epoch:Long,val receivedAtMs:Long):Effect
        class Ready(val generation:Long,val epoch:Long,val nonce:ByteArray):Effect
        data class Failed(val generation:Long,val epoch:Long,val reason:Failure):Effect
    }
    @Volatile var phase=Phase.IDLE;private set
    var generation=-1L;private set
    var epoch=0L;private set
    val active get()=phase in setOf(Phase.PRE_MUTE,Phase.NONCE,Phase.POST_MUTE,Phase.STATE,Phase.SETTLE)
    private var serial=0L
    private var request:Request?=null
    private var replyPayloadLength:Int?=null
    private var submitted=false
    private var written=false
    private var earlyReply:ByteArray?=null
    private var nonce:ByteArray?=null
    private var nonceReceivedAt:Long?=null
    private var stateReceivedAt:Long?=null
    private var deadline=0L
    private var settleUntil=0L

    fun begin(currentGeneration:Long,subscriptionsConfirmed:Boolean,nowMs:Long):List<Effect> {
        // Never restart an uncertain transaction on the same GATT.
        if(currentGeneration<=generation)return emptyList()
        clear();failureMetadata=null;generation=currentGeneration;epoch++
        if(!subscriptionsConfirmed)return fail(Failure.SUBSCRIPTION)
        return send(Phase.PRE_MUTE,Operation.MUTE,nowMs)
    }
    fun expectsWrite(token:Request)=active && token==request && !submitted
    fun writeStarted(token:Request):Boolean {
        if(!expectsWrite(token))return false
        submitted=true;return true
    }
    fun settleRemaining(nowMs:Long)=if(phase in setOf(Phase.STATE,Phase.SETTLE))(settleUntil-nowMs).coerceAtLeast(0) else 0L
    fun writeCompleted(token:Request,success:Boolean,nowMs:Long):List<Effect> {
        if(!active || token!=request || !submitted || written)return emptyList()
        if(!success)return fail(Failure.WRITE)
        if(nowMs>=deadline || nonceExpired(nowMs) || stateExpired(nowMs))return fail(Failure.TIMEOUT)
        written=true
        val pending=earlyReply ?: return emptyList()
        earlyReply=null
        return try {accept(pending,nowMs)} finally {pending.fill(0)}
    }
    /** Source generation plus opcode/payload are all the wire actually supplies. */
    fun reply(sourceGeneration:Long,opcode:Int,payload:ByteArray,nowMs:Long):List<Effect> {
        val expected=request ?: return emptyList()
        if(!active || !submitted || sourceGeneration!=generation || opcode!=expected.operation.opcode)return emptyList()
        replyPayloadLength=payload.size
        if(nowMs>=deadline || nonceExpired(nowMs))return fail(Failure.TIMEOUT)
        // Pinned MIT RTB2cf0544 docs/RTB_PROTOCOL.md:109 specifies [state],
        // not an empty ACK/status byte. Both Mute ACKs therefore look identical.
        if(expected.operation==Operation.MUTE && payload.size!=1)return fail(Failure.MALFORMED_ACK)
        if(expected.operation==Operation.MUTE && payload[0].toInt()!=RtbProtocol.STATE_MUTE)return fail(Failure.UNEXPECTED_STATE)
        if(expected.operation==Operation.NONCE && payload.size!=12)return fail(Failure.MALFORMED_NONCE)
        // Pinned MIT FreeBee c2ec762 docs/PROTOCOL.md:50 and actual Frontier
        // research: query is [state,codec]. This AAC-only collector requires 1.
        if(expected.operation==Operation.STATE && payload.size!=2)return fail(Failure.MALFORMED_STATE)
        if(expected.operation==Operation.STATE && payload[0].toInt()!=RtbProtocol.STATE_MUTE)return fail(Failure.UNEXPECTED_STATE)
        if(expected.operation==Operation.STATE && payload[1].toInt()!=1)return fail(Failure.UNSUPPORTED_CODEC)
        // Duplicate replies cannot refresh either receipt clock or observation.
        if(earlyReply!=null)return emptyList()
        val observed=if(expected.operation==Operation.STATE && stateReceivedAt==null) {
            stateReceivedAt=nowMs
            listOf(Effect.ObservedMuted(generation,epoch,nowMs))
        } else emptyList()
        if(expected.operation==Operation.NONCE && nonceReceivedAt==null)nonceReceivedAt=nowMs
        if(!written) {
            // At most one bounded reply may precede the ATT completion callback.
            earlyReply=payload.copyOf()
            return observed
        }
        return observed+accept(payload,nowMs)
    }

    fun rejected(sourceGeneration:Long,opcode:Int?):List<Effect> {
        if(!active || sourceGeneration!=generation || opcode!=null && Operation.entries.none {it.opcode==opcode})return emptyList()
        return fail(Failure.REJECTED)
    }
    fun unexpected(sourceGeneration:Long,reason:Failure):List<Effect> =
        if(active && sourceGeneration==generation)fail(reason) else emptyList()
    fun tick(sourceGeneration:Long,sourceEpoch:Long,nowMs:Long):List<Effect> {
        if(!active || sourceGeneration!=generation || sourceEpoch!=epoch)return emptyList()
        if(nonceExpired(nowMs) || stateExpired(nowMs))return fail(Failure.TIMEOUT)
        if(phase==Phase.SETTLE && nowMs>=settleUntil)return ready(nowMs)
        if(phase!=Phase.SETTLE && nowMs>=deadline)return fail(Failure.TIMEOUT)
        return emptyList()
    }
    fun cancel() {clear();epoch++;phase=Phase.CANCELLED}
    /** Only a new connection may discard the immutable prior failure receipt. */
    fun newConnection() {clear();failureMetadata=null;epoch++;phase=Phase.IDLE}
    fun rememberFailure(reason:String,payloadLength:Int?=replyPayloadLength) {
        if(failureMetadata!=null)return
        val fixed=reason.takeIf {it in failureReasons} ?: "unclassified"
        failureMetadata=FailureMetadata(phase,fixed,payloadLength?.takeIf {it>=0})
    }

    private fun accept(payload:ByteArray,nowMs:Long):List<Effect> = when(phase) {
        Phase.PRE_MUTE -> send(Phase.NONCE,Operation.NONCE,nowMs)
        Phase.NONCE -> if(payload.size!=12)fail(Failure.MALFORMED_NONCE) else {
            nonce=payload.copyOf();send(Phase.POST_MUTE,Operation.MUTE,nowMs)
        }
        Phase.POST_MUTE -> {
            settleUntil=nowMs+settleMs
            send(Phase.STATE,Operation.STATE,nowMs)
        }
        Phase.STATE -> when {
            payload.size!=2 -> fail(Failure.MALFORMED_STATE)
            payload[0].toInt()!=RtbProtocol.STATE_MUTE -> fail(Failure.UNEXPECTED_STATE)
            payload[1].toInt()!=1 -> fail(Failure.UNSUPPORTED_CODEC)
            else -> {
                request=null;phase=Phase.SETTLE
                if(nowMs>=settleUntil)ready(nowMs) else listOf(Effect.Wait(generation,epoch,minOf(settleUntil,nonceReceivedAt!!+timeoutMs,stateReceivedAt!!+timeoutMs)))
            }
        }
        else -> emptyList()
    }
    private fun send(next:Phase,operation:Operation,nowMs:Long):List<Effect> {
        earlyReply?.fill(0);earlyReply=null
        phase=next;replyPayloadLength=null;submitted=false;written=false;deadline=minOf(nowMs+timeoutMs,nonceReceivedAt?.plus(timeoutMs) ?: Long.MAX_VALUE)
        val nextRequest=Request(generation,epoch,++serial,operation);request=nextRequest
        return listOf(Effect.Send(nextRequest),Effect.Wait(generation,epoch,deadline))
    }
    private fun nonceExpired(nowMs:Long)=nonceReceivedAt?.let {nowMs<it || nowMs-it>=timeoutMs} ?: false
    private fun stateExpired(nowMs:Long)=stateReceivedAt?.let {nowMs<it || nowMs-it>=timeoutMs} ?: false
    private fun ready(nowMs:Long):List<Effect> {
        if(nonceReceivedAt==null || stateReceivedAt==null || nonceExpired(nowMs) || stateExpired(nowMs))return fail(Failure.TIMEOUT)
        val value=nonce ?: return fail(Failure.MALFORMED_NONCE)
        val committed=value.copyOf();clear();phase=Phase.READY
        return listOf(Effect.Ready(generation,epoch,committed))
    }
    private fun fail(reason:Failure):List<Effect> {
        rememberFailure(reason.name.lowercase())
        clear();phase=Phase.FAILED
        return listOf(Effect.Failed(generation,epoch,reason))
    }
    private fun clear() {
        nonce?.fill(0);nonce=null;earlyReply?.fill(0);earlyReply=null
        nonceReceivedAt=null;stateReceivedAt=null
        request=null;replyPayloadLength=null;submitted=false;written=false;deadline=0;settleUntil=0
    }
    companion object {
        private val failureReasons=Failure.entries.map {it.name.lowercase()}.toSet()+setOf(
            "cancelled_by_pause","cancelled_by_mute","bluetooth_unavailable","connection_unconfirmed",
            "link_unconfirmed","subscription_failed","subscription_refused","subscription_missing",
            "subscription_unconfirmed","record_write_blocked","write_unconfirmed","unexpected_record_path",
            "malformed_reply","input_during_initialization","state_during_initialization","intent_changed",
            "ready_unconfirmed","audio_during_initialization","handshake_rejected","unclassified")
    }
}
