package io.github.pablocollantes.releasethebee.service

import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class LinkLifecycleTest {
    private class Scheduler {
        data class Task(val at:Long,val order:Long,val body:()->Unit)
        var now=0L;private var order=0L
        private val tasks=ArrayList<Task>()
        fun post(body:()->Unit) {tasks+=Task(now,++order,body)}
        fun later(ms:Long,body:()->Unit) {tasks+=Task(now+ms,++order,body)}
        fun one():Boolean {
            val next=tasks.filter {it.at<=now}.minWithOrNull(compareBy<Task>{it.at}.thenBy{it.order}) ?: return false
            tasks.remove(next);next.body();return true
        }
        fun ready() {var count=0;while(one())check(++count<1000)}
        fun advance(ms:Long) {now+=ms;ready()}
    }
    private class FakeLink(val epoch:Long) {
        var stops=0;var releases=0
        var stopped:(()->Unit)?=null
        var released:((Boolean)->Unit)?=null
    }
    private class Harness(asyncFinality:Boolean=false) {
        val scheduler=Scheduler()
        val links=ArrayList<FakeLink>()
        val events=ArrayList<String>()
        val problems=ArrayList<String>()
        var autoRelease=true
        var releaseResult=true
        var throwStop=false
        var throwRelease=false
        var throwCreate=false
        var throwStart=false
        var throwFinal=false
        var finalizations=0
        var frames=0
        var framesAtFinal=-1
        var finishFinality:((Boolean)->Unit)?=null
        val life=LinkLifecycle<FakeLink>(
            post=scheduler::post,later=scheduler::later,
            create={epoch ->if(throwCreate)error("synthetic create failure");FakeLink(epoch).also {links+=it;events+="create:${it.epoch}"}},
            start={link ->events+="start:${link.epoch}";if(throwStart)error("synthetic start failure")},
            stop={link,done ->link.stops++;events+="stop:${link.epoch}";link.stopped=done;if(throwStop)error("synthetic stop failure")},
            release={link,done ->
                link.releases++;events+="release:${link.epoch}";link.released=done
                if(throwRelease)error("synthetic release failure")
                if(autoRelease)done(releaseResult)
            },
            finalizeStream={reason ->finalizations++;framesAtFinal=frames;events+="final:$reason";if(throwFinal)error("synthetic final failure")},
            activeChanged={link ->events+="active:${link?.epoch}"},problem={problems+=it},
            awaitFinalized=if(asyncFinality) ({done ->finishFinality=done}) else null,
        )
        fun initial():FakeLink {assertTrue(life.connect());scheduler.ready();return links.last()}
        fun stopDone(link:FakeLink) {link.stopped!!.invoke();scheduler.ready()}
    }

    @Test fun `hardware retirement proceeds while durable finality remains pending`() {
        val h=Harness(asyncFinality=true);val old=h.initial();h.life.streamStarted(old.epoch){}
        val outcomes=ArrayList<LinkLifecycle.Outcome>()
        h.life.disconnect {outcomes+=it}
        assertEquals(1,old.stops);assertFalse(h.life.event(old.epoch){error("retired frame")})
        h.stopDone(old);assertTrue(outcomes.isEmpty());assertEquals(1,h.life.ownedLinks())
        h.finishFinality!!.invoke(true);h.scheduler.ready()
        assertEquals(listOf(LinkLifecycle.Outcome.CLOSED),outcomes);assertEquals(0,h.life.ownedLinks())
    }

    @Test fun `asynchronous finality failure refuses closure success and replacement`() {
        val h=Harness(asyncFinality=true);val old=h.initial();h.life.streamStarted(old.epoch){}
        val outcomes=ArrayList<LinkLifecycle.Outcome>()
        h.life.disconnect {outcomes+=it};h.stopDone(old)
        h.finishFinality!!.invoke(false);h.scheduler.ready()
        assertEquals(listOf(LinkLifecycle.Outcome.FAILED),outcomes)
        assertFalse(h.life.connect());assertEquals(1,h.links.size)
    }

    @Test fun `held old stop callback cannot resurrect a cancelled Connect`() {
        val h=Harness();val old=h.initial();assertTrue(h.life.connect())
        val outcomes=ArrayList<LinkLifecycle.Outcome>();h.life.disconnect {outcomes+=it}
        assertTrue(outcomes.isEmpty());assertEquals(1,old.stops)
        h.stopDone(old)
        assertEquals(listOf(LinkLifecycle.Outcome.CLOSED),outcomes)
        assertEquals(1,h.links.size);assertEquals(1,old.releases);assertEquals(0,h.life.ownedLinks())
        old.stopped!!.invoke();h.scheduler.ready();assertEquals(1,h.links.size);assertEquals(1,old.releases)
    }

    @Test fun `queued replacement creation rechecks intent after cancellation`() {
        val h=Harness();val old=h.initial();h.life.connect();old.stopped!!.invoke()
        assertTrue(h.scheduler.one()) // stop completion, release callback queued
        assertTrue(h.scheduler.one()) // released; replacement creation queued
        val outcomes=ArrayList<LinkLifecycle.Outcome>();h.life.disconnect {outcomes+=it}
        h.scheduler.ready()
        assertEquals(1,h.links.size);assertEquals(listOf(LinkLifecycle.Outcome.CLOSED),outcomes)
    }

    @Test fun `replacement created first must close before Disconnect is acknowledged`() {
        val h=Harness();val old=h.initial();h.life.connect();h.stopDone(old)
        val replacement=h.links.last();assertNotSame(old,replacement)
        h.autoRelease=false
        val outcomes=ArrayList<LinkLifecycle.Outcome>();h.life.disconnect {outcomes+=it}
        replacement.stopped!!.invoke();h.scheduler.ready()
        assertTrue(outcomes.isEmpty());assertEquals(1,replacement.releases)
        replacement.released!!.invoke(true);h.scheduler.ready()
        assertEquals(listOf(LinkLifecycle.Outcome.CLOSED),outcomes)
        assertEquals(0,h.life.ownedLinks());assertEquals(1,old.stops);assertEquals(1,replacement.stops)
    }

    @Test fun `later native Stop cancels an earlier reload continuation`() {
        val h=Harness();val old=h.initial();val outcomes=ArrayList<LinkLifecycle.Outcome>()
        h.life.disconnect(requireCurrent=true) {result ->outcomes+=result;if(result==LinkLifecycle.Outcome.CLOSED)h.life.connect()}
        h.life.disconnect(requireCurrent=true) {outcomes+=it}
        h.stopDone(old)
        assertEquals(listOf(LinkLifecycle.Outcome.SUPERSEDED,LinkLifecycle.Outcome.CLOSED),outcomes)
        assertEquals(1,h.links.size);assertEquals(1,old.stops)
    }

    @Test fun `repeated Stop and destroy retain retiring ownership and stop once`() {
        val h=Harness();val old=h.initial();h.autoRelease=false
        val outcomes=ArrayList<LinkLifecycle.Outcome>()
        h.life.disconnect {outcomes+=it};h.life.disconnect {outcomes+=it}
        h.life.destroy {outcomes+=it};h.life.destroy {outcomes+=it}
        assertEquals(1,old.stops);assertEquals(1,old.releases);assertTrue(outcomes.isEmpty())
        assertFalse(h.life.connect());assertFalse(h.life.event(old.epoch){error("retired callback")})
        old.released!!.invoke(true);h.scheduler.ready()
        assertEquals(4,outcomes.size);assertTrue(outcomes.all {it==LinkLifecycle.Outcome.CLOSED})
        old.stopped!!.invoke();h.scheduler.ready();assertEquals(1,old.releases);assertEquals(1,h.links.size)
    }

    @Test fun `destroy invalidates creation that has not run`() {
        val h=Harness();h.life.connect();val outcomes=ArrayList<LinkLifecycle.Outcome>()
        h.life.destroy {outcomes+=it};h.scheduler.ready()
        assertTrue(h.links.isEmpty());assertEquals(listOf(LinkLifecycle.Outcome.CLOSED),outcomes)
        assertFalse(h.life.connect())
    }

    @Test fun `stream finalizes once before its listener is retired and old callbacks drop`() {
        val h=Harness();val old=h.initial()
        assertTrue(h.life.streamStarted(old.epoch){h.events+="stream"})
        assertTrue(h.life.event(old.epoch){h.frames++})
        h.life.disconnect {}
        assertEquals(1,h.finalizations);assertEquals(1,h.framesAtFinal)
        assertTrue(h.events.indexOf("final:disconnected")<h.events.indexOf("active:null"))
        assertFalse(h.life.event(old.epoch){h.frames++})
        assertFalse(h.life.streamStarted(old.epoch){error("reopen")})
        assertFalse(h.life.streamEnded(old.epoch){h.finalizations++})
        h.stopDone(old);assertEquals(1,h.finalizations);assertEquals(1,h.frames)
    }

    @Test fun `natural stream end is not finalized again on retirement`() {
        val h=Harness();val old=h.initial()
        h.life.streamStarted(old.epoch){}
        assertTrue(h.life.streamEnded(old.epoch){h.finalizations++})
        assertFalse(h.life.streamEnded(old.epoch){h.finalizations++})
        h.life.disconnect {};h.stopDone(old);assertEquals(1,h.finalizations)
    }

    @Test fun `callback already executing finishes before retirement closes its stream`() {
        val h=Harness();val old=h.initial();h.life.streamStarted(old.epoch){}
        val entered=CountDownLatch(1);val release=CountDownLatch(1);val cancelling=CountDownLatch(1)
        val pool=Executors.newFixedThreadPool(2)
        try {
            val event=pool.submit<Boolean> {h.life.event(old.epoch){entered.countDown();check(release.await(5,TimeUnit.SECONDS));h.frames++}}
            assertTrue(entered.await(5,TimeUnit.SECONDS))
            val stop=pool.submit {cancelling.countDown();h.life.disconnect {}}
            assertTrue(cancelling.await(5,TimeUnit.SECONDS))
            assertThrows(java.util.concurrent.TimeoutException::class.java){stop.get(150,TimeUnit.MILLISECONDS)}
            release.countDown();assertTrue(event.get(5,TimeUnit.SECONDS));stop.get(5,TimeUnit.SECONDS)
            assertEquals(1,h.framesAtFinal);assertEquals(1,h.finalizations)
            assertFalse(h.life.event(old.epoch){h.frames++})
        } finally {release.countDown();pool.shutdownNow();pool.awaitTermination(5,TimeUnit.SECONDS)}
    }

    @Test fun `stop failure falls back to verified release without claiming early closure`() {
        val h=Harness();val old=h.initial();h.throwStop=true;h.autoRelease=false
        val outcomes=ArrayList<LinkLifecycle.Outcome>();h.life.disconnect {outcomes+=it}
        assertTrue(outcomes.isEmpty());assertEquals(1,old.stops);assertEquals(1,old.releases)
        old.released!!.invoke(true);h.scheduler.ready();assertEquals(listOf(LinkLifecycle.Outcome.CLOSED),outcomes)
    }

    @Test fun `missing stop callback forces release and late stop cannot restart`() {
        val h=Harness();val old=h.initial();val outcomes=ArrayList<LinkLifecycle.Outcome>()
        h.life.connect();h.life.disconnect {outcomes+=it}
        h.scheduler.advance(3000)
        assertEquals(listOf(LinkLifecycle.Outcome.CLOSED),outcomes);assertEquals(1,old.stops);assertEquals(1,old.releases)
        old.stopped!!.invoke();h.scheduler.ready();assertEquals(1,h.links.size)
    }

    @Test fun `release failure retains ownership and refuses success or replacement`() {
        val h=Harness();val old=h.initial();h.releaseResult=false
        val outcomes=ArrayList<LinkLifecycle.Outcome>();h.life.disconnect {outcomes+=it};h.stopDone(old)
        assertEquals(listOf(LinkLifecycle.Outcome.FAILED),outcomes);assertEquals(1,h.life.ownedLinks())
        assertFalse(h.life.connect());assertFalse(h.life.event(old.epoch){error("failed link callback")})
        assertEquals(listOf("closure_unconfirmed"),h.problems)
    }

    @Test fun `missing release callback fails and late result cannot silently revive intent`() {
        val h=Harness();val old=h.initial();h.autoRelease=false
        val outcomes=ArrayList<LinkLifecycle.Outcome>();h.life.disconnect {outcomes+=it};h.stopDone(old)
        h.scheduler.advance(3000)
        assertEquals(listOf(LinkLifecycle.Outcome.FAILED),outcomes);assertFalse(h.life.connect())
        old.released!!.invoke(true);h.scheduler.ready()
        assertEquals(listOf(LinkLifecycle.Outcome.FAILED),outcomes);assertEquals(1,h.links.size)
    }

    @Test fun `factory and start failures do not create an unowned replacement`() {
        val h=Harness();h.throwCreate=true;h.life.connect();h.scheduler.ready()
        assertTrue(h.links.isEmpty());assertEquals(listOf("creation_failed"),h.problems)
        val outcomes=ArrayList<LinkLifecycle.Outcome>();h.life.disconnect {outcomes+=it}
        assertEquals(listOf(LinkLifecycle.Outcome.CLOSED),outcomes)
        h.throwCreate=false;h.throwStart=true;h.life.connect();h.scheduler.ready()
        val failed=h.links.last();assertEquals(1,failed.stops)
        h.life.disconnect {outcomes+=it};h.stopDone(failed)
        assertEquals(0,h.life.ownedLinks());assertEquals(1,failed.releases)
        assertEquals(1,h.links.size)
    }

    @Test fun `finalization failure never reports successful durable cancellation`() {
        val h=Harness();val old=h.initial();h.life.streamStarted(old.epoch){};h.throwFinal=true
        val outcomes=ArrayList<LinkLifecycle.Outcome>();h.life.disconnect {outcomes+=it};h.stopDone(old)
        assertEquals(listOf(LinkLifecycle.Outcome.FAILED),outcomes);assertEquals(1,h.finalizations)
        assertFalse(h.life.event(old.epoch){error("reopened failed source")});assertFalse(h.life.connect())
        assertEquals(0,h.life.ownedLinks())
    }

    @Test fun `cancellation capability is explicit and does not imply handshake Mute`() {
        val status=CollectorEvidence {0}.message("ready",0,0,"connected",0,null)
        assertEquals("retired_link_epoch",status.getString("connection_cancellation"))
        assertEquals("independent_state_write",status.getString("command_ack_tracking"))
    }
    @Test fun `new connection intent supersedes an unfinished disconnect without losing old ownership`() {
        val h=Harness();val old=h.initial();val outcomes=ArrayList<LinkLifecycle.Outcome>()
        h.life.disconnect {outcomes+=it};h.life.connect()
        assertEquals(listOf(LinkLifecycle.Outcome.SUPERSEDED),outcomes)
        assertEquals(1,h.life.ownedLinks());assertEquals(1,h.links.size)
        h.stopDone(old)
        assertEquals(2,h.links.size);assertEquals(1,old.stops);assertEquals(1,old.releases)
    }

    @Test fun `release exception is a failure with retained ownership rather than a false closed receipt`() {
        val h=Harness();val old=h.initial();h.throwRelease=true
        val outcomes=ArrayList<LinkLifecycle.Outcome>();h.life.disconnect {outcomes+=it};h.stopDone(old)
        assertEquals(listOf(LinkLifecycle.Outcome.FAILED),outcomes)
        assertEquals(1,h.life.ownedLinks());assertFalse(h.life.connect())
    }

    @Test fun `queued old failure cannot affect a later connection command`() {
        val h=Harness();val old=h.initial();var failuresDelivered=0
        // Stop and a later Connect are already ahead of this BLE-side failure
        // on the service queue. Delivery must recheck epoch when it executes.
        h.scheduler.post {h.life.disconnect {}}
        h.scheduler.post {h.life.connect()}
        h.life.postEvent(old.epoch) {failuresDelivered++}
        h.scheduler.ready()
        assertEquals(0,failuresDelivered)
        h.stopDone(old)
        val current=h.links.last();assertNotSame(old,current)
        h.life.postEvent(current.epoch) {failuresDelivered++};h.scheduler.ready()
        assertEquals(1,failuresDelivered)
    }

}
