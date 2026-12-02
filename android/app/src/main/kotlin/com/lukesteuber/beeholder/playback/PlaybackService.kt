package com.lukesteuber.beeholder.playback

import android.content.Intent
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import androidx.media3.session.SessionResult
import androidx.media3.session.SessionError

/** Native background lifecycle and system media controls are independent of the Activity. */
@UnstableApi
class PlaybackService:MediaSessionService() {
    private var session:MediaSession?=null
    override fun onCreate() {
        super.onCreate()
        // A cold system restart cannot scan/decrypt the library on this main thread.
        // Opening the app initializes storage on IO before an explicit Play request.
        if(!PlaybackRuntime.isInstalled) {stopSelf();return}
        val player=ExoPlayer.Builder(this)
            .setMediaSourceFactory(DefaultMediaSourceFactory(PlaybackDataSourceFactory(PlaybackRuntime.cache,PlaybackRuntime.hostSources)))
            .setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_SPEECH).build(),true)
            .setHandleAudioBecomingNoisy(true).build()
        session=MediaSession.Builder(this,player).setCallback(object:MediaSession.Callback {
            @Suppress("OVERRIDE_DEPRECATION")
            override fun onPlayerCommandRequest(session:MediaSession,controller:MediaSession.ControllerInfo,playerCommand:Int):Int {
                if(PlaybackRuntime.backend.currentPlaybackPermitted())return SessionResult.RESULT_SUCCESS
                // A system controller cannot resume/seek already buffered retired audio.
                // This check is memory-only, even while a tombstone fsync is blocked.
                session.player.pause();session.player.clearMediaItems()
                return SessionError.ERROR_PERMISSION_DENIED
            }
        }).build()
    }
    override fun onGetSession(controllerInfo:MediaSession.ControllerInfo):MediaSession?=session
    override fun onTaskRemoved(rootIntent:Intent?) {
        val player=session?.player
        if(player==null || !player.playWhenReady || player.mediaItemCount==0)stopSelf()
    }
    override fun onDestroy() {
        session?.run {player.release();release()};session=null
        super.onDestroy()
    }
}
