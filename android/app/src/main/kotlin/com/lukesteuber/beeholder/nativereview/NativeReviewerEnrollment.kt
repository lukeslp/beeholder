package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.NativeAuthorityProfile
import com.lukesteuber.beeholder.nativehost.NativeEnrollment
import com.lukesteuber.beeholder.nativehost.NativeHostJson
import com.lukesteuber.beeholder.nativehost.ReaderEnrollment
import java.io.InputStream

/** Explicit SAF import entrypoint; never upgrades or accepts a reader credential. */
object NativeReviewerEnrollment {
    fun parse(input:InputStream,allowLoopbackUsb:Boolean=false):ReaderEnrollment = try {
        NativeEnrollment.decode(NativeHostJson.read(input,NativeEnrollment.MAX_BYTES),allowLoopbackUsb,NativeAuthorityProfile.REVIEWER)
    } catch(_:Exception) {
        throw IllegalArgumentException("Invalid or oversized native reviewer file; no credential imported")
    }
}
