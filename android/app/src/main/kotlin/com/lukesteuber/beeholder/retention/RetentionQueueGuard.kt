package com.lukesteuber.beeholder.retention

import java.io.File
import java.nio.file.Files
import java.nio.file.LinkOption
import java.util.UUID

/** No outbox monitor is acquired. Only a proved absent canonical path permits removal. */
internal fun retentionQueueReference(root: File, id: String): Boolean {
    require(UUID.fromString(id).toString()==id)
    if(Files.isSymbolicLink(root.toPath()))return true
    return !Files.notExists(File(root,id).toPath(),LinkOption.NOFOLLOW_LINKS)
}
