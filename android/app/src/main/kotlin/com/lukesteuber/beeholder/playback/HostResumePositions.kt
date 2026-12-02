package com.lukesteuber.beeholder.playback

import com.lukesteuber.beeholder.nativehost.HostAudioReader
import com.lukesteuber.beeholder.nativehost.HostSourceRef
import com.lukesteuber.beeholder.nativehost.NativeHostDisk
import com.lukesteuber.beeholder.nativehost.NativeHostJson
import com.lukesteuber.beeholder.nativehost.integer
import org.json.JSONObject
import java.io.File
import javax.crypto.SecretKey

/** Optional encrypted resume metadata; no UUID coercion or collector/review preference reuse. */
internal class HostResumePositions(root:File,key:SecretKey,syncDirectory:((File)->Unit)?=null) {
    private val disk=if(syncDirectory==null)NativeHostDisk(root,key) else NativeHostDisk(root,key,syncDirectory)
    private val empty=ByteArray(0)
    fun read(ref:HostSourceRef,guard:HostAudioReader):Long {
        guard.readAt(0,empty,0,0)
        val file=File(disk.root,hostPlaybackKey(ref)+".enc")
        if(!file.exists())return 0
        val value=runCatching {NativeHostJson.parse(disk.read(file,"host-resume/${hostPlaybackKey(ref)}",1024).toString(Charsets.UTF_8))}.getOrNull()
        guard.readAt(0,empty,0,0)
        if(value==null)return 0
        require(value.integer("version")==1L)
        val result=value.integer("position_ms").coerceAtLeast(0)
        guard.readAt(0,empty,0,0);return result
    }
    fun save(ref:HostSourceRef,guard:HostAudioReader,positionMs:Long) {
        guard.readAt(0,empty,0,0)
        val key=hostPlaybackKey(ref);val file=File(disk.root,"$key.enc")
        require(file.exists() || disk.root.listFiles().orEmpty().size<4096) {"Host resume index is full"}
        val value=JSONObject().put("version",1).put("position_ms",positionMs.coerceAtLeast(0)).toString().toByteArray()
        guard.readAt(0,empty,0,0)
        disk.write(file,"host-resume/$key",value,1024)
        guard.readAt(0,empty,0,0)
    }
}

internal fun gapDetailsOmitted(rejectedPackets:Long,gaps:List<AudioGap>):Boolean {
    if(rejectedPackets<0 || rejectedPackets>Long.MAX_VALUE/1024)return true
    val covered=gaps.sumOf {(it.endSample-it.startSample).coerceAtLeast(0)}
    return rejectedPackets*1024>covered
}
