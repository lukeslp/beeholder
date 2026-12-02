package io.github.pablocollantes.releasethebee.rtb

/**
 * When a muted link asks for its session nonce, and what follows the reply.
 *
 * A muted connection mutes first, then requests GetSessionNonce once, then mutes again
 * inside that session: SetDeviceState(0) → GetSessionNonce → SetDeviceState(0). Release
 * the Bee, the official app's ConnectionGuard and beefree's `open_session` all fetch a
 * nonce on every connection. Beeholder's muted Connect used to skip it, and on Frontier
 * 1.0.12 Bee's own button then stayed dark until a phone Record fetched one. Phone
 * Bluetooth history from 2026-11-06 shows each dead-button trial on a fresh radio link
 * with no nonce request. Each working one had a nonce on that link, or reconnected in
 * under four seconds, before Android dropped the link. The button-to-session link is
 * inferred, not a documented contract.
 *
 * The nonce request itself never records: [afterNonce] mutes unless recording is wanted.
 * Muting first means a failed or ignored nonce request never delays the mute.
 * Pause keeps today's behaviour, with no session and a button that does nothing.
 */
object SessionOpening {
    enum class Next { RECORD, MUTE }

    /**
     * After a settled mute: open this link's session if it has none and hasn't tried.
     * [sessionOpen] means a nonce is in hand or audio is streaming. [attempted] covers
     * any earlier try on this link, failed ones included, so a mute ACK never loops.
     */
    fun opensAfterMute(paused:Boolean,sessionOpen:Boolean,attempted:Boolean)=!paused && !sessionOpen && !attempted

    /**
     * Paused, Bee reported a state other than mute (its button, with a session open on
     * this link): mute it again once the link is idle. Pause wins over the button.
     */
    fun remuteWhilePaused(state:Int,idle:Boolean)=idle && state!=RtbProtocol.STATE_MUTE

    /** The nonce arrived: record only if that is still wanted. */
    fun afterNonce(wanted:Boolean)=if(wanted)Next.RECORD else Next.MUTE

    /**
     * A muted connection whose nonce request failed (rejected, short, or no reply)
     * mutes again and stays connected. The button may stay dark, but capture never
     * loops through reconnects. A wanted recording keeps the old behaviour, retrying
     * the link (null).
     */
    fun nonceFailed(wanted:Boolean)=if(wanted)null else Next.MUTE
}
