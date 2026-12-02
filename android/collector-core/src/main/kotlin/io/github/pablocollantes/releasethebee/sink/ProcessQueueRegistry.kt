package io.github.pablocollantes.releasethebee.sink

/** One constructor state per canonical root. Slow construction holds only the IO
 * cache lock; owner claim/release remains independent and never waits for IO. */
internal class ProcessQueueRegistry<Q> {
    private val cacheLock=Any()
    private val ownerLock=Any()
    private val queues=HashMap<String,Q>()
    private val owners=HashMap<String,Any>()
    fun open(root:String,create:()->Q):Q=synchronized(cacheLock) {queues.getOrPut(root,create)}
    fun claim(root:String,owner:Any)=synchronized(ownerLock) {
        check(owners[root]==null || owners[root]===owner) {"Previous collector has not closed"}
        owners[root]=owner
    }
    fun release(owner:Any)=synchronized(ownerLock) {owners.entries.removeAll {it.value===owner};Unit}
}
