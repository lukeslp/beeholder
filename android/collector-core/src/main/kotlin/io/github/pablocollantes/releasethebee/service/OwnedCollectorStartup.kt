package io.github.pablocollantes.releasethebee.service

/** A legacy enabled flag is never permission for the owned app/release to connect. */
object OwnedCollectorStartup {
    fun currentOptIn(marker:String?,build:String)=build.isNotBlank() && marker==build
    fun mayResume(ownedOptIn:Boolean,serviceEnabled:Boolean,hasPermissions:Boolean)=ownedOptIn && serviceEnabled && hasPermissions
    fun mayResumeFromBroadcast(action:String?,ownedOptIn:Boolean,serviceEnabled:Boolean,hasPermissions:Boolean)=
        action=="android.intent.action.BOOT_COMPLETED" && mayResume(ownedOptIn,serviceEnabled,hasPermissions)
}
