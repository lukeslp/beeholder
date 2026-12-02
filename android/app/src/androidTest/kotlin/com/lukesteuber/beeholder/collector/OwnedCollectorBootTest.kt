package com.lukesteuber.beeholder.collector

import android.content.ComponentName
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import io.github.pablocollantes.releasethebee.service.BootReceiver
import io.github.pablocollantes.releasethebee.service.RtbService
import io.github.pablocollantes.releasethebee.store.Settings
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.util.UUID

/** Direct receiver calls against synthetic prefs; every service start is intercepted.
 * No real service, BLE, owner provisioning, outbox or Keystore is opened. */
@RunWith(AndroidJUnit4::class)
class OwnedCollectorBootTest {
    @Test fun packagedCollectorConsentMatchesTheOwningApplicationRelease() {
        val context=androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().targetContext
        val installed=context.packageManager.getPackageInfo(context.packageName,0).versionName
        // Read the target APK's actual field instead of an inlined test-APK constant.
        val collector=context.classLoader.loadClass("io.github.pablocollantes.releasethebee.BuildConfig")
            .getField("VERSION_NAME").get(null)
        assertEquals(installed,collector)
        assertEquals(installed,com.lukesteuber.beeholder.BuildConfig.VERSION_NAME)
    }
    private class Fixture(context:Context):ContextWrapper(context),AutoCloseable {
        private val prefix="synthetic-owned-boot-${UUID.randomUUID()}"
        val starts=mutableListOf<Intent>()
        var permissions=true
        override fun getSharedPreferences(name:String,mode:Int):SharedPreferences=baseContext.getSharedPreferences("$prefix-$name",mode)
        override fun checkSelfPermission(permission:String)=if(permissions)PackageManager.PERMISSION_GRANTED else PackageManager.PERMISSION_DENIED
        override fun startForegroundService(service:Intent):ComponentName? {
            starts.add(Intent(service));return service.component
        }
        override fun close() {baseContext.deleteSharedPreferences("$prefix-settings")}
    }
    @Test fun legacyOrOldReleaseFlagsDoNotStartButCurrentExplicitConsentCanResumeOnBoot() {
        Fixture(ApplicationProvider.getApplicationContext()).use {fixture ->
            val settings=Settings(fixture);val receiver=BootReceiver()
            settings.serviceEnabled=true
            receiver.onReceive(fixture,Intent(Intent.ACTION_MY_PACKAGE_REPLACED))
            receiver.onReceive(fixture,Intent(Intent.ACTION_BOOT_COMPLETED))
            assertTrue(fixture.starts.isEmpty());assertFalse(settings.ownedCollectorOptIn)
            fixture.getSharedPreferences("settings",Context.MODE_PRIVATE).edit().putString("beeholder_owned_collector_build","synthetic-prior-owned-release").commit()
            receiver.onReceive(fixture,Intent(Intent.ACTION_BOOT_COMPLETED));assertTrue(fixture.starts.isEmpty())
            fixture.getSharedPreferences("settings",Context.MODE_PRIVATE).edit()
                .putString("beeholder_owned_collector_build","0.5.3-beeholder.2").commit()
            assertFalse(settings.ownedCollectorOptIn)
            receiver.onReceive(fixture,Intent(Intent.ACTION_BOOT_COMPLETED));assertTrue(fixture.starts.isEmpty())
            settings.enableOwnedCollectorFromUser();assertTrue(settings.ownedCollectorOptIn)
            receiver.onReceive(fixture,Intent(Intent.ACTION_MY_PACKAGE_REPLACED));assertTrue(fixture.starts.isEmpty())
            fixture.permissions=false;receiver.onReceive(fixture,Intent(Intent.ACTION_BOOT_COMPLETED));assertTrue(fixture.starts.isEmpty())
            fixture.permissions=true;receiver.onReceive(fixture,Intent(Intent.ACTION_BOOT_COMPLETED))
            assertEquals(1,fixture.starts.size);assertEquals(RtbService.ACTION_START,fixture.starts.single().action)
            assertEquals(RtbService::class.java.name,fixture.starts.single().component!!.className)
            settings.serviceEnabled=false
            receiver.onReceive(fixture,Intent(Intent.ACTION_BOOT_COMPLETED));assertEquals(1,fixture.starts.size)
        }
    }
}
