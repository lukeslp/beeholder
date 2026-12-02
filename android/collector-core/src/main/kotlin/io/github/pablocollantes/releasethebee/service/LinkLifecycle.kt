package io.github.pablocollantes.releasethebee.service

/** Owns every active/retiring link. Operations and continuations are dispatched
 * on the service thread; event delivery shares this monitor with retirement so
 * recorder finality cannot race a callback that already passed an epoch check. */
class LinkLifecycle<L>(
    private val post:(()->Unit)->Unit,
    private val later:(Long,()->Unit)->Unit,
    private val create:(Long)->L,
    private val start:(L)->Unit,
    private val stop:(L,()->Unit)->Unit,
    private val release:(L,(Boolean)->Unit)->Unit,
    private val finalizeStream:(String)->Unit,
    private val activeChanged:(L?)->Unit,
    private val problem:(String)->Unit,
    private val stopTimeoutMs:Long=3000,
    private val releaseTimeoutMs:Long=3000,
    /** Optional asynchronous durable barrier. Its callback is marshalled through post. */
    private val awaitFinalized:(((Boolean)->Unit)->Unit)?=null,
) {
    enum class Outcome { CLOSED,FAILED,SUPERSEDED }
    private class Owned<L>(val epoch:Long,val link:L) {
        var streamOpen=false
        var stopStarted=false
        var releaseStarted=false
        var releaseFinished=false
        var releasedSuccessfully=false
        var finalizationFinished=false
    }
    private data class Waiter(val intent:Long,val requireCurrent:Boolean,val callback:(Outcome)->Unit)
    private var intent=0L
    private var lastConnect=0L
    private var epoch=0L
    private var desiredConnected=false
    private var destroyed=false
    private var failed=false
    private var queuedCreation:Long?=null
    private var active:Owned<L>?=null
    private val retiring=linkedMapOf<Long,Owned<L>>()
    private val waiters=ArrayList<Waiter>()

    @Synchronized fun connect():Boolean {
        if(destroyed || failed)return false
        intent++;lastConnect=intent;desiredConnected=true
        completeWaiters(Outcome.SUPERSEDED)
        retireActive("reconnecting")
        pump()
        return !failed
    }

    @Synchronized fun disconnect(requireCurrent:Boolean=false,callback:(Outcome)->Unit) {
        intent++;desiredConnected=false
        waiters+=Waiter(intent,requireCurrent,callback)
        retireActive("disconnected")
        pump()
    }

    @Synchronized fun destroy(callback:(Outcome)->Unit={}) {
        intent++;desiredConnected=false;destroyed=true
        waiters+=Waiter(intent,false,callback)
        retireActive("service_destroyed")
        // Teardown has to outlive a delayed polite-stop callback. Stop is still
        // called at most once; release provides the authoritative closure result.
        retiring.values.toList().forEach {beginRelease(it)}
        pump()
    }

    fun postEvent(listenerEpoch:Long,callback:()->Unit) {post {event(listenerEpoch,callback)}}
    @Synchronized fun event(listenerEpoch:Long,callback:()->Unit):Boolean {
        if(destroyed || active?.epoch!=listenerEpoch)return false
        callback()
        return true
    }
    @Synchronized fun streamStarted(listenerEpoch:Long,callback:()->Unit):Boolean {
        val owned=active
        if(destroyed || owned?.epoch!=listenerEpoch)return false
        owned.streamOpen=true
        callback()
        return true
    }
    @Synchronized fun streamEnded(listenerEpoch:Long,callback:()->Unit):Boolean {
        val owned=active
        if(destroyed || owned?.epoch!=listenerEpoch || !owned.streamOpen)return false
        return try {callback();owned.streamOpen=false;true}
        catch(_:Exception) {
            owned.streamOpen=false;failed=true
            postEvent(listenerEpoch) {problem("finalization_failed")}
            false
        }
    }
    @Synchronized fun ownedLinks()=retiring.size+if(active==null)0 else 1
    @Synchronized fun wantsConnection()=desiredConnected && !destroyed

    private fun retireActive(reason:String) {
        val owned=active ?: return
        if(owned.streamOpen) {
            try {finalizeStream(reason)} catch(_:Exception) {failed=true;problem("finalization_failed")}
            finally {owned.streamOpen=false}
        }
        // Finalization happens before the listener becomes ineligible, with no
        // callback able to interleave between these two operations.
        active=null;retiring[owned.epoch]=owned;activeChanged(null)
        if(awaitFinalized==null)owned.finalizationFinished=true
        else try {awaitFinalized.invoke {ok ->post {finalized(owned,ok)}}}
        catch(_:Exception) {finalized(owned,false)}
        beginStop(owned)
    }
    private fun beginStop(owned:Owned<L>) {
        if(owned.stopStarted)return
        owned.stopStarted=true
        later(stopTimeoutMs) {post {stopExpired(owned)}}
        try {stop(owned.link) {post {stopCompleted(owned)}}}
        catch(_:Exception) {beginRelease(owned)}
    }
    @Synchronized private fun stopCompleted(owned:Owned<L>) {
        if(retiring[owned.epoch]!==owned)return
        beginRelease(owned)
    }
    @Synchronized private fun stopExpired(owned:Owned<L>) {
        if(retiring[owned.epoch]===owned && !owned.releaseStarted)beginRelease(owned)
    }
    private fun beginRelease(owned:Owned<L>) {
        if(retiring[owned.epoch]!==owned || owned.releaseStarted)return
        owned.releaseStarted=true
        later(releaseTimeoutMs) {post {released(owned,false)}}
        try {release(owned.link) {closed ->post {released(owned,closed)}}}
        catch(_:Exception) {released(owned,false)}
    }
    @Synchronized private fun released(owned:Owned<L>,closed:Boolean) {
        if(retiring[owned.epoch]!==owned || owned.releaseFinished)return
        owned.releaseFinished=true
        if(!closed) {
            failed=true;problem("closure_unconfirmed")
            completeWaiters(Outcome.FAILED)
            return
        }
        owned.releasedSuccessfully=true
        if(owned.finalizationFinished)retiring.remove(owned.epoch)
        pump()
    }

    @Synchronized private fun finalized(owned:Owned<L>,ok:Boolean) {
        if(retiring[owned.epoch]!==owned || owned.finalizationFinished)return
        owned.finalizationFinished=true
        if(!ok) {failed=true;problem("finalization_failed")}
        if(owned.releasedSuccessfully)retiring.remove(owned.epoch)
        pump()
    }

    private fun pump() {
        if(failed) {completeWaiters(Outcome.FAILED);return}
        if(active!=null || retiring.isNotEmpty())return
        if(!desiredConnected || destroyed) {completeWaiters(Outcome.CLOSED);return}
        val ticket=intent
        if(queuedCreation==ticket)return
        queuedCreation=ticket
        post {createIfCurrent(ticket)}
    }
    @Synchronized private fun createIfCurrent(ticket:Long) {
        if(queuedCreation==ticket)queuedCreation=null
        if(ticket!=intent || !desiredConnected || destroyed || failed || active!=null || retiring.isNotEmpty())return
        val owned=try {Owned(++epoch,create(epoch))} catch(_:Exception) {
            desiredConnected=false;problem("creation_failed");completeWaiters(Outcome.FAILED);return
        }
        active=owned;activeChanged(owned.link)
        try {start(owned.link)} catch(_:Exception) {
            desiredConnected=false;problem("start_failed")
            retireActive("start_failed")
            completeWaiters(Outcome.FAILED)
        }
    }
    private fun completeWaiters(outcome:Outcome) {
        val ready=waiters.toList();waiters.clear()
        ready.forEach {waiter ->
            val current=if(lastConnect>waiter.intent || (waiter.requireCurrent && waiter.intent!=intent))Outcome.SUPERSEDED else outcome
            waiter.callback(current)
        }
    }
}
