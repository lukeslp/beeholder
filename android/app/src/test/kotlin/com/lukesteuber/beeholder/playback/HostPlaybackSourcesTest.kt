package com.lukesteuber.beeholder.playback

import com.lukesteuber.beeholder.nativehost.NativeHostFixture
import com.lukesteuber.beeholder.nativehost.NativeReadUnavailable
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class HostPlaybackSourcesTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun hostResumeIsEncryptedSourceBoundAndSurvivesMetadataStoreRestart() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(16000);val cache=f.store();val manifest=f.manifest(wav)
            cache.download(manifest,{offset,count->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            cache.openReader(manifest.source).use {guard ->
                val root=temporary.newFolder();val positions=HostResumePositions(root,f.key)
                positions.save(manifest.source,guard,512)
                assertEquals(512,HostResumePositions(root,f.key).read(manifest.source,guard))
                assertFalse(root.listFiles()!!.single().readBytes().toString(Charsets.ISO_8859_1).contains("position_ms"))
                val ref2=manifest.source.copy(recordingId="another-legacy-id")
                val other=manifest.copy(source=ref2)
                cache.download(other,{offset,count->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
                cache.openReader(ref2).use {otherGuard ->assertEquals(0,positions.read(ref2,otherGuard))}
                val before=root.listFiles()!!.single().readBytes();f.authority.revoke()
                assertThrows(NativeReadUnavailable::class.java){positions.save(manifest.source,guard,900)}
                assertArrayEquals(before,root.listFiles()!!.single().readBytes())
            }
        }
    }
    @Test fun corruptResumeFallsBackToStartWhileAuthorityChecksStillApply() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(16000);val cache=f.store();val manifest=f.manifest(wav)
            cache.download(manifest,{offset,count->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            cache.openReader(manifest.source).use {guard ->
                val root=temporary.newFolder();val positions=HostResumePositions(root,f.key);positions.save(manifest.source,guard,512)
                val file=root.listFiles()!!.single();file.writeBytes(file.readBytes().also {it[it.lastIndex]=(it.last().toInt() xor 1).toByte()})
                assertEquals(0,positions.read(manifest.source,guard));f.authority.revoke()
                assertThrows(NativeReadUnavailable::class.java){positions.read(manifest.source,guard)}
            }
        }
    }
    @Test fun staleRegistrationRetirementCannotRemoveANewerSameSourceRegistration() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val store=f.store();var current:com.lukesteuber.beeholder.nativehost.EncryptedHostAudioStore?=store
            val registry=HostPlaybackRegistry {current};val ready=com.lukesteuber.beeholder.nativehost.HostAudioReady(f.manifest(),"5".repeat(64))
            val old=registry.register(store,ready);val replacement=registry.register(store,ready)
            assertNotEquals(old,replacement);registry.remove(old)
            assertEquals(ready,registry.resolve(replacement).ready)
            current=null;assertThrows(PlaybackUnavailable::class.java){registry.resolve(replacement)}
        }
    }
    @Test fun hostOpaqueKeysIncludeAuthorityEpochOriginAndActualSource() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val ref=f.manifest().source;val base=hostPlaybackKey(ref)
            assertTrue(base.matches(Regex("[0-9a-f]{64}")))
            assertNotEquals(base,hostPlaybackKey(ref.copy(binding=ref.binding.copy(localEpoch=ref.binding.localEpoch+1))))
            assertNotEquals(base,hostPlaybackKey(ref.copy(binding=ref.binding.copy(origin="https://other.invalid/"))))
            assertNotEquals(base,hostPlaybackKey(ref.copy(revision="6".repeat(64))))
        }
    }
    @Test fun boundedGapLedgerOmissionsAreIndependentOfUnknownDurationLoss() {
        val one=AudioGap(0,1024,"undecodable_packet")
        assertTrue(gapDetailsOmitted(2,listOf(one)))
        assertFalse(gapDetailsOmitted(2,listOf(one.copy(endSample=2048))))
        assertFalse(gapDetailsOmitted(0,emptyList()))
        assertTrue(gapDetailsOmitted(Long.MAX_VALUE,emptyList()))
    }
}
