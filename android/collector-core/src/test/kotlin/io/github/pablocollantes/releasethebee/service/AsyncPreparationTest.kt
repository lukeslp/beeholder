package io.github.pablocollantes.releasethebee.service

import org.junit.Assert.*
import org.junit.Test

class AsyncPreparationTest {
    private class Fixture {
        val work=ArrayDeque<()->Unit>();val main=ArrayDeque<()->Unit>()
        val ready=ArrayList<String>();val errors=ArrayList<String>();var builds=0
        val preparation=AsyncPreparation<String>({work.addLast(it)},{main.addLast(it)})
        fun start(value:String="prepared",fail:Boolean=false)=preparation.start({builds++;if(fail)error("synthetic failure");value},{ready+=it},{errors+=it.message.orEmpty()})
        fun finishWork() {while(work.isNotEmpty())work.removeFirst().invoke()}
        fun finishMain() {while(main.isNotEmpty())main.removeFirst().invoke()}
    }
    @Test fun stopBeforeWorkerStartsDoesNoIoOrConnect() {
        val f=Fixture();f.start();assertTrue(f.preparation.pending);f.preparation.cancel()
        f.finishWork();f.finishMain();assertEquals(0,f.builds);assertTrue(f.ready.isEmpty());assertFalse(f.preparation.pending)
    }
    @Test fun stopAfterIoButBeforeMainDeliveryNeverConnects() {
        val f=Fixture();f.start();f.finishWork();f.preparation.cancel();f.finishMain()
        assertEquals(1,f.builds);assertTrue(f.ready.isEmpty());assertTrue(f.errors.isEmpty())
    }
    @Test fun destroyFencesCompletionAndFutureStarts() {
        val f=Fixture();f.start();f.finishWork();f.preparation.destroy();assertFalse(f.start("late"));f.finishMain();assertTrue(f.ready.isEmpty())
    }
    @Test fun replacedTicketIgnoresOldSuccessAndOldFailure() {
        for(fail in listOf(false,true)) {
            val f=Fixture();f.start("old",fail);f.finishWork();f.preparation.cancel();f.start("new");f.finishWork();f.finishMain()
            assertEquals(listOf("new"),f.ready);assertTrue(f.errors.isEmpty())
        }
    }
    @Test fun duplicateStartDoesNotBuildTwoQueues() {
        val f=Fixture();assertTrue(f.start());assertFalse(f.start());f.finishWork();f.finishMain()
        assertEquals(1,f.builds);assertEquals(listOf("prepared"),f.ready);assertFalse(f.preparation.pending)
    }
    @Test fun failureReleasesPendingStateAndCanRetry() {
        val f=Fixture();f.start(fail=true);f.finishWork();f.finishMain();assertEquals(listOf("synthetic failure"),f.errors)
        assertTrue(f.start("retry"));f.finishWork();f.finishMain();assertEquals(listOf("retry"),f.ready)
    }
    @Test fun cancellationDuringBlockedIoReturnsWithoutWaitingAndFencesResult() {
        val work=java.util.concurrent.Executors.newSingleThreadExecutor();val posts=java.util.concurrent.ConcurrentLinkedQueue<()->Unit>()
        val entered=java.util.concurrent.CountDownLatch(1);val resume=java.util.concurrent.CountDownLatch(1)
        val p=AsyncPreparation<String>({work.execute(it)},{posts.add(it)})
        var connected=false
        try {
            p.start({entered.countDown();check(resume.await(3,java.util.concurrent.TimeUnit.SECONDS));"ready"},{connected=true},{throw AssertionError(it)})
            assertTrue(entered.await(3,java.util.concurrent.TimeUnit.SECONDS));p.cancel();assertFalse(p.pending)
            resume.countDown();work.shutdown();assertTrue(work.awaitTermination(3,java.util.concurrent.TimeUnit.SECONDS))
            while(posts.isNotEmpty())posts.remove().invoke();assertFalse(connected)
        } finally {resume.countDown();work.shutdownNow()}
    }    @Test fun destroyBeforeDelayedClaimPreventsDeadOwnerLease() {
        val executor=java.util.concurrent.Executors.newSingleThreadExecutor()
        val posts=java.util.concurrent.ConcurrentLinkedQueue<()->Unit>()
        val entered=java.util.concurrent.CountDownLatch(1);val resume=java.util.concurrent.CountDownLatch(1)
        val registry=io.github.pablocollantes.releasethebee.sink.ProcessQueueRegistry<String>()
        val dead=Any();val current=Any();var claimed=true;var connected=false
        val p=AsyncPreparation<String>({executor.execute(it)},{posts.add(it)})
        try {
            p.startGuarded({guard ->
                entered.countDown();check(resume.await(3,java.util.concurrent.TimeUnit.SECONDS))
                claimed=guard {registry.claim("root",dead)};"unused"
            },{connected=true},{throw AssertionError(it)})
            assertTrue(entered.await(3,java.util.concurrent.TimeUnit.SECONDS))
            p.destroy();registry.release(dead);registry.claim("root",current)
            resume.countDown();executor.shutdown();assertTrue(executor.awaitTermination(3,java.util.concurrent.TimeUnit.SECONDS))
            while(posts.isNotEmpty())posts.remove().invoke()
            assertFalse(claimed);assertFalse(connected)
            registry.claim("root",current)
            assertThrows(IllegalStateException::class.java) {registry.claim("root",dead)}
        } finally {resume.countDown();executor.shutdownNow()}
    }
    @Test fun cancelledTicketCannotClaimAfterReplacementStarts() {
        val tasks=ArrayDeque<()->Unit>();val posts=ArrayDeque<()->Unit>();val registry=io.github.pablocollantes.releasethebee.sink.ProcessQueueRegistry<String>()
        val old=Any();val next=Any();var oldGuard:(((()->Unit)->Boolean))?=null
        val p=AsyncPreparation<String>({tasks.addLast(it)},{posts.addLast(it)})
        p.startGuarded({guard ->oldGuard=guard;"old"},{},{})
        tasks.removeFirst().invoke();p.cancel()
        p.startGuarded({guard ->assertTrue(guard {registry.claim("root",next)});"new"},{},{})
        tasks.removeFirst().invoke()
        assertFalse(oldGuard!! {registry.claim("root",old)})
        registry.claim("root",next)
    }

}
