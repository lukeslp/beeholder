package com.lukesteuber.beeholder

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.IBinder
import com.lukesteuber.beeholder.collector.ButtonConfiguration
import com.lukesteuber.beeholder.collector.CollectorControl
import com.lukesteuber.beeholder.collector.CollectorEvent
import com.lukesteuber.beeholder.collector.CollectorEvents
import com.lukesteuber.beeholder.collector.ReceiverConfiguration
import com.lukesteuber.beeholder.recordings.AndroidRecordings
import com.lukesteuber.beeholder.recordings.EncryptedRecordingStore
import com.lukesteuber.beeholder.recordings.RecordingMetadata
import com.lukesteuber.beeholder.recordings.RecordingIssue
import com.lukesteuber.beeholder.recordings.HostDisposition
import com.lukesteuber.beeholder.playback.PlaybackBackend
import com.lukesteuber.beeholder.playback.PlaybackRuntime
import com.lukesteuber.beeholder.playback.PlaybackSnapshot
import com.lukesteuber.beeholder.ui.*
import com.lukesteuber.beeholder.nativehost.*
import com.lukesteuber.beeholder.retention.retentionQueueReference
import com.lukesteuber.beeholder.retention.RetentionCoordinator
import com.lukesteuber.beeholder.retention.StoreRetentionBackend
import com.lukesteuber.beeholder.workflow.NativeReviewCoordinator
import io.github.pablocollantes.releasethebee.rtb.DeviceKeyImport
import io.github.pablocollantes.releasethebee.rtb.RtbLink
import io.github.pablocollantes.releasethebee.service.AppStatus
import io.github.pablocollantes.releasethebee.service.RtbService
import io.github.pablocollantes.releasethebee.sink.DurableSink
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import io.github.pablocollantes.releasethebee.store.SecretStore
import io.github.pablocollantes.releasethebee.store.Settings
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import org.json.JSONObject
import java.text.DateFormat
import java.util.Date
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

/** Real production bindings only. UI never derives receipt or capture success from an intention. */
@androidx.annotation.OptIn(markerClass=[androidx.media3.common.util.UnstableApi::class])
class ProductionController(private val context:Context):BeeholderController,AutoCloseable {
    private val scope=CoroutineScope(SupervisorJob()+Dispatchers.Main.immediate)
    private val mutable=MutableStateFlow(BeeholderUiState())
    override val state:StateFlow<BeeholderUiState> = mutable
    private val settings=Settings(context)
    @Volatile private var buttonConfig=ButtonConfiguration()
    @Volatile private var buttonSettingsLoaded=false
    private var buttonSaveUncertain=false
    private var store:EncryptedRecordingStore?=null
    private var player:PlaybackBackend?=null
    private var review:ReviewPreferences?=null
    private var nativeLibrary:NativeLibrary?=null
    private data class NativeView(val access:AccessState=AccessState.UNAVAILABLE,val detail:String="Preparing separate read access",val available:Boolean=false,val enrolled:Boolean=false)
    @Volatile private var nativeView=NativeView()
    private var control:CollectorControl?=null
    private var observation:AutoCloseable?=null
    private var pendingId:String?=null
    private var pendingGeneration:Long?=null
    private var permissionConnect=false
    private var permissionMutedExperiment=false
    private var closed=false
    private var configuring=false
    private var awaitingRetirement=false
    private var closureUncertain=false
    private var disconnectRequested=false
    private var wasRunning=false
    private var askPermissions:(()->Unit)?=null
    private val prepared=java.util.concurrent.ConcurrentHashMap<String,PlaybackSnapshot>()
    private var visible=false
    private data class ConfigurationView(val url:String="",val readable:Boolean=false,val hasDeviceKey:Boolean=false,val keySlotOccupied:Boolean=true,val loaded:Boolean=false)
    @Volatile private var configuration=ConfigurationView()
    private val refreshing=AtomicBoolean(false)
    private val refreshRequested=AtomicBoolean(false)
    private val readDisplay=NativeReadDisplayFence()
    @Volatile private var lastSnapshot=AppStatus.snapshot
    private val reviewWorkflow=NativeReviewCoordinator(context,scope,sourceChanged={id,revision ->
        if(revision!=null) {
            runCatching {nativeLibrary?.observedCurrentRevision(id,revision)}
            scope.launch {if(mutable.value.player.recordingId=="host-$id")player?.stop();refresh()}
        }
    },publish={reviewState ->mutable.update {it.copy(review=reviewState)}})
    private val retentionWorkflow=RetentionCoordinator(scope,
        StoreRetentionBackend({store},{id ->retentionQueueReference(File(context.filesDir,"encrypted-outbox"),id) || id in lastSnapshot.live}),
        cleanupSafe={mutable.value.capture.hardware==HardwareState.MUTED && mutable.value.capture.pending==null && lastSnapshot.live.isEmpty()},
        beforeCleanup={ids ->ids.forEach {player?.invalidate(it)}},
        removed={ids ->scope.launch {withContext(Dispatchers.IO) {ids.forEach {id ->prepared.remove(id);review?.delete(id)}};refresh()}},
        publish={status ->mutable.update {it.copy(retention=status)}})
    private val eventSubscription=CollectorEvents.observe {event -> scope.launch {
        when(event) {
            is CollectorEvent.InstanceRetired -> if(awaitingRetirement) {
                awaitingRetirement=false;closureUncertain=!event.linksClosed
                if(event.linksClosed) {yield();bindCollector()}
                else notice("Connection closure is unconfirmed. Capture remains disabled; preserve the encrypted queue and recover the collector before reconnecting.")
            }
            is CollectorEvent.CommandReceipt -> if(event.id==pendingId && event.generation==pendingGeneration) {
                if(event.state!="requested") {
                    pendingId=null;pendingGeneration=null
                    mutable.update {it.copy(capture=it.capture.copy(pending=null,error=if(event.state=="failed")"Command not confirmed: ${event.reason ?: "unknown"}" else null))}
                }
            }
            is CollectorEvent.EntryChanged -> if(event.entry.status=="deleted") {
                player?.invalidate(event.entry.id)
                withContext(Dispatchers.IO) {runCatching {review?.delete(event.entry.id)}}
            }
            else -> Unit
        }
        refresh()
    } }
    private val connection=object:ServiceConnection {
        override fun onServiceConnected(name:ComponentName,binder:IBinder) {
            control=binder as? CollectorControl
            observation?.close()
            observation=control?.observe {snapshot ->
                lastSnapshot=snapshot;updateDevice(snapshot)
            }
        }
        override fun onServiceDisconnected(name:ComponentName) {
            control=null;observation?.close();observation=null
            lastSnapshot=AppStatus.Snapshot()
            pendingId=null;pendingGeneration=null
            mutable.update {it.copy(capture=CaptureStatus(error="Collector disconnected; microphone state unconfirmed"))}
            updateDevice(lastSnapshot)
        }
    }
    private var bound=false
    private fun bindCollector() {
        if(!bound && !closed && !closureUncertain)bound=context.bindService(Intent(context,RtbService::class.java),connection,Context.BIND_AUTO_CREATE)
    }
    init {
        bindCollector()
        scope.launch {
            try {
                var importFailed=false
                val storage=withContext(Dispatchers.IO) {
                    configuration=readConfiguration()
                    buttonConfig=settings.buttonConfiguration();buttonSettingsLoaded=true
                    val retained=AndroidRecordings.open(context)
                    // Reconcile still-present legacy bytes for offline review,
                    // without starting delivery or a Bluetooth connection.
                    runCatching {AndroidOutbox.open(context)}.onFailure {importFailed=true}
                    retained
                }
                store=storage;review=ReviewPreferences(context)
                updateDevice(lastSnapshot)
                player=PlaybackRuntime.install(context,storage)
                try {
                    nativeLibrary=withContext(Dispatchers.IO) {
                        val key=AndroidOutbox.key()
                        val authority=NativeAuthorityStore(File(context.filesDir,"native-reader-authority-v1"),key,syncDirectory=AndroidOutbox::sync)
                        val audio=EncryptedHostAudioStore(File(context.filesDir,"native-host-audio-v1"),key,authority,syncDirectory=AndroidOutbox::sync)
                        NativeLibrary(authority,audio)
                    }
                    PlaybackRuntime.attachHostStore(nativeLibrary!!.audio)
                } catch(_:Exception) {nativeView=NativeView(detail="Encrypted read access needs recovery. Phone capture remains separate; no credential fallback.")}
                scope.launch {player!!.state.collect {value ->
                    if(value.id!=null && value.durationMs>0)prepared[value.id]=value
                    mutable.update {it.copy(player=PlayerStatus(value.id,PlayerState.valueOf(value.phase.name),value.positionMs,value.durationMs,value.error))}
                    if(value.id!=null && !value.id.startsWith("host-") && value.durationMs>0 && value.phase.name in setOf("PAUSED","ENDED"))savePosition(value.id,value.positionMs)
                } }
                refresh()
                if(importFailed)notice("Pending delivery needs recovery. Existing retained recordings remain available; originals were not removed.")
            } catch(_:Exception) {
                mutable.update {it.copy(loading=false,notice="Encrypted recording storage unavailable. Originals remain in place; capture requires recovery.")}
            }
        }
        scope.launch {
            while(isActive) {
                delay(2000)
                if(visible) {updateDevice(control?.status() ?: lastSnapshot);refresh()}
            }
        }
    }
    private fun updateDevice(st:AppStatus.Snapshot) {
        if(closed)return
        if(st.serviceRunning)wasRunning=true
        if(!st.serviceRunning && bound && !awaitingRetirement && (disconnectRequested || wasRunning || st.link==RtbLink.State.FAILED)) {
            disconnectRequested=false;wasRunning=false;awaitingRetirement=true
            observation?.close();observation=null;control=null;bound=false
            pendingId=null;pendingGeneration=null
            mutable.update {it.copy(capture=it.capture.copy(pending=null))}
            context.unbindService(connection)
        }
        val diagnostics=runCatching {JSONObject(st.diagnostics)}.getOrDefault(JSONObject())
        val hardware=CollectorDiagnosticProjection.freshHardwareState(st.serviceRunning,st.link,st.captureState,st.connectionGeneration,diagnostics)
        val link=when(st.link) {
            RtbLink.State.MUTED,RtbLink.State.STREAMING,RtbLink.State.PAUSED -> LinkState.CONNECTED
            RtbLink.State.SCANNING,RtbLink.State.CONNECTING,RtbLink.State.HANDSHAKE,RtbLink.State.SEALING -> LinkState.CONNECTING
            RtbLink.State.WAITING -> if(st.serviceRunning)LinkState.CONNECTING else LinkState.DISCONNECTED
            RtbLink.State.FAILED,RtbLink.State.STOPPED -> LinkState.DISCONNECTED
        }
        val storageReady=store!=null && diagnostics.optString("storage_state","ready")=="ready"
        // Status can arrive for every audio notification. Vault reads belong on
        // explicit IO refresh/setup, not in the main-thread telemetry hot path.
        val config=configuration
        val hasKey=config.hasDeviceKey
        val keyState=deviceKeyState(config.loaded,hasKey,config.keySlotOccupied)
        val experimental=BuildConfig.DEBUG && CollectorDiagnosticProjection.mutedExperimentActive(
            st.serviceRunning,st.link,st.connectionGeneration,diagnostics)
        mutable.update {old -> old.copy(
            capture=old.capture.copy(hardware=hardware,evidence=if(hardware==HardwareState.UNKNOWN)"No fresh hardware confirmation" else "Fresh Bee state observation; generation ${st.connectionGeneration}",
                canRecord=storageReady && control!=null && old.capture.pending==null &&
                    CollectorDiagnosticProjection.recordingReady(st.serviceRunning,st.link,st.captureState,st.connectionGeneration,diagnostics),
                canMute=control!=null && st.serviceRunning && (link==LinkState.CONNECTED || experimental && st.link==RtbLink.State.HANDSHAKE),
                canStartShortNote=storageReady && control!=null && old.capture.pending==null && !st.commandOpen && st.link==RtbLink.State.MUTED &&
                    !settings.wakeOnly && !diagnostics.optBoolean("muted_initialization_experiment",false) && !diagnostics.optBoolean("state_write_pending",true) &&
                    CollectorDiagnosticProjection.recordingReady(st.serviceRunning,st.link,st.captureState,st.connectionGeneration,diagnostics),
                canFinishShortNote=storageReady && control!=null && st.serviceRunning && st.commandOpen && old.capture.pending==null && st.link==RtbLink.State.STREAMING &&
                    !settings.wakeOnly && !diagnostics.optBoolean("muted_initialization_experiment",false) && !diagnostics.optBoolean("state_write_pending",true)),
            connection=ConnectionStatus(link,st.linkDetail.ifBlank {"No confirmed Bee connection"},
                if(st.serviceRunning)st.sinks["network"] ?: "Delivery connection unconfirmed" else "Collector stopped",
                canConnect=store!=null && config.readable && !buttonSaveUncertain && !configuring && !awaitingRetirement && !closureUncertain && !st.serviceRunning && control!=null && hasKey && link==LinkState.DISCONNECTED,
                canDisconnect=control!=null && st.serviceRunning,
                canRetryDelivery=st.serviceRunning && diagnostics.optLong("parked_sessions",0)>0,
                mutedPreparationExperiment=experimental),
            settings=old.settings.copy(buttonActions=buttonConfig,buttonActionsNeedSave=buttonSaveUncertain,
                canConfigureButtonActions=buttonSettingsLoaded && store!=null && !configuring && !awaitingRetirement && !closureUncertain &&
                    !st.serviceRunning && st.live.isEmpty() && old.capture.pending==null && !preparationInProgress(st),
                deviceKey=keyState,
                canImportDeviceKey=keyState==DeviceKeyState.EMPTY && store!=null && !configuring && !awaitingRetirement && !closureUncertain && !st.serviceRunning && st.live.isEmpty(),
                receiverUrl=config.url,
                receiver=if(!config.readable)AccessState.UNAVAILABLE else if(config.url.isBlank())AccessState.UNCONFIGURED else AccessState.CHECKING,
                receiverDetail=if(!config.readable)"Encrypted receiver configuration unavailable; no credential fallback" else if(config.url.isBlank())"Phone capture can queue without a receiver" else "Upload authority only; actual delivery shown separately",
                readAccess=nativeView.access,readAccessDetail=nativeView.detail,canEnrollRead=nativeView.available,canRefreshRead=nativeView.enrolled,
                storageDetail=if(store==null)"Encrypted storage unavailable" else "Encrypted source retained independently of delivery",
                diagnostics=listOf(DiagnosticItem("Build",BuildConfig.VERSION_NAME),DiagnosticItem("Source","Owned app with attributed collector core"),
                    DiagnosticItem("Provisioning",when(keyState) {
                        DeviceKeyState.CHECKING -> "Checking stored device key"
                        DeviceKeyState.ENROLLED -> "Existing encrypted device key present"
                        DeviceKeyState.UNREADABLE -> "Stored device key unreadable; not replaced"
                        DeviceKeyState.EMPTY -> "Device key not enrolled; import it in Settings"
                    }),
                    DiagnosticItem("Queued sessions",diagnostics.optLong("queued_sessions",0).toString()),
                    DiagnosticItem("Queued bytes",diagnostics.optLong("queued_bytes",0).toString()),
                    DiagnosticItem("Wake","Disabled: quality gate did not pass"))+
                    CollectorDiagnosticProjection.project(st.serviceRunning,st.link,st.captureState,st.connectionGeneration,diagnostics))
        )}
    }
    private fun refresh() {
        val storage=store ?: return
        if(!refreshing.compareAndSet(false,true)) {refreshRequested.set(true);return}
        val readToken=readDisplay.token()
        scope.launch {
            try {
                var binding:AuthorityBinding?=null
                val sourceDisplayEpoch=nativeLibrary?.displayEpoch
                var view=nativeView
                var readerFailed=false
                val rows=withContext(Dispatchers.IO) {
                    val local=storage.listRecordings().map {row -> recording(row)}
                    val library=nativeLibrary
                    val host=try {if(library!=null) {
                        val snapshot=library.authority.snapshot()
                        binding=snapshot?.binding
                        view=if(snapshot==null)NativeView(if(library.authority.epoch==0L)AccessState.UNCONFIGURED else AccessState.REVOKED,
                            "Import a reviewed Beeholder read file for selected recordings on your Mac. Collector credentials cannot read history.",true,false)
                        else NativeView(AccessState.READY,"Selected recordings only · expires ${DateFormat.getDateTimeInstance().format(Date(snapshot.expiresAtMs))}. Offline copies learn server revocation after reconnecting.",true,true)
                    };library?.entries().orEmpty().map {hostRecording(it)}} catch(_:Exception) {
                        readerFailed=true;view=NativeView(detail="Encrypted read access needs recovery. Phone capture remains separate; no credential fallback.")
                        emptyList()
                    }
                    // Keep source representations distinct: legacy phone archives can
                    // lack a retired prefix even when the Mac has the full recording.
                    local+host
                }
                val permitted=nativeLibrary?.let {readDisplay.permits(readToken,binding,it.authority)} ?: true
                if(readerFailed)stopHostPlayer()
                if(readToken!=readDisplay.token() || sourceDisplayEpoch!=nativeLibrary?.displayEpoch || !permitted && !readerFailed) {
                    mutable.update {it.copy(recordings=rows.filterNot {row ->row.hostSource},loading=false)}
                    // A newer mutation or expiry gets a fresh view, never this old text.
                    refreshRequested.set(true)
                } else {
                    nativeView=view
                    mutable.update {it.copy(recordings=rows,loading=false,settings=it.settings.copy(readAccess=view.access,readAccessDetail=view.detail,canEnrollRead=view.available,canRefreshRead=view.enrolled))}
                }
            } catch(_:Exception) {clearHostDisplay();notice("Recording index unavailable; encrypted originals retained")}
            finally {refreshing.set(false);if(refreshRequested.getAndSet(false))refresh()}
        }
    }
    private fun recording(row:RecordingMetadata):RecordingItem {
        val active=row.recordingId in lastSnapshot.live
        val checking=RecordingIssue.VERIFICATION_PENDING in row.issues
        val storedReview=runCatching {review?.read(row.recordingId,row.generation)}.getOrNull() ?: ReviewPreferences.Review()
        val p=mutable.value.player.takeIf {it.recordingId==row.recordingId}
        val decoded=prepared[row.recordingId]
        val failure=if(checking)null else player?.failure(row.recordingId)
        val warnings=buildList {
            if(row.missingLegacyPrefixBytes>0)add("Earlier phone bytes were retired by the previous app; this local copy begins after that missing prefix.")
            if(checking)add("Saved audio is awaiting verification. Original files are preserved; Play checks this recording before playback.")
            if(!checking && (row.interrupted || row.end==null && !active))add("Capture was interrupted or its final marker is still pending.")
            if(row.issues.any {it!=RecordingIssue.VERIFICATION_PENDING})add("Integrity diagnostics: ${row.issues.filter {it!=RecordingIssue.VERIFICATION_PENDING}.joinToString {it.name.lowercase().replace('_',' ')}}")
            if(decoded?.gaps?.isNotEmpty()==true)add("${decoded.gaps.size} known damaged interval(s) retain their duration as silence.")
            if(decoded?.unknownLoss==true)add(UNKNOWN_AUDIO_TIMING_WARNING)
            if(decoded?.gapDetailsTruncated==true)add("The damaged-interval list is truncated; retained duration still includes all known rejected frames.")
            if(failure!=null)add(failure.message)
        }
        val valid=row.start!=null && row.issues.isEmpty()
        val play=(valid || checking) && row.start!=null && row.end!=null && row.retainedBytes>0
        val finalReceipt=row.allSavedAudioReceived
        val receipt=when {
            checking -> ReceiptState.UNKNOWN
            row.latestReceipt?.receipt?.disposition==HostDisposition.DELETED -> ReceiptState.HOST_REMOVED
            finalReceipt -> ReceiptState.COMPLETE
            row.latestReceipt!=null -> ReceiptState.PARTIAL
            row.acknowledgedOffset!=null -> ReceiptState.UNKNOWN
            else -> ReceiptState.WAITING
        }
        val date=row.start?.startedAtMs?.let {DateFormat.getDateTimeInstance(DateFormat.MEDIUM,DateFormat.SHORT).format(Date(it))} ?: "Date unavailable"
        return RecordingItem(row.recordingId,"$date · ${row.recordingId.takeLast(6)}",date,
            durationMs=decoded?.durationMs ?: 0,
            phoneSave=when { checking -> PhoneSaveState.UNKNOWN;!valid -> PhoneSaveState.FAILED;active -> PhoneSaveState.SAVING;row.interrupted || row.end==null -> PhoneSaveState.INTERRUPTED;else -> PhoneSaveState.SAVED },
            phoneDetail=if(checking)"Checking saved audio; original files are preserved" else "${row.retainedBytes} encrypted source bytes · ${row.frameCount} notifications",
            receipt=receipt,receiptDetail=when {
                checking -> "Checking saved source and delivery receipts"
                receipt==ReceiptState.HOST_REMOVED -> "The host copy was removed or expired; encrypted phone source is retained"
                finalReceipt -> "Exact final range and marker acknowledged; receipt retained on phone"
                row.latestReceipt!=null -> "Matched receipt covers ${row.acknowledgedOffset ?: 0} source bytes"
                row.acknowledgedOffset!=null -> "Legacy transport progress only; exact historical receipt unavailable"
                else -> "No verified host receipt retained yet"
            },
            audio=when {p?.state==PlayerState.PREPARING -> AudioState.PREPARING;p?.state==PlayerState.FAILED || failure!=null -> AudioState.FAILED;decoded!=null -> decodedAudioState(decoded.gaps.isNotEmpty() || decoded.gapDetailsTruncated,decoded.unknownLoss);play -> AudioState.RAW_AVAILABLE;else -> AudioState.UNAVAILABLE},
            audioDetail=failure?.message ?: if(checking)"Play verifies this saved recording before preparing audio" else if(play)"Encrypted source is on this phone; decoding does not require your Mac" else if(active)"Available after capture finalizes" else "Original source retained with diagnostics",
            transcript=TextStatus(TextState.UNKNOWN,"Not loaded; separate read enrollment for your Mac is required"),
            summary=TextStatus(TextState.UNKNOWN,"Not loaded; audio receipt and playback do not depend on summaries"),
            retentionLabel="Kept on this phone. Cleanup needs a separate review in Settings.",
            warnings=warnings,bookmarks=storedReview.bookmarks,resumePositionMs=if(checking)storedReview.positionMs else player?.resumePosition(row.recordingId) ?: storedReview.positionMs,pinned=row.pinned,
            canPlay=play,canDeleteLocal=finalReceipt && !active && row.end!=null && !pendingDelivery(row.recordingId),canPin=valid,canBookmark=play && (decoded?.durationMs ?: 0)>0)
    }
    override fun dispatch(action:BeeholderAction) {
        scope.launch {try {when(action) {
            is BeeholderAction.Review -> reviewWorkflow.dispatch(action.action)
            is BeeholderAction.Retention -> retentionWorkflow.dispatch(action.action)
            BeeholderAction.Refresh -> {configuration=withContext(Dispatchers.IO) {readConfiguration()};updateDevice(lastSnapshot);refresh()}
            BeeholderAction.Connect -> if(mutable.value.connection.canConnect) {
                requestConnection(false)
            }
            BeeholderAction.ConnectMutedInitializationExperiment -> if(BuildConfig.DEBUG && mutable.value.connection.canConnect)requestConnection(true)
            BeeholderAction.Disconnect -> if(mutable.value.connection.canDisconnect) {disconnectRequested=true;control?.disconnect()}
            BeeholderAction.Record -> if(mutable.value.capture.canRecord)requestCapture(true)
            BeeholderAction.Mute -> if(mutable.value.capture.canMute)requestCapture(false)
            BeeholderAction.ToggleShortNote -> if(mutable.value.capture.canStartShortNote || mutable.value.capture.canFinishShortNote) {
                control?.toggleShortNote()
                notice("Short-note request sent. Bee state and saved audio are shown separately.")
            }
            is BeeholderAction.SaveButtonActions -> saveButtonActions(action.configuration)
            BeeholderAction.RetryDelivery -> control?.retryDelivery()
            is BeeholderAction.Play -> if(item(action.recordingId)?.canPlay==true) {
                if(action.recordingId.startsWith("host-")) {
                    val ready=withContext(Dispatchers.IO) {nativeLibrary?.entry(action.recordingId.removePrefix("host-"))?.ready}
                    if(ready!=null)player?.playHost(ready,action.recordingId,action.positionMs)
                } else player?.play(action.recordingId,action.positionMs)
            }
            BeeholderAction.Pause -> player?.pause()
            is BeeholderAction.PlayTranscriptSegment -> {
                // Recheck the source at execution, not just when its row was rendered.
                val entry=withContext(Dispatchers.IO) {nativeLibrary?.entry(action.recordingId.removePrefix("host-"))}
                val row=entry?.recording;val ready=entry?.ready
                if(action.recordingId=="host-${action.source.recordingId}" && row!=null && ready!=null &&
                    row.binding.origin==action.origin && row.id==action.source.recordingId &&
                    row.revision==action.source.revision && row.sourceRevision==action.source.sourceRevision &&
                    ready.manifest.source.revision==row.revision && ready.manifest.source.sourceRevision==row.sourceRevision &&
                    !entry.downloading && action.positionMs in 0 until ready.manifest.durationMs) {
                    player?.playHost(ready,action.recordingId,action.positionMs)
                } else notice("This transcript's matching audio is unavailable or changed. Refresh the selected source before listening.")
            }
            is BeeholderAction.Seek -> if(mutable.value.player.recordingId==action.recordingId)player?.seek(action.positionMs.coerceIn(0,mutable.value.player.durationMs))
            is BeeholderAction.SetPinned -> withSource(action.recordingId) {storage,row ->storage.setPinned(row.recordingId,row.generation,action.pinned)}
            is BeeholderAction.AddBookmark -> if(item(action.recordingId)?.canBookmark==true)withSource(action.recordingId) {_,row ->review?.bookmark(row.recordingId,row.generation,action.positionMs)}
            is BeeholderAction.DeleteLocalRecording -> if(item(action.recordingId)?.canDeleteLocal==true) {
                if(action.recordingId.startsWith("host-")) {
                    player?.stop()
                    withContext(Dispatchers.IO) {nativeLibrary?.removeCopy(action.recordingId.removePrefix("host-"))};refresh()
                } else withSource(action.recordingId) {storage,row ->
                    check(row.allSavedAudioReceived && row.end!=null && row.recordingId !in lastSnapshot.live && !pendingDelivery(row.recordingId))
                    player?.invalidate(row.recordingId);storage.deleteRecording(row.recordingId,row.generation);review?.delete(row.recordingId)
                }
            }
            is BeeholderAction.ConfigureReceiver -> configure(action)
            is BeeholderAction.ImportDeviceKey -> if(mutable.value.settings.canImportDeviceKey)importDeviceKey(action.uri)
                else notice("Import isn't available right now. Nothing was enrolled.")
            is BeeholderAction.ImportReadAccess -> {
                val readToken=beginReadChange()
                withContext(Dispatchers.IO) {
                    val library=nativeLibrary ?: throw NativeReadUnavailable("Read storage unavailable")
                    context.contentResolver.openInputStream(android.net.Uri.parse(action.uri)).use {input ->
                        requireNotNull(input);val enrollment=NativeEnrollment.parse(input,action.allowLoopbackUsb)
                        check(readToken==readDisplay.token());library.enroll(enrollment)
                    }
                }
                stopHostPlayer();refresh();refreshRead()
            }
            is BeeholderAction.EnrollReadAccess -> {
                val readToken=beginReadChange()
                withContext(Dispatchers.IO) {
                    val enrollment=NativeEnrollment.parse(action.credential.byteInputStream(),action.allowLoopbackUsb)
                    check(readToken==readDisplay.token());requireNotNull(nativeLibrary).enroll(enrollment)
                }
                stopHostPlayer();refresh();refreshRead()
            }
            BeeholderAction.RevokeReadAccess -> {
                beginReadChange();withContext(Dispatchers.IO) {nativeLibrary?.removeAccess()};refresh()
            }
            BeeholderAction.RefreshReadAccess -> refreshRead()
            is BeeholderAction.OpenRecording -> if(action.recordingId.startsWith("host-")) {
                withContext(Dispatchers.IO) {nativeLibrary?.open(action.recordingId.removePrefix("host-"))};refresh()
            }
            is BeeholderAction.LoadMoreTranscript -> if(action.recordingId.startsWith("host-")) {
                withContext(Dispatchers.IO) {nativeLibrary?.loadTranscript(action.recordingId.removePrefix("host-"))};refresh()
            }
            is BeeholderAction.DownloadHostAudio -> if(item(action.recordingId)?.canDownload==true) {
                if(mutable.value.player.recordingId==action.recordingId)player?.stop()
                withContext(Dispatchers.IO) {nativeLibrary?.download(action.recordingId.removePrefix("host-")) {refresh()}};refresh()
            }
            is BeeholderAction.OpenAdvanced -> notice("${action.title} is tracked in the full plan; this native surface is not integrated yet.")
        }} catch(e:DeviceKeyImport.Rejected) {refresh();notice(e.message ?: "Bee audio key not imported")}
        catch(_:NativeReadDenied) {beginReadChange();refresh();notice("Your Mac denied this read access. Phone capture and queued uploads remain independent.")}
        catch(_:HostSourceChanged) {refresh();notice("This source on your Mac changed or is no longer selected. Refresh selected recordings.")}
        catch(_:Exception) {refresh();notice("Action could not complete. Source retained; check connection and storage diagnostics.")}}
    }
    private fun preparationInProgress(st:AppStatus.Snapshot):Boolean =
        runCatching {JSONObject(st.diagnostics).optString("storage_state")=="preparing"}.getOrDefault(true)

    private suspend fun saveButtonActions(value:ButtonConfiguration) {
        val current=AppStatus.snapshot
        if(!mutable.value.settings.canConfigureButtonActions || current.serviceRunning || current.live.isNotEmpty() || preparationInProgress(current)) {
            notice("Disconnect Bee and finish capture before changing button actions.");return
        }
        configuring=true;updateDevice(current)
        try {
            val committed=withContext(Dispatchers.IO) {settings.saveButtonConfiguration(value)}
            buttonSaveUncertain=false
            notice(if(committed) "Button actions saved on this phone." else "Changes were not saved. Previous button actions were restored.")
        } catch(_:ButtonConfiguration.PersistenceUncertain) {
            buttonSaveUncertain=true
            notice("Button actions could not be confirmed on storage. Save again before connecting Bee.")
        } finally {buttonConfig=settings.buttonConfiguration();configuring=false;updateDevice(lastSnapshot)}
    }
    private fun stopHostPlayer() {if(mutable.value.player.recordingId?.startsWith("host-")==true)player?.stop()}
    private fun clearHostDisplay() {
        stopHostPlayer()
        nativeView=NativeView(detail="Read access is being checked. Phone capture and uploads remain separate.")
        mutable.update {it.copy(recordings=it.recordings.filterNot {row ->row.hostSource},settings=it.settings.copy(readAccess=AccessState.CHECKING,readAccessDetail=nativeView.detail,canRefreshRead=false))}
    }
    private fun beginReadChange():Long {val token=readDisplay.invalidate();clearHostDisplay();return token}
    private suspend fun refreshRead() {withContext(Dispatchers.IO) {nativeLibrary?.refresh()};refresh()}
    private fun hostRecording(entry:NativeLibraryEntry):RecordingItem {
        val row=entry.recording;val ready=entry.ready;val id="host-${row.id}";val info=ready?.manifest?.diagnostics
        val playing=mutable.value.player.takeIf {it.recordingId==id}
        val date=row.startedAtMs?.let {DateFormat.getDateTimeInstance(DateFormat.MEDIUM,DateFormat.SHORT).format(Date(it))} ?: "Date unavailable offline; refresh to load metadata"
        val snapshot=nativeLibrary?.authority?.snapshot()
        fun textState(value:String?)=when(value) {"ready","done"->TextState.READY;"pending","waiting"->TextState.WAITING;"running"->TextState.RUNNING;"failed","error"->TextState.FAILED;"no_speech"->TextState.NO_SPEECH;else->TextState.UNKNOWN}
        return RecordingItem(id,row.title ?: "Recording on your Mac · ${row.id.takeLast(6)}",date,
            durationMs=ready?.manifest?.durationMs ?: ((row.durationSeconds ?: 0.0)*1000).toLong(),
            phoneSave=if(ready!=null)PhoneSaveState.SAVED else PhoneSaveState.UNKNOWN,
            phoneDetail=if(ready!=null)"Downloaded host copy · encrypted on this phone" else "Host source; audio has not been downloaded",
            receipt=ReceiptState.UNKNOWN,receiptDetail="Host copy; historical phone capture/delivery receipt unavailable",
            audio=if(playing?.state==PlayerState.FAILED)AudioState.FAILED else if(entry.downloading)AudioState.PREPARING else if(ready==null)AudioState.HOST_ONLY else decodedAudioState(info?.gaps?.isNotEmpty()==true || info?.gapDetailsTruncated==true,info?.unknownLoss==true),
            audioDetail=playing?.error ?: if(ready!=null)"Encrypted source-aligned host WAV; playback needs no network while read access remains valid" else "Download is deliberate; browsing text does not save audio",
            transcript=TextStatus(textState(row.transcriptState),if("transcript" !in snapshot?.fields.orEmpty())"Not selected in this read access" else if(!entry.detailLoaded)"Open to load selected transcript" else "${entry.transcript.size} source-linked segments loaded${if(entry.nextTranscript!=null)"; more available" else ""}",
                entry.transcript.takeIf {it.isNotEmpty()}?.joinToString("\n") {"[${it.startSeconds.toLong()/60}:${(it.startSeconds.toLong()%60).toString().padStart(2,'0')}] ${it.text}"}),
            summary=TextStatus(if(row.summaryStale==true)TextState.STALE else textState(row.summaryState),if("summary" !in snapshot?.fields.orEmpty())"Not selected in this read access" else if(!entry.detailLoaded)"Open to load selected summary" else "Selected host output",row.summary?.text,row.summary?.method),
            warnings=buildList {
                add(if(ready!=null)"Downloaded host derivation; original phone capture/delivery receipt is unavailable." else "Host source; original phone capture/delivery receipt is unavailable.")
                if(info?.gaps?.isNotEmpty()==true)add("${info.gaps.size} known damaged interval(s) retain their duration as silence.")
                if(info?.unknownLoss==true)add(UNKNOWN_AUDIO_TIMING_WARNING)
                if(info?.gapDetailsTruncated==true)add("The damaged-interval list is truncated.")
            },canPlay=ready!=null && !entry.downloading,canDeleteLocal=(ready!=null || entry.progress!=null) && !entry.downloading,
            retentionLabel="Offline copy is available until read access expires or is removed; remote revocation is learned on reconnect",
            hostSource=true,canDownload=snapshot?.audio==true && row.audioAvailable && !entry.downloading,
            downloadProgress=if(entry.downloading)entry.progress?.let {"${it.savedBytes} / ${it.source.byteLength} encrypted bytes saved"} ?: "Preparing source-aligned audio" else null,
            canLoadMoreTranscript=entry.nextTranscript!=null,
            transcriptSource=ReviewSource(row.id,row.revision,row.sourceRevision),hostOrigin=row.binding.origin,
            transcriptSegments=entry.transcript.map {ReviewSegment(it.startSeconds,it.endSeconds,it.text,it.speaker)})
    }
    private fun item(id:String)=mutable.value.recordings.firstOrNull {it.id==id}
    private suspend fun withSource(id:String,operation:(EncryptedRecordingStore,RecordingMetadata)->Unit) {
        val storage=store ?: return
        withContext(Dispatchers.IO) {synchronized(storage) {
            val cursor=storage.openCursor(id);storage.requireCurrent(cursor)
            val row=storage.metadata(id);operation(storage,row)
        }}
        refresh()
    }
    private fun requestCapture(record:Boolean) {
        val service=control ?: return
        if(record && pendingId!=null)return
        if(record)settings.enableOwnedCollectorFromUser()
        pendingGeneration=service.status().connectionGeneration
        pendingId=if(record)service.record() else service.mute()
        mutable.update {it.copy(capture=it.capture.copy(pending=if(record)CaptureRequest.RECORD else CaptureRequest.MUTE,error=null,canRecord=false))}
        val request=pendingId
        scope.launch {delay(22_000);if(pendingId==request) {
            pendingId=null;pendingGeneration=null
            mutable.update {it.copy(capture=it.capture.copy(pending=null,error="Command outcome unconfirmed; check fresh hardware state"))}
        }}
    }
    private suspend fun configure(action:BeeholderAction.ConfigureReceiver) {
        check(!configuring)
        check(!lastSnapshot.serviceRunning && !settings.serviceEnabled && lastSnapshot.live.isEmpty()) {"Disconnect before changing delivery"}
        val target=ReceiverConfiguration.normalize(action.url)
        configuring=true;permissionConnect=false;permissionMutedExperiment=false;updateDevice(lastSnapshot)
        try {withContext(Dispatchers.IO) {
            check(!lastSnapshot.serviceRunning && !settings.serviceEnabled)
            val root=File(context.filesDir,"encrypted-outbox")
            val directories=if(root.exists())requireNotNull(root.listFiles()) else emptyArray()
            // Stopped telemetry is not queue evidence. Neither a new origin nor
            // an account credential may inherit a pending frozen request.
            require(directories.none {it.isDirectory && File(it,"meta.enc").exists()}) {"Queued delivery must drain before reconfiguration"}
            ReceiverConfiguration.write(context,target,action.collectorCredential)
            settings.sinkKind=Settings.SinkKind.WEBSOCKET;settings.collectorOnly=true
            configuration=readConfiguration()
        }} finally {configuring=false;updateDevice(lastSnapshot)}
        notice("Delivery configured. Connect deliberately; this does not enroll library-read access.");updateDevice(lastSnapshot)
    }
    /** First-time key enrollment from an owner-picked file. Collector stopped; never replaces a key. */
    private suspend fun importDeviceKey(uri:String) {
        // With an empty slot the collector can't prepare (MissingDeviceKey), so a stale
        // service_enabled flag alone doesn't block import; a running or live collector does.
        val stopped={!lastSnapshot.serviceRunning && lastSnapshot.live.isEmpty()}
        if(configuring || !stopped())throw DeviceKeyImport.Rejected(DISCONNECT_FOR_KEY)
        configuring=true;permissionConnect=false;permissionMutedExperiment=false;updateDevice(lastSnapshot)
        var fingerprint=""
        try {withContext(Dispatchers.IO) {try {
            val content=context.contentResolver.openInputStream(android.net.Uri.parse(uri)).use {input ->
                DeviceKeyImport.readBounded(input ?: throw DeviceKeyImport.Rejected("That file couldn't be opened. Nothing was enrolled."))
            }
            try {
                if(!stopped())throw DeviceKeyImport.Rejected(DISCONNECT_FOR_KEY)
                val secrets=SecretStore(context)
                // Any stored blob blocks import, even one this phone can't decrypt now. Throws before writing.
                val key=DeviceKeyImport.accept(secrets.hasRtbKeySlot,content)
                try {
                    secrets.rtbKey=key
                    check(secrets.rtbKey?.sameKeyAs(key)==true)
                } catch(_:Exception) {
                    // The slot was empty before this import. A failed commit can leave the
                    // in-memory prefs updated, so clear it rather than run on an unsaved key.
                    runCatching {secrets.rtbKey=null}
                    throw DeviceKeyImport.Rejected("The Bee audio key didn't save. Nothing was enrolled.")
                }
                fingerprint=DeviceKeyImport.fingerprint(key)
            } finally {content.fill(0)}
        } finally {configuration=readConfiguration()}}} finally {configuring=false;updateDevice(lastSnapshot)}
        notice("Bee audio key imported, fingerprint $fingerprint. Delete the key file you picked, and empty your Files app's trash if it has one.")
    }
    private suspend fun savePosition(id:String,position:Long) {
        withContext(Dispatchers.IO) {runCatching {
            val storage=store ?: return@runCatching
            synchronized(storage) {
                val cursor=storage.openCursor(id);storage.requireCurrent(cursor)
                review?.savePosition(id,cursor.generation,position)
            }
        }}
    }
    private fun pendingDelivery(id:String)=File(context.filesDir,"encrypted-outbox/$id").exists()
    private fun readConfiguration():ConfigurationView {
        val key=runCatching {SecretStore(context).rtbKey!=null}.getOrDefault(false)
        // Fail closed: if the slot can't be checked, treat it as occupied so import stays off.
        val slot=key || runCatching {SecretStore(context).hasRtbKeySlot}.getOrDefault(true)
        val destination=runCatching {ReceiverConfiguration.read(context)}.getOrNull()
        return ConfigurationView(destination?.url.orEmpty(),destination!=null,key,slot,loaded=true)
    }
    fun permissionsReturned() {
        if(permissionConnect && !configuring && mutable.value.connection.canConnect && RtbService.hasPermissions(context))connectFromUser(permissionMutedExperiment)
        else if(permissionConnect)notice("Bluetooth permissions are required to connect; no capture started")
        permissionConnect=false;permissionMutedExperiment=false;updateDevice(lastSnapshot)
    }
    private fun requestConnection(experiment:Boolean) {
        if(!RtbService.hasPermissions(context)) {
            permissionConnect=true;permissionMutedExperiment=experiment
            askPermissions?.invoke() ?: notice("Open Beeholder to grant Bluetooth permissions")
        } else connectFromUser(experiment)
    }
    private fun connectFromUser(experiment:Boolean=false) {
        val service=control ?: return
        permissionConnect=false;permissionMutedExperiment=false
        settings.enableOwnedCollectorFromUser()
        if(experiment && BuildConfig.DEBUG)service.connectMutedInitializationExperiment() else service.connect()
    }
    fun attachPermissionsRequester(requester:(()->Unit)?) {askPermissions=requester}
    private companion object {
        const val DISCONNECT_FOR_KEY="Disconnect Bee before importing its audio key. Nothing was enrolled."
    }
    fun setVisible(value:Boolean) {visible=value;if(value)refresh()}
    private fun notice(message:String) {mutable.update {it.copy(notice=message)}}
    override fun close() {
        closed=true;observation?.close();eventSubscription.close()
        if(bound)context.unbindService(connection)
        scope.cancel()
        // Playback and collection are service-owned and survive screen recreation.
    }
}
