package com.lukesteuber.beeholder.playback

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import android.os.Handler
import android.os.Looper
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.lukesteuber.beeholder.recordings.EncryptedRecordingStore
import com.lukesteuber.beeholder.nativehost.EncryptedHostAudioStore
import com.lukesteuber.beeholder.nativehost.HostAudioReader
import com.lukesteuber.beeholder.nativehost.HostAudioReady
import com.lukesteuber.beeholder.nativehost.HostSourceRef
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.roundToLong

enum class PlaybackPhase { IDLE, PREPARING, PLAYING, PAUSED, ENDED, FAILED }
data class PlaybackSnapshot(val id:String?=null,val phase:PlaybackPhase=PlaybackPhase.IDLE,
    val positionMs:Long=0,val durationMs:Long=0,val gaps:List<AudioGap> = emptyList(),val unknownLoss:Boolean=false,val error:String?=null,
    val gapDetailsTruncated:Boolean=false,val hostSource:HostSourceRef?=null)

/** Installed once by the Application. MediaSessionService owns the actual player. */
@UnstableApi
object PlaybackRuntime {
    internal lateinit var cache:EncryptedPcmCache;private set
    @Volatile lateinit var backend:PlaybackBackend;private set
    @Volatile private var attachedHostStore:EncryptedHostAudioStore?=null
    internal val hostSources=HostPlaybackRegistry {attachedHostStore}
    internal fun hostStore()=attachedHostStore
    val isInstalled:Boolean get()=::backend.isInitialized
    @Synchronized fun install(context:Context,store:EncryptedRecordingStore):PlaybackBackend {
        if(::backend.isInitialized)return backend
        cache=EncryptedPcmCache(File(context.filesDir,"encrypted-pcm-cache-v1"),store,AndroidOutbox.key())
        backend=PlaybackBackend(context.applicationContext,cache)
        return backend
    }
    /** No IO/network. Removing/replacing this provider fences HOST playback only. */
    @Synchronized fun attachHostStore(store:EncryptedHostAudioStore?) {
        val changed=attachedHostStore!==store;attachedHostStore=store
        if(changed)hostSources.clear()
        if(::backend.isInitialized)backend.hostStoreChanged(changed)
    }
}

@UnstableApi
class PlaybackBackend internal constructor(private val context:Context,private val cache:EncryptedPcmCache) {
    private val main=Handler(Looper.getMainLooper())
    private val worker=Executors.newSingleThreadExecutor {Thread(it,"beeholder-playback").apply {isDaemon=true}}
    private val epoch=AtomicLong()
    private val mutable=MutableStateFlow(PlaybackSnapshot())
    val state:StateFlow<PlaybackSnapshot> = mutable.asStateFlow()
    private var controller:MediaController?=null
    private var controllerFuture:com.google.common.util.concurrent.ListenableFuture<MediaController>?=null
    @Volatile private var requestedId:String?=null
    @Volatile private var requestedHost=false
    private var active:PreparedSource?=null
    /** Main/MediaSession only. Prepared source permits never acquire IO-held monitors. */
    internal fun currentPlaybackPermitted():Boolean {
        val source=active ?: return false // A queued stop/clear must not reopen a buffered source.
        return try {source.current();true} catch(_:Exception) {false}
    }
    private var hostPositions:HostResumePositions?=null
    private fun hostPositions():HostResumePositions=hostPositions ?: HostResumePositions(
        File(context.filesDir,"encrypted-host-resume-v1"),AndroidOutbox.key(),AndroidOutbox::sync).also {hostPositions=it}
    private abstract class PreparedSource {
        abstract val id:String
        abstract val persistenceKey:String
        abstract val durationMs:Long
        abstract val uri:Uri
        abstract val gaps:List<AudioGap>
        abstract val unknownLoss:Boolean
        abstract val truncated:Boolean
        open val hostRef:HostSourceRef?=null
        abstract fun current()
        abstract fun resume():Long
        abstract fun save(position:Long)
        open fun close()=Unit
        fun snapshot(phase:PlaybackPhase,position:Long)=PlaybackSnapshot(id,phase,position,durationMs,gaps,unknownLoss,
            gapDetailsTruncated=truncated,hostSource=hostRef)
    }
    private inner class LocalSource(private val pcm:CachedPcm):PreparedSource() {
        override val id=pcm.id
        override val persistenceKey="local/${pcm.id}/${pcm.cursor.generation}/${pcm.rawDigest}"
        override val durationMs=pcm.durationMs
        override val uri=Uri.Builder().scheme("beeholder").authority("recording").appendPath(id).build()
        override val gaps=pcm.info.gaps
        override val unknownLoss=pcm.info.unknownLoss
        override val truncated=gapDetailsOmitted(pcm.info.rejectedPackets,gaps)
        override fun current()=cache.requireCurrent(pcm)
        override fun resume()=cache.position(id)
        override fun save(position:Long)=cache.savePosition(id,position)
    }
    private inner class HostSource(val store:EncryptedHostAudioStore,val audio:HostAudioReady,override val id:String,
        private val guard:HostAudioReader,private val registration:String):PreparedSource() {
        override val hostRef=audio.manifest.source
        override val persistenceKey="host/"+hostPlaybackKey(hostRef)
        override val durationMs=audio.manifest.durationMs
        override val uri=Uri.Builder().scheme("beeholder-host").authority("recording").appendPath(registration).build()
        override val gaps=audio.manifest.diagnostics.gaps.map {gap ->
            val start=(gap.startSeconds*PCM_RATE).roundToLong();val end=(gap.endSeconds*PCM_RATE).roundToLong()
            require(start>=0 && end>=start && end<=audio.manifest.totalSamples)
            AudioGap(start,end,gap.reason)
        }
        override val unknownLoss=audio.manifest.diagnostics.unknownLoss
        override val truncated=audio.manifest.diagnostics.gapDetailsTruncated || gapDetailsOmitted(audio.manifest.diagnostics.rejectedPackets,gaps)
        override fun current() {
            if(PlaybackRuntime.hostStore()!==store)throw PlaybackUnavailable("Native host read access changed")
            // Permit captures the worker-opened reader generation. No disk/crypto/IO-held lock.
            guard.permit.requireCurrent()
        }
        override fun resume():Long {current();return hostPositions().read(hostRef,guard).also {current()}}
        override fun save(position:Long) {current();hostPositions().save(hostRef,guard,position);current()}
        override fun close(){try {guard.close()} finally {PlaybackRuntime.hostSources.remove(registration)}}
    }
    private var lastSavedAt=0L
    private var lastSavedKey:String?=null
    private var lastSavedPosition=-1L
    private fun saveChanged(source:PreparedSource,position:Long,force:Boolean=false) {
        val bounded=position.coerceIn(0,source.durationMs)
        if(lastSavedKey==source.persistenceKey && lastSavedPosition==bounded)return
        val now=android.os.SystemClock.elapsedRealtime()
        if(force || lastSavedKey!=source.persistenceKey || now-lastSavedAt>=5000) {
            lastSavedAt=now;lastSavedKey=source.persistenceKey;lastSavedPosition=bounded
            worker.execute {runCatching {source.save(bounded)}}
        }
    }
    private fun retire(source:PreparedSource?) {if(source!=null)worker.execute {runCatching {source.close()}}}
    private fun failActive(message:String) {
        val source=active;active=null;main.removeCallbacks(tick)
        controller?.stop();controller?.clearMediaItems();retire(source)
        mutable.value=mutable.value.copy(phase=PlaybackPhase.FAILED,error=message)
    }
    private fun updatePosition() {
        main.removeCallbacks(tick)
        val c=controller ?: return;val source=active ?: return
        try {source.current()} catch(_:Exception) {
            failActive(if(source.hostRef!=null)"Native host read access or downloaded source is no longer available" else "Recording is no longer retained on this phone");return
        }
        val phase=when {
            c.playerError!=null -> PlaybackPhase.FAILED
            c.playbackState==Player.STATE_ENDED -> PlaybackPhase.ENDED
            c.isPlaying -> PlaybackPhase.PLAYING
            c.playbackState==Player.STATE_BUFFERING && c.playWhenReady -> PlaybackPhase.PREPARING
            else -> PlaybackPhase.PAUSED
        }
        val position=c.currentPosition.coerceAtLeast(0)
        mutable.value=mutable.value.copy(phase=phase,positionMs=position)
        saveChanged(source,position,phase in setOf(PlaybackPhase.PAUSED,PlaybackPhase.ENDED,PlaybackPhase.FAILED))
        if(c.isPlaying || c.playWhenReady && c.playbackState==Player.STATE_BUFFERING)main.postDelayed(tick,250)
    }
    private val tick=Runnable {updatePosition()}
    private val listener=object:Player.Listener {
        override fun onEvents(player:Player,events:Player.Events)=updatePosition()
        override fun onPlayerError(error:PlaybackException) {
            val source=active ?: return
            main.removeCallbacks(tick)
            if(source.hostRef!=null)try {source.current()} catch(_:Exception) {
                failActive("Native host read access or downloaded source is no longer available");return
            }
            mutable.value=mutable.value.copy(phase=PlaybackPhase.FAILED,error=if(source.hostRef!=null)
                "Downloaded host audio playback failed; check read access and cache integrity" else "Saved audio playback failed; retained source is preserved")
            saveChanged(source,mutable.value.positionMs,true)
        }
    }
    private fun withController(request:Long,ready:(MediaController)->Unit) {
        controller?.takeIf {it.isConnected}?.let {if(request==epoch.get())ready(it);return}
        val stale=controller;controller=null
        if(stale!=null) {controllerFuture=null;runCatching {stale.release()}}
        val token=SessionToken(context,ComponentName(context,PlaybackService::class.java))
        val future=controllerFuture ?: MediaController.Builder(context,token)
            .setListener(object:MediaController.Listener {
                override fun onDisconnected(disconnected:MediaController) {
                    if(controller!==disconnected)return
                    main.removeCallbacks(tick)
                    active?.let {saveChanged(it,mutable.value.positionMs,true)}
                    val previous=active;controller=null;controllerFuture=null;active=null;retire(previous)
                    epoch.incrementAndGet();runCatching {disconnected.release()}
                    mutable.value=mutable.value.copy(phase=PlaybackPhase.PAUSED,error="Playback service stopped. Play reconnects to saved audio.")
                }
            }).buildAsync().also {controllerFuture=it}
        future.addListener({
            try {
                val c=future.get()
                if(controllerFuture!==future) {c.release();return@addListener}
                check(c.isConnected) {"Playback session disconnected"}
                if(controller==null) {controller=c;c.addListener(listener)}
                if(request==epoch.get())ready(c)
            } catch(_:Exception) {
                if(controllerFuture===future)controllerFuture=null
                if(request==epoch.get())mutable.value=mutable.value.copy(phase=PlaybackPhase.FAILED,error="Audio playback service is unavailable. Play retries the connection.")
            }
        },{main.post(it)})
    }
    private fun requestPlay(id:String,isHost:Boolean,positionMs:Long?,matches:(PreparedSource)->Boolean,prepare:()->PreparedSource) {
        requestedId=id;requestedHost=isHost;val request=epoch.incrementAndGet()
        main.post {
            if(request!=epoch.get())return@post
            val existing=active;val connected=controller?.takeIf {it.isConnected}
            if(existing!=null && matches(existing) && connected!=null && connected.playerError==null && connected.mediaItemCount>0 && connected.currentMediaItem?.mediaId==existing.id) {
                try {existing.current();if(positionMs!=null)connected.seekTo(positionMs.coerceIn(0,existing.durationMs));connected.play();updatePosition();return@post}
                catch(_:Exception) { /* Reopen current authorized source below. */ }
            }
            existing?.let {saveChanged(it,connected?.currentPosition ?: mutable.value.positionMs,true)}
            active=null;connected?.pause();connected?.clearMediaItems();retire(existing)
            mutable.value=PlaybackSnapshot(id,PlaybackPhase.PREPARING)
            worker.execute(work@{
                if(request!=epoch.get())return@work
                var prepared:PreparedSource?=null
                try {
                    val source=prepare();prepared=source;source.current()
                    val start=(positionMs ?: source.resume()).coerceIn(0,source.durationMs)
                    main.post(deliver@{
                        if(request!=epoch.get()) {retire(source);return@deliver}
                        try {source.current()} catch(_:Exception) {retire(source);mutable.value=PlaybackSnapshot(id,PlaybackPhase.FAILED,error=if(isHost)"Native host read access or downloaded source is unavailable" else "Recording is no longer retained on this phone");return@deliver}
                        active=source;mutable.value=source.snapshot(PlaybackPhase.PREPARING,start)
                        withController(request) {c ->
                            try {source.current()} catch(_:Exception) {failActive(if(isHost)"Native host read access or downloaded source is unavailable" else "Recording is no longer retained on this phone");return@withController}
                            val item=MediaItem.Builder().setMediaId(id).setUri(source.uri).setMimeType("audio/wav")
                                .setMediaMetadata(MediaMetadata.Builder().setTitle(if(isHost)"Downloaded recording from your Mac" else "Beeholder recording").build()).build()
                            c.setMediaItem(item,start);c.prepare();c.play()
                        }
                    })
                } catch(_:Exception) {
                    prepared?.let {runCatching {it.close()}}
                    main.post {if(request==epoch.get())mutable.value=PlaybackSnapshot(id,PlaybackPhase.FAILED,error=if(isHost)
                        "Downloaded host audio is unavailable under current read access" else "Saved audio could not be prepared; retained source is preserved")}
                }
            })
        }
    }
    fun play(id:String,positionMs:Long?=null)=requestPlay(id,false,positionMs,{it is LocalSource && it.id==id},{LocalSource(cache.prepare(id))})
    fun playHost(audio:HostAudioReady,presentationId:String="host-"+audio.manifest.source.recordingId,positionMs:Long?=null) {
        require(presentationId.isNotBlank() && presentationId.length<=256)
        requestPlay(presentationId,true,positionMs,{it is HostSource && it.id==presentationId && it.audio==audio && it.store===PlaybackRuntime.hostStore()},{
            val store=PlaybackRuntime.hostStore() ?: throw PlaybackUnavailable("Native host store is not attached")
            require(store.ready(audio.manifest.source)==audio) {"Downloaded host source changed"}
            val guard=store.openReader(audio.manifest.source)
            var registered:String?=null
            try {
                guard.readAt(0,EMPTY,0,0)
                val registration=PlaybackRuntime.hostSources.register(store,audio);registered=registration
                HostSource(store,audio,presentationId,guard,registration)
            } catch(error:Exception) {guard.close();registered?.let {PlaybackRuntime.hostSources.remove(it)};throw error}
        })
    }
    internal fun hostStoreChanged(replaced:Boolean) {
        if(replaced && requestedHost)epoch.incrementAndGet()
        main.post {
            val source=active
            if(source?.hostRef!=null)try {source.current()} catch(_:Exception) {failActive("Native host read access or downloaded source is no longer available")}
            else if(replaced && requestedHost && source==null && state.value.phase==PlaybackPhase.PREPARING)
                mutable.value=state.value.copy(phase=PlaybackPhase.FAILED,error="Native host read access changed")
        }
    }
    fun pause() {
        epoch.incrementAndGet();main.post {
            controller?.pause();updatePosition()
            if(state.value.phase==PlaybackPhase.PREPARING)mutable.value=state.value.copy(phase=PlaybackPhase.PAUSED)
            active?.let {saveChanged(it,controller?.currentPosition ?: state.value.positionMs,true)}
            main.removeCallbacks(tick)
        }
    }
    fun seek(positionMs:Long) {main.post {
        if(active!=null && controller?.isConnected==true) {
            if(!currentPlaybackPermitted()) {failActive("Recording source is no longer available");return@post}
            controller?.seekTo(positionMs.coerceIn(0,state.value.durationMs));updatePosition()
        }
    }}
    fun stop() {
        requestedId=null;requestedHost=false;epoch.incrementAndGet();main.post {
            active?.let {saveChanged(it,controller?.currentPosition ?: state.value.positionMs,true)}
            val previous=controller;val source=active
            controller=null;controllerFuture=null;active=null;main.removeCallbacks(tick);retire(source)
            previous?.run {stop();clearMediaItems();release()};mutable.value=PlaybackSnapshot()
            context.stopService(android.content.Intent(context,PlaybackService::class.java))
        }
    }
    fun invalidate(id:String) {
        // Host IDs are presentation-only; this method retains its local raw-store contract.
        if(!requestedHost && (requestedId==id || state.value.id==id))stop()
        worker.execute {cache.invalidate(id)}
    }
    fun resumePosition(id:String):Long=cache.position(id)
    fun failure(id:String):PlaybackFailureDiagnostic?=cache.failure(id)
    companion object {private val EMPTY=ByteArray(0)}
}
