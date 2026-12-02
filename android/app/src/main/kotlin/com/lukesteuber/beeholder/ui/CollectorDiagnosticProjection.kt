package com.lukesteuber.beeholder.ui

import io.github.pablocollantes.releasethebee.rtb.RtbLink
import org.json.JSONObject

/** Presentation only. No raw diagnostic value, identifier or device content is copied to the UI. */
internal object CollectorDiagnosticProjection {
    private const val UNKNOWN = "Unknown"
    private val handshakes = mapOf("IDS" to "Secure IDs", "SEAL" to "Sealing", "IDS_AFTER_SEAL" to "Secure IDs after sealing",
        "NONCE" to "Session nonce", "RECORD" to "Record state write", "MUTE" to "Mute state write",
        "MUTED_INITIALIZATION" to "Muted preparation")
    private val gates = mapOf("none" to "No state event yet", "not_connected" to "Not connected", "paused" to "Paused",
        "state_write" to "State write", "handshake" to "Handshake", "settle" to "Settle window", "accepted" to "Accepted")
    private val mutedPhases=mapOf("idle" to "Not selected","pre_mute" to "Confirming initial mute",
        "nonce" to "Preparing encrypted audio","post_mute" to "Reconfirming mute","state" to "Reading hardware state",
        "settle" to "Waiting for settle window","ready" to "Muted setup complete",
        "failed" to "Failed; readiness unconfirmed","cancelled" to "Cancelled; readiness unconfirmed")
    private val failureReasons=mapOf(
        "subscription" to "Notifications unconfirmed", "write" to "Request write failed", "rejected" to "Request rejected",
        "malformed_ack" to "Unsupported mute reply shape", "malformed_nonce" to "Unsupported nonce reply shape",
        "malformed_state" to "Unsupported state reply shape", "unexpected_state" to "Device did not report mute",
        "unsupported_codec" to "Unsupported audio format", "audio" to "Unexpected audio during setup",
        "input" to "Setup interrupted by input", "timeout" to "Setup timed out",
        "cancelled_by_pause" to "Cancelled by Pause", "cancelled_by_mute" to "Cancelled by Mute",
        "bluetooth_unavailable" to "Bluetooth unavailable", "connection_unconfirmed" to "Connection unconfirmed",
        "link_unconfirmed" to "Link unconfirmed", "subscription_failed" to "Notification setup failed",
        "subscription_unconfirmed" to "Notification setup unconfirmed", "subscription_refused" to "Notification setup refused",
        "subscription_missing" to "Notification descriptor missing", "record_write_blocked" to "Record request blocked",
        "write_unconfirmed" to "Request write unconfirmed", "unexpected_record_path" to "Record path blocked",
        "malformed_reply" to "Unsupported control reply shape", "input_during_initialization" to "Input during setup",
        "state_during_initialization" to "Unexpected state during setup", "handshake_rejected" to "Handshake rejected",
        "intent_changed" to "Setup intent changed", "ready_unconfirmed" to "Readiness unconfirmed",
        "audio_during_initialization" to "Unexpected audio during setup", "unclassified" to "Unclassified setup failure")
    private fun integer(value:Any?):Long?=when(value) {is Int -> value.toLong();is Long -> value;else -> null}?.takeIf {it>=0}
    // A stopped, replaced or connecting link can leave a previous in-memory snapshot.
    private fun available(serviceRunning:Boolean,link:RtbLink.State,generation:Long,diagnostics:JSONObject)=
        serviceRunning && link in setOf(RtbLink.State.HANDSHAKE,RtbLink.State.SEALING,RtbLink.State.MUTED,RtbLink.State.STREAMING,RtbLink.State.PAUSED) &&
            diagnostics.opt("service_running")==true && integer(diagnostics.opt("link_generation"))==generation &&
            diagnostics.opt("running")==true && diagnostics.opt("connected")==true

    /** Shared by capture controls and diagnostics; a retained typed value alone is never fresh. */
    fun freshHardwareState(serviceRunning:Boolean,link:RtbLink.State,capture:String,generation:Long,diagnostics:JSONObject):HardwareState {
        if(!available(serviceRunning,link,generation,diagnostics))return HardwareState.UNKNOWN
        val observed=diagnostics.opt("capture") as? String
        if(observed!=capture)return HardwareState.UNKNOWN
        return when(observed) {"muted" -> HardwareState.MUTED;"recording" -> HardwareState.RECORDING;else -> HardwareState.UNKNOWN}
    }

    /** A fresh mute observation during a handshake/write/settle interval is not control readiness. */
    fun recordingReady(serviceRunning:Boolean,link:RtbLink.State,capture:String,generation:Long,diagnostics:JSONObject):Boolean =
        link in setOf(RtbLink.State.MUTED,RtbLink.State.PAUSED) &&
        freshHardwareState(serviceRunning,link,capture,generation,diagnostics)==HardwareState.MUTED &&
        diagnostics.opt("handshake")==JSONObject.NULL && diagnostics.opt("state_write_pending")==false &&
        integer(diagnostics.opt("settle_remaining_ms"))==0L &&
        (diagnostics.opt("muted_initialization_experiment")==false ||
            diagnostics.opt("muted_initialization_experiment")==true && diagnostics.opt("muted_init_phase")=="ready" &&
            diagnostics.opt("control_notify_confirmed")==true && diagnostics.opt("audio_notify_confirmed")==true)

    fun mutedExperimentActive(serviceRunning:Boolean,link:RtbLink.State,generation:Long,diagnostics:JSONObject):Boolean =
        available(serviceRunning,link,generation,diagnostics) && diagnostics.opt("muted_initialization_experiment")==true

    fun project(serviceRunning:Boolean,link:RtbLink.State,capture:String,generation:Long,diagnostics:JSONObject):List<DiagnosticItem> {
        // The existing generation/service fields must agree before presenting link details.
        val current = if(available(serviceRunning,link,generation,diagnostics)) diagnostics else JSONObject()
        // A closed failed link may retain bounded failure facts. They never become
        // live hardware observations or make recording controls ready.
        val failure=if(serviceRunning && link==RtbLink.State.FAILED && diagnostics.opt("service_running")==true &&
            integer(diagnostics.opt("link_generation"))==generation && diagnostics.opt("muted_initialization_experiment")==true &&
            diagnostics.opt("muted_init_phase")=="failed" && diagnostics.opt("muted_init_failure_phase") in mutedPhases.keys &&
            diagnostics.opt("muted_init_failure_reason") in failureReasons.keys)diagnostics else JSONObject()
        val setup=if(failure.length()>0)failure else current
        fun flag(key:String)=when(current.opt(key)) {true -> "Yes";false -> "No";else -> UNKNOWN}
        fun number(key:String)=integer(current.opt(key))
        fun count(key:String)=number(key)?.toString() ?: UNKNOWN
        fun age(key:String)=number(key)?.let {"$it ms"} ?: UNKNOWN
        fun choice(key:String,allowed:Map<String,String>)=(current.opt(key) as? String)?.let(allowed::get) ?: UNKNOWN
        val handshake=if(current.has("handshake") && current.opt("handshake")==JSONObject.NULL) "None" else choice("handshake",handshakes)
        val freshCapture=when(freshHardwareState(serviceRunning,link,capture,generation,diagnostics)) {
            HardwareState.MUTED -> "Muted";HardwareState.RECORDING -> "Recording";HardwareState.UNKNOWN -> UNKNOWN
        }
        return listOf(
            DiagnosticItem("Collector service running",if(serviceRunning) "Yes" else "No"),
            DiagnosticItem("Link phase",if(serviceRunning) link.name.lowercase().replaceFirstChar {it.uppercase()} else UNKNOWN),
            DiagnosticItem("Link generation",generation.takeIf {serviceRunning && it>=0}?.toString() ?: UNKNOWN),
            DiagnosticItem("Fresh hardware capture",freshCapture),
            // This age is not currently supplied by the owned service. Missing stays unknown;
            // last_event_age_ms below measures a different event and cannot stand in for it.
            DiagnosticItem("Hardware observation age",age("ack_age_ms")),
            DiagnosticItem("Link running",flag("running")),
            DiagnosticItem("Control characteristic present",flag("connected")),
            DiagnosticItem("Effective pause",flag("effective_paused")),
            DiagnosticItem("Desired recording",flag("wanted_recording")),
            DiagnosticItem("Handshake step",handshake),
            DiagnosticItem("State write pending",flag("state_write_pending")),
            DiagnosticItem("Audio nonce ready",flag("nonce_ready")),
            DiagnosticItem("State events",count("state_events")),
            DiagnosticItem("Hold/double-press events (short press uses state events)",count("button_events")),
            DiagnosticItem("Last state/gesture event age",age("last_event_age_ms")),
            DiagnosticItem("Last state event gate",choice("last_event_gate",gates)),
            DiagnosticItem("Settle window remaining",age("settle_remaining_ms")),
            DiagnosticItem("Muted initialization phase",(setup.opt("muted_init_phase") as? String)?.let(mutedPhases::get) ?: UNKNOWN),
            DiagnosticItem("Control notifications confirmed",flag("control_notify_confirmed")),
            DiagnosticItem("Audio notifications confirmed",flag("audio_notify_confirmed")),
            DiagnosticItem("Record state write requests",integer(setup.opt("record_state_write_requests"))?.toString() ?: UNKNOWN),
            DiagnosticItem("Audio notifications during muted setup",integer(setup.opt("muted_init_audio_notifications"))?.toString() ?: UNKNOWN),
            DiagnosticItem("Muted setup failure phase",(failure.opt("muted_init_failure_phase") as? String)?.let(mutedPhases::get) ?: UNKNOWN),
            DiagnosticItem("Muted setup failure reason",(failure.opt("muted_init_failure_reason") as? String)?.let(failureReasons::get) ?: UNKNOWN),
            DiagnosticItem("Failed reply payload length",integer(failure.opt("muted_init_failure_payload_length"))?.takeIf {it<=512}?.toString() ?: UNKNOWN),
        )
    }
}
