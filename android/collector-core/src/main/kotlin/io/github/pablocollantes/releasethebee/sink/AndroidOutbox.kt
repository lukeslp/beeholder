package io.github.pablocollantes.releasethebee.sink

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.system.Os
import android.system.OsConstants
import java.io.File
import java.security.KeyStore
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import com.lukesteuber.beeholder.collector.RetainedOutboxArchive
import com.lukesteuber.beeholder.recordings.AndroidRecordings

object AndroidOutbox {
    @Synchronized fun key():SecretKey {
        val ks=KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val key=(ks.getKey("freebee-outbox-v2",null) as? SecretKey) ?: KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder("freebee-outbox-v2",KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build())
            generateKey()
        }
        return key
    }
    fun sync(dir:File) {
        val fd=Os.open(dir.absolutePath,OsConstants.O_RDONLY,0)
        try { Os.fsync(fd) } finally { Os.close(fd) }
    }
    private val registry=ProcessQueueRegistry<DiskOutbox>()
    private val preparation=java.util.concurrent.Executors.newSingleThreadExecutor {
        Thread(it,"beeholder-storage-prepare").apply {isDaemon=true}
    }
    private val recovery=java.util.concurrent.Executors.newSingleThreadExecutor {
        Thread({android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_BACKGROUND);it.run()},
            "beeholder-source-recovery").apply {isDaemon=true}
    }
    fun executePreparation(work:()->Unit) {preparation.execute(work)}
    /** UI imports/reads the same state without reconciling an active collector. IO only. */
    fun open(ctx:Context):DiskOutbox {
        val root=File(ctx.applicationContext.filesDir,"encrypted-outbox").canonicalFile
        return registry.open(root.path) {
            DiskOutbox(root,key(),syncDirectory=::sync,retention=RetainedOutboxArchive(AndroidRecordings.open(ctx)),
                deferExistingRetention=true)
        }
    }
    fun canonicalRoot(ctx:Context):File=File(ctx.applicationContext.filesDir,"encrypted-outbox").canonicalFile
    /** Call only inside the startup ticket's tiny guarded effect, before any private IO. */
    fun claimCollector(root:File,owner:Any) {registry.claim(root.path,owner)}
    /** Serialized IO startup after a guarded claim and the preceding link closure. */
    fun prepareCollector(ctx:Context):DiskOutbox=open(ctx).also {queue ->
        queue.reconcileInterruptedSessions()
        // Ordinary library reads never finalize an interrupted collector.
        // Existing source is verified without holding new capture/delivery up.
        recovery.execute {queue.recoverDeferredRetentions()}
    }
    fun releaseCollector(owner:Any) {registry.release(owner)}
}
