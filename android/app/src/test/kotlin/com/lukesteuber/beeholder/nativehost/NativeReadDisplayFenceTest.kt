package com.lukesteuber.beeholder.nativehost

import java.io.File
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class NativeReadDisplayFenceTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun delayedDisplayCannotRepopulateAfterRemoveOrReplacementBegins() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val fence=NativeReadDisplayFence();val old=fence.token();val binding=f.authority.snapshot()!!.binding
            assertTrue(fence.permits(old,binding,f.authority))
            fence.invalidate() // main thread clears the display before IO commits
            assertFalse(fence.permits(old,binding,f.authority))
            f.authority.revoke();assertFalse(fence.permits(fence.token(),binding,f.authority))
            f.authority.enroll(f.enrollment)
            assertFalse(fence.permits(fence.token(),binding,f.authority))
            assertTrue(fence.permits(fence.token(),f.authority.snapshot()!!.binding,f.authority))
        }
    }
    @Test fun expiryBetweenIoBuildAndMainPublicationDeniesTheOldDisplay() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val fence=NativeReadDisplayFence();val token=fence.token();val binding=f.authority.snapshot()!!.binding
            f.now+=601000
            assertFalse(fence.permits(token,binding,f.authority))
        }
    }
    @Test fun uncertainRevokeCommitCannotKeepPlaintextDisplayAuthorized() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            var fail=false
            val authority=NativeAuthorityStore(File(temporary.newFolder(),"authority"),f.key,{f.now}) {if(fail)throw java.io.IOException("Synthetic fsync failure")}
            authority.enroll(f.enrollment)
            val fence=NativeReadDisplayFence();val token=fence.token();val binding=authority.snapshot()!!.binding
            fail=true;assertThrows(NativeReadUnavailable::class.java) {authority.revoke()}
            assertFalse(fence.permits(token,binding,authority))
        }
    }
}
