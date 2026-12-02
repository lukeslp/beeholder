package io.github.pablocollantes.releasethebee.service

import org.junit.Assert.*
import org.junit.Test

class OwnedCollectorStartupTest {
    @Test fun aLegacyEnabledCollectorCannotAuthorizeBootOrStickyRestore() {
        val owned=OwnedCollectorStartup.currentOptIn(null,"owned-release-20")
        assertFalse(OwnedCollectorStartup.mayResumeFromBroadcast("android.intent.action.BOOT_COMPLETED",owned,true,true))
        assertFalse(OwnedCollectorStartup.mayResume(owned,true,true))
    }
    @Test fun aNewReleaseCannotInheritConsentFromThePreviousRelease() {
        assertTrue(OwnedCollectorStartup.currentOptIn("owned-release-20","owned-release-20"))
        val upgraded=OwnedCollectorStartup.currentOptIn("owned-release-19","owned-release-20")
        assertFalse(upgraded);assertFalse(OwnedCollectorStartup.mayResume(upgraded,true,true))
        assertFalse(OwnedCollectorStartup.currentOptIn("",""))
    }
    @Test fun packageReplacementNeverConnectsEvenWithCurrentConsentAndPermissions() {
        for(action in listOf(null,"","android.intent.action.MY_PACKAGE_REPLACED","synthetic.other"))
            assertFalse(OwnedCollectorStartup.mayResumeFromBroadcast(action,true,true,true))
    }
    @Test fun currentUserConsentCanResumeOnlyTheStillEnabledPermittedCollector() {
        for(owned in listOf(false,true))for(enabled in listOf(false,true))for(permission in listOf(false,true)) {
            val expected=owned && enabled && permission
            assertEquals(expected,OwnedCollectorStartup.mayResume(owned,enabled,permission))
            assertEquals(expected,OwnedCollectorStartup.mayResumeFromBroadcast("android.intent.action.BOOT_COMPLETED",owned,enabled,permission))
        }
    }
}
