package com.lukesteuber.beeholder.nativehost

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/** Blocking durability is deliberate: read/permit probes must finish before it is released. */
class NativeMemoryPermitTest {
    @get:Rule val temporary=TemporaryFolder()
    private fun sync(dir:File) {FileChannel.open(dir.toPath(),StandardOpenOption.READ).use {it.force(true)}}
    @Test fun revokeAndReplacementFenceMemoryBeforeBlockedFsyncWithoutBlockingReaders() {
        for(replace in listOf(false,true))NativeHostFixture(temporary.newFolder()).use {f ->
            val block=AtomicBoolean(false);val entered=CountDownLatch(1);val resume=CountDownLatch(1)
            val authority=NativeAuthorityStore(temporary.newFolder(),f.key,{f.now},{dir ->
                if(block.get()){entered.countDown();check(resume.await(5,TimeUnit.SECONDS))};sync(dir)
            })
            val old=authority.enroll(f.enrollment);val executor=Executors.newFixedThreadPool(2)
            try {
                block.set(true)
                val mutation=executor.submit {if(replace)authority.enroll(f.enrollment("synthetic-native-reader-token-for-tests-0002")) else authority.revoke()}
                assertTrue(entered.await(2,TimeUnit.SECONDS))
                // These probes would time out against the old synchronized snapshot monitor.
                assertNull(executor.submit<AuthoritySnapshot?> {authority.snapshot()}.get(1,TimeUnit.SECONDS))
                executor.submit {assertThrows(NativeReadUnavailable::class.java){authority.requireCurrent(old)}}.get(1,TimeUnit.SECONDS)
                assertTrue(authority.epoch>old.binding.localEpoch)
                resume.countDown();mutation.get(3,TimeUnit.SECONDS)
                assertThrows(NativeReadUnavailable::class.java){authority.requireCurrent(old)}
                if(replace) {
                    val replacement=authority.snapshot()!!;assertTrue(replacement.binding.localEpoch>old.binding.localEpoch)
                    authority.enroll(f.enrollment)
                    assertThrows(NativeReadUnavailable::class.java){authority.requireCurrent(old)}
                } else assertNull(authority.snapshot())
            } finally {resume.countDown();executor.shutdownNow()}
        }
    }
    @Test fun failedAuthorityCommitCannotReloadPrecedingCredentialOnRestart() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val root=temporary.newFolder();var reject=false
            val authority=NativeAuthorityStore(root,f.key,{f.now},{dir ->if(reject)throw IOException("synthetic pending change fsync failure") else sync(dir)})
            val old=authority.enroll(f.enrollment);val before=File(root,"authority.enc").readBytes()
            reject=true;assertThrows(NativeReadUnavailable::class.java){authority.revoke()}
            assertArrayEquals(before,File(root,"authority.enc").readBytes())
            assertTrue(File(root,"authority-changing").isFile)
            assertThrows(NativeReadUnavailable::class.java){authority.requireCurrent(old)}
            val restart=NativeAuthorityStore(root,f.key,{f.now})
            assertThrows(NativeReadUnavailable::class.java){restart.snapshot()}
        }
    }
    @Test fun failedFinalAuthorityDirectorySyncRestoresRestartDenial() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val root=temporary.newFolder();var attempt=0;var rejectAt=Int.MAX_VALUE
            val authority=NativeAuthorityStore(root,f.key,{f.now},{dir ->
                attempt++;if(attempt==rejectAt)throw IOException("synthetic final authority directory failure") else sync(dir)
            })
            val old=authority.enroll(f.enrollment)
            // Intent, encrypted state, then intent unlink are the three directory syncs.
            rejectAt=attempt+3
            assertThrows(NativeReadUnavailable::class.java){authority.enroll(f.enrollment("synthetic-native-reader-token-for-tests-0002"))}
            assertThrows(NativeReadUnavailable::class.java){authority.requireCurrent(old)}
            assertTrue(File(root,"authority-changing").isFile)
            val restart=NativeAuthorityStore(root,f.key,{f.now})
            assertThrows(NativeReadUnavailable::class.java){restart.snapshot()}
        }
    }
    @Test fun audioPermitRejectsInvalidationWhileItsMarkerFsyncIsBlocked() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val block=AtomicBoolean(false);val entered=CountDownLatch(1);val resume=CountDownLatch(1)
            val store=EncryptedHostAudioStore(f.cacheRoot,f.key,f.authority,availableBytes={Long.MAX_VALUE/4},syncDirectory={dir ->
                if(block.get() && dir.name=="invalid"){entered.countDown();check(resume.await(5,TimeUnit.SECONDS))};sync(dir)
            })
            val wav=f.wav(1000);val manifest=f.manifest(wav)
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            store.openReader(manifest.source).use {reader ->
                val executor=Executors.newFixedThreadPool(2)
                try {
                    block.set(true);val mutation=executor.submit {store.invalidate(manifest.source)}
                    assertTrue(entered.await(2,TimeUnit.SECONDS))
                    executor.submit {assertThrows(HostSourceChanged::class.java){reader.permit.requireCurrent()}}.get(1,TimeUnit.SECONDS)
                    resume.countDown();mutation.get(3,TimeUnit.SECONDS)
                } finally {resume.countDown();executor.shutdownNow()}
            }
        }
    }
    @Test fun audioPermitRejectsAuthorityRevokeBeforeThatRevokeCanFinishFsync() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val block=AtomicBoolean(false);val entered=CountDownLatch(1);val resume=CountDownLatch(1)
            val authority=NativeAuthorityStore(temporary.newFolder(),f.key,{f.now},{dir ->
                if(block.get()){entered.countDown();check(resume.await(5,TimeUnit.SECONDS))};sync(dir)
            })
            authority.enroll(f.enrollment)
            val store=EncryptedHostAudioStore(temporary.newFolder(),f.key,authority,availableBytes={Long.MAX_VALUE/4})
            val wav=f.wav(1000);val original=f.manifest(wav);val manifest=original.copy(source=original.source.copy(binding=authority.snapshot()!!.binding))
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            store.openReader(manifest.source).use {reader ->
                val executor=Executors.newFixedThreadPool(2)
                try {
                    block.set(true);val mutation=executor.submit {authority.revoke()}
                    assertTrue(entered.await(2,TimeUnit.SECONDS))
                    executor.submit {assertThrows(NativeReadUnavailable::class.java){reader.permit.requireCurrent()}}.get(1,TimeUnit.SECONDS)
                    resume.countDown();mutation.get(3,TimeUnit.SECONDS)
                } finally {resume.countDown();executor.shutdownNow()}
            }
        }
    }
}
