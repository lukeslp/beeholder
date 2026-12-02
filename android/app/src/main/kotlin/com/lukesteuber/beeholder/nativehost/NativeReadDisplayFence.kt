package com.lukesteuber.beeholder.nativehost

import java.util.concurrent.atomic.AtomicLong

/** Last check on the UI thread, after IO has built a plaintext presentation.
 * Access edits invalidate outstanding displays before any asynchronous disk/network work. */
class NativeReadDisplayFence {
    private val generation=AtomicLong()
    fun token():Long=generation.get()
    fun invalidate():Long=generation.incrementAndGet()
    fun permits(token:Long,binding:AuthorityBinding?,authority:NativeAuthorityStore):Boolean =
        token==generation.get() && runCatching {authority.snapshot()?.binding==binding}.getOrDefault(false)
}
