package io.github.pablocollantes.releasethebee.rtb

import org.junit.Assert.*
import org.junit.Test

class MutedReplyContractTest {
    @Test fun `pinned state ACK and mute AAC query reach ready without Record requests`() {
        // Pinned MIT RTB 2cf054485c2b59e735cf82bb79ca6b54ee65047a,
        // docs/RTB_PROTOCOL.md:103-109: C006 OK payload [state].
        // Pinned MIT FreeBee c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8,
        // docs/PROTOCOL.md:47-56 and mac/tests/test_protocol.py:18-24:
        // C00A OK payload [state, codec], AAC=1; nonce is twelve bytes.
        val machine=MutedInitialization()
        val requests=mutableListOf<MutedInitialization.Request>()
        val effects=mutableListOf<MutedInitialization.Effect>()
        fun apply(next:List<MutedInitialization.Effect>) {
            effects+=next
            next.filterIsInstance<MutedInitialization.Effect.Send>().forEach {
                requests+=it.request;assertTrue(machine.writeStarted(it.request))
            }
        }
        fun reply(packet:ByteArray) {
            val request=requests.last()
            apply(machine.writeCompleted(request,true,100))
            val message=RtbProtocol.parse(packet) as Reply.Ok
            apply(machine.reply(1,message.op,message.payload,100))
            assertTrue("A documented reply must not fail initialization",effects.none {it is MutedInitialization.Effect.Failed})
        }
        apply(machine.begin(1,true,100))
        reply(byteArrayOf(0,0x80.toByte(),0x06,0xC0.toByte(),0))
        assertEquals(MutedInitialization.Phase.NONCE,machine.phase)
        reply(byteArrayOf(0,0x80.toByte(),0x19,0xC0.toByte())+ByteArray(12))
        reply(byteArrayOf(0,0x80.toByte(),0x06,0xC0.toByte(),0))
        reply(byteArrayOf(0,0x80.toByte(),0x0A,0xC0.toByte(),0,1))
        assertEquals(MutedInitialization.Phase.SETTLE,machine.phase)
        apply(machine.tick(1,machine.epoch,1600))
        assertEquals(MutedInitialization.Phase.READY,machine.phase)
        assertEquals(1,effects.filterIsInstance<MutedInitialization.Effect.Ready>().size)
        assertEquals(listOf(MutedInitialization.Operation.MUTE,MutedInitialization.Operation.NONCE,
            MutedInitialization.Operation.MUTE,MutedInitialization.Operation.STATE),requests.map {it.operation})
    }
}
