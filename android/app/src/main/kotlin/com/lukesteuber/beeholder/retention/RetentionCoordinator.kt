package com.lukesteuber.beeholder.retention

import com.lukesteuber.beeholder.recordings.*
import com.lukesteuber.beeholder.ui.*
import kotlinx.coroutines.*
import java.text.DateFormat
import java.util.Date
import java.util.UUID

interface RetentionBackend {
    fun state(): RecordingRetentionState
    fun savePolicy(expectedRevision: Long, value: RecordingRetentionPolicy)
    fun preview(): RecordingCleanupPreview
    fun remove(previewId: String): List<String>
    fun cancel()
}

/** The exclusion predicate must never acquire an outbox monitor (ACK has the opposite lock order). */
class StoreRetentionBackend(private val store: () -> EncryptedRecordingStore?, private val excluded: (String) -> Boolean) : RetentionBackend {
    private fun current() = store() ?: throw RecordingUnavailable("Phone storage is preparing")
    override fun state() = current().retentionState()
    override fun savePolicy(expectedRevision: Long, value: RecordingRetentionPolicy) = current().configureReviewedRetention(expectedRevision, value)
    override fun preview() = current().previewAcknowledgedCleanup(excluded)
    override fun remove(previewId: String) = current().removeReviewedAcknowledgedCopies(previewId, excluded)
    override fun cancel() { current().cancelCleanupPreview() }
}

/** Explicit actions only: constructing, loading or saving a rule never invokes cleanup. */
class RetentionCoordinator(
    private val scope: CoroutineScope,
    private val backend: RetentionBackend,
    private val cleanupSafe: () -> Boolean,
    private val beforeCleanup: (List<String>) -> Unit = {},
    private val removed: (List<String>) -> Unit = {},
    private val publish: (RetentionUiState) -> Unit,
    private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private data class PolicyProof(val id: String, val revision: Long, val value: RecordingRetentionPolicy, val at: Long)
    private var policyProof: PolicyProof? = null
    private var cleanupProof: RecordingCleanupPreview? = null
    private var ui = RetentionUiState()
    private var busy = false
    private fun set(value: RetentionUiState) { ui=value;publish(value) }
    fun dispatch(action: RetentionAction) {
        scope.launch {
            if(busy)return@launch
            busy=true;set(ui.copy(busy=true,error=null,notice=null))
            var deleting=false
            try {
                when(action) {
                    RetentionAction.Load -> { clearPreviews();load() }
                    is RetentionAction.ReviewPolicy -> {
                        clearPreviews()
                        val state=withContext(ioDispatcher) {backend.state()};check(state.readable)
                        val hours=action.keepHours
                        require(hours==null || hours in 1..(Long.MAX_VALUE/3_600_000))
                        val value=RecordingRetentionPolicy(hours?.let {Math.multiplyExact(it,3_600_000L)})
                        val proof=PolicyProof(UUID.randomUUID().toString(),state.revision,value,clock());policyProof=proof
                        set(ui.copy(policyPreview=RetentionPolicyPreview(proof.id,policyLabel(value))))
                    }
                    is RetentionAction.SavePolicy -> {
                        val proof=requireNotNull(policyProof);require(proof.id==action.previewId && clock() in proof.at..(proof.at+60_000))
                        policyProof=null;set(ui.copy(policyPreview=null))
                        withContext(ioDispatcher) {backend.savePolicy(proof.revision,proof.value)}
                        load();set(ui.copy(notice="Phone retention rule saved. No audio was removed."))
                    }
                    RetentionAction.PreviewCleanup -> {
                        clearPreviews()
                        val preview=withContext(ioDispatcher) {backend.preview()};cleanupProof=preview
                        val safe=cleanupSafe()
                        set(ui.copy(cleanupPreview=RetentionCleanupPreview(preview.id,policyLabel(preview.policy),preview.items.map {
                            RetentionCopy(it.recordingId,dateLabel(it.startedAtMs),it.bytes,dateLabel(it.receivedAtMs))
                        },preview.bytes,safe && preview.items.isNotEmpty(),if(!safe)"Confirm Mute and finish active recordings before removing phone copies." else null)))
                    }
                    is RetentionAction.ConfirmCleanup -> {
                        val proof=requireNotNull(cleanupProof);require(proof.id==action.previewId && proof.items.isNotEmpty())
                        check(cleanupSafe()) {"Capture state changed"}
                        cleanupProof=null;set(ui.copy(cleanupPreview=null));deleting=true
                        beforeCleanup(proof.items.map {it.recordingId})
                        val ids=withContext(ioDispatcher) {backend.remove(proof.id)}
                        removed(ids);load();set(ui.copy(notice="Removed ${ids.size} reviewed phone ${if(ids.size==1)"copy" else "copies"}. Your Mac and downloaded host copies were not changed."))
                    }
                    RetentionAction.CancelPreview -> clearPreviews()
                }
            } catch(e:CancellationException) {throw e} catch(_:Exception) {
                policyProof=null;cleanupProof=null
                set(ui.copy(policyPreview=null,cleanupPreview=null,error=if(deleting)
                    "Cleanup did not fully complete. Some reviewed copies may already be removed. Check the library and prepare a fresh preview; nothing is retried automatically."
                    else "This review could not complete or its recordings changed. Check storage and prepare a fresh preview. No cleanup was requested by saving a rule."))
                if(deleting)removed(emptyList())
            } finally {busy=false;set(ui.copy(busy=false))}
        }
    }
    private suspend fun clearPreviews() {
        policyProof=null;cleanupProof=null
        withContext(ioDispatcher) {backend.cancel()}
        set(ui.copy(policyPreview=null,cleanupPreview=null))
    }
    private suspend fun load() {
        val state=withContext(ioDispatcher) {backend.state()}
        set(ui.copy(loaded=true,policyLabel=if(state.readable)policyLabel(state.policy) else "Phone retention rule unavailable",
            canReviewPolicy=state.readable,canPreviewCleanup=state.readable,
            detail="Saving a rule never removes audio. Cleanup is a separate reviewed action. Pinned, queued, incomplete and recovery-needed phone recordings are protected; downloaded copies from your Mac are separate."))
    }
}

internal fun policyLabel(value: RecordingRetentionPolicy): String = value.acknowledgedAudioRetentionMs?.let {
    if(it%3_600_000==0L)"Eligible after ${it/3_600_000} hours from your Mac's complete receipt" else "Eligible after ${it/1000.0} seconds from your Mac's complete receipt"
} ?: "Keep until I delete"
private fun dateLabel(value: Long) = DateFormat.getDateTimeInstance(DateFormat.MEDIUM,DateFormat.SHORT).format(Date(value))
