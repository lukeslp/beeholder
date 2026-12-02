package io.github.pablocollantes.releasethebee.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import io.github.pablocollantes.releasethebee.store.Settings

/**
 * A package replacement never connects. Boot resume needs consent for this owned release.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        val settings=Settings(ctx)
        if (!OwnedCollectorStartup.mayResumeFromBroadcast(intent.action,settings.ownedCollectorOptIn,settings.serviceEnabled,RtbService.hasPermissions(ctx))) return
        RtbService.send(ctx, RtbService.ACTION_START)
    }
}
