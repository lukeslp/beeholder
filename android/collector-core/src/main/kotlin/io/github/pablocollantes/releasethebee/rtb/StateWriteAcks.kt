package io.github.pablocollantes.releasethebee.rtb

/** The pending control write outlives starting the audio stream. One state write
 * may await an ACK; a retired connection's ACK/timeout cannot consume its successor. */
class StateWriteAcks {
    data class Ticket(val generation:Long,val serial:Long,val target:Int)
    data class Expired(val ticket:Ticket,val recordOnRecovery:Boolean=false)
    var generation=0L;private set
    private var serial=0L
    var pending:Ticket?=null;private set

    fun begin(target:Int):Ticket {
        check(pending==null) {"A state write is already awaiting acknowledgement"}
        return Ticket(generation,++serial,target).also {pending=it}
    }
    fun take(sourceGeneration:Long):Ticket? {
        val current=pending ?: return null
        if(sourceGeneration!=generation || current.generation!=sourceGeneration)return null
        pending=null
        return current
    }
    fun timeout(ticket:Ticket):Expired? {
        if(pending!=ticket)return null
        retire()
        return Expired(ticket)
    }
    fun retire() {pending=null;generation++}
}
