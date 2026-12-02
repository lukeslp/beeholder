package io.github.pablocollantes.releasethebee.wake

import io.github.pablocollantes.releasethebee.sink.AudioFrame
import io.github.pablocollantes.releasethebee.sink.SessionInfo
import org.json.JSONObject
import java.util.UUID

/** The only path from wake listening to persistence. Calls are serialized and epoch fenced. */
class WakeGate(private val out: Output, private val now: () -> Long = {System.nanoTime()/1_000_000},
               private val wall: () -> Long = System::currentTimeMillis, private val newId: () -> String = {UUID.randomUUID().toString()}) {
    interface Output {
        fun start(session:SessionInfo)
        fun audio(frame:AudioFrame)
        fun end(session:SessionInfo,reason:String,discard:Boolean)
        fun changed()
        fun feedback(start:Boolean)
    }
    private data class Held(val audio:AudioFrame,val samples:Int)
    private val ring=ArrayDeque<Held>()
    private var samples=0
    private var bytes=0
    private var epoch=0L
    private var streamSamples=0L
    private var triggerSample=0L
    private var lastSpeechSample=0L
    private var speechSeen=false
    private var cooldownUntil=0L
    @Volatile private var session:SessionInfo?=null
    private var device=""
    private var lastAudio:Long?=null
    private var preparingAt=0L
    @Volatile var state="disarmed";private set
    @Volatile var reason:String?=null;private set
    var modelId:String?=null;private set
    var triggers=0L;private set
    @Volatile var mode="manual";private set
    val activeSession get()=session?.id
    val accepting get()=state in setOf("preparing","listening","capturing")

    @Synchronized fun arm(deviceId:String,model:String):Long {
        disarm();mode="wake_only";device=deviceId;modelId=model;state="preparing";reason="preparing"
        streamSamples=0;cooldownUntil=0
        preparingAt=now();out.changed();return epoch
    }
    @Synchronized fun restoreMode(wakeOnly:Boolean) {disarm();mode=if(wakeOnly)"wake_only" else "manual";out.changed()}
    @Synchronized fun preparing() {disarm();mode="wake_only";modelId=null;state="preparing";reason="preparing";preparingAt=now();out.changed()}
    @Synchronized fun manual() {disarm();mode="manual";out.changed()}
    @Synchronized fun disarm(discard:Boolean=false) {
        epoch++; finish("muted",discard);clear();lastAudio=null;state="disarmed";reason=null;out.changed()
    }
    @Synchronized fun unavailable(why:String) {
        epoch++;finish(why,false);clear();lastAudio=null;state="unavailable";reason=why;out.changed()
    }
    @Synchronized fun cancel() {finish("cancelled",true);disarm()}
    @Synchronized fun currentEpoch()=epoch
    @Synchronized fun tick() {
        if(accepting && ((lastAudio!=null && now()-lastAudio!!>3000) || (lastAudio==null && now()-preparingAt>10000))) unavailable("audio_stale")
    }
    /** Input owns complete AAC and PCM; neither is written while merely listening. */
    @Synchronized fun frame(ticket:Long,audio:AudioFrame,pcm:ShortArray,detected:Boolean,speech:Boolean) {
        if(ticket!=epoch || !accepting)return
        require(pcm.size==1024) {"Unexpected source frame duration"}
        lastAudio=now();streamSamples+=pcm.size
        if(state=="preparing") {state="listening";reason=null;out.changed()}
        if(session==null) {
            ring.addLast(Held(audio.copyOwned(),pcm.size));samples+=pcm.size;bytes+=audio.adts.size
            while(samples>48_000 || bytes>128*1024) {
                val old=ring.removeFirst();samples-=old.samples;bytes-=old.audio.adts.size;old.audio.adts.fill(0)
            }
            if(detected && streamSamples>=cooldownUntil) {
                val first=ring.firstOrNull()?.audio?.capturedAtMs ?: wall()
                val s=SessionInfo(newId(),device,first,SessionInfo.Kind.COMMAND,SessionInfo.Trigger.WAKE_WORD)
                session=s;triggerSample=streamSamples;lastSpeechSample=streamSamples;speechSeen=false
                state="capturing";triggers++;out.start(s)
                ring.forEach {out.audio(it.audio)};clear();out.feedback(true);out.changed()
            }
        } else {
            out.audio(audio)
            if(speech) {speechSeen=true;lastSpeechSample=streamSamples}
            when {
                !speechSeen && streamSamples-triggerSample>=80_000 -> finish("no_speech",true)
                streamSamples-triggerSample>=480_000 -> finish("limit",false)
                speechSeen && streamSamples-lastSpeechSample>=32_000 -> finish("silence",false)
            }
        }
    }
    @Synchronized fun snapshot():JSONObject=JSONObject().put("version",1).put("mode",mode).put("state",state)
        .put("ready",state in setOf("listening","capturing"))
        .put("model_id",modelId ?: JSONObject.NULL).put("last_audio_age_ms",lastAudio?.let {(now()-it).coerceAtLeast(0)} ?: JSONObject.NULL)
        .put("buffered_ms",samples*1000/16000).put("triggers",triggers).put("active_session",session?.id ?: JSONObject.NULL)
        .put("reason",reason ?: JSONObject.NULL)
    private fun AudioFrame.copyOwned()=AudioFrame(seq,capturedAtMs,adts.copyOf())
    private fun clear() {ring.forEach {it.audio.adts.fill(0)};ring.clear();samples=0;bytes=0}
    private fun finish(why:String,discard:Boolean) {
        val s=session ?: return;session=null
        out.end(s,why,discard);out.feedback(false);cooldownUntil=streamSamples+16_000
        state="listening";out.changed()
    }
}
