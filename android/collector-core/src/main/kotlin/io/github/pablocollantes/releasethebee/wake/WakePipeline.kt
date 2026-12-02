package io.github.pablocollantes.releasethebee.wake

import android.content.Context
import io.github.pablocollantes.releasethebee.sink.AudioFrame
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong

/** One bounded worker. Revocation closes the persistence gate synchronously, before queued work. */
class WakePipeline(private val context:Context,private val gate:WakeGate,private val ready:(Boolean,Long)->Unit) : AutoCloseable {
    private val epoch=AtomicLong()
    private val worker=ThreadPoolExecutor(1,1,0,TimeUnit.MILLISECONDS,ArrayBlockingQueue(8),{r ->Thread(r,"freebee-wake").apply {isDaemon=true}})
    private var detector:WakeDetector?=null
    private var decoder:WakeDecoder?=null
    private var framer=WakeAdtsFramer()
    @Volatile private var armed=false
    private class Task(val work:()->Unit,val wipe:()->Unit={}) : Runnable {
        override fun run() {try {work()} finally {wipe()}}
    }
    fun isCurrent(ticket:Long)=ticket==epoch.get()
    fun arm(device:String) {
        val ticket=epoch.incrementAndGet();armed=false;gate.preparing()
        submit(Task({
            release()
            if(!isCurrent(ticket))return@Task
            try {
                detector=WakeDetector(context)
                try {decoder=WakeDecoder()} catch(_:Exception) {error("decoder_unavailable")}
                framer=WakeAdtsFramer()
                if(!isCurrent(ticket)) {release();return@Task}
                gate.arm(device,detector!!.modelId);armed=true;ready(true,ticket)
            } catch(e:Exception) {
                release()
                if(isCurrent(ticket)) {gate.unavailable(reason(e,"model_unavailable"));ready(false,ticket)}
            }
        }))
    }
    fun feed(frame:AudioFrame) {
        if(!armed)return
        val ticket=epoch.get();val gateEpoch=gate.currentEpoch()
        val copy=AudioFrame(frame.seq,frame.capturedAtMs,frame.adts.copyOf())
        submit(Task({
            if(!isCurrent(ticket) || !armed)return@Task
            var packets:List<AudioFrame> = emptyList()
            try {
                packets=framer.feed(copy)
                for(packet in packets) {
                    if(!isCurrent(ticket))break
                    decoder!!.feed(packet) {audio,pcm ->
                        if(isCurrent(ticket) && armed) {
                            val result=try {detector!!.accept(pcm)} catch(_:Exception) {error("detector_failed")}
                            if(isCurrent(ticket) && armed)gate.frame(gateEpoch,audio,pcm,result.first,result.second)
                        }
                    }
                }
            } catch(e:Exception) {if(isCurrent(ticket))fail(reason(e,"audio_gap"))}
            finally {packets.forEach {it.adts.fill(0)}}
        },{copy.adts.fill(0)}))
    }
    fun disarm(discard:Boolean=false) {
        epoch.incrementAndGet();armed=false;gate.disarm(discard);cleanup()
    }
    fun fail(reason:String) {
        val ticket=epoch.incrementAndGet();armed=false;gate.unavailable(reason);ready(false,ticket);cleanup()
    }
    fun cancel() {epoch.incrementAndGet();armed=false;gate.cancel();cleanup()}
    private fun submit(task:Task) {
        try {worker.execute(task)} catch(_:java.util.concurrent.RejectedExecutionException) {
            task.wipe()
            if(!worker.isShutdown)fail("buffer_overflow")
        }
    }
    private fun cleanup() {
        val pending=ArrayList<Runnable>();worker.queue.drainTo(pending);pending.forEach {(it as Task).wipe()}
        if(!worker.isShutdown)try {worker.execute(Task({release()}))} catch(_:java.util.concurrent.RejectedExecutionException) { /* closing */ }
    }
    private fun release() {runCatching {decoder?.close()};decoder=null;runCatching {detector?.close()};detector=null;framer.clear()}
    private fun reason(e:Exception,fallback:String)=e.message?.takeIf {it in setOf("model_invalid","quality_gate","decoder_unavailable","detector_failed","audio_gap","buffer_overflow","storage_unavailable")} ?: fallback
    override fun close() {disarm();worker.shutdown()}
}
