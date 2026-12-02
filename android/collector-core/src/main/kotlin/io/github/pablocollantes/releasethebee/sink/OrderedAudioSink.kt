package io.github.pablocollantes.releasethebee.sink

import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong

/** Keeps accepted capture in order without doing private IO on the BLE or UI thread.
 * The bounded audio backlog fails capture closed; accepted work still drains. Finality
 * is a separate barrier, never inferred from enqueueing an end marker or closing GATT. */
class OrderedAudioSink(
    private val delegate: AudioSink,
    private val requireFinalized: () -> Unit,
    private val onFailure: () -> Unit,
    private val afterEnd: (SessionInfo, String, Boolean) -> Unit = { _, _, _ -> },
    private val maxPendingAudioBytes: Long = 512L * 1024,
) : AudioSink {
    init { require(maxPendingAudioBytes > 0) }
    private val worker = Executors.newSingleThreadExecutor { task -> Thread(task, "beeholder-capture-io").apply { isDaemon = true } }
    private val admission = Any()
    private val operations = AtomicInteger()
    private val bytes = AtomicLong()
    @Volatile var failed = false; private set
    private var closing = false
    private var closed = false
    private val closeWaiters = ArrayList<(Boolean) -> Unit>()
    val pendingOperations get() = operations.get()
    val pendingAudioBytes get() = bytes.get()

    private fun fail() {
        val first = synchronized(admission) { if (failed) false else { failed = true; true } }
        if (first) onFailure()
    }

    private fun enqueue(allowFailed: Boolean = false, task: () -> Unit): Boolean = synchronized(admission) {
        if (closing || (!allowFailed && failed)) return@synchronized false
        operations.incrementAndGet()
        worker.execute {
            try { task() } catch (_: Exception) { fail() }
            finally { operations.decrementAndGet() }
        }
        true
    }

    override fun open() { enqueue { delegate.open() } }
    override fun sessionStart(s: SessionInfo) { enqueue { delegate.sessionStart(s) } }
    override fun audio(f: AudioFrame) {
        val owned = synchronized(admission) {
            if (closing || failed) return
            if (f.adts.size.toLong() > maxPendingAudioBytes - bytes.get()) null
            else f.adts.copyOf().also { bytes.addAndGet(it.size.toLong()) }
        }
        if (owned == null) { fail(); return }
        if (!enqueue { try { delegate.audio(AudioFrame(f.seq, f.capturedAtMs, owned)) }
            finally { owned.fill(0); bytes.addAndGet(-owned.size.toLong()) } }) {
            owned.fill(0); bytes.addAndGet(-owned.size.toLong())
        }
    }
    override fun sessionEnd(s: SessionInfo, reason: String, discard: Boolean) {
        enqueue(allowFailed = true) {
            val actualReason = if (failed && !discard) "storage_unavailable" else reason
            delegate.sessionEnd(s, actualReason, discard)
            requireFinalized()
            afterEnd(s, actualReason, discard)
        }
    }
    fun awaitFinalized(done: (Boolean) -> Unit) {
        if (!enqueue(allowFailed = true) {
                var ok = !failed
                try { requireFinalized() } catch (_: Exception) { fail(); ok = false }
                done(ok && !failed)
            }) done(false)
    }
    override fun close() = closeWhenComplete {}
    fun closeWhenComplete(done: (Boolean) -> Unit) {
        synchronized(admission) {
            if (closed) { done(!failed); return }
            closeWaiters += done
            if (closing) return
            closing = true
            operations.incrementAndGet()
            worker.execute {
                try { delegate.close(); requireFinalized() } catch (_: Exception) { fail() }
                finally {
                    operations.decrementAndGet()
                    val callbacks = synchronized(admission) { closed = true; closeWaiters.toList().also { closeWaiters.clear() } }
                    callbacks.forEach { callback ->runCatching {callback(!failed)} }
                    worker.shutdown()
                }
            }
        }
    }
}
