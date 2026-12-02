package io.github.pablocollantes.releasethebee.service

import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

class ControlIoTest {
    @Test fun `ownership release follows admitted writes and fencing rejects late continuations`() {
        val io=ControlIo();val entered=CountDownLatch(1);val release=CountDownLatch(1);val closed=CountDownLatch(1)
        val events=CopyOnWriteArrayList<String>()
        try {
            assertTrue(io.execute {entered.countDown();check(release.await(5,TimeUnit.SECONDS));events+="write"})
            assertTrue(entered.await(5,TimeUnit.SECONDS))
            io.closeAfterQueued {events+="ownership released";closed.countDown()}
            assertFalse(io.execute {events+="late write"})
            assertFalse(closed.await(100,TimeUnit.MILLISECONDS))
            release.countDown();assertTrue(closed.await(5,TimeUnit.SECONDS))
            assertEquals(listOf("write","ownership released"),events.toList())
        } finally {release.countDown();io.shutdown()}
    }

    @Test fun `new owned setup resumes IO only after the preceding barrier`() {
        val io=ControlIo();val retired=CountDownLatch(1);val newWrite=CountDownLatch(1)
        try {
            io.closeAfterQueued {retired.countDown()};assertTrue(retired.await(5,TimeUnit.SECONDS))
            assertFalse(io.execute {fail("Closed instance admitted a write")})
            io.resume();assertTrue(io.execute {newWrite.countDown()});assertTrue(newWrite.await(5,TimeUnit.SECONDS))
            io.shutdown();assertFalse(io.execute {fail("Retired worker admitted a write")})
        } finally {io.shutdown()}
    }
}
