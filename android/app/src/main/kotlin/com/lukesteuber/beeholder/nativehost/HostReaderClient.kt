package com.lukesteuber.beeholder.nativehost

import okhttp3.Authenticator
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.Proxy
import java.util.concurrent.TimeUnit

/** Only independently enrolled reader authority. Fixed GET paths, exact origin, no redirects. */
class HostReaderClient(private val authority:NativeAuthorityStore,private val audioStore:EncryptedHostAudioStore,http:OkHttpClient=OkHttpClient()) {
    private val client=http.newBuilder().apply {interceptors().clear();networkInterceptors().clear()}
        .eventListener(okhttp3.EventListener.NONE).followRedirects(false).followSslRedirects(false).proxy(Proxy.NO_PROXY)
        .authenticator(Authenticator.NONE).proxyAuthenticator(Authenticator.NONE).cookieJar(CookieJar.NO_COOKIES).cache(null)
        .retryOnConnectionFailure(false).connectTimeout(10,TimeUnit.SECONDS).readTimeout(20,TimeUnit.SECONDS).callTimeout(30,TimeUnit.SECONDS).build()
    private fun snapshot()=(authority.snapshot() ?: throw NativeReadUnavailable("Enroll native read access before opening history on your Mac")).also {
        require(it.binding.kind==NativeAuthorityProfile.READER.kind) {"Native reader authority is required"}
    }
    private fun id(value:String)=value.also {require(it.matches(Regex("[A-Za-z0-9_-]{1,64}"))) {"Invalid host recording ID"}}
    private fun revision(value:String)=value.also {require(validHash(it)) {"Invalid host source revision"}}
    private fun url(s:AuthoritySnapshot,parts:List<String>,query:Map<String,String> = emptyMap()):HttpUrl {
        val origin=s.binding.origin.toHttpUrl();val builder=origin.newBuilder().addPathSegments("freebee/native/v1")
        parts.forEach {builder.addPathSegment(it)};query.forEach {(key,value)->builder.addQueryParameter(key,value)}
        return builder.build().also {require(it.scheme==origin.scheme && it.host==origin.host && it.port==origin.port)}
    }
    private fun request(s:AuthoritySnapshot,url:HttpUrl):Request {
        authority.requireCurrent(s);val origin=s.binding.origin.toHttpUrl()
        require(url.scheme==origin.scheme && url.host==origin.host && url.port==origin.port)
        return Request.Builder().url(url).header("Authorization","Bearer ${s.token}").header("Cache-Control","no-store").get().build()
    }
    private fun reject(response:Response,s:AuthoritySnapshot) {
        val code=if(response.code in setOf(403,409))runCatching {
            response.body?.byteStream()?.use {NativeHostJson.read(it,16384).optionalText("code",128)}
        }.getOrNull() else null
        if(response.code==403 && code=="native_source_unavailable" && response.request.url.encodedPath.startsWith("/freebee/native/v1/recordings/"))throw HostSourceChanged()
        if(response.code in setOf(401,403)) {authority.denyIfCurrent(s.binding);throw NativeReadDenied()}
        if(response.code==412 || response.code==409 && code=="native_source_changed")throw HostSourceChanged()
        if(response.code in 300..399)throw NativeReadUnavailable("Reader redirects are refused")
        if(!response.isSuccessful)throw NativeReadUnavailable("The Mac reader request failed (${response.code})")
    }
    private fun json(s:AuthoritySnapshot,url:HttpUrl,limit:Int):JSONObject {
        authority.requireCurrent(s)
        val value=client.newCall(request(s,url)).execute().use {response ->
            reject(response,s)
            require(response.header("Content-Type")?.substringBefore(';')?.trim()=="application/json") {"Unexpected reader content type"}
            val body=response.body ?: throw IOException("Missing reader response")
            require(body.contentLength()<=limit || body.contentLength()==-1L)
            val result=body.byteStream().use {NativeHostJson.read(it,limit)}
            authority.requireCurrent(s);scope(result,s);result
        }
        authority.requireCurrent(s);return value
    }
    private fun scope(value:JSONObject,s:AuthoritySnapshot) {
        val scope=value.getJSONObject("scope")
        require(scope.text("id",36)==s.binding.readerId && scope.text("epoch",36)==s.binding.readerEpoch) {"Reader response belongs to a different scope"}
    }
    fun catalogue(cursor:String?=null,limit:Int=100):HostCataloguePage {
        require(limit in 1..100 && (cursor==null || cursor.length in 1..4096))
        val s=snapshot();val query=linkedMapOf("limit" to limit.toString());if(cursor!=null)query["cursor"]=cursor
        val value=json(s,url(s,listOf("catalog"),query),512*1024)
        val array=value.getJSONArray("recordings");require(array.length()<=limit)
        val rows=(0 until array.length()).map {recording(array.getJSONObject(it),s)}
        // Only the complete catalogue snapshot may retire missing/changed
        // sources. The library reconciles it after all pages validate.
        require(value.has("next_cursor"))
        val next=value.optionalText("next_cursor",4096)?.also {require(it.isNotEmpty())};authority.requireCurrent(s)
        return HostCataloguePage(s.binding,rows,next)
    }
    fun detail(recordingId:String,sourceRevision:String):HostRecording {
        id(recordingId);revision(sourceRevision);val s=snapshot()
        try {
            val value=json(s,url(s,listOf("recordings",recordingId),mapOf("revision" to sourceRevision)),512*1024)
            val row=recording(value.getJSONObject("recording"),s)
            require(row.id==recordingId && row.revision==sourceRevision)
            audioStore.observeRevision(row.binding,row.id,row.revision);authority.requireCurrent(s);return row
        } catch(error:HostSourceChanged) {audioStore.invalidateRecording(s.binding,recordingId);throw error}
    }
    fun transcript(recordingId:String,sourceRevision:String,cursor:Long=0,limit:Int=100):HostTranscriptPage {
        id(recordingId);revision(sourceRevision);require(cursor>=0 && limit in 1..100)
        val s=snapshot();require("transcript" in s.fields) {"Reader has no transcript authority"}
        try {
            val value=json(s,url(s,listOf("recordings",recordingId,"transcript"),mapOf("revision" to sourceRevision,"cursor" to cursor.toString(),"limit" to limit.toString())),512*1024)
            require(value.text("recording_id",64)==recordingId && value.text("revision",64)==sourceRevision)
            val rawSource=revision(value.text("source_revision",64));val array=value.getJSONArray("segments");require(array.length()<=limit)
            val segments=(0 until array.length()).map {i ->val segment=array.getJSONObject(i)
                val start=number(segment,"start");val end=number(segment,"end");require(start>=0 && end>=start && end<=604800)
                HostTranscriptSegment(start,end,segment.text("text",128*1024),segment.optionalText("speaker",128))}
            require(value.has("next_cursor"))
            val next=if(value.isNull("next_cursor"))null else value.integer("next_cursor").also {require(it>cursor)}
            audioStore.observeRevision(s.binding,recordingId,sourceRevision);authority.requireCurrent(s)
            return HostTranscriptPage(s.binding,recordingId,sourceRevision,rawSource,segments,next)
        } catch(error:HostSourceChanged) {audioStore.invalidateRecording(s.binding,recordingId);throw error}
    }
    fun audioManifest(recordingId:String,sourceRevision:String):HostAudioManifest {
        id(recordingId);revision(sourceRevision);val s=snapshot();require(s.audio) {"Reader has no audio authority"}
        try {
            val value=json(s,url(s,listOf("recordings",recordingId,"audio-manifest"),mapOf("revision" to sourceRevision)),512*1024)
            require(value.text("recording_id",64)==recordingId && value.text("revision",64)==sourceRevision)
            require(value.text("format")=="wav-pcm-s16le-16000-mono" && value.text("content_type")=="audio/wav" && value.integer("sample_rate")==16000L && value.integer("channels")==1L)
            val samples=value.integer("total_samples");val length=value.integer("byte_length");val duration=value.integer("duration_ms")
            require(samples>0 && samples<=audioStore.maxRecordingBytes/2 && length==44+samples*2 && duration==samples*1000/16000)
            val source=HostSourceRef(s.binding,recordingId,sourceRevision,revision(value.text("source_revision",64)),revision(value.text("audio_source",64)),
                value.text("etag",66).also {require(it.matches(Regex("\"[0-9a-f]{64}\"")))},length,revision(value.text("raw_sha256",64)),value.text("decoder_version",512))
            val info=value.getJSONObject("info");val gaps=info.getJSONArray("gaps");require(gaps.length()<=4096)
            val diagnostics=HostAudioDiagnostics(info.flag("unknown_loss"),nonnegative(info,"resync_discarded_bytes"),nonnegative(info,"partial_tail_bytes"),nonnegative(info,"skipped_packets"),
                (0 until gaps.length()).map {i ->val gap=gaps.getJSONObject(i);val start=number(gap,"start");val end=number(gap,"end");require(start>=0 && end>=start && end<=samples/16000.0+0.001);HostAudioGap(start,end,gap.text("reason",128))},info.optionalFlag("gap_details_truncated") ?: false)
            val path=value.text("download_path",2048);validateDownloadPath(s,source,path)
            require(value.has("wav_sha256"))
            val wavHash=value.optionalText("wav_sha256",64)?.also {require(validHash(it))}
            audioStore.observeAudioSource(source);authority.requireCurrent(s)
            return HostAudioManifest(source,16000,1,samples,duration,diagnostics,path,wavHash)
        } catch(error:HostSourceChanged) {audioStore.invalidateRecording(s.binding,recordingId);throw error}
    }
    /** Deliberate caller action only. The store commits encrypted chunks before progress. */
    fun downloadAudio(manifest:HostAudioManifest,progress:(HostDownloadProgress)->Unit={}):HostDownloadProgress {
        val ref=manifest.source;val s=snapshot();require(s.binding==ref.binding && s.audio)
        validateDownloadPath(s,ref,manifest.downloadPath);authority.requireCurrent(s)
        audioStore.observeAudioSource(ref)
        try {
            val result=audioStore.download(manifest,{offset,length ->range(s,ref,offset,length)},progress)
            authority.requireCurrent(s);return result
        } catch(error:HostSourceChanged) {audioStore.invalidate(ref);throw error}
    }
    private fun validateDownloadPath(s:AuthoritySnapshot,ref:HostSourceRef,path:String) {
        require(path.startsWith("/freebee/native/v1/recordings/")) {"Host download must use the fixed relative native path"}
        val expected=audioUrl(s,ref);val supplied=s.binding.origin.toHttpUrl().resolve(path) ?: error("Invalid source download path")
        require(supplied.username.isEmpty() && supplied.password.isEmpty() && supplied.scheme==expected.scheme && supplied.host==expected.host && supplied.port==expected.port && supplied.encodedPath==expected.encodedPath)
        require(supplied.queryParameterNames==setOf("revision","audio_source") && supplied.queryParameterValues("revision")==listOf(ref.revision) && supplied.queryParameterValues("audio_source")==listOf(ref.audioSource) && supplied.fragment==null)
    }
    private fun audioUrl(s:AuthoritySnapshot,ref:HostSourceRef)=url(s,listOf("recordings",id(ref.recordingId),"playback.wav"),mapOf("revision" to revision(ref.revision),"audio_source" to revision(ref.audioSource)))
    private fun range(s:AuthoritySnapshot,ref:HostSourceRef,offset:Long,length:Int):ByteArray {
        require(length in 1..EncryptedHostAudioStore.CHUNK_BYTES && offset>=0 && offset+length<=ref.byteLength)
        authority.requireCurrent(s)
        val call=request(s,audioUrl(s,ref)).newBuilder().header("Range","bytes=$offset-${offset+length-1}").header("If-Match",ref.etag).header("Accept-Encoding","identity").build()
        return client.newCall(call).execute().use {response ->
            reject(response,s);require(response.code==206)
            if(response.headers.values("ETag")!=listOf(ref.etag) || response.headers.values("Content-Range")!=listOf("bytes $offset-${offset+length-1}/${ref.byteLength}"))throw HostSourceChanged()
            val headers=mapOf("X-Freebee-Scope" to ref.binding.readerId,"X-Freebee-Scope-Epoch" to ref.binding.readerEpoch,
                "X-Freebee-Recording" to ref.recordingId,"X-Freebee-Revision" to ref.revision,"X-Freebee-Audio-Source" to ref.audioSource)
            if(!headers.all {(key,value)->response.headers.values(key)==listOf(value)} || response.headers.values("Content-Type").size!=1 || response.header("Content-Type")?.substringBefore(';')?.trim()!="audio/wav")throw HostSourceChanged()
            require(response.header("Content-Encoding").let {it==null || it=="identity"})
            val body=response.body ?: throw IOException("Missing source range");require(body.contentLength()==length.toLong())
            val out=ByteArrayOutputStream(length);val buffer=ByteArray(32768)
            body.byteStream().use {input ->
                while(out.size()<=length) {authority.requireCurrent(s);val n=input.read(buffer,0,minOf(buffer.size,length+1-out.size()));if(n<0)break;out.write(buffer,0,n)}
            }
            require(out.size()==length) {"Source range was interrupted or exceeded its bound"};authority.requireCurrent(s);out.toByteArray()
        }
    }
    private fun recording(value:JSONObject,s:AuthoritySnapshot):HostRecording {
        val title=value.optionalText("title",4096);require(title==null || "title" in s.fields)
        val summary=value.optionalText("summary",128*1024)?.let {text ->
            require("summary" in s.fields)
            HostSummary(text,value.text("summary_method",64).also {require(it in setOf("extractive","inference-model","unknown"))},value.optionalText("summary_source_revision",64)?.also {require(validHash(it))})
        }
        val transcript=value.optJSONObject("transcript")?.also {require("transcript" in s.fields)}
        val duration=if(!value.has("duration_s")||value.isNull("duration_s"))null else number(value,"duration_s").also {require(it>=0)}
        return HostRecording(s.binding,id(value.text("id",64)),revision(value.text("revision",64)),revision(value.text("source_revision",64)),
            if(value.isNull("started_at"))null else value.integer("started_at").also {require(it>=0)},
            duration,value.text("status",64),value.flag("audio_available"),title,value.optionalFlag("summary_stale"),value.optionalText("transcript_state",64),value.optionalText("summary_state",64),summary,
            transcript?.integer("segment_count")?.also {require(it>=0)},transcript?.optionalText("language",128))
    }
    private fun number(value:JSONObject,name:String)=(value.get(name) as? Number ?: error("Invalid $name")).toDouble().also {require(it.isFinite())}
    private fun nonnegative(value:JSONObject,name:String)=value.integer(name).also {require(it>=0)}
}
