package com.lukesteuber.beeholder.ui

data class RetentionUiState(
    val loaded: Boolean = false,
    val busy: Boolean = false,
    val policyLabel: String = "Phone retention rule not loaded",
    val detail: String = "Phone recordings and downloaded copies from your Mac have separate storage rules.",
    val canReviewPolicy: Boolean = false,
    val canPreviewCleanup: Boolean = false,
    val policyPreview: RetentionPolicyPreview? = null,
    val cleanupPreview: RetentionCleanupPreview? = null,
    val notice: String? = null,
    val error: String? = null,
)
data class RetentionPolicyPreview(val id: String, val label: String)
data class RetentionCleanupPreview(val id: String, val policyLabel: String, val items: List<RetentionCopy>,
    val bytes: Long, val canRemove: Boolean, val unavailableReason: String? = null)
data class RetentionCopy(val id: String, val dateLabel: String, val bytes: Long, val receivedLabel: String)
sealed interface RetentionAction {
    data object Load : RetentionAction
    /** Null means keep until explicit deletion; no age rule is selected automatically. */
    data class ReviewPolicy(val keepHours: Long? = null) : RetentionAction
    data class SavePolicy(val previewId: String) : RetentionAction
    data object PreviewCleanup : RetentionAction
    data class ConfirmCleanup(val previewId: String) : RetentionAction
    data object CancelPreview : RetentionAction
}
