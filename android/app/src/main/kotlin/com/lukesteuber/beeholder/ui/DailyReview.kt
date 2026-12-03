package com.lukesteuber.beeholder.ui

/** Text, review and audio selections must refer to the same origin and revision. */
internal fun RecordingItem.matchesReview(source: ReviewSource, origin: String?): Boolean =
    hostSource && origin != null && hostOrigin == origin && transcriptSource == source && id == "host-${source.recordingId}"

internal fun RecordingItem.reviewSource(state: ReviewUiState): ReviewRecording? =
    if (state.access != AccessState.READY || ReviewCapability.CORRECTIONS !in state.capabilities) null
    else state.recordings.firstOrNull { matchesReview(it.source, state.origin) }

internal fun segmentPositionMs(segment: ReviewSegment): Long? =
    segment.startSeconds.takeIf { it.isFinite() && it >= 0 && segment.endSeconds.isFinite() && segment.endSeconds >= it && it < Long.MAX_VALUE / 1000.0 }
        ?.let { (it * 1000).toLong() }

internal fun RecordingItem.canPlaySegment(source: ReviewSource, origin: String?, positionMs: Long): Boolean =
    matchesReview(source, origin) && canPlay && positionMs >= 0 && positionMs < durationMs
