package com.lukesteuber.beeholder

import android.app.Application
import io.github.pablocollantes.releasethebee.service.AppStatus

class BeeholderApplication:Application() {
    val controller:ProductionController by lazy {ProductionController(this)}
    override fun onCreate() {
        super.onCreate()
        AppStatus.init(this)
        // No automatic connect, microphone command, inference, import or data cleanup.
        // Collector and playback initialize their encrypted stores when needed.
    }
}
