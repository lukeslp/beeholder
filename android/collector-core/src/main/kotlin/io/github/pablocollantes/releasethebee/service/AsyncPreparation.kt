package io.github.pablocollantes.releasethebee.service

/** IO may finish after Stop/Destroy. Only the current main-thread ticket can publish
 * resources or initiate BLE. Cancellation never waits for a constructor/fsync. */
internal class AsyncPreparation<T>(private val execute:(()->Unit)->Unit,private val post:(()->Unit)->Unit) {
    private var epoch=0L
    private var active:Long?=null
    private var destroyed=false
    val pending:Boolean @Synchronized get()=active!=null
    fun start(prepare:()->T,ready:(T)->Unit,failed:(Exception)->Unit):Boolean = startGuarded({_->prepare()},ready,failed)
    /** Only tiny ownership claims belong inside guard; constructors/decryption stay outside. */
    @Synchronized fun startGuarded(prepare:((()->Unit)->Boolean)->T,ready:(T)->Unit,failed:(Exception)->Unit):Boolean {
        if(destroyed || active!=null)return false
        val ticket=++epoch;active=ticket
        execute(work@{
            if(!current(ticket))return@work
            val guard:((()->Unit)->Boolean)={effect ->synchronized(this) {
                if(!current(ticket))false else {effect();true}
            }}
            val result=try {Result.success(prepare(guard))} catch(error:Exception) {Result.failure(error)}
            post {
                synchronized(this) {
                    if(!current(ticket))return@synchronized
                    active=null
                    result.fold(ready) {failed(it as Exception)}
                }
            }
        })
        return true
    }
    @Synchronized private fun current(ticket:Long)=!destroyed && active==ticket && epoch==ticket
    @Synchronized fun cancel() {epoch++;active=null}
    @Synchronized fun destroy() {destroyed=true;epoch++;active=null}
}
