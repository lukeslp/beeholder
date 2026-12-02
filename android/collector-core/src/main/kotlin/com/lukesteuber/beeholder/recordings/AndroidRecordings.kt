package com.lukesteuber.beeholder.recordings

import android.content.Context
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import java.io.File
import java.io.FileOutputStream

/** One serialized store per private installation. Existing non-exportable outbox key is preserved. */
object AndroidRecordings {
    private var instance:EncryptedRecordingStore?=null
    private var directory:File?=null
    @Synchronized fun open(context:Context):EncryptedRecordingStore {
        val root=File(context.applicationContext.filesDir,"beeholder-recordings").canonicalFile
        instance?.let {check(directory==root);return it}
        val durability=object:RecordingDurability {
            override fun syncFile(output:FileOutputStream)=output.fd.sync()
            override fun syncDirectory(directory:File)=AndroidOutbox.sync(directory)
        }
        return EncryptedRecordingStore(root,AndroidOutbox.key(),durability,recoverOpenSessionsOnStartup=false,lazyStartup=true).also {directory=root;instance=it}
    }
}
