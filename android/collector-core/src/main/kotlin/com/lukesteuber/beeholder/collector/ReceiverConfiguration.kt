package com.lukesteuber.beeholder.collector

import android.content.Context
import io.github.pablocollantes.releasethebee.sink.DurableSink
import io.github.pablocollantes.releasethebee.store.SecretStore
import io.github.pablocollantes.releasethebee.store.Settings
import org.json.JSONObject
import java.net.URI

/** The atomic encrypted bundle supersedes legacy independent URL/token preferences. */
object ReceiverConfiguration {
    class Destination(val url:String,val credential:String?) {
        override fun toString()="Receiver destination (credential redacted)"
    }
    fun normalize(url:String):String {
        val u=URI(url.trim())
        val normalized=if(u.scheme=="https")URI("wss",u.userInfo,u.host,u.port,u.path,u.query,u.fragment).toString() else u.toString()
        require(DurableSink.validUrl(normalized)) {"Receiver must use private HTTPS/WSS or explicit loopback WS"}
        return normalized
    }
    @Synchronized fun read(context:Context):Destination {
        val secrets=SecretStore(context)
        if(secrets.hasReceiverConfiguration) {
            val value=JSONObject(requireNotNull(secrets.receiverConfiguration) {"Encrypted destination unavailable"})
            require(value.getInt("version")==1)
            val url=normalize(value.getString("url"));val token=value.getString("credential")
            require(token.isNotBlank())
            return Destination(url,token)
        }
        val settings=Settings(context)
        return Destination(settings.wsUrl,secrets.sinkToken)
    }
    @Synchronized fun write(context:Context,url:String,credential:String) {
        val target=normalize(url);val old=read(context)
        val token=credential.trim().ifEmpty {
            require(old.url==target) {"New destination needs its own credential"}
            requireNotNull(old.credential)
        }
        require(token.isNotBlank() && token.length<=4096)
        SecretStore(context).receiverConfiguration=JSONObject().put("version",1).put("url",target).put("credential",token).toString()
    }
}
