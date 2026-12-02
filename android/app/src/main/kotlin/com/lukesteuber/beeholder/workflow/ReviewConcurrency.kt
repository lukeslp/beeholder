package com.lukesteuber.beeholder.workflow

import com.lukesteuber.beeholder.ui.ReviewSource
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicLong
import kotlin.coroutines.AbstractCoroutineContextElement
import kotlin.coroutines.CoroutineContext

/** Cancellation, not an error to publish into a newer authority's screen. */
internal class ReviewWorkReplaced : CancellationException("Review work was replaced")
internal class ReviewWorkTicket(val generation: Long) : AbstractCoroutineContextElement(Key) {
    companion object Key : CoroutineContext.Key<ReviewWorkTicket>
}

/** Latest intent fences parsing and serializes durable import/remove commits. */
internal class ReviewAuthorityFence {
    private val generation = AtomicLong()
    private val commits = Mutex()
    fun get() = generation.get()
    fun incrementAndGet() = generation.incrementAndGet()
    fun requireCurrent(ticket: Long) { if (ticket != get()) throw ReviewWorkReplaced() }
    suspend fun <T> commit(ticket: Long, action: suspend () -> T): T = commits.withLock {
        requireCurrent(ticket)
        action().also { requireCurrent(ticket) }
    }
}

/** One editor/selection owner, including the flush before a business request is sent. */
internal class ReviewEditorGate {
    class Lease internal constructor(val generation: Long, val source: ReviewSource?, val requestId: String?)
    private var owner: Lease? = null
    val busy: Boolean @Synchronized get() = owner != null
    @Synchronized fun begin(generation: Long, source: ReviewSource? = null, requestId: String? = null): Lease {
        check(owner == null) { "A reviewed operation is already preparing" }
        return Lease(generation, source, requestId).also { owner = it }
    }
    @Synchronized fun owns(lease: Lease) = owner === lease
    @Synchronized fun end(lease: Lease): Boolean = if (owner === lease) { owner = null; true } else false
    @Synchronized fun reset() { owner = null }
}

/** Invalidating before remove prevents queued old saves from resurrecting discarded drafts.
 * A nonce also distinguishes a freshly reloaded deterministic episode ID from its former draft. */
internal class ReviewDraftWrites {
    class Ticket internal constructor(val id: String, val version: Long, internal val nonce: Long)
    private val nonce = AtomicLong()
    private val versions = ConcurrentHashMap<String, Ticket>()
    private val writes = Mutex()
    fun track(id: String, version: Long): Ticket = Ticket(id, version, nonce.incrementAndGet()).also { versions[id] = it }
    fun current(id: String, version: Long) = versions[id]?.takeIf { it.version == version }
    fun invalidate(id: String) { versions.remove(id) }
    fun clear() { versions.clear() }
    fun isCurrent(ticket: Ticket) = versions[ticket.id] == ticket
    suspend fun write(ticket: Ticket, encodeAndWrite: () -> Unit): Boolean = writes.withLock {
        if (!isCurrent(ticket)) false else { encodeAndWrite(); true }
    }
    suspend fun remove(remove: () -> Unit) = writes.withLock { remove() }
}
