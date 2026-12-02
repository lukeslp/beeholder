package io.github.pablocollantes.releasethebee.sink

import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.Executors

class ProcessQueueRegistryTest {
    @Test fun uiAndServiceReceiveOneConstructorState() {
        val registry=ProcessQueueRegistry<Any>();var builds=0
        val first=registry.open("canonical-root") {builds++;Any()}
        assertSame(first,registry.open("canonical-root") {builds++;Any()});assertEquals(1,builds)
    }
    @Test fun failedConstructorCanRetryWithoutPublishingPartialState() {
        val registry=ProcessQueueRegistry<String>()
        assertThrows(IllegalStateException::class.java) {registry.open("root") {error("synthetic IO failure")}}
        assertEquals("recovered",registry.open("root") {"recovered"})
    }
    @Test fun newCollectorCannotClaimUntilPrecedingOwnerReleases() {
        val registry=ProcessQueueRegistry<Any>();val old=Any();val next=Any()
        registry.claim("root",old);registry.claim("root",old)
        assertThrows(IllegalStateException::class.java) {registry.claim("root",next)}
        registry.release(next)
        assertThrows(IllegalStateException::class.java) {registry.claim("root",next)}
        registry.release(old);registry.claim("root",next)
    }
    @Test fun releasingOwnerNeverWaitsForBlockedQueueConstruction() {
        val registry=ProcessQueueRegistry<Any>();val old=Any();val next=Any();registry.claim("root",old)
        val entered=CountDownLatch(1);val resume=CountDownLatch(1);val worker=Executors.newSingleThreadExecutor()
        try {
            val future=worker.submit<Any> {registry.open("root") {entered.countDown();check(resume.await(3,TimeUnit.SECONDS));Any()}}
            assertTrue(entered.await(3,TimeUnit.SECONDS))
            registry.release(old);registry.claim("root",next)
            resume.countDown();assertSame(future.get(3,TimeUnit.SECONDS),registry.open("root") {error("duplicate constructor")})
        } finally {resume.countDown();worker.shutdownNow()}
    }
}
