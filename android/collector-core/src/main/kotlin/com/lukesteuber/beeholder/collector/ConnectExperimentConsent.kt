package com.lukesteuber.beeholder.collector

/** Process-local selection for one locally requested link. Never persisted or
 * inferred from a network Connect, sticky restart, boot or prior active link. */
class ConnectExperimentConsent(private val debugBuild:Boolean) {
    private var epoch=0L
    private var pending:Pair<Long,Boolean>?=null
    private var armed=false

    @Synchronized fun localRequest(experiment:Boolean):Long {
        epoch++;pending=epoch to (debugBuild && experiment);armed=false
        return epoch
    }
    @Synchronized fun acceptLocalStart(requestEpoch:Long):Boolean {
        val request=pending ?: return false
        if(request.first!=requestEpoch)return false
        pending=null;armed=request.second
        return true
    }
    @Synchronized fun discardLocalStart(requestEpoch:Long) {
        if(pending?.first==requestEpoch)pending=null
    }
    @Synchronized fun ordinaryConnect() {epoch++;pending=null;armed=false}
    @Synchronized fun consumeForNewLink():Boolean {
        val selected=armed;armed=false;pending=null
        return selected
    }
}
