package io.github.pablocollantes.releasethebee.service

import io.github.pablocollantes.releasethebee.wake.WakeGate
import io.github.pablocollantes.releasethebee.wake.WakePipeline
import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.bluetooth.BluetoothAdapter
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Handler
import android.os.Binder
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import io.github.pablocollantes.releasethebee.BuildConfig
import io.github.pablocollantes.releasethebee.R
import io.github.pablocollantes.releasethebee.rtb.RtbKey
import io.github.pablocollantes.releasethebee.rtb.RtbProtocol
import io.github.pablocollantes.releasethebee.rtb.RtbLink
import io.github.pablocollantes.releasethebee.rtb.hexToBytes
import io.github.pablocollantes.releasethebee.sink.AudioFrame
import io.github.pablocollantes.releasethebee.sink.AudioSink
import io.github.pablocollantes.releasethebee.sink.SessionInfo
import io.github.pablocollantes.releasethebee.sink.DurableSink
import io.github.pablocollantes.releasethebee.sink.OrderedAudioSink
import io.github.pablocollantes.releasethebee.sink.DiskOutbox
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import org.json.JSONObject
import com.lukesteuber.beeholder.collector.CollectorControl
import com.lukesteuber.beeholder.collector.CollectorEvents
import com.lukesteuber.beeholder.collector.CollectorEvent
import com.lukesteuber.beeholder.collector.LegacyDeletion
import com.lukesteuber.beeholder.collector.ReceiverConfiguration
import com.lukesteuber.beeholder.collector.ConnectExperimentConsent
import com.lukesteuber.beeholder.collector.ShortNoteGate
import io.github.pablocollantes.releasethebee.store.SecretStore
import io.github.pablocollantes.releasethebee.store.Settings
import java.util.concurrent.atomic.AtomicLong

/**
 * Foreground service (type connectedDevice) that owns the RTB link and the audio sinks,
 * so streaming continues with the screen off and no UI open. START_STICKY plus
 * [BootReceiver] bring it back after the process is killed, a reboot, or an app update.
 * [Recorder] decides what each stretch of audio is (summary or command) from the RTB's
 * button; this service carries out what it asks for.
 */
class RtbService : Service(), RtbLink.Listener {

    private val main = Handler(Looper.getMainLooper())
    private val commandIo=ControlIo()
    private var destroyed=false
    @Volatile private var resourcesClosing=false
    private val captureIntent=AtomicLong()
    private data class PreparedStorage(val key:RtbKey,val queue:DiskOutbox,val destination:ReceiverConfiguration.Destination)
    private class MissingDeviceKey:java.io.IOException("Device key is not enrolled")
    private val preparation=AsyncPreparation<PreparedStorage>(AndroidOutbox::executePreparation,{main.post(it)})
    private lateinit var settings: Settings
    private lateinit var wakeLock: PowerManager.WakeLock
    private lateinit var haptics: Haptics

    @Volatile private var link: RtbLink? = null
    @Volatile private var recorder: Recorder? = null
    @Volatile private var sinks: List<AudioSink> = emptyList()
    @Volatile private var key: RtbKey? = null
    /** The RTB's deviceId, for the receiver's hello. Null until a ctrKey-only key has bound. */
    @Volatile private var deviceIdHex: String? = null
    private var frames = 0L
    private var lastNotified = 0L
    private val evidence = CollectorEvidence()
    private var wakePipeline:WakePipeline?=null
    private var armGeneration=-1L
    private var lastDiagnostics=JSONObject()
    private val experimentConsent=ConnectExperimentConsent(BuildConfig.DEBUG)
    /** Actual current-link mode, separate from one-shot pending local selection. */
    private var mutedInitializationExperiment=false
    private val wake:WakeGate=WakeGate(object:WakeGate.Output {
        override fun start(session:SessionInfo) {check(durable?.storageState=="ready") {"storage_unavailable"};recorderOut.sessionStart(session)}
        override fun audio(frame:AudioFrame) {check(durable?.storageState=="ready") {"storage_unavailable"};recorderOut.audio(frame)}
        override fun end(session:SessionInfo,reason:String,discard:Boolean)=recorderOut.sessionEnd(session,reason,discard)
        override fun feedback(start:Boolean) {main.post {if(start)haptics.commandStart() else haptics.commandEnd()}}
        override fun changed() { main.post {publishWake();checkCommands()} }
    })
    private val statusTick=object:Runnable {
        override fun run() {
            val before=wake.state
            wake.tick()
            if(before!="unavailable" && wake.state=="unavailable" && settings.wakeOnly) {wakePipeline?.fail(wake.reason ?: "audio_stale");link?.setWakeListening(false);link?.setRecording(false)}
            publishWake();link?.requestDiagnostics();main.postDelayed(this,1000)
        }
    }
    private fun publishWake() {
        val snapshot=wake.snapshot()
        val queue=durable?.queueSnapshot
        AppStatus.update {it.copy(wakeState=snapshot.getString("state"),wakeMode=snapshot.getString("mode"),wakeReason=snapshot.optString("reason").takeUnless {v->v=="null"},
            diagnostics=JSONObject(lastDiagnostics.toString()).put("build",BuildConfig.VERSION_NAME).put("capture",evidence.capture())
                .put("wake",snapshot).put("service_running",it.serviceRunning).put("link_generation",evidence.generation)
                .put("storage_state",if(preparation.pending)"preparing" else if(ordered?.failed==true)"error" else durable?.storageState ?: "unavailable")
                .put("queued_sessions",cachedQueuedSessions()).put("queued_bytes",cachedQueuedBytes())
                .put("pending_sink_operations",ordered?.pendingOperations ?: 0)
                .put("recovery_pending_sessions",queue?.recoveryPending ?: 0).put("recovery_failed_sessions",queue?.recoveryFailed ?: 0)
                .put("muted_initialization_experiment",mutedInitializationExperiment).toString())}
    }
    private fun disarmWake(discard:Boolean=false) {wakePipeline?.disarm(discard);link?.setWakeListening(false)}
    private fun cancelWake() {wakePipeline?.cancel();link?.setWakeListening(false);link?.setRecording(false)}
    private fun armWake():Boolean {
        // The evaluated model failed its quality gate. No wake activation ships.
        wake.unavailable("quality_gate")
        return false
    }
    private fun manualRecord():Boolean {
        if(AppStatus.snapshot.link !in setOf(RtbLink.State.MUTED,RtbLink.State.PAUSED) || !storageReady() || recorder?.startPending==true)return false
        disarmWake();wake.manual();settings.wakeOnly=false;settings.paused=false
        captureIntent.incrementAndGet()
        link?.setPaused(false);link?.setRecording(true);return true
    }

    private fun muteRecording() {
        captureIntent.incrementAndGet()
        recorder?.cancelPendingStart()
        disarmWake()
        link?.setRecording(false)
    }

    private fun toggleLocalShortNote() {
        val snapshot=AppStatus.snapshot
        val recording=recorder ?: return
        val pendingWrite=lastDiagnostics.optBoolean("state_write_pending",true)
        if(link==null || !ShortNoteGate.accepts(snapshot.serviceRunning,storageReady(),
                preparation.pending,pendingCommands.isNotEmpty() || admittingCommands.isNotEmpty() || pendingWrite,settings.wakeOnly,
                mutedInitializationExperiment,
                snapshot.link==RtbLink.State.MUTED && evidence.capture()=="muted",
                snapshot.link==RtbLink.State.STREAMING,recording.commandOpen)) {
            AppStatus.log("Short note unavailable while Bee is busy or capture is unconfirmed")
            return
        }
        recording.toggleShortNote()
    }

    @Volatile private var durable: DurableSink? = null
    @Volatile private var ordered: OrderedAudioSink? = null
    @Volatile private var outbox: DiskOutbox? = null
    private val pendingCommands = linkedMapOf<String, Triple<String,Long,Long>>()
    private val admittedCommands=mutableSetOf<String>()
    private val admittingCommands=mutableSetOf<String>()
    private val finishingCommands=mutableSetOf<String>()
    private val commandGenerations=mutableMapOf<String,Long>()
    private val connections=LinkLifecycle<RtbLink>(
        post={main.post(it)},later={delay,task -> main.postDelayed(task,delay)},
        create={epoch ->makeLink(epoch)},start={it.setPaused(false);it.start()},
        stop={owned,done ->owned.stop(done)},release={owned,done ->owned.release(done)},
        finalizeStream={reason ->finalizeRecorder(reason)},
        activeChanged={current ->
            link=current
            if(current==null) {
                evidence.state("waiting")
                AppStatus.update {it.copy(link=RtbLink.State.WAITING,captureState="unknown",linkDetail="Disconnecting Bee; closure unconfirmed")}
                if(wakeLock.isHeld)wakeLock.release()
            }
        },problem={reason ->connectionProblem(reason)},
        awaitFinalized={done ->ordered?.awaitFinalized(done) ?: done(true)},
    )
    private val captureProbe = object : Runnable {
        override fun run() {
            link?.requestCaptureState()
            checkCommands()
            main.postDelayed(this,10_000)
        }
    }

    inner class LocalBinder : Binder(), CollectorControl {
        override fun status() = AppStatus.snapshot
        override fun observe(listener: (AppStatus.Snapshot) -> Unit): AutoCloseable {
            val update = { listener(AppStatus.snapshot) }
            AppStatus.addListener(update)
            main.post(update)
            return AutoCloseable { AppStatus.removeListener(update) }
        }
        override fun connect() { main.post { startFromLocal(false) } }
        override fun connectMutedInitializationExperiment() { main.post {
            if(!BuildConfig.DEBUG || AppStatus.snapshot.serviceRunning || preparation.pending)return@post
            startFromLocal(true)
        } }
        override fun disconnect() { main.post { send(this@RtbService, ACTION_STOP) } }
        override fun record() = submitLocal("record")
        override fun mute() = submitLocal("mute")
        override fun toggleShortNote() { main.post {toggleLocalShortNote()} }
        override fun retryDelivery() {
            if(resourcesClosing)return
            val sink=durable ?: return
            commandIo.execute {
            val conflicts=sink.conflicts()
            for(index in 0 until conflicts.length()) {
                val conflict=conflicts.getJSONObject(index)
                sink.retryDelivery(JSONObject().put("id",java.util.UUID.randomUUID().toString())
                    .put("session_id",conflict.getString("session_id")).put("conflict_id",conflict.getString("conflict_id")))
            }
        } }
    }
    private val binder = LocalBinder()
    private fun startFromLocal(experiment:Boolean) {
        if(AppStatus.snapshot.serviceRunning || preparation.pending)return
        settings.serviceEnabled=true
        val ticket=experimentConsent.localRequest(experiment)
        startForegroundService(Intent(this,RtbService::class.java).setAction(ACTION_START)
            .putExtra(EXTRA_LOCAL_CONNECT_TICKET,ticket))
    }
    override fun onBind(intent: Intent?): IBinder = binder
    private fun submitLocal(action: String): String {
        val id = java.util.UUID.randomUUID().toString()
        main.post { command(JSONObject().put("id", id).put("action", action)) }
        return id
    }

    override fun onCreate() {
        super.onCreate()
        AppStatus.update {AppStatus.Snapshot()}
        settings = Settings(this)
        // A persisted mode is a preference, never authority to restart listening.
        settings.wakeOnly = false
        wake.restoreMode(false)
        wakePipeline=WakePipeline(this,wake) {ok,ticket -> main.post {
            if(wakePipeline?.isCurrent(ticket)!=true)return@post
            if(ok && wake.accepting && armGeneration==evidence.generation) {link?.setWakeListening(true);link?.setPaused(false);link?.setRecording(true)}
            else if(!ok && wake.state=="unavailable")link?.setRecording(false)
        }}
        main.postDelayed(statusTick,1000)
        haptics = Haptics(this)
        wakeLock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "ReleaseTheBee:stream")
            .apply { setReferenceCounted(false) }
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, "Beeholder connection", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Shown while Beeholder keeps your Bee connected"
            },
        )
        registerReceiver(bluetoothReceiver, IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED), RECEIVER_NOT_EXPORTED)
        main.postDelayed(captureProbe,10_000)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Framework sticky restoration cannot adopt the predecessor/release's enabled flag.
        if(intent==null && !OwnedCollectorStartup.mayResume(settings.ownedCollectorOptIn,settings.serviceEnabled,hasPermissions(this))) {
            experimentConsent.ordinaryConnect()
            stopSelf();return START_NOT_STICKY
        }
        if(intent?.action in setOf(ACTION_ARM_WAKE,ACTION_DISARM_WAKE,ACTION_RECORD,ACTION_MUTE,ACTION_CANCEL_WAKE,ACTION_RECONNECT) && !AppStatus.snapshot.serviceRunning) {
            experimentConsent.ordinaryConnect()
            stopSelf();return START_NOT_STICKY
        }
        when (intent?.action) {
            ACTION_ARM_WAKE -> {if(!armWake())wake.unavailable("quality_gate");return START_STICKY}
            ACTION_DISARM_WAKE -> {muteRecording();return START_STICKY}
            ACTION_RECORD -> {if(durable?.storageState=="ready")manualRecord();return START_STICKY}
            ACTION_MUTE -> {muteRecording();return START_STICKY}
            ACTION_CANCEL_WAKE -> {cancelWake();return START_STICKY}
            ACTION_RECONNECT -> {
                experimentConsent.ordinaryConnect()
                disarmWake()
                shutdown {begin()}
                return START_STICKY
            }
            ACTION_STOP -> {
                experimentConsent.ordinaryConnect()
                disarmWake()
                settings.serviceEnabled = false
                shutdown {
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                }
                return START_NOT_STICKY
            }
            ACTION_PAUSE, ACTION_RESUME -> {
                val pause = intent.action == ACTION_PAUSE
                settings.paused = pause
                if(pause) {captureIntent.incrementAndGet();recorder?.cancelPendingStart();disarmWake()}
                link?.setPaused(pause)
                if (link != null) return START_STICKY
            }
            ACTION_WARM_MUTE -> {
                link?.setWarmMute(settings.warmMute)
                if (link != null || AppStatus.snapshot.serviceRunning) return START_STICKY
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_RELOAD -> if (AppStatus.snapshot.serviceRunning) {
                experimentConsent.ordinaryConnect()
                shutdown { begin() }
                return START_STICKY
            }
            ACTION_DISCARD -> {
                val id = intent.getStringExtra(EXTRA_ID)
                if(id!=null && id==wake.activeSession)cancelWake()
                else if (id != null && recorder?.discard(id) != true) AppStatus.log("delete: ${id.take(8)} wasn't recording anymore")
                if (link != null || AppStatus.snapshot.serviceRunning) return START_STICKY
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_TEST -> {
                val l = link
                if (l == null) {
                    AppStatus.log("test not sent: the RTB isn't connected")
                    if (AppStatus.snapshot.serviceRunning) return START_STICKY
                    stopSelf()
                    return START_NOT_STICKY
                }
                val v = intent.getIntExtra(EXTRA_VALUE, 0)
                when (intent.getStringExtra(EXTRA_TEST)) {
                    TEST_BLINK -> l.blink(settings.blinkMs.toLong(), v)
                    TEST_RECORD -> if(v != 0)manualRecord() else muteRecording()
                    TEST_SLEEP -> l.sleep(v)
                }
                return START_STICKY
            }
            ACTION_DEBUG_SEND -> {
                val bytes = intent.getStringExtra(EXTRA_HEX)?.let { runCatching { it.hexToBytes() }.getOrNull() }
                if (bytes == null) AppStatus.log("debug: pass the request as an even-length hex string")
                else link?.debugSend(bytes) ?: AppStatus.log("debug: no RTB link")
                return START_STICKY
            }
        }
        // ACTION_START, or a sticky restart (null intent).
        if(!AppStatus.snapshot.serviceRunning && !preparation.pending) {
            val ticket=intent?.getLongExtra(EXTRA_LOCAL_CONNECT_TICKET,-1L) ?: -1L
            if(intent?.action==ACTION_START && ticket>=0) {
                if(!experimentConsent.acceptLocalStart(ticket)) {stopSelf(startId);return START_NOT_STICKY}
            } else experimentConsent.ordinaryConnect()
        } else {
            experimentConsent.discardLocalStart(intent?.getLongExtra(EXTRA_LOCAL_CONNECT_TICKET,-1L) ?: -1L)
        }
        if (!goForeground()) {
            experimentConsent.ordinaryConnect()
            stopSelf()
            return START_NOT_STICKY
        }
        if (link == null) {if(sinks.isEmpty())begin() else connectBle()}
        else link?.setPaused(settings.paused)
        return START_STICKY
    }

    override fun onDestroy() {
        destroyed=true
        captureIntent.incrementAndGet()
        experimentConsent.ordinaryConnect()
        recorder?.cancelPendingStart()
        preparation.destroy()
        main.removeCallbacks(captureProbe)
        main.removeCallbacks(statusTick)
        wakePipeline?.close();wakePipeline=null
        unregisterReceiver(bluetoothReceiver)
        connections.destroy {outcome ->
            if(outcome==LinkLifecycle.Outcome.FAILED)connectionProblem("closure_unconfirmed")
            closeResources {
                if(outcome==LinkLifecycle.Outcome.CLOSED)markDisconnected()
                val closed=connections.ownedLinks()==0
                if(closed)AndroidOutbox.releaseCollector(this)
                CollectorEvents.publish(CollectorEvent.InstanceRetired(closed))
                commandIo.shutdown()
            }
        }
        super.onDestroy()
    }

    // ------------------------------------------------------------------ lifecycle

    private fun goForeground(): Boolean = try {
        startForeground(NOTIFICATION_ID, buildNotification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        true
    } catch (e: Exception) {
        AppStatus.log("can't run in the background: ${e.message}")
        false
    }

    private fun begin() {
        if(preparation.pending)return
        if(!hasPermissions(this)) {preparationFailed("Bluetooth permission is not granted");return}
        AppStatus.update {it.copy(serviceRunning=true,link=RtbLink.State.WAITING,captureState="unknown",
            linkDetail="Preparing encrypted phone storage; Bee has not connected",sinks=mapOf("network" to "preparing phone storage"))}
        preparation.startGuarded(prepare={claim ->
            val app=applicationContext
            val root=AndroidOutbox.canonicalRoot(app)
            check(claim {AndroidOutbox.claimCollector(root,this)}) {"Startup cancelled"}
            val deviceKey=SecretStore(app).rtbKey ?: throw MissingDeviceKey()
            val destination=ReceiverConfiguration.read(app)
            PreparedStorage(deviceKey,AndroidOutbox.prepareCollector(app),destination)
        },ready={prepared ->
            try {
                key=prepared.key;deviceIdHex=prepared.key.deviceIdHex
                sinks=buildSinks(prepared.queue,prepared.destination)
                sinks.forEach {it.open()}
                recorder=Recorder({settings.recorderConfig()},recorderOut)
                AppStatus.update {it.copy(serviceRunning=true)}
                connectBle()
            } catch(_:Exception) {preparationFailed("Encrypted phone storage is unavailable; recording has not started")}
        },failed={error ->
            preparationFailed(if(error is MissingDeviceKey)"Device key is not enrolled; import it in Settings"
                else "Encrypted phone storage is unavailable; recording has not started")
        })
        refreshNotification(force=true)
    }
    private fun preparationFailed(reason:String) {
        experimentConsent.ordinaryConnect()
        closeResources {if(connections.ownedLinks()==0)AndroidOutbox.releaseCollector(this)}
        AppStatus.update {it.copy(serviceRunning=false,link=RtbLink.State.FAILED,captureState="unknown",linkDetail=reason)}
        stopForeground(STOP_FOREGROUND_REMOVE);stopSelf()
    }

    private fun connectBle():Boolean=connections.connect()

    private fun makeLink(epoch:Long):RtbLink {
        val k=key ?: error("Collector key unavailable")
        settings.rtbRecording=false;settings.warmMute=false
        mutedInitializationExperiment=experimentConsent.consumeForNewLink()
        return RtbLink(this,k,settings.deviceAddress,settings.deviceAddressType,scopedListener(epoch),false,false,
            mutedInitializationExperiment=mutedInitializationExperiment)
    }

    /** Delivery and retirement share the coordinator monitor, including recorder finality. */
    private fun scopedListener(epoch:Long)=object:RtbLink.Listener {
        private fun deliver(callback:()->Unit) {connections.event(epoch,callback)}
        override fun onDiagnostics(snapshot:JSONObject)=deliver {lastDiagnostics=snapshot;publishWake()}
        override fun onHardwareMute()=deliver {disarmWake()}
        override fun onWakeInterrupted(reason:String)=deliver {wakePipeline?.fail(reason)}
        override fun onState(state:RtbLink.State,detail:String)=deliver {this@RtbService.onState(state,detail)}
        override fun onLog(line:String)=deliver {this@RtbService.onLog(line)}
        override fun onAddressConfirmed(address:String,addressType:Int)=deliver {this@RtbService.onAddressConfirmed(address,addressType)}
        override fun onDeviceBound(deviceId:ByteArray)=deliver {this@RtbService.onDeviceBound(deviceId)}
        override fun onStreamStart(deviceIdHex:String) {connections.streamStarted(epoch) {this@RtbService.onStreamStart(deviceIdHex)}}
        override fun onAudio(seq:Long,adts:ByteArray)=deliver {this@RtbService.onAudio(seq,adts)}
        override fun onStreamEnd(reason:String) {connections.streamEnded(epoch) {this@RtbService.onStreamEnd(reason)}}
        override fun onButton(b:RtbLink.Button)=deliver {this@RtbService.onButton(b)}
        override fun onReply(line:String)=deliver {this@RtbService.onReply(line)}
        override fun onRecordingChoice(on:Boolean)=deliver {this@RtbService.onRecordingChoice(on)}
        override fun onBattery(level:Int?,charging:Boolean?)=deliver {this@RtbService.onBattery(level,charging)}
        override fun onCaptureObserved(state:Int)=deliver {this@RtbService.onCaptureObserved(state)}
        override fun onCaptureSettled(state:Int)=deliver {this@RtbService.onCaptureSettled(state)}
        override fun onCaptureWriteUnconfirmed(target:Int,reason:String) {
            connections.postEvent(epoch) {this@RtbService.onCaptureWriteUnconfirmed(target,reason)}
        }
    }

    private fun supersedeLinkCommands() {
        pendingCommands.toMap().filterValues {it.first in setOf("connect","record","mute","arm_wake","disarm_wake")}
            .forEach {(id,pending) ->finishCommand(id,pending.first,"failed","superseded")}
    }
    private fun markDisconnected() {
        evidence.state("stopped")
        AppStatus.update {it.copy(link=RtbLink.State.STOPPED,captureState="unknown",linkDetail="Bee disconnected; microphone mute is not verified")}
    }
    private fun finalizeRecorder(reason:String) {
        if(wake.accepting)wakePipeline?.fail("not_connected")
        recorder?.streamEnded(reason)
    }
    private fun closeResources(then:()->Unit={}) {
        resourcesClosing=true
        val owned=ordered
        val complete:(Boolean)->Unit={ok ->commandIo.closeAfterQueued {main.post {
            if(!ok)connectionProblem("finalization_failed")
            if(ordered===owned) {sinks=emptyList();ordered=null;durable=null;outbox=null;recorder=null}
            if(wakeLock.isHeld)wakeLock.release()
            AppStatus.update {it.copy(serviceRunning=false,sinks=emptyMap())}
            then()
        }}}
        if(owned!=null)owned.closeWhenComplete(complete) else complete(true)
    }
    private fun connectionProblem(reason:String) {
        evidence.state("failed")
        AppStatus.update {it.copy(link=RtbLink.State.FAILED,captureState="unknown",linkDetail="Connection closure or setup needs attention")}
        pendingCommands.toMap().filterValues {it.first=="connect"}
            .forEach {(id,pending) ->finishCommand(id,pending.first,"failed",if(reason=="finalization_failed")"storage_unavailable" else "hardware_unknown")}
    }

    /** Native Stop/reload cannot leave a queued Connect continuation behind. */
    private fun shutdown(then:()->Unit) {
        captureIntent.incrementAndGet()
        preparation.cancel()
        recorder?.cancelPendingStart()
        disarmWake()
        supersedeLinkCommands()
        connections.disconnect(requireCurrent=true) {outcome ->
            if(outcome!=LinkLifecycle.Outcome.SUPERSEDED) {
                if(outcome==LinkLifecycle.Outcome.CLOSED)markDisconnected()
                else connectionProblem("closure_unconfirmed")
                closeResources {
                    if(outcome==LinkLifecycle.Outcome.CLOSED)then()
                    else {stopForeground(STOP_FOREGROUND_REMOVE);stopSelf()}
                }
            }
        }
    }

    private fun buildSinks(queue:DiskOutbox,destination:ReceiverConfiguration.Destination):List<AudioSink> {
        commandIo.resume();resourcesClosing=false
        outbox=queue
        val target=destination.url.takeIf {settings.sinkKind==Settings.SinkKind.WEBSOCKET && it.isNotBlank()}
        if(target!=null)require(DurableSink.validUrl(target) && !destination.credential.isNullOrBlank())
        val sink=DurableSink(target,destination.credential,queue,
            status={ telemetry() },onStatus=sinkStatus("network"),
            onEntry={ entry -> main.post {
                if(entry.status=="deleted") {
                    if(entry.id==wake.activeSession)cancelWake() else recorder?.discard(entry.id)
                    LegacyDeletion.apply(this,entry.id)
                }
                CollectorEvents.publish(CollectorEvent.EntryChanged(entry))
            } },
            onCommand={ message -> main.post { command(message) } },
            onStorageFailure={ main.post {CollectorEvents.publish(CollectorEvent.StorageFailure);wakePipeline?.fail("storage_unavailable");muteRecording()} })
        durable=sink
        val proxy=OrderedAudioSink(sink,sink::requireFinalized,onFailure={main.post {
            CollectorEvents.publish(CollectorEvent.StorageFailure);muteRecording()
        }},afterEnd={s,reason,discard ->CollectorEvents.publish(CollectorEvent.Finalized(s,reason,discard))})
        ordered=proxy
        return listOf(proxy)
    }

    private fun storageReady()=durable?.storageState=="ready" && ordered?.failed!=true
    private fun cachedQueuedBytes()=(durable?.queueSnapshot?.bytes ?: 0)+(ordered?.pendingAudioBytes ?: 0)
    private fun cachedQueuedSessions()=maxOf(durable?.queueSnapshot?.sessions ?: 0,if((ordered?.pendingOperations ?: 0)>0)1 else 0)

    private fun telemetry():JSONObject {
        val sink=durable
        val capture=evidence.capture()
        if(AppStatus.snapshot.captureState!=capture) AppStatus.update {it.copy(captureState=capture)}
        return evidence.message(if(ordered?.failed==true)"error" else sink?.storageState ?: "error",cachedQueuedBytes(),
            cachedQueuedSessions(),sink?.deliveryState ?: "waiting",sink?.acknowledgedBytes ?: 0,
            AppStatus.snapshot.live.lastOrNull(),sink?.ownerDeleteRequiredCount() ?: 0,
            sink?.parkedSessions() ?: 0,sink?.conflicts() ?: org.json.JSONArray(),sink?.deliveryError)
            .put("wake_control","local_gate_v1").put("wake",wake.snapshot())
    }

    private fun command(message:JSONObject) {
        val id=message.optString("id")
        val action=message.optString("action")
        if(destroyed || resourcesClosing || !id.matches(Regex("[A-Za-z0-9_-]{1,64}")) || action !in setOf("connect","stop","record","mute","arm_wake","disarm_wake"))return
        val queue=outbox ?: return
        if(pendingCommands.containsKey(id)) {
            if(pendingCommands[id]?.first!=action)return
            if(id in admittedCommands)durable?.sendControl(receipt(id,action,"requested",null))
            return
        }
        if(!admittingCommands.add(id))return
        val generation=evidence.generation
        val captureTicket=captureIntent.get()
        val requestedAt=android.os.SystemClock.elapsedRealtime()
        val settledAfter=evidence.settledCheckpoint()
        val admission=CommandAdmission(action,generation,captureTicket,requestedAt)
        // A new safety command never waits for a disk-held queue monitor. Known IDs
        // must first validate their saved action/terminal receipt, with no replay effect.
        val earlyMute=CommandAdmission.earlySafetyMute(action,queue.isKnownCommand(id))
        if(earlyMute) {muteRecording();link?.requestCaptureState()}
        commandIo.execute {
            val read=runCatching {queue.command(id)}
            main.post {
                admittingCommands.remove(id)
                val rejected=admission.rejection(evidence.generation,captureIntent.get(),android.os.SystemClock.elapsedRealtime(),
                    outbox===queue,!destroyed && !resourcesClosing)
                if(rejected!=null) {
                    if(!destroyed && !resourcesClosing && outbox===queue)publishReceipt(id,action,"failed",rejected)
                    return@post
                }
                if(read.isFailure) {publishReceipt(id,action,"failed","storage_unavailable");return@post}
                val old=read.getOrNull()
                if(old!=null && old.optString("action")!=action)return@post
                if(old!=null && old.optString("state") in setOf("acknowledged","failed")) {durable?.sendControl(old);return@post}
                if(action=="arm_wake" && pendingCommands.values.any {it.first=="arm_wake"}) {publishReceipt(id,action,"failed","busy");return@post}
                if(action=="connect" && pendingCommands.values.any {it.first=="connect"}) {publishReceipt(id,action,"failed","busy");return@post}
                if(action=="record" && AppStatus.snapshot.link==RtbLink.State.STREAMING) {publishReceipt(id,action,"failed","busy");return@post}
                if(action in setOf("mute","disarm_wake"))pendingCommands.toMap().filterValues {it.first in setOf("record","arm_wake")}.forEach {(oldId,oldCommand) ->finishCommand(oldId,oldCommand.first,"failed","superseded")}
                if(pendingCommands.size>=16) {publishReceipt(id,action,"failed","busy");return@post}
                pendingCommands[id]=Triple(action,requestedAt,settledAfter)
                commandGenerations[id]=generation
                publishReceipt(id,action,"requested",null) {persisted ->
                    if(pendingCommands[id]?.first!=action || id in finishingCommands)return@publishReceipt
                    val rejectedAfterWrite=admission.rejection(evidence.generation,captureIntent.get(),android.os.SystemClock.elapsedRealtime(),
                        outbox===queue,!destroyed && !resourcesClosing)
                    if(rejectedAfterWrite!=null) {finishCommand(id,action,"failed",rejectedAfterWrite);return@publishReceipt}
                    if(!persisted && action in setOf("record","connect","arm_wake")) {finishCommand(id,action,"failed","storage_unavailable");return@publishReceipt}
                    admittedCommands+=id
                    performCommand(id,action,earlyMute)
                    checkCommands()
                }
            }
        }
    }

    private fun performCommand(id:String,action:String,earlyMute:Boolean) {
        when(action) {
            "record","mute","disarm_wake" -> {
                val l=link
                if(action=="mute" && mutedInitializationExperiment && l!=null && AppStatus.snapshot.link==RtbLink.State.HANDSHAKE) {
                    muteRecording()
                    finishCommand(id,action,"failed","hardware_unknown")
                    return
                }
                if(l==null || AppStatus.snapshot.link !in setOf(RtbLink.State.MUTED,RtbLink.State.STREAMING,RtbLink.State.PAUSED)) {
                    finishCommand(id,action,"failed","not_connected");return
                }
                if(action=="record" && !storageReady()) {finishCommand(id,action,"failed","storage_unavailable");return}
                if(action=="record") {if(!manualRecord()){finishCommand(id,action,"failed","busy");return}} else if(!earlyMute)muteRecording()
                l.requestCaptureState()
            }
            "arm_wake" -> {if(!armWake())finishCommand(id,action,"failed","quality_gate")}
            "connect" -> {
                if(evidence.capture()=="recording") {finishCommand(id,action,"failed","busy");return}
                experimentConsent.ordinaryConnect()
                if(!connectBle())finishCommand(id,action,"failed","hardware_unknown")
            }
            "stop" -> {
                experimentConsent.ordinaryConnect()
                recorder?.cancelPendingStart()
                disarmWake();supersedeLinkCommands()
                connections.disconnect {outcome ->
                    when(outcome) {
                        LinkLifecycle.Outcome.CLOSED -> {markDisconnected();finishCommand(id,action,"acknowledged","collector_stopped")}
                        LinkLifecycle.Outcome.FAILED -> {connectionProblem("closure_unconfirmed");finishCommand(id,action,"failed","hardware_unknown")}
                        LinkLifecycle.Outcome.SUPERSEDED -> finishCommand(id,action,"failed","superseded")
                    }
                }
            }
        }
        main.postDelayed({checkCommands()},20_000)
    }
    private fun receipt(id:String,action:String,state:String,reason:String?)=JSONObject()
        .put("type","command_receipt").put("version",2).put("id",id).put("action",action)
        .put("state",state).put("generation",evidence.generation).apply {if(reason!=null)put("reason",reason)}
    private fun publishReceipt(id:String,action:String,state:String,reason:String?,done:(Boolean)->Unit={}) {
        val queue=outbox
        if(queue==null || resourcesClosing || commandIo.isShutdown) {done(false);return}
        val r=receipt(id,action,state,reason)
        val generation=r.getLong("generation")
        val sink=durable
        commandIo.execute {
            val ok=runCatching {queue.saveCommand(id,r)}.isSuccess
            main.post {
                if(ok) {
                    CollectorEvents.publish(CollectorEvent.CommandReceipt(id,action,state,reason,generation))
                    sink?.sendControl(r)
                }
                done(ok)
            }
        }
    }
    private fun finishCommand(id:String,action:String,state:String,reason:String) {
        if(!finishingCommands.add(id))return
        publishReceipt(id,action,state,reason) {persisted ->
            finishingCommands.remove(id)
            if(persisted || action in setOf("mute","stop","disarm_wake") || state=="failed") {
                pendingCommands.remove(id);admittedCommands.remove(id);commandGenerations.remove(id)
                if(!persisted) {
                    val fallback=receipt(id,action,"failed",if(state=="failed")reason else "storage_unavailable")
                    CollectorEvents.publish(CollectorEvent.CommandReceipt(id,action,"failed",fallback.optString("reason"),fallback.getLong("generation")))
                    durable?.sendControl(fallback)
                }
            }
        }
    }
    private fun checkCommands() {
        val now=android.os.SystemClock.elapsedRealtime()
        pendingCommands.toMap().filterKeys {it in admittedCommands && it !in finishingCommands}.forEach { (id,value) ->
            val (action,at,settledAfter)=value
            if(action!="connect" && commandGenerations[id]!=evidence.generation)
                finishCommand(id,action,"failed","hardware_unknown")
            else if(action=="arm_wake" && wake.state=="listening" && armGeneration==evidence.generation && evidence.confirms("record",settledAfter))
                finishCommand(id,action,"acknowledged","wake_ready")
            else if(action=="disarm_wake" && !wake.accepting && evidence.confirms("mute",settledAfter))
                finishCommand(id,action,"acknowledged","wake_disarmed")
            else if(action=="arm_wake" && wake.state=="unavailable")finishCommand(id,action,"failed",wake.reason ?: "hardware_unknown")
            else if(evidence.confirms(action,settledAfter))
                finishCommand(id,action,"acknowledged","hardware_ack")
            else if(now-at>=20_000) {if(action=="arm_wake"){disarmWake();link?.setRecording(false)};finishCommand(id,action,"failed",if(action in setOf("disarm_wake","mute"))"hardware_unconfirmed" else "timeout")}
        }
    }

    private fun sinkStatus(name: String): (String) -> Unit = { status ->
        AppStatus.update { it.copy(sinks = it.sinks + (name to status)) }
        // Back in touch with the receiver: catch up on the pushes missed while away
        // (reminders' alarms depend on them).
        // Collector transport has no owner-library authority. The authenticated dashboard reads notes.
        if (!status.startsWith("recording")) AppStatus.log("$name: $status")
        refreshNotification(force = false)
    }

    // ------------------------------------------------------------------ RtbLink.Listener (link thread)

    override fun onState(state: RtbLink.State, detail: String) {
        if(state in setOf(RtbLink.State.WAITING,RtbLink.State.FAILED,RtbLink.State.STOPPED))recorder?.cancelPendingStart()
        evidence.state(state.name.lowercase())
        AppStatus.update { it.copy(link = state, linkDetail = detail,captureState=evidence.capture(),connectionGeneration=evidence.generation) }
        AppStatus.log("Bee link state: ${state.name.lowercase()}")
        if (state == RtbLink.State.STREAMING) {
            wakeLock.acquire(WAKELOCK_MS)
        } else if (wakeLock.isHeld) {
            wakeLock.release()
        }
        if (state == RtbLink.State.FAILED) settings.serviceEnabled = false
        refreshNotification(force = true)
    }

    override fun onCaptureObserved(state:Int) {
        evidence.observed(state)
        AppStatus.update {it.copy(captureState=evidence.capture())}
        main.post { checkCommands() }
    }

    override fun onCaptureSettled(state:Int) {
        evidence.settled(state)
        main.post {checkCommands()}
    }

    override fun onCaptureWriteUnconfirmed(target:Int,reason:String) {
        // Invoked on main through connections.postEvent, rechecking the epoch at
        // execution rather than leaking an older link's delayed failure forward.
        if(target==RtbProtocol.STATE_RECORDING)recorder?.cancelPendingStart()
        pendingCommands.toMap().filterValues { pending ->
            if(target==RtbProtocol.STATE_RECORDING)pending.first in setOf("record","arm_wake")
            else pending.first in setOf("mute","connect","disarm_wake")
        }.forEach {(id,pending) ->finishCommand(id,pending.first,"failed",reason)}
    }

    override fun onLog(line: String) { /* Raw BLE diagnostics are deliberately not retained. */ }

    override fun onAddressConfirmed(address: String, addressType: Int) {
        settings.deviceAddress = address
        settings.deviceAddressType = addressType
        AppStatus.log("Remembered the confirmed Bee pairing")
    }

    override fun onDeviceBound(deviceId: ByteArray) {
        val bound = (key as? RtbKey.CtrOnly)?.boundTo(deviceId) ?: return
        key = bound
        deviceIdHex = bound.deviceIdHex
        // Persist the binding, unless the user replaced the key in the meantime.
        val secrets = SecretStore(this)
        val stored = secrets.rtbKey
        if (stored != null && stored.sameKeyAs(bound)) secrets.rtbKey = bound
    }

    override fun onStreamStart(deviceIdHex: String) {
        this.deviceIdHex=deviceIdHex
        if(!settings.wakeOnly)recorder?.streamStarted(deviceIdHex)
    }

    override fun onAudio(seq: Long, adts: ByteArray) {
        evidence.observed(RtbProtocol.STATE_RECORDING)
        main.post { checkCommands() }
        val frame=AudioFrame(seq,System.currentTimeMillis(),adts)
        if(settings.wakeOnly)try {wakePipeline?.feed(frame)} finally {adts.fill(0)} else recorder?.audio(frame)
        if (++frames % 8 == 0L) {        // ~1/s
            AppStatus.update { it.copy(frames = frames,captureState=evidence.capture()) }
            if (frames % (8 * 60) == 0L) wakeLock.acquire(WAKELOCK_MS)   // extend while streaming
            refreshNotification(force = false)
        }
    }

    override fun onStreamEnd(reason: String) {
        finalizeRecorder(reason)
    }

    override fun onButton(b: RtbLink.Button) {
        if(!settings.wakeOnly)recorder?.button(b)
    }

    override fun onReply(line: String) {
        AppStatus.update { it.copy(reply = "Device reply received; inspect metadata diagnostics") }
    }

    override fun onRecordingChoice(on: Boolean) {
        if(!on)captureIntent.incrementAndGet()
        settings.rtbRecording = on
    }

    override fun onBattery(level: Int?, charging: Boolean?) {
        val was = AppStatus.snapshot
        AppStatus.update {
            it.copy(battery = level?.takeIf {v->v in 0..100} ?: it.battery, charging = charging ?: it.charging, batteryAt = System.currentTimeMillis())
        }
        if (level != null && level in 0..100 && level != was.battery) AppStatus.log("RTB battery $level%")
        if (charging != null && charging != was.charging) AppStatus.log(if (charging) "RTB charging" else "RTB not charging")
        refreshNotification(force = true)
    }

    // ------------------------------------------------------------------ Recorder.Output

    private val recorderOut = object : Recorder.Output {
        override fun sessionStart(s: SessionInfo) {
            sinks.forEach { it.sessionStart(s) }
            CollectorEvents.publish(CollectorEvent.Started(s))
            val inside = s.parentId?.let { " inside ${it.take(8)}" } ?: ""
            AppStatus.log("recording ${s.id.take(8)}: ${s.kind.wire}$inside, from ${s.trigger?.wire ?: "?"}")
            val live = if(settings.wakeOnly)listOfNotNull(wake.activeSession) else recorder?.live.orEmpty()
            if (s.parentId == null) {
                frames = 0
                AppStatus.update {
                    it.copy(sessionStartedAt = s.startedAtMs, frames = 0, commandOpen = s.kind == SessionInfo.Kind.COMMAND, live = live)
                }
            } else {
                AppStatus.update { it.copy(commandOpen = true, live = live) }
            }
            refreshNotification(force = true)
        }

        override fun audio(f: AudioFrame) = sinks.forEach { it.audio(f) }

        override fun sessionEnd(s: SessionInfo, reason: String, discard: Boolean) {
            sinks.forEach { it.sessionEnd(s, reason, discard) }
            if (discard) AppStatus.log("recording ${s.id.take(8)} ${if (reason == "deleted") "deleted while recording" else "not kept ($reason)"}; the receiver throws it away")
            val live = if(settings.wakeOnly)listOfNotNull(wake.activeSession) else recorder?.live.orEmpty()
            AppStatus.update {
                if (s.parentId == null) it.copy(sessionStartedAt = null, commandOpen = false, live = live)
                else it.copy(commandOpen = false, live = live)
            }
            refreshNotification(force = true)
        }

        override fun setRecording(on: Boolean, temporary: Boolean) {
            link?.setRecording(on, temporary)
        }

        override fun commandFeedback(start: Boolean, ledShows: Boolean) {
            if (settings.feedbackVibrate) if (start) haptics.commandStart() else haptics.commandEnd()
            if (!settings.feedbackBlink) return
            // At the start, always: it says "command, speak now" (from a muted RTB, after the
            // light has come on and the RTB has settled). At the end, only inside a summary:
            // otherwise the light going off already says it.
            val ms = settings.blinkMs.toLong()
            when {
                // A press that read as a hold ends its "command" before this fires: no blink then.
                start && ledShows -> main.postDelayed({ if (recorder?.commandOpen == true) link?.blink(ms, 1) }, BLINK_AFTER_UNMUTE_MS)
                start -> link?.blink(ms, 1)
                !ledShows -> link?.blink(ms, 2)
            }
        }

        override fun schedule(ms: Long, f: () -> Unit): () -> Unit {
            val r = Runnable(f)
            main.postDelayed(r, ms)
            return { main.removeCallbacks(r) }
        }

        override fun log(line: String) = AppStatus.log(line)
    }

    // ------------------------------------------------------------------ notification

    private fun refreshNotification(force: Boolean) {
        val now = System.currentTimeMillis()
        if (!force && now - lastNotified < 5_000) return
        lastNotified = now
        main.post {
            if (link != null || preparation.pending) getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, buildNotification())
        }
    }

    private fun buildNotification(): Notification {
        val st = AppStatus.snapshot
        val title = if(preparation.pending)"Preparing encrypted phone storage" else if(st.wakeMode=="wake_only") when(st.wakeState) {
            "listening" -> "Listening for hey geepers"
            "capturing" -> "Saving a request"
            "preparing" -> "Preparing wake listening"
            "unavailable" -> "Wake listening unavailable"
            else -> "Wake listening disarmed"
        } else if(st.link in setOf(RtbLink.State.MUTED,RtbLink.State.STREAMING,RtbLink.State.PAUSED) && st.captureState=="unknown") "Bee capture state unconfirmed" else when (st.link) {
            RtbLink.State.STREAMING -> if (st.commandOpen) "Recording a command" else "Streaming from your RTB"
            RtbLink.State.PAUSED -> "Paused: RTB connected, not recording"
            RtbLink.State.MUTED -> "Bee reports muted"
            RtbLink.State.FAILED -> "Needs attention"
            else -> "Keeping your RTB connected"
        }
        val text = buildString {
            if(preparation.pending)append("Bee has not connected; Disconnect cancels startup. ")
            st.sessionStartedAt?.let {
                val mins = (System.currentTimeMillis() - it) / 60_000
                append("${mins} min · ")
            }
            append(st.sinks["network"]?.let { "receiver $it" } ?: st.linkDetail)
            st.battery?.let { append(" · RTB $it%") }
            if (st.charging == true) append(", charging")
        }
        val open = PendingIntent.getActivity(
            this, 0, requireNotNull(packageManager.getLaunchIntentForPackage(packageName)), PendingIntent.FLAG_IMMUTABLE,
        )
        val toggle = if (settings.paused) ACTION_RESUME else ACTION_PAUSE
        return Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_rtb)
            .setContentTitle(title)
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
            .addAction(Notification.Action.Builder(null, if (settings.paused) "Resume" else "Pause", servicePending(toggle)).build())
            .addAction(Notification.Action.Builder(null, "Stop", servicePending(ACTION_STOP)).build())
            .build()
    }

    private fun servicePending(action: String) = PendingIntent.getService(
        this, action.hashCode(), Intent(this, RtbService::class.java).setAction(action),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    private val bluetoothReceiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            when (i.getIntExtra(BluetoothAdapter.EXTRA_STATE, -1)) {
                BluetoothAdapter.STATE_ON -> link?.bluetoothChanged(true)
                BluetoothAdapter.STATE_OFF -> link?.bluetoothChanged(false)
            }
        }
    }

    companion object {
        const val ACTION_ARM_WAKE = "io.github.pablocollantes.releasethebee.ARM_WAKE"
        const val ACTION_DISARM_WAKE = "io.github.pablocollantes.releasethebee.DISARM_WAKE"
        const val ACTION_RECORD = "io.github.pablocollantes.releasethebee.RECORD"
        const val ACTION_MUTE = "io.github.pablocollantes.releasethebee.MUTE"
        const val ACTION_RECONNECT = "io.github.pablocollantes.releasethebee.RECONNECT"
        const val ACTION_CANCEL_WAKE = "io.github.pablocollantes.releasethebee.CANCEL_WAKE"
        const val ACTION_START = "io.github.pablocollantes.releasethebee.START"
        private const val EXTRA_LOCAL_CONNECT_TICKET="beeholder.local-connect-ticket"
        const val ACTION_STOP = "io.github.pablocollantes.releasethebee.STOP"
        const val ACTION_PAUSE = "io.github.pablocollantes.releasethebee.PAUSE"
        const val ACTION_RESUME = "io.github.pablocollantes.releasethebee.RESUME"
        const val ACTION_RELOAD = "io.github.pablocollantes.releasethebee.RELOAD"
        /** Settings changed [Settings.warmMute]. */
        const val ACTION_WARM_MUTE = "io.github.pablocollantes.releasethebee.WARM_MUTE"
        /** Requests from the light tests in Settings: [EXTRA_TEST] is one of the TEST_ values. */
        const val ACTION_TEST = "io.github.pablocollantes.releasethebee.TEST"
        const val EXTRA_TEST = "test"
        const val EXTRA_VALUE = "value"
        const val TEST_BLINK = "blink"                      // value: how many flashes
        const val TEST_RECORD = "record"                    // value: 1 record, 0 mute
        const val TEST_SLEEP = "sleep"                      // value: device state 2 or 4

        /** Stop and throw away recording [EXTRA_ID]: the user deleted it while it ran. */
        const val ACTION_DISCARD = "io.github.pablocollantes.releasethebee.DISCARD"
        const val EXTRA_ID = "id"

        /** Debug builds only, from adb: see `src/debug/…/DebugReceiver.kt`. */
        const val ACTION_DEBUG_SEND = "io.github.pablocollantes.releasethebee.DEBUG_SEND"
        const val EXTRA_HEX = "hex"

        private const val CHANNEL = "link"
        private const val NOTIFICATION_ID = 1
        private const val WAKELOCK_MS = 10 * 60 * 1000L
        /** The RTB drops a state change sent right after the one that unmuted it. */
        private const val BLINK_AFTER_UNMUTE_MS = 800L

        val PERMISSIONS = arrayOf(
            Manifest.permission.BLUETOOTH_SCAN,
            Manifest.permission.BLUETOOTH_CONNECT,
            Manifest.permission.POST_NOTIFICATIONS,
        )

        /** Bluetooth is required; notifications are only nice to have. */
        fun hasPermissions(ctx: Context) = listOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
            .all { ctx.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

        fun test(ctx: Context, what: String, value: Int = 0) {
            ctx.startService(Intent(ctx, RtbService::class.java).setAction(ACTION_TEST).putExtra(EXTRA_TEST, what).putExtra(EXTRA_VALUE, value))
        }

        fun discard(ctx: Context, id: String) {
            ctx.startService(Intent(ctx, RtbService::class.java).setAction(ACTION_DISCARD).putExtra(EXTRA_ID, id))
        }

        fun send(ctx: Context, action: String) {
            val i = Intent(ctx, RtbService::class.java).setAction(action)
            if (action == ACTION_START) ctx.startForegroundService(i) else ctx.startService(i)
        }
    }
}
