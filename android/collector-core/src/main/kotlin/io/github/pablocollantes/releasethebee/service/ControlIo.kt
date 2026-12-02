package io.github.pablocollantes.releasethebee.service

import java.util.concurrent.Executors

/** Fences command files before queue ownership is released, without blocking callers. */
class ControlIo {
    private val admission=Any()
    private val worker=Executors.newSingleThreadExecutor {task ->Thread(task,"beeholder-command-io").apply {isDaemon=true}}
    private var accepting=true
    val isShutdown get()=worker.isShutdown

    fun execute(task:()->Unit):Boolean=synchronized(admission) {
        if(!accepting || worker.isShutdown)return@synchronized false
        worker.execute(task)
        true
    }
    fun closeAfterQueued(done:()->Unit) {
        synchronized(admission) {
            accepting=false
            if(worker.isShutdown)done() else worker.execute(done)
        }
    }
    /** Only after the preceding close continuation and a new owned setup. */
    fun resume()=synchronized(admission) {check(!worker.isShutdown);accepting=true}
    fun shutdown()=synchronized(admission) {accepting=false;worker.shutdown()}
}
