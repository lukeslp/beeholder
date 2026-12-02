package io.github.pablocollantes.releasethebee.sink

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.channels.FileChannel
import java.nio.file.StandardCopyOption
import java.nio.file.StandardOpenOption
import java.nio.file.Files
import java.util.Base64
import java.util.TreeMap
import java.util.UUID
import java.security.MessageDigest
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Authenticated disk queue. An acknowledged range is persisted before files are removed.
 * Every committed frame has an atomic encrypted file; an uncommitted .tmp can be discarded.
 * Capture stops on a full/error queue instead of deleting older unacknowledged audio. */
class DiskOutbox(
    private val root: File,
    private val key: SecretKey,
    private val maxBytes: Long = 512L * 1024 * 1024,
    private val syncDirectory: (File) -> Unit = { dir -> FileChannel.open(dir.toPath(), StandardOpenOption.READ).use { it.force(true) } },
    private val clock:()->Long={System.nanoTime()/1_000_000},
    private val retention: OutboxRetention? = null,
    /** Park old IDs until their retained source is authenticated off the capture path. */
    private val deferExistingRetention: Boolean = false,
    private val synchronousFinalAckBytes: Long = 1024L * 1024,
) {
    class Full : java.io.IOException("Encrypted phone storage is full")
    data class Batch(val id:String,val encodedBody:String,val endOffset:Long,val final:Boolean) {
        // Returning a fresh view prevents callers from mutating the frozen wire body.
        val body:JSONObject get()=JSONObject(encodedBody)
        val digest:String=MessageDigest.getInstance("SHA-256").digest(encodedBody.toByteArray())
            .joinToString(""){"%02x".format(it)}
        val discard:Boolean get()=body.optBoolean("discard",false)
    }
    private data class State(val id:String,val meta:JSONObject,var total:Long,var ack:Long,var ended:JSONObject?,
        var ackDigest:String?=null,var ackFinalized:Boolean=false,var flight:Batch?=null,var retryAfter:Long=0,
        val frames:TreeMap<Long,File> = TreeMap(),var framesDirty:Boolean=false,var conflict:JSONObject?=null,
        var retentionPending:Boolean=false,var retentionRecovering:Boolean=false,var retentionFailed:Boolean=false)
    private val states = linkedMapOf<String, State>()
    private val tombstones = mutableSetOf<String>()
    private val pendingEnds = linkedMapOf<String,JSONObject>()
    private val knownCommands=java.util.concurrent.ConcurrentHashMap.newKeySet<String>()
    private val commandLock=Any()
    /** Queue -> file IO and command -> file IO; never acquire either outer lock here. */
    private val fileIoLock=Any()
    @Volatile private var bytesOnDisk = 0L
    @Volatile private var capacityHit = false
    private val encoder = Base64.getEncoder()
    private val framePattern=Regex("[0-9a-f]{16}\\.frame\\.enc")
    private val idPattern=Regex("[A-Za-z0-9_-]{1,64}")
    private var frameScans=0L
    private var slowAcknowledgement:Batch?=null
    private val acknowledgementWorker by lazy {java.util.concurrent.Executors.newSingleThreadExecutor {
        Thread(it,"beeholder-receipt-verification").apply {isDaemon=true}
    }}
    @Synchronized fun frameDirectoryScans()=frameScans


    init {
        root.mkdirs()
        File(root,"commands").listFiles().orEmpty().filter {it.name.endsWith(".enc")}.forEach {
            val id=it.name.removeSuffix(".enc");if(valid(id))knownCommands.add(id)
        }
        val dead = File(root,"tombstones.enc")
        if (dead.exists()) {
            val ids = JSONArray(decrypt(dead,"tombstones").toString(Charsets.UTF_8))
            for (i in 0 until ids.length()) tombstones += ids.getString(i)
        }
        val completed=ArrayList<String>()
        root.listFiles().orEmpty().filter { it.isDirectory && valid(it.name) }.forEach { dir ->
            if(dir.name in tombstones) {
                dir.listFiles().orEmpty().forEach { check(it.delete()) }
                check(dir.delete());syncDirectory(root)
                return@forEach
            }
            dir.listFiles().orEmpty().filter { it.name.endsWith(".tmp") }.forEach { it.delete() }
            val ackFile = File(dir,"ack.enc")
            val savedAck=if(ackFile.exists()) read(dir.name,"ack.enc") else null
            val end = File(dir,"end.enc").takeIf { it.exists() }?.let { read(dir.name,it.name) }
            val metaFile = File(dir,"meta.enc")
            if (!metaFile.exists()) return@forEach
            val meta = read(dir.name,"meta.enc")
            val ack = savedAck?.getLong("next_offset") ?: 0L
            var total = ack
            val indexed=TreeMap<Long,File>()
            scanFrames(dir).forEach { file ->
                val frame = read(dir.name,file.name)
                val offset=file.name.substringBefore('.').toLong(16)
                require(offset==frame.getLong("offset"))
                indexed[offset]=file
                total = maxOf(total,offset + Base64.getDecoder().decode(frame.getString("data")).size)
            }
            val state=State(dir.name,meta,total,ack,end,
                savedAck?.optString("batch_sha256")?.takeIf {it.isNotEmpty()},savedAck?.optBoolean("finalized",false)==true)
            if(File(dir,"flight.enc").exists()) {
                val saved=read(dir.name,"flight.enc")
                val flight=Batch(dir.name,saved.getString("body"),saved.getLong("end_offset"),saved.getBoolean("final"))
                val body=flight.body
                require(body.getJSONObject("session").getString("id")==dir.name && body.getBoolean("final")==flight.final)
                var expected=body.getLong("offset");require(expected>=0)
                val frames=body.getJSONArray("frames")
                for(i in 0 until frames.length()) expected+=Base64.getDecoder().decode(frames.getJSONObject(i).getString("data")).size
                require(expected==flight.endOffset)
                state.flight=flight;state.total=maxOf(state.total,flight.endOffset)
            }
            state.frames.putAll(indexed)
            state.retentionPending=deferExistingRetention && retention!=null
            if(!state.retentionPending)importRetained(state)
            if(!state.retentionPending && savedAck?.optBoolean("finalized",false)==true && end?.optBoolean("discard")!=true) {
                completed+=dir.name
                return@forEach
            }
            if(File(dir,"conflict.enc").exists()) {
                val conflict=read(dir.name,"conflict.enc")
                require(conflict.getString("reason") in setOf("session_conflict","offset_conflict"))
                require(valid(conflict.getString("conflict_id")))
                if(conflict.getBoolean("active")) {
                    require(state.ended?.optBoolean("discard")==true || state.flight?.digest==conflict.getString("batch_sha256"))
                    state.conflict=conflict
                }
            }
            states[dir.name] = state
        }
        bytesOnDisk = root.walkTopDown().filter { it.isFile }.sumOf { it.length() }
        completed.forEach { tombstone(it) }
        states.values.filterNot {it.retentionPending}.forEach { state ->
            if(state.ended?.optBoolean("discard")==true) cleanupDiscard(state)
            val flight=state.flight
            if(flight!=null) {
                if(state.ended?.optBoolean("discard")==true && !flight.discard) clearFlight(state)
                else if(retired(state,flight)) {deactivateConflict(state);clearFlight(state);pruneAcknowledged(state)}
                else check(flight.discard || flight.body.getLong("offset")>=state.ack || state.ackDigest==flight.digest) {"Frozen batch conflicts with saved acknowledgement"}
            }
        }
        // The old recording cannot resume across a process restart; close it honestly.
        reconcileInterruptedSessions()
    }

    /** No queue monitor is held while legacy retained files are authenticated. Old
     * IDs cannot append, send or prune until the exact imported snapshot is ready. */
    fun recoverDeferredRetentions() {
        val work=synchronized(this) {
            states.values.filter {it.retentionPending && !it.retentionRecovering && !it.retentionFailed}.map {state ->
                state.retentionRecovering=true
                state to state.copy(meta=JSONObject(state.meta.toString()),
                    ended=state.ended?.let {JSONObject(it.toString())},frames=TreeMap(state.frames))
            }
        }
        work.forEach {(owned,snapshot) ->
            try {
                // Restart cannot continue an earlier capture. Preserve any exact
                // frozen wire body; its final marker is a subsequent request.
                val recoveredEnd=snapshot.ended ?: JSONObject().put("reason","collector_restarted").put("discard",false)
                snapshot.ended=recoveredEnd
                importRetained(snapshot)
                synchronized(this) {
                    if(states[owned.id]!==owned || !owned.retentionPending)return@synchronized
                    check(owned.total==snapshot.total && owned.ack==snapshot.ack && owned.flight==snapshot.flight)
                    if(owned.ended==null) {
                        write(owned.id,"end.enc",recoveredEnd);owned.ended=recoveredEnd
                    }
                    owned.retentionPending=false;owned.retentionRecovering=false
                    if(owned.ackFinalized && owned.ended?.optBoolean("discard")!=true)tombstone(owned.id)
                    else {
                        if(owned.ended?.optBoolean("discard")==true)cleanupDiscard(owned)
                        owned.flight?.let {flight ->
                            if(owned.ended?.optBoolean("discard")==true && !flight.discard)clearFlight(owned)
                            else if(retired(owned,flight)) {deactivateConflict(owned);clearFlight(owned);pruneAcknowledged(owned)}
                        }
                    }
                }
            } catch(_:Exception) {
                synchronized(this) {
                    if(states[owned.id]===owned) {
                        owned.retentionPending=true;owned.retentionRecovering=false;owned.retentionFailed=true
                    }
                }
            }
        }
    }

    @Synchronized fun recoveryPendingSessions()=states.values.count {it.retentionPending && !it.retentionFailed} + if(slowAcknowledgement!=null)1 else 0
    @Synchronized fun recoveryFailedSessions()=states.values.count {it.retentionFailed}

    private fun importRetained(state:State) {
        retention?.let { archive ->
            if(state.ended?.optBoolean("discard")!=true) {
                val frozenFrames=TreeMap<Long,JSONObject>()
                state.flight?.body?.let { body ->
                    var offset=body.getLong("offset")
                    val frames=body.getJSONArray("frames")
                    for(i in 0 until frames.length()) {
                        val frame=frames.getJSONObject(i);frozenFrames[offset]=frame
                        offset+=Base64.getDecoder().decode(frame.getString("data")).size
                    }
                }
                val offsets=(state.frames.keys+frozenFrames.keys).toSortedSet()
                archive.start(state.meta,offsets.firstOrNull() ?: state.ack)
                offsets.forEach { offset ->
                    val disk=state.frames[offset]?.let {read(state.id,it.name)}
                    val frozen=frozenFrames[offset]
                    if(disk!=null && frozen!=null) require(
                        disk.getLong("seq")==frozen.getLong("seq") &&
                        disk.getLong("captured_at_ms")==frozen.getLong("captured_at_ms") &&
                        disk.getString("data")==frozen.getString("data")) {"Frozen source differs from disk"}
                    val frame=disk ?: requireNotNull(frozen)
                    archive.frame(state.id,offset,frame.getLong("seq"),
                        frame.getLong("captured_at_ms"),Base64.getDecoder().decode(frame.getString("data")))
                }
                if(state.ended!=null)archive.finish(state.id,state.ended!!.getString("reason"),false)
                if(File(root,"${state.id}/ack.enc").exists())archive.legacyAcknowledgement(state.id,state.ack,state.ackDigest,state.ackFinalized)
                state.flight?.takeUnless {retired(state,it)}?.let {archive.frozen(it)}
            } else archive.finish(state.id,state.ended!!.getString("reason"),true)
        }
    }

    @Synchronized fun start(s: SessionInfo) {
        require(valid(s.id))
        if(s.id in tombstones) return
        val meta=JSONObject().put("id",s.id).put("device",s.deviceIdHex).put("started_at",s.startedAtMs)
            .put("kind",s.kind.wire).put("trigger",s.trigger?.wire ?: JSONObject.NULL).put("parent",s.parentId ?: JSONObject.NULL)
        if(states.containsKey(s.id)) { require(states[s.id]!!.meta.toString()==meta.toString());return }
        require(states.size < 4096) { "Too many pending recordings" }
        write(s.id,"meta.enc",meta)
        states[s.id]=State(s.id,meta,0,0,null)
        retention?.start(meta,0)
    }

    @Synchronized fun append(id: String, frame: AudioFrame) {
        if(id in tombstones) return
        require(frame.adts.isNotEmpty() && frame.adts.size<=8192)
        val state=states[id] ?: error("Recording is not open")
        check(!state.retentionPending) {"Previous source verification is pending"}
        check(state.ended==null)
        refreshFrames(state)
        val blob=JSONObject().put("offset",state.total).put("seq",frame.seq and 0xffffffffL)
            .put("captured_at_ms",frame.capturedAtMs).put("data",encoder.encodeToString(frame.adts))
        val name="%016x.frame.enc".format(state.total)
        try { write(id,name,blob) } catch(error:Exception) { state.framesDirty=true;throw error }
        state.frames[state.total]=File(root,"$id/$name")
        val offset=state.total
        state.total += frame.adts.size
        retention?.frame(id,offset,frame.seq and 0xffffffffL,frame.capturedAtMs,frame.adts)
    }

    @Synchronized fun finish(id:String,reason:String,discard:Boolean=false) {
        if(id in tombstones) return
        val state=states[id] ?: return
        check(!state.retentionPending) {"Previous source verification is pending"}
        // A normal shutdown cannot undo a discard. If its marker is still pending,
        // it must retry that exact intent rather than report successful finality.
        if(state.ended?.optBoolean("discard")==true && !discard && id !in pendingEnds) return
        if(!discard)refreshFrames(state)
        // A failed final marker remains owned by the shared queue after its sink/service
        // retires. Preserve its exact reason/discard intent until a durable retry succeeds.
        val end=pendingEnds[id]?.takeUnless {discard && !it.optBoolean("discard",false)}
            ?: JSONObject().put("reason",reason.take(160)).put("discard",discard)
        if(discard && state.ended?.optBoolean("owner_delete_required")==true)end.put("owner_delete_required",true)
        pendingEnds[id]=end
        // Stop replay in this process immediately if an explicit discard's
        // fsync reports an uncertain failure. Never fall back to its old audio.
        if(end.getBoolean("discard")) state.ended=end
        write(id,"end.enc",end);state.ended=end
        retention?.finish(id,end.getString("reason"),end.getBoolean("discard"))
        if(end.getBoolean("discard")) {
            // Persist intent before dropping a potentially committed old request.
            deactivateConflict(state)
            clearFlight(state)
            deleteFrames(state)
        }
        pendingEnds.remove(id)
    }

    /** Called only after collector ownership is released, never by ordinary UI reads.
     * Frozen requests remain byte-identical; recovery only completes source end intent. */
    @Synchronized fun reconcileInterruptedSessions() {
        pendingEnds.toMap().forEach {(id,end) ->finish(id,end.getString("reason"),end.getBoolean("discard"))}
        states.values.filter {!it.retentionPending && it.ended==null}.toList().forEach {finish(it.id,"collector_restarted",false)}
    }

    @Synchronized fun nextBatch():Batch? {
        for(state in states.values.sortedBy {it.meta.getLong("started_at")}) {
            if(state.retentionPending)continue
            // One queue-owned slow receipt lane cannot monopolize delivery of
            // new short recordings or grow one executor per service reconnect.
            if(slowAcknowledgement!=null && (state.id==slowAcknowledgement?.id ||
                    state.ended!=null && state.total>synchronousFinalAckBytes))continue
            // RAM suppression is not a durable discard. Never remove source/flight
            // bytes or publish a discard batch until the owned end marker commits.
            // A crash before that commit can recover only the previous disk state.
            pendingEnds[state.id]?.takeIf {it.getBoolean("discard")}?.let {end ->
                finish(state.id,end.getString("reason"),true)
            }
            refreshFrames(state)
            if(state.ended?.optBoolean("discard")==true) cleanupDiscard(state)
            if(state.conflict!=null) continue
            if(state.ended?.optBoolean("owner_delete_required")==true && clock()<state.retryAfter) continue
            state.flight?.let { flight ->
                if(state.ended?.optBoolean("discard")==true && !flight.discard) clearFlight(state)
                else if(retired(state,flight)) {deactivateConflict(state);clearFlight(state);pruneAcknowledged(state)}
                else {retention?.frozen(flight);return flight}
            }
            val frames=JSONArray();var end=state.ack;var bytes=0
            if(state.ended?.optBoolean("discard")!=true) {
                for(file in state.frames.tailMap(state.ack,true).values) {
                    val f=read(state.id,file.name);val offset=f.getLong("offset")
                    val size=Base64.getDecoder().decode(f.getString("data")).size
                    if(offset<state.ack) continue
                    check(offset==end) {"Phone queue has a missing range"}
                    if(frames.length()>=48 || bytes+size>49152) break
                    frames.put(JSONObject().put("seq",f.getLong("seq")).put("captured_at_ms",f.getLong("captured_at_ms")).put("data",f.getString("data")))
                    end+=size;bytes+=size
                }
            }
            val final=state.ended!=null && (end==state.total || state.ended!!.optBoolean("discard"))
            if(frames.length()==0 && !final && File(root,"${state.id}/ack.enc").exists()) continue
            val body=JSONObject().put("session",state.meta).put("offset",state.ack).put("frames",frames).put("final",final)
            if(final) body.put("reason",state.ended!!.getString("reason")).put("discard",state.ended!!.optBoolean("discard"))
            val batch=Batch(state.id,body.toString(),end,final)
            // Commit the exact request before exposing it to the network. Later
            // audio/end markers never rebuild a lost-ACK retry at the same offset.
            write(state.id,"flight.enc",JSONObject().put("body",batch.encodedBody).put("end_offset",end).put("final",final))
            state.flight=batch
            retention?.frozen(batch)
            return batch
        }
        return null
    }

    /** Returns true when a large receipt is handled outside the delivery thread.
     * A busy lane leaves the exact frozen request for a later identical retry. */
    fun acknowledgeInBackgroundIfLarge(batch:Batch,next:Long,finalized:Boolean,deleted:Boolean,
        responseBody:String,completed:(Boolean,Long)->Unit):Boolean {
        synchronized(this) {
            val state=states[batch.id] ?: return false
            if(!(batch.final || deleted) || state.total<=synchronousFinalAckBytes)return false
            acknowledgeable(batch,next,finalized,deleted) ?: return true
            if(slowAcknowledgement!=null)return true
            slowAcknowledgement=batch
        }
        acknowledgementWorker.execute {
            var ok=false;var advanced=0L
            try {advanced=acknowledge(batch,next,finalized,deleted,responseBody);ok=true}
            catch(_:Exception) {
                synchronized(this) {
                    states[batch.id]?.let {it.retentionPending=true;it.retentionFailed=true;it.retentionRecovering=false}
                }
            } finally {
                synchronized(this) {if(slowAcknowledgement==batch)slowAcknowledgement=null}
            }
            completed(ok,advanced)
        }
        return true
    }

    /** Returns newly acknowledged progress, never the size of a retried request.
     * Retained-source authentication can be very slow for a resumed final batch;
     * it owns no queue monitor. Revalidate before committing or pruning anything. */
    fun acknowledge(batch:Batch,next:Long,finalized:Boolean,deleted:Boolean=false,responseBody:String?=null):Long {
        val (owned,total)=synchronized(this) {
            val state=acknowledgeable(batch,next,finalized,deleted) ?: return 0L
            state to state.total
        }
        retention?.acknowledged(batch,next,finalized,deleted,requireNotNull(responseBody))
        return synchronized(this) {
            val state=acknowledgeable(batch,next,finalized,deleted) ?: return@synchronized 0L
            check(state===owned) {"Recording ownership changed during receipt authentication"}
            if(deleted || finalized)check(state.total==total) {"Source advanced during full-range authentication"}
            if(deleted) {tombstone(batch.id);return@synchronized 0L}
            val advanced=next-state.ack
            write(batch.id,"ack.enc",JSONObject().put("next_offset",next).put("finalized",finalized).put("batch_sha256",batch.digest))
            state.ack=next;state.ackDigest=batch.digest;state.ackFinalized=finalized
            deactivateConflict(state)
            if(finalized && batch.final)tombstone(batch.id)
            else {
                pruneAcknowledged(state)
                if(!batch.final && state.flight?.digest==batch.digest)clearFlight(state)
            }
            advanced
        }
    }

    /** Caller owns the queue monitor; this performs no retained-source IO. */
    private fun acknowledgeable(batch:Batch,next:Long,finalized:Boolean,deleted:Boolean):State? {
        val state=states[batch.id] ?: return null
        check(!state.retentionPending) {"Source verification must precede acknowledgement cleanup"}
        if(deleted) {
            require(state.flight?.digest==batch.digest) {"Deletion does not match frozen request"}
            return state
        }
        if(state.ended?.optBoolean("discard")==true && !batch.discard)return null
        require(next==batch.endOffset && next<=state.total) {"Receiver acknowledgement does not match the sent range"}
        require(!finalized || batch.final) {"Unexpected final acknowledgement"}
        require(!batch.discard) {"Discard requires a receiver deletion acknowledgement"}
        if(next<state.ack)return null
        require(state.flight?.digest==batch.digest || (state.ackDigest==batch.digest && next==state.ack)) {"Acknowledgement does not match frozen request"}
        return state
    }

    @Synchronized fun tombstone(id:String) {
        require(valid(id))
        val bytes=JSONArray((tombstones+id).toList()).toString().toByteArray()
        atomic(File(root,"tombstones.enc"),encrypt(bytes,"tombstones"))
        tombstones+=id;states.remove(id);pendingEnds.remove(id)
        val dir=File(root,id);dir.listFiles().orEmpty().forEach {remove(it)};dir.delete();syncDirectory(root)
    }

    /** Authenticated owner deletion is distinct from successful delivery retirement. */
    fun ownerDelete(id:String) {
        require(valid(id))
        val deferred=synchronized(this) {states[id]?.takeIf {it.retentionPending}}
        if(deferred!=null) {
            // Fence retained readers outside the queue monitor. A concurrent
            // legacy scan may finish, but cannot publish over that deletion.
            retention?.finish(id,"owner_deleted",true)
            synchronized(this) {if(states[id]===deferred)tombstone(id)}
        } else synchronized(this) {
            if(id in states)finish(id,"owner_deleted",true)
            else retention?.finish(id,"owner_deleted",true)
            tombstone(id)
        }
    }

    private fun cleanupDiscard(state:State) {
        retention?.finish(state.id,state.ended?.getString("reason") ?: "owner_deleted",true)
        deactivateConflict(state)
        if(state.flight?.discard==false) clearFlight(state)
        deleteFrames(state)
    }
    private fun retired(state:State,batch:Batch)=state.ackDigest==batch.digest && state.ack==batch.endOffset && (!batch.final || state.ackFinalized)
    private fun clearFlight(state:State) {
        val file=File(root,"${state.id}/flight.enc")
        if(file.exists()) remove(file)
        state.flight=null
    }
    private fun pruneAcknowledged(state:State) {
        refreshFrames(state)
        val iterator=state.frames.headMap(state.ack,false).entries.iterator()
        while(iterator.hasNext()) {
            val file=iterator.next().value
            try {remove(file)} finally {if(!file.exists())iterator.remove()}
        }
    }

    @Synchronized fun parkOwnerDeletion(batch:Batch) {
        val state=states[batch.id] ?: return
        require(batch.discard && state.ended?.optBoolean("discard")==true && state.flight?.digest==batch.digest)
        val marker=JSONObject(state.ended.toString()).put("owner_delete_required",true)
        state.ended=marker
        write(state.id,"end.enc",marker)
        state.retryAfter=clock()+30_000
    }
    @Synchronized fun retryParkedOnReconnect() {states.values.forEach {it.retryAfter=0}}
    @Synchronized fun ownerDeleteRequiredCount()=states.values.count {it.ended?.optBoolean("owner_delete_required")==true}

    private fun deactivateConflict(state:State) {
        val current=state.conflict ?: return
        write(state.id,"conflict.enc",JSONObject(current.toString()).put("active",false))
        state.conflict=null
    }
    @Synchronized fun parkConflict(batch:Batch,reason:String) {
        require(reason in setOf("session_conflict","offset_conflict"))
        val state=states[batch.id] ?: return
        require(state.flight?.digest==batch.digest)
        val marker=JSONObject().put("active",true).put("conflict_id",UUID.randomUUID().toString())
            .put("reason",reason).put("batch_sha256",batch.digest)
            .put("offset",batch.body.getLong("offset")).put("end_offset",batch.endOffset)
        // Suppress automatic replay even if directory fsync reports uncertainty.
        state.conflict=marker
        write(state.id,"conflict.enc",marker)
    }
    @Synchronized fun retryConflict(id:String,conflictId:String):Boolean {
        require(valid(id) && valid(conflictId))
        val state=states[id] ?: return false
        val current=state.conflict ?: File(root,"$id/conflict.enc").takeIf {it.exists()}?.let {read(id,"conflict.enc")} ?: return false
        if(current.getString("conflict_id")!=conflictId)return false
        if(!current.getBoolean("active"))return true
        val cleared=JSONObject(current.toString()).put("active",false)
        write(id,"conflict.enc",cleared)
        state.conflict=null
        return true
    }
    @Synchronized fun parkedSessions()=states.values.count {it.conflict!=null}
    @Synchronized fun conflicts():JSONArray = JSONArray().apply {
        states.values.filter {it.conflict!=null}.take(16).forEach {state ->
            val row=JSONObject(state.conflict.toString());row.remove("active")
            put(row.put("session_id",state.id))
        }
    }

    fun command(id:String):JSONObject?=synchronized(commandLock) {
        require(valid(id));File(root,"commands/$id.enc").takeIf { it.exists() }?.let { read("commands","$id.enc") }
    }
    /** A filename fence only, never authority to execute or acknowledge a command.
     * Known IDs must undergo their ordinary authenticated lookup before effects. */
    fun isKnownCommand(id:String)=id in knownCommands
    fun saveCommand(id:String,receipt:JSONObject)=synchronized(commandLock) {
        require(valid(id));knownCommands.add(id);write("commands","$id.enc",receipt)
        File(root,"commands").listFiles().orEmpty().filter { it.name.endsWith(".enc") }.sortedByDescending { it.lastModified() }.drop(256).forEach {
            remove(it);knownCommands.remove(it.name.removeSuffix(".enc"))
        }
    }
    @Synchronized fun queuedBytes()=states.values.sumOf {if(it.ended?.optBoolean("discard")==true)0L else it.total-it.ack}
    @Synchronized fun queuedSessions()=states.size
    @Synchronized fun full()=capacityHit || bytesOnDisk>=maxBytes

    private fun scanFrames(dir:File):List<File> {
        frameScans++
        return dir.listFiles().orEmpty().filter {framePattern.matches(it.name)}
    }
    private fun refreshFrames(state:State) {
        if(!state.framesDirty)return
        val rebuilt=TreeMap<Long,File>();var total=state.ack
        scanFrames(File(root,state.id)).forEach {file ->
            val offset=file.name.substringBefore('.').toLong(16)
            val frame=read(state.id,file.name);require(frame.getLong("offset")==offset)
            val bytes=Base64.getDecoder().decode(frame.getString("data"))
            total=maxOf(total,offset+bytes.size)
            // A rename may have committed before append's directory fsync failed.
            // Retain that authenticated source before any normal final marker.
            if(state.ended?.optBoolean("discard")!=true)retention?.frame(state.id,offset,
                frame.getLong("seq"),frame.getLong("captured_at_ms"),bytes)
            rebuilt[offset]=file
        }
        state.frames.clear();state.frames.putAll(rebuilt)
        state.total=maxOf(total,state.flight?.endOffset ?: 0);state.framesDirty=false
    }
    private fun deleteFrames(state:State) {
        refreshFrames(state)
        val iterator=state.frames.entries.iterator()
        while(iterator.hasNext()) {
            val file=iterator.next().value
            try {remove(file)} finally {if(!file.exists())iterator.remove()}
        }
    }
    private fun valid(id:String)=idPattern.matches(id)
    private fun read(id:String,name:String)=JSONObject(decrypt(File(root,"$id/$name"),"$id/$name").toString(Charsets.UTF_8))
    private fun write(id:String,name:String,value:JSONObject) {
        require(valid(id));val dir=File(root,id)
        if(!dir.exists()) { check(dir.mkdir());syncDirectory(root) }
        atomic(File(dir,name),encrypt(value.toString().toByteArray(),"$id/$name"))
    }
    private fun atomic(file:File,bytes:ByteArray)=synchronized(fileIoLock) {
        val ceiling=if(file.name.endsWith(".frame.enc")) maxBytes else maxBytes+8L*1024*1024
        if(bytesOnDisk+bytes.size>ceiling) {capacityHit=true;throw Full()}
        val temp=File(file.parentFile,file.name+".tmp")
        FileOutputStream(temp).use { it.write(bytes);it.fd.sync() }
        val old=file.length()
        Files.move(temp.toPath(),file.toPath(),StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING)
        bytesOnDisk+=bytes.size-old
        syncDirectory(file.parentFile!!)
    }
    private fun remove(file:File)=synchronized(fileIoLock) {
        val old=file.length();check(file.delete());bytesOnDisk-=old;capacityHit=false;syncDirectory(file.parentFile!!)
    }
    private fun encrypt(data:ByteArray,aad:String):ByteArray {
        val c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.ENCRYPT_MODE,key)
        c.updateAAD(("freebee-outbox-v2:"+aad).toByteArray());return c.iv+c.doFinal(data)
    }
    private fun decrypt(file:File,aad:String):ByteArray {
        val b=file.readBytes();require(b.size>=28)
        val c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.DECRYPT_MODE,key,GCMParameterSpec(128,b,0,12))
        c.updateAAD(("freebee-outbox-v2:"+aad).toByteArray());return c.doFinal(b,12,b.size-12)
    }
}
