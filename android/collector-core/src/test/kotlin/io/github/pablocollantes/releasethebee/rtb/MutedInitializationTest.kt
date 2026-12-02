package io.github.pablocollantes.releasethebee.rtb

import org.junit.Assert.*
import org.junit.Test

class MutedInitializationTest {
    /** Fake ATT completions have local tokens. Parsed wire replies have ONLY opcode/payload. */
    private class Harness(private val autoSubmit:Boolean=true) {
        val machine=MutedInitialization()
        val requests=mutableListOf<MutedInitialization.Request>()
        val wire=mutableListOf<ByteArray>()
        val ready=mutableListOf<ByteArray>()
        val observations=mutableListOf<MutedInitialization.Effect.ObservedMuted>()
        val failures=mutableListOf<MutedInitialization.Failure>()
        val waits=mutableListOf<MutedInitialization.Effect.Wait>()
        var now=100L
        fun apply(effects:List<MutedInitialization.Effect>) {
            effects.forEach {when(it) {
                is MutedInitialization.Effect.Send -> {
                    requests+=it.request
                    if(autoSubmit)machine.writeStarted(it.request)
                    wire+=when(it.request.operation) {
                        MutedInitialization.Operation.MUTE -> RtbProtocol.setDeviceState(RtbProtocol.STATE_MUTE)
                        MutedInitialization.Operation.NONCE -> RtbProtocol.getSessionNonce()
                        MutedInitialization.Operation.STATE -> RtbProtocol.getDeviceState()
                    }
                }
                is MutedInitialization.Effect.ObservedMuted -> observations+=it
                is MutedInitialization.Effect.Ready -> ready+=it.nonce
                is MutedInitialization.Effect.Failed -> failures+=it.reason
                is MutedInitialization.Effect.Wait -> waits+=it
            } }
        }
        fun start(generation:Long=1,subscriptions:Boolean=true)=apply(machine.begin(generation,subscriptions,now))
        fun written(token:MutedInitialization.Request=requests.last(),success:Boolean=true) {
            machine.writeStarted(token)
            apply(machine.writeCompleted(token,success,now))
        }
        fun reply(op:Int=requests.last().operation.opcode,payload:ByteArray=byteArrayOf(0),generation:Long=machine.generation) {
            val packet=byteArrayOf(0,0x80.toByte(),(op and 255).toByte(),(op shr 8).toByte())+payload
            val parsed=RtbProtocol.parse(packet) as Reply.Ok
            apply(machine.reply(generation,parsed.op,parsed.payload,now))
        }
        fun complete(payload:ByteArray=byteArrayOf(0)) {written();reply(payload=payload)}
        fun tick(at:Long,token:MutedInitialization.Effect.Wait=waits.last()) {now=at;apply(machine.tick(token.generation,token.epoch,at))}
        fun throughNonce() {start();complete();complete(ByteArray(12){it.toByte()})}
        fun throughState() {throughNonce();complete();complete(byteArrayOf(0,1))}
        fun assertNoRecord() {
            assertTrue(wire.isNotEmpty())
            wire.forEach {bytes ->
                val op=(bytes[0].toInt() and 255) or ((bytes[1].toInt() and 255) shl 8)
                assertTrue(op in setOf(RtbProtocol.OP_SET_DEVICE_STATE,RtbProtocol.OP_GET_SESSION_NONCE,RtbProtocol.OP_GET_DEVICE_STATE))
                if(op==RtbProtocol.OP_SET_DEVICE_STATE)assertArrayEquals(RtbProtocol.setDeviceState(0),bytes)
            }
        }
    }

    @Test fun `success requests only mute nonce mute state and commits after settle`() {
        val h=Harness();h.throughState()
        assertEquals(MutedInitialization.Phase.SETTLE,h.machine.phase)
        assertTrue(h.ready.isEmpty())
        assertEquals(listOf(MutedInitialization.Operation.MUTE,MutedInitialization.Operation.NONCE,MutedInitialization.Operation.MUTE,MutedInitialization.Operation.STATE),h.requests.map {it.operation})
        h.tick(1599);assertTrue(h.ready.isEmpty())
        h.tick(1600);assertEquals(MutedInitialization.Phase.READY,h.machine.phase)
        assertArrayEquals(ByteArray(12){it.toByte()},h.ready.single())
        assertTrue(h.failures.isEmpty());h.assertNoRecord()
    }

    @Test fun `reply before ATT completion waits for the real completion`() {
        val h=Harness();h.start()
        h.reply();assertEquals(1,h.requests.size)
        h.written();assertEquals(MutedInitialization.Operation.NONCE,h.requests.last().operation)
        val nonce=ByteArray(12){7};h.reply(payload=nonce);nonce.fill(9)
        assertEquals(2,h.requests.size)
        h.written();assertEquals(MutedInitialization.Operation.MUTE,h.requests.last().operation)
        h.complete();h.complete(byteArrayOf(0,1));h.tick(1600)
        assertArrayEquals(ByteArray(12){7},h.ready.single());h.assertNoRecord()
    }

    @Test fun `both subscription confirmations are required before sending any request`() {
        val h=Harness();h.start(subscriptions=false)
        assertEquals(listOf(MutedInitialization.Failure.SUBSCRIPTION),h.failures)
        assertTrue(h.requests.isEmpty());assertTrue(h.ready.isEmpty())
    }

    @Test fun `write refusal at each stage fails without ready`() {
        repeat(4) {stage ->
            val h=Harness();h.start()
            repeat(stage) {index ->h.complete(if(index==1)ByteArray(12) else byteArrayOf(0))}
            h.written(success=false)
            assertEquals(listOf(MutedInitialization.Failure.WRITE),h.failures)
            assertTrue(h.ready.isEmpty());h.assertNoRecord()
        }
    }

    @Test fun `both mute rejections fail rather than publishing muted ready`() {
        repeat(2) {mute ->
            val h=Harness();if(mute==0)h.start() else h.throughNonce()
            h.apply(h.machine.rejected(1,RtbProtocol.OP_SET_DEVICE_STATE))
            assertEquals(listOf(MutedInitialization.Failure.REJECTED),h.failures)
            assertTrue(h.ready.isEmpty());h.assertNoRecord()
        }
    }

    @Test fun `nonce and state rejection also fail closed`() {
        repeat(2) {which ->
            val h=Harness();h.start();h.complete()
            if(which==1) {h.complete(ByteArray(12));h.complete()}
            h.apply(h.machine.rejected(1,h.requests.last().operation.opcode))
            assertEquals(listOf(MutedInitialization.Failure.REJECTED),h.failures)
            assertTrue(h.ready.isEmpty());h.assertNoRecord()
        }
    }

    @Test fun `nonce must have exactly twelve bytes including early replies`() {
        listOf(0,1,11,13,512).forEach {size ->
            listOf(false,true).forEach {early ->
                val h=Harness();h.start();h.complete()
                if(!early)h.written()
                h.reply(payload=ByteArray(size))
                assertEquals(listOf(MutedInitialization.Failure.MALFORMED_NONCE),h.failures)
                assertTrue(h.ready.isEmpty());h.assertNoRecord()
            }
        }
    }

    @Test fun `state query requires exactly state and codec bytes`() {
        listOf(ByteArray(0),byteArrayOf(0),byteArrayOf(0,1,0)).forEach {payload ->
            val h=Harness();h.throughNonce();h.complete();h.complete(payload)
            assertEquals(MutedInitialization.Failure.MALFORMED_STATE,h.failures.single())
            assertTrue(h.ready.isEmpty());h.assertNoRecord()
        }
    }

    @Test fun `state query rejects every nonmute state even with AAC codec`() {
        listOf(1,2,3,4,255).forEach {state ->
            val h=Harness();h.throughNonce();h.complete();h.complete(byteArrayOf(state.toByte(),1))
            assertEquals(MutedInitialization.Failure.UNEXPECTED_STATE,h.failures.single())
            assertTrue(h.ready.isEmpty());h.assertNoRecord()
        }
    }

    @Test fun `state query distinguishes unsupported codecs from wrong state or shape`() {
        listOf(0,2,255).forEach {codec ->
            val h=Harness();h.throughNonce();h.complete();h.complete(byteArrayOf(0,codec.toByte()))
            assertEquals(MutedInitialization.Failure.UNSUPPORTED_CODEC,h.failures.single())
            assertTrue(h.ready.isEmpty());h.assertNoRecord()
        }
    }

    @Test fun `timeout of every outstanding request fails and later replies do not resume`() {
        repeat(4) {stage ->
            val h=Harness();h.start()
            repeat(stage) {index ->h.complete(if(index==1)ByteArray(12) else byteArrayOf(0))}
            val token=h.requests.last();h.tick(8100)
            h.written(token);h.reply(op=token.operation.opcode,payload=when(stage){1->ByteArray(12);3->byteArrayOf(0,1);else->byteArrayOf(0)})
            assertEquals(listOf(MutedInitialization.Failure.TIMEOUT),h.failures)
            assertTrue(h.ready.isEmpty());h.assertNoRecord()
        }
    }

    @Test fun `mute stop or disconnect cancellation invalidates all late completions`() {
        repeat(5) {stage ->
            val h=Harness();h.start()
            repeat(stage.coerceAtMost(4)) {index ->h.complete(when(index){1->ByteArray(12);3->byteArrayOf(0,1);else->byteArrayOf(0)})}
            val token=h.requests.last();val wait=h.waits.last();val count=h.requests.size
            h.machine.cancel();h.written(token);h.reply(op=token.operation.opcode,payload=byteArrayOf(0,1))
            h.tick(9000,wait)
            assertEquals(MutedInitialization.Phase.CANCELLED,h.machine.phase)
            assertEquals(count,h.requests.size);assertTrue(h.ready.isEmpty());h.assertNoRecord()
        }
    }

    @Test fun `failed or cancelled initialization cannot restart on the same GATT`() {
        val h=Harness();h.start();h.machine.cancel();val count=h.requests.size
        h.start();assertEquals(count,h.requests.size)
        h.start(2);assertEquals(count+1,h.requests.size)
        assertEquals(MutedInitialization.Phase.PRE_MUTE,h.machine.phase);h.assertNoRecord()
    }

    @Test fun `old GATT replies write completions and timers cannot change a new initialization`() {
        val h=Harness();h.start();val oldWrite=h.requests.single();val oldTimer=h.waits.single()
        h.machine.cancel();h.start(2)
        h.written(oldWrite);h.reply(generation=1);h.tick(8100,oldTimer)
        assertEquals(MutedInitialization.Phase.PRE_MUTE,h.machine.phase)
        assertTrue(h.failures.isEmpty());assertTrue(h.ready.isEmpty());assertEquals(2,h.requests.size)
        h.now=200;h.complete();assertEquals(MutedInitialization.Phase.NONCE,h.machine.phase);h.assertNoRecord()
    }

    @Test fun `unexpected recording state or audio aborts every preparation stage`() {
        listOf(MutedInitialization.Failure.UNEXPECTED_STATE,MutedInitialization.Failure.AUDIO,MutedInitialization.Failure.INPUT).forEach {reason ->
            repeat(5) {stage ->
                val h=Harness();h.start()
                repeat(stage.coerceAtMost(4)) {index ->h.complete(when(index){1->ByteArray(12);3->byteArrayOf(0,1);else->byteArrayOf(0)})}
                h.apply(h.machine.unexpected(1,reason));h.tick(2000)
                assertEquals(listOf(reason),h.failures);assertTrue(h.ready.isEmpty());h.assertNoRecord()
            }
        }
    }

    @Test fun `unsolicited reads and stale settle timers cannot substitute for requested state evidence`() {
        val h=Harness();h.start();val oldTimer=h.waits.single()
        h.reply(op=RtbProtocol.OP_GET_DEVICE_STATE,payload=byteArrayOf(0,1))
        assertEquals(MutedInitialization.Phase.PRE_MUTE,h.machine.phase)
        h.complete();h.complete(ByteArray(12));h.complete()
        h.tick(1600,oldTimer)
        assertTrue(h.ready.isEmpty());assertEquals(MutedInitialization.Phase.STATE,h.machine.phase)
        h.complete(byteArrayOf(0,1));assertEquals(1,h.ready.size);h.assertNoRecord()
    }

    @Test fun `same-GATT duplicate mute ACK is ambiguous but cannot replace final state read`() {
        val h=Harness();h.throughNonce()
        // This real-shaped opcode-only reply could be a duplicate of the first Mute.
        h.reply(op=RtbProtocol.OP_SET_DEVICE_STATE)
        h.written()
        assertEquals(MutedInitialization.Phase.STATE,h.machine.phase)
        h.tick(1600)
        assertTrue(h.ready.isEmpty())
        h.written();h.reply(payload=byteArrayOf(1,1))
        assertEquals(listOf(MutedInitialization.Failure.UNEXPECTED_STATE),h.failures)
        assertTrue(h.ready.isEmpty());h.assertNoRecord()
    }

    @Test fun `state reply before its request is submitted cannot become fresh read evidence`() {
        val h=Harness(autoSubmit=false);h.start();h.complete();h.complete(ByteArray(12));h.complete()
        assertEquals(MutedInitialization.Phase.STATE,h.machine.phase)
        h.reply(payload=byteArrayOf(0,1));h.tick(1600)
        assertTrue(h.ready.isEmpty())
        h.written();assertTrue(h.ready.isEmpty())
        h.reply(payload=byteArrayOf(1,1))
        assertEquals(listOf(MutedInitialization.Failure.UNEXPECTED_STATE),h.failures);h.assertNoRecord()
    }

    @Test fun `late mute rejection during nonce or settle fails conservatively`() {
        repeat(2) {stage ->
            val h=Harness();if(stage==0){h.start();h.complete()} else h.throughState()
            h.apply(h.machine.rejected(1,RtbProtocol.OP_SET_DEVICE_STATE));h.tick(2000)
            assertEquals(listOf(MutedInitialization.Failure.REJECTED),h.failures)
            assertTrue(h.ready.isEmpty());h.assertNoRecord()
        }
    }

    @Test fun `late settle timer fails rather than rejuvenating an old mute read`() {
        val h=Harness();h.throughState()
        assertEquals(100L,h.observations.single().receivedAtMs)
        h.tick(30_000)
        assertEquals(listOf(MutedInitialization.Failure.TIMEOUT),h.failures)
        assertTrue(h.ready.isEmpty());assertEquals(1,h.observations.size);h.assertNoRecord()
    }

    @Test fun `early state reply clock is not renewed by late ATT completion`() {
        val h=Harness();h.throughNonce();h.complete()
        h.reply(payload=byteArrayOf(0,1))
        assertEquals(100L,h.observations.single().receivedAtMs)
        h.now=8200;h.written()
        assertEquals(listOf(MutedInitialization.Failure.TIMEOUT),h.failures)
        assertTrue(h.ready.isEmpty());assertEquals(1,h.observations.size);h.assertNoRecord()
    }

    @Test fun `duplicate reads and old timers never renew the original observation`() {
        val h=Harness();h.throughNonce();h.complete()
        val old=h.waits.first()
        h.reply(payload=byteArrayOf(0,1));h.now=900;h.reply(payload=byteArrayOf(0,1))
        assertEquals(100L,h.observations.single().receivedAtMs)
        h.written();h.now=1000;h.reply(op=RtbProtocol.OP_GET_DEVICE_STATE,payload=byteArrayOf(0,1))
        h.tick(1100,old)
        assertEquals(100L,h.observations.single().receivedAtMs);assertTrue(h.ready.isEmpty())
        h.tick(1600);assertEquals(1,h.ready.size)
        assertEquals(1,h.observations.size);h.assertNoRecord()
    }

    @Test fun `early nonce receipt clock bounds later phases and cannot be renewed by ATT completion`() {
        val h=Harness();h.start();h.complete();h.reply(payload=ByteArray(12))
        h.now=7900;h.written();h.complete()
        h.now=8100;h.complete(byteArrayOf(0,1))
        assertEquals(listOf(MutedInitialization.Failure.TIMEOUT),h.failures)
        assertTrue(h.ready.isEmpty());h.assertNoRecord()
    }

    @Test fun `mute ACK requires exactly one reported state byte at either stage including early replies`() {
        repeat(2) {stage ->
            listOf(false,true).forEach {early ->
                listOf(ByteArray(0),byteArrayOf(0,0),ByteArray(513)).forEach {payload ->
                    val h=Harness();if(stage==0)h.start() else h.throughNonce()
                    if(!early)h.written()
                    h.reply(payload=payload)
                    assertEquals(listOf(MutedInitialization.Failure.MALFORMED_ACK),h.failures)
                    assertTrue(h.ready.isEmpty());h.assertNoRecord()
                }
            }
        }
    }

    @Test fun `mute ACK reports state and nonmute values fail rather than being treated as status codes`() {
        repeat(2) {stage ->
            listOf(false,true).forEach {early ->
                listOf(1,2,3,4,255).forEach {state ->
                    val h=Harness();if(stage==0)h.start() else h.throughNonce()
                    if(!early)h.written()
                    h.reply(payload=byteArrayOf(state.toByte()))
                    assertEquals(listOf(MutedInitialization.Failure.UNEXPECTED_STATE),h.failures)
                    assertTrue(h.ready.isEmpty());h.assertNoRecord()
                }
            }
        }
    }

    @Test fun `first failure metadata preserves phase reason and length through cancel teardown and late replies`() {
        val h=Harness();h.start();h.written();h.reply(payload=byteArrayOf(0,0))
        val first=h.machine.failureMetadata!!
        assertEquals(MutedInitialization.Phase.PRE_MUTE,first.phase)
        assertEquals("malformed_ack",first.reason);assertEquals(2,first.replyPayloadLength)
        h.machine.rememberFailure("ready_unconfirmed",123)
        h.machine.cancel();h.machine.cancel()
        h.reply(payload=byteArrayOf(0));h.tick(9000)
        assertSame(first,h.machine.failureMetadata)
        h.start(2)
        assertNull(h.machine.failureMetadata)
        assertEquals(MutedInitialization.Phase.PRE_MUTE,h.machine.phase)
    }

    @Test fun `state codec failure metadata records only shape with no payload values`() {
        val h=Harness();h.throughNonce();h.complete();h.complete(byteArrayOf(0,0))
        assertEquals(MutedInitialization.FailureMetadata(MutedInitialization.Phase.STATE,"unsupported_codec",2),h.machine.failureMetadata)
        h.machine.cancel()
        assertEquals(MutedInitialization.Phase.STATE,h.machine.failureMetadata!!.phase)
    }

    @Test fun `known adapter failure reasons persist through cancel until next connection`() {
        listOf("subscription_refused","audio_during_initialization","handshake_rejected").forEach {reason ->
            val h=Harness()
            h.machine.rememberFailure(reason)
            val first=h.machine.failureMetadata!!
            assertEquals(MutedInitialization.Phase.IDLE,first.phase)
            assertEquals(reason,first.reason);assertNull(first.replyPayloadLength)
            h.machine.cancel();h.machine.cancel();assertSame(first,h.machine.failureMetadata)
            assertEquals(reason,h.machine.failureMetadata!!.reason)
            h.machine.newConnection();assertNull(h.machine.failureMetadata)
            assertEquals(MutedInitialization.Phase.IDLE,h.machine.phase)
        }
    }

    @Test fun `failure metadata cannot retain arbitrary caller strings or negative lengths`() {
        val h=Harness();h.machine.rememberFailure("synthetic-non-whitelisted-value",-1)
        assertEquals("unclassified",h.machine.failureMetadata!!.reason)
        assertNull(h.machine.failureMetadata!!.replyPayloadLength)
    }

    @Test fun `nonce input is copied and candidate never appears in failure effects`() {
        val h=Harness();h.start();h.complete();h.written()
        val nonce=ByteArray(12){5};h.reply(payload=nonce);nonce.fill(8)
        h.complete();h.complete(byteArrayOf(0,1));h.tick(1600)
        assertArrayEquals(ByteArray(12){5},h.ready.single())
        val other=Harness();other.throughNonce();other.machine.cancel()
        assertTrue(other.ready.isEmpty());assertEquals(MutedInitialization.Phase.CANCELLED,other.machine.phase)
    }
}
