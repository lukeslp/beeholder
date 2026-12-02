package com.lukesteuber.beeholder

import android.os.Bundle
import android.content.Intent
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import com.lukesteuber.beeholder.ui.BeeholderApp
import com.lukesteuber.beeholder.ui.BeeholderAction
import com.lukesteuber.beeholder.ui.ReviewAction
import io.github.pablocollantes.releasethebee.service.RtbService

class MainActivity:ComponentActivity() {
    private lateinit var controller:ProductionController
    private var allowLoopbackForImport=false
    private var allowLoopbackForReviewImport=false
    private var contextRecordingId:String?=null
    private var watchRecordingId:String?=null
    private val permissions=registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if(::controller.isInitialized)controller.permissionsReturned()
    }
    private val readerFile=registerForActivityResult(ActivityResultContracts.OpenDocument()) {uri ->
        val allowLoopback=allowLoopbackForImport
        allowLoopbackForImport=false
        if(uri!=null && ::controller.isInitialized)controller.dispatch(BeeholderAction.ImportReadAccess(uri.toString(),allowLoopback))
    }
    private val reviewerFile=registerForActivityResult(ActivityResultContracts.OpenDocument()) {uri ->
        val allow=allowLoopbackForReviewImport
        allowLoopbackForReviewImport=false
        if(uri!=null && ::controller.isInitialized)controller.dispatch(BeeholderAction.Review(ReviewAction.ImportAccess(uri.toString(),allow)))
    }
    private val contextFile=registerForActivityResult(ActivityResultContracts.OpenDocument()) {uri ->
        val id=contextRecordingId
        contextRecordingId=null
        if(uri!=null && id!=null && ::controller.isInitialized)controller.dispatch(BeeholderAction.Review(ReviewAction.ImportContextFile(id,uri.toString())))
    }
    private val watchFile=registerForActivityResult(ActivityResultContracts.OpenDocument()) {uri ->
        val id=watchRecordingId
        watchRecordingId=null
        if(uri!=null && id!=null && ::controller.isInitialized)controller.dispatch(BeeholderAction.Review(ReviewAction.ImportWatchFile(id,uri.toString())))
    }
    private val deviceKeyFile=registerForActivityResult(ActivityResultContracts.OpenDocument()) {uri ->
        if(uri!=null && ::controller.isInitialized)controller.dispatch(BeeholderAction.ImportDeviceKey(uri.toString()))
    }
    override fun onCreate(savedInstanceState:Bundle?) {
        super.onCreate(savedInstanceState)
        controller=(application as BeeholderApplication).controller
        allowLoopbackForImport=savedInstanceState?.getBoolean(PENDING_USB_IMPORT,false) ?: false
        allowLoopbackForReviewImport=savedInstanceState?.getBoolean(PENDING_USB_REVIEW_IMPORT,false) ?: false
        contextRecordingId=savedInstanceState?.getString(PENDING_CONTEXT_RECORDING)
        watchRecordingId=savedInstanceState?.getString(PENDING_WATCH_RECORDING)
        if(savedInstanceState==null)handleWatchIntent(intent)
        setContent {BeeholderApp(controller,onImportReadAccessFile={allowLoopback ->
            allowLoopbackForImport=allowLoopback
            readerFile.launch(arrayOf("application/json"))
        },onImportReviewAccessFile={allowLoopback ->
            allowLoopbackForReviewImport=allowLoopback
            reviewerFile.launch(arrayOf("application/json"))
        },onImportContextFile={id ->
            contextRecordingId=id
            contextFile.launch(arrayOf("application/json"))
        },onImportWatchFile={id ->
            watchRecordingId=id
            watchFile.launch(arrayOf("application/json"))
        },onImportDeviceKeyFile={
            // A raw token file has no reliable MIME type; the controller validates its contents.
            deviceKeyFile.launch(arrayOf("*/*"))
        })}
    }
    override fun onNewIntent(intent:Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleWatchIntent(intent)
    }
    private fun handleWatchIntent(incoming:Intent?) {
        if(incoming?.action==Intent.ACTION_VIEW)incoming.dataString?.let { url ->
            controller.dispatch(BeeholderAction.Review(ReviewAction.OpenWatchLink(url)))
        }
    }
    override fun onSaveInstanceState(outState:Bundle) {
        outState.putBoolean(PENDING_USB_IMPORT,allowLoopbackForImport)
        outState.putBoolean(PENDING_USB_REVIEW_IMPORT,allowLoopbackForReviewImport)
        outState.putString(PENDING_CONTEXT_RECORDING,contextRecordingId)
        outState.putString(PENDING_WATCH_RECORDING,watchRecordingId)
        super.onSaveInstanceState(outState)
    }
    override fun onStart() {
        super.onStart()
        controller.attachPermissionsRequester {permissions.launch(RtbService.PERMISSIONS)}
        controller.setVisible(true)
    }
    override fun onStop() {
        controller.attachPermissionsRequester(null)
        controller.setVisible(false)
        super.onStop()
    }
    private companion object {
        const val PENDING_USB_IMPORT="beeholder.pending-read-import.allow-loopback"
        const val PENDING_USB_REVIEW_IMPORT="beeholder.pending-review-import.allow-loopback"
        const val PENDING_CONTEXT_RECORDING="beeholder.pending-context-import.recording"
        const val PENDING_WATCH_RECORDING="beeholder.pending-watch-import.recording"
    }
}
