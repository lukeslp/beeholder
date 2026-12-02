package com.lukesteuber.beeholder.workflow

import com.lukesteuber.beeholder.nativehost.AuthorityBinding
import com.lukesteuber.beeholder.nativehost.NativeAuthorityProfile
import com.lukesteuber.beeholder.nativereview.ReviewWatchIntent
import java.net.URI
import java.net.URLDecoder
import java.util.UUID

/** Existing Gadget source URL, interpreted as an untrusted intent, never authority. */
object GadgetReviewLink {
    fun parse(raw:String,binding:AuthorityBinding):ReviewWatchIntent = try {
        require(binding.kind==NativeAuthorityProfile.REVIEWER.kind && raw.length in 1..4096 && raw==raw.trim())
        val uri=URI(raw)
        require(uri.scheme in setOf("https","http") && uri.rawUserInfo==null && uri.rawQuery==null && uri.rawPath=="/freebee/")
        require("${uri.scheme}://${uri.rawAuthority}/"==binding.origin) {"Gadget origin differs from enrolled review origin"}
        val fragment=requireNotNull(uri.rawFragment);require(fragment.length<=3072)
        val values=linkedMapOf<String,String>()
        fragment.split('&').forEach {part ->
            val pair=part.split('=',limit=2);require(pair.size==2)
            val key=URLDecoder.decode(pair[0],"UTF-8");val value=URLDecoder.decode(pair[1],"UTF-8")
            require(values.put(key,value)==null)
        }
        require(values.keys==setOf("recording","at","watch_review","grant","revision","request","watch_request"))
        require(values["watch_review"]=="1")
        val recording=values.getValue("recording").also {require(it.matches(Regex("[A-Za-z0-9_-]{1,64}")))}
        val revision=values.getValue("revision").also {require(it.matches(Regex("[0-9a-f]{64}")))}
        fun uuid(key:String)=values.getValue(key).also {value ->val id=UUID.fromString(value);require(id.version()==4 && id.toString()==value)}
        val time=values.getValue("at").toDouble().also {require(it.isFinite() && it in 0.0..604800.0)}
        val watch=values.getValue("watch_request").toInt().also {require(it>0)}
        ReviewWatchIntent(uuid("grant"),recording,revision,time,uuid("request"),watch)
    } catch(_:Exception) {throw IllegalArgumentException("Invalid or out-of-scope Gadget source link; no action performed")}
}
