package io.github.pablocollantes.releasethebee.sink
import org.junit.Assert.*
import org.junit.Test
import org.junit.Rule
import org.junit.rules.TemporaryFolder
import java.io.File
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import javax.crypto.KeyGenerator
class PhoneArchiveTest {
    @get:Rule val temp=TemporaryFolder()
    private val key=KeyGenerator.getInstance("AES").apply {init(256)}.generateKey()
    private fun archive(dir:File)=PhoneArchive(dir,key){FileChannel.open(it.toPath(),StandardOpenOption.READ).use{f->f.force(true)}}
    @Test fun `legacy audio is encrypted and verified before its original is removed`() {
        val source=temp.newFolder();val file=File(source,"2026-11-02/123456_sample.aac");file.parentFile!!.mkdirs()
        val bytes=ByteArray(2*1024*1024+7){(it%251).toByte()};file.writeBytes(bytes)
        val target=temp.newFolder();val a=archive(target);assertEquals(1,a.migrate(source));assertFalse(file.exists())
        val sealed=target.listFiles()!!.single();val meta=a.verify(sealed,sealed.name.removeSuffix(".enc"))
        assertEquals(bytes.size.toLong(),meta.getLong("bytes"));assertEquals("2026-11-02/123456_sample.aac",meta.getString("path"))
        assertEquals(1,a.deleteMatching{path,_->path.endsWith("sample.aac")});assertFalse(sealed.exists())
    }
    @Test fun `corrupt existing archive preserves original for recovery`() {
        val source=temp.newFolder();val file=File(source,"2026-11-02/123456_sample.aac");file.parentFile!!.mkdirs();file.writeText("synthetic source")
        val target=temp.newFolder();val a=archive(target);a.migrate(source);val sealed=target.listFiles()!!.single()
        file.writeText("synthetic source");sealed.writeBytes(byteArrayOf(0,1,2))
        assertThrows(Exception::class.java){a.migrate(source)};assertTrue(file.exists())
    }
    @Test fun `deletion waits for another instance migration and removes its committed copy`() {
        val source=temp.newFolder();val file=File(source,"2026-11-02/123456_sample.aac");file.parentFile!!.mkdirs();file.writeText("synthetic audio")
        val target=temp.newFolder();val staged=java.util.concurrent.CountDownLatch(1)
        val release=java.util.concurrent.CountDownLatch(1);val deletionStarted=java.util.concurrent.CountDownLatch(1)
        val deletionFinished=java.util.concurrent.CountDownLatch(1)
        val pool=java.util.concurrent.Executors.newFixedThreadPool(2)
        val migrating=PhoneArchive(target,key) { changed ->
            if(changed==target) {staged.countDown();check(release.await(5,java.util.concurrent.TimeUnit.SECONDS))}
        }
        try {
            val migration=pool.submit<Int> {migrating.migrate(source)}
            assertTrue(staged.await(5,java.util.concurrent.TimeUnit.SECONDS))
            assertTrue(file.exists()) // archive committed, original not yet removed
            val deletion=pool.submit<Int> {
                deletionStarted.countDown()
                try {archive(target).deleteMatching(source){path,_->path.endsWith("sample.aac")}}
                finally {deletionFinished.countDown()}
            }
            assertTrue(deletionStarted.await(5,java.util.concurrent.TimeUnit.SECONDS))
            assertFalse(deletionFinished.await(150,java.util.concurrent.TimeUnit.MILLISECONDS))
            release.countDown()
            assertEquals(1,migration.get(5,java.util.concurrent.TimeUnit.SECONDS).toInt())
            assertEquals(1,deletion.get(5,java.util.concurrent.TimeUnit.SECONDS).toInt())
            assertFalse(file.exists());assertTrue(target.listFiles()!!.isEmpty())
            assertEquals(0,archive(target).migrate(source))
        } finally {release.countDown();pool.shutdownNow();pool.awaitTermination(5,java.util.concurrent.TimeUnit.SECONDS)}
    }
    @Test fun `deleting an unmigrated legacy source leaves nothing for a later migration`() {
        val source=temp.newFolder();val file=File(source,"2026-11-02/123456_sample.aac");file.parentFile!!.mkdirs();file.writeText("synthetic audio")
        val target=temp.newFolder()
        assertEquals(1,archive(target).deleteMatching(source){path,_->path.endsWith("sample.aac")})
        assertFalse(file.exists());assertEquals(0,archive(target).migrate(source))
        assertTrue(target.listFiles()!!.isEmpty())
    }

}
