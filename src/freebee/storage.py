"""Encrypted entry catalog and explicit, resumable legacy application migration."""
from __future__ import annotations
import base64
import copy
import hashlib
import json
from pathlib import Path
import time
import uuid
from .upstream import entries as e
from .vault import VaultError, CorruptVault
from .history import empty_history, append_version, purge_versions, metadata, version

SOURCE_FIELDS = ('id', 'transcript', 'started_at', 'duration_s')
SOURCE_MUTATION_FIELDS = SOURCE_FIELDS + ('capture',)
AUTHORITY_FIELDS = SOURCE_MUTATION_FIELDS + ('title', 'summary')
ANALYSIS_FIELDS = ('title', 'summary', 'action_items', 'summary_method', 'summary_inference',
                   'summary_source_revision', 'summary_stale')


def source_revision(entry):
    fields = {key: entry.get(key) for key in SOURCE_FIELDS}
    if entry.get('capture') is not None:
        fields['capture'] = entry['capture']
    if entry.get('source_epoch'):
        fields['source_epoch'] = entry['source_epoch']
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def revision(entry):
    fields={k:entry.get(k) for k in ('id','title','summary','transcript','started_at','duration_s')}
    if entry.get('capture') is not None:
        fields['capture'] = entry['capture']
    if entry.get('authority_epoch'):
        fields['authority_epoch'] = entry['authority_epoch']
    return hashlib.sha256(json.dumps(fields,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


class Store(e.EntryStore):
    def __init__(self, root, vault, on_change=None):
        super().__init__(root,on_change)
        self.vault=vault;self._words=[]
        self.retention={'days':None,'audio_days':None}
        self.history = empty_history()
        self.history_enrollment = {'history_schema': 1}
        self._committed_entries = {}

    def save(self):
        self.vault.write_json('catalog',{'version':1,'entries':self.entries,'deleted':self.deleted,
            'generations':self.gen,'words':self._words,'retention':self.retention,'history':self.history,
            **self.history_enrollment})
        self._committed_entries = copy.deepcopy(self.entries)

    def load(self,recent_s=0):
        saved=self.vault.read_json('catalog',{})
        self.entries=saved.get('entries',{});self.deleted=saved.get('deleted',{});self.gen=saved.get('generations',{})
        self._words=saved.get('words',[]);self.retention=saved.get('retention',self.retention)
        self.history = saved.get('history', empty_history())
        self.history_enrollment = {key: saved[key] for key in
            ('history_schema', 'history_migration_pending', 'history_migration_id') if key in saved}
        if not saved.get('entries') and not saved.get('deleted') and not self.history['snapshots']:
            self.history_enrollment.setdefault('history_schema', 1)
        self._committed_entries = copy.deepcopy(self.entries)
        self.stems={id:'vault:'+id for id in self.entries}
        unfinished=[]
        for id in self.deleted:
            purge_versions(self.history, id)
            # The entry can already be absent when a crash interrupted its unlink.
            self.vault.delete_audio(id);self.vault.delete("metadata/"+id)
        for id,entry in list(self.entries.items()):
            if id in self.deleted:
                self.entries.pop(id);self.vault.delete_audio(id);continue
            if entry.get("audio_expired"):
                # This catalog flag is a durable audio-only tombstone. Complete any
                # interrupted unlink before reopening the retained text library.
                self.vault.delete_audio(id);self.vault.delete("metadata/"+id)
                self.gen.setdefault(id,0)
                if entry['status'] in ('recording','queued','transcribing','diarizing','summarizing'):entry['status']='done'
                continue
            journal=self.vault.journal(id)
            if entry.get("durable_offset",0)>journal.next_offset: raise CorruptVault("Acknowledged audio is missing")
            if entry.get('durable_finalized') and not journal.finalized:raise CorruptVault('Acknowledged recording finality is missing')
            if journal.finalized:entry['durable_finalized']=True
            if entry['status'] in ('recording','transcribing','summarizing','diarizing','queued'):
                # An encrypted final record is authoritative across a catalog-write crash.
                if journal.finalized: entry['status']='queued';self.queue.add(id)
                else: entry['status']='recording';unfinished.append(id)
            self.gen.setdefault(id,0)
        for id, entry in self.entries.items():
            entry['revision'] = revision(entry)
            if id not in self.history['references']:
                self._archive(entry, reason='migration-baseline')
        if saved or self.history_enrollment:self.save()
        return unfinished

    def _write(self,id):
        old = self._committed_entries.get(id)
        entry = self.entries[id]
        history = copy.deepcopy(self.history)
        content_changed = old is None or any(entry.get(key) != old.get(key)
                                             for key in SOURCE_MUTATION_FIELDS + ANALYSIS_FIELDS)
        try:
            # Epochs are owned here, never restored from a caller's old snapshot.
            # Content hashes alone would revive grants after an A -> B -> A edit.
            for field, fields in (('authority_epoch', AUTHORITY_FIELDS), ('source_epoch', SOURCE_MUTATION_FIELDS)):
                if old and any(entry.get(key) != old.get(key) for key in fields):
                    entry[field] = str(uuid.uuid4())
                elif old and old.get(field):
                    entry[field] = old[field]
                elif old is None and self.history_enrollment.get('history_schema') == 1:
                    entry[field] = str(uuid.uuid4())
                else:
                    entry.pop(field, None)
            entry['revision'] = revision(entry)
            self._archive(entry, previous=old)
            self.save()
        except Exception:
            self.history = history
            if old is not None and content_changed:
                self.entries[id] = copy.deepcopy(old)
                if old.get('status') == 'queued': self.queue.add(id)
                else: self.queue.discard(id)
            elif old is None:
                self.entries.pop(id, None)
                self.stems.pop(id, None)
                self.gen.pop(id, None)
                self.queue.discard(id)
            # Delivery intent/checkpoint failures retain their conservative RAM
            # flags. Ingest retries must persist intent before appending final
            # audio and must not advance its generation a second time.
            raise

    def _archive(self, entry, reason='changed', previous=None):
        id = entry['id']
        if isinstance(entry.get('transcript'), dict):
            payload = {key: entry.get(key) for key in ('transcript', 'started_at', 'duration_s', 'capture')}
            append_version(self.history, id, 'transcript', payload, source_revision=source_revision(entry),
                           actor='owner' if entry['transcript'].get('language') == 'edited' else 'processor', reason=reason)
        if entry.get('title') is not None or entry.get('summary') is not None:
            # Preserve the source that actually produced the note. A transcript
            # edit alone must not relabel an earlier generated analysis as new.
            if not entry.get('summary_source_revision'):
                entry['summary_source_revision'] = source_revision(previous or entry)
            if previous and all(entry.get(key) == previous.get(key) for key in ANALYSIS_FIELDS):
                return
            payload = {key: entry.get(key) for key in ANALYSIS_FIELDS}
            append_version(self.history, id, 'analysis', payload,
                           source_revision=entry['summary_source_revision'], reason=reason)

    def history_list(self, recording_id, kind=None):
        with self.lock:
            return metadata(self.history, recording_id, kind) if self.get(recording_id) else []

    def history_get(self, recording_id, version_id):
        with self.lock:
            if not self.get(recording_id): raise KeyError(recording_id)
            return version(self.history, recording_id, version_id)
    def _write_deleted(self): self.save()
    def _load_deleted(self): pass
    def create(self,entry,stem=None):
        if self.is_deleted(entry['id']):raise ValueError('Recording was deleted')
        return super().create(entry,'vault:'+entry['id'])
    def delete(self,id,keep_files=False):
        with self.lock:
            old=self.entries.pop(id,None)
            if old is None:
                if id in self.history['references'] or id in self.deleted:
                    previous = self._committed_entries.get(id, {})
                    purge_versions(self.history, id); self.save()
                    self.vault.delete_audio(id); self.vault.delete('metadata/'+id)
                    self._notify({'id': id, 'kind': previous.get('kind', 'note'), 'status': 'deleted', 'title': None})
                return False
            self.stems.pop(id,None);self.gen.pop(id,None);self.queue.discard(id)
            self.deleted[id]=e.now_ms();purge_versions(self.history, id)
            self.save() # Tombstone and history purge are durable before deleting audio.
            self.vault.delete_audio(id)
            self.vault.delete("metadata/"+id)
        self._notify({'id':id,'kind':old['kind'],'status':'deleted','title':None})
        return True
    def words(self): return self._words.copy()
    def set_words(self,words):
        with self.lock:self._words=e.rtb_process.clean_words(words);self.save()
        return self._words.copy()
    def audio_file(self,id): return None,None # Audio is decrypted to memory by the adapter.
    def is_audio_expired(self,id):
        return bool(self.entries.get(id,{}).get('audio_expired'))
    def audio_bytes(self,id):
        with self.lock:
            if self.is_deleted(id) or id not in self.entries or self.is_audio_expired(id):return b''
            return self.vault.journal(id).audio()
    def reprocess(self,id):
        if self.is_audio_expired(id):return False
        return super().reprocess(id)
    def set_retention(self,days=None,audio_days=None):
        for v in (days,audio_days):
            if v is not None and (isinstance(v,bool) or not isinstance(v,int) or not 1<=v<=36500):raise ValueError('Invalid retention')
        self.retention={'days':days,'audio_days':audio_days};self.save();return self.retention
    def expiration_plan(self,now=None):
        now=e.now_ms() if now is None else now
        result={"recording_ids":[],"audio_ids":[],"sources":{},"retention":dict(self.retention)}
        days=self.retention.get('days');audio_days=self.retention.get('audio_days')
        for id,entry in list(self.entries.items()):
            if entry['status']=='recording':continue
            age=now-(entry.get('started_at') or now)
            if days and age>days*86400000:result['recording_ids'].append(id)
            elif audio_days and age>audio_days*86400000 and not entry.get('audio_expired'):result['audio_ids'].append(id)
            else:continue
            result['sources'][id]={"revision":revision(entry),"status":entry['status']}
        result['records']=len(result['recording_ids']);result['audio_recordings']=len(result['audio_ids'])
        result['preview_digest']=hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()
        return result
    def apply_expiration(self,plan):
        with self.lock:
            if plan['retention']!=self.retention:raise ValueError('Retention policy changed; preview again')
            for id,source in plan['sources'].items():
                entry=self.get(id)
                if not entry or revision(entry)!=source['revision'] or entry['status']!=source['status']:raise ValueError('Recording changed; preview again')
            for id in plan['recording_ids']:self.delete(id)
            for id in plan['audio_ids']:
                # Persist the policy tombstone first. If the process dies during
                # unlink, load() completes it and late delivery still cannot revive it.
                self.gen[id]=self.gen.get(id,0)+1
                status=self.entries[id]['status']
                if status in ('queued','transcribing','diarizing','summarizing'):status='done'
                self.update(id,audio=None,audio_expired=True,audio_expired_at=e.now_ms(),status=status,notify=True)
                self.vault.delete_audio(id);self.vault.delete("metadata/"+id)
        return {'deleted':plan['recording_ids'],'audio_removed':plan['audio_ids']}
    def expire(self,now=None):
        return self.apply_expiration(self.expiration_plan(now))['deleted']


def legacy_inventory(data):
    data=Path(data);found=[]
    for pattern in ('recordings/**/*.aac','recordings/**/*.wav','recordings/**/*.m4a','recordings/**/*.json','recordings/**/*.jsonl','search.sqlite3*'):
        found.extend(p for p in data.glob(pattern) if p.is_file())
    return sorted(set(found))


def migrate_legacy(data,vault):
    """Only application-library files; research originals/exports are outside this boundary.

    Encrypt complete migration staging as one authenticated blob first. Verification
    precedes removing originals; rerunning after interruption resumes from staging.
    """
    data=Path(data);files=legacy_inventory(data)
    staged=vault.read_json('legacy-migration')
    if staged is None:
        if not files:return {'migrated':0,'remaining':0}
        staged={'files':{str(p.relative_to(data)):base64.b64encode(p.read_bytes()).decode() for p in files}}
        vault.write_json('legacy-migration',staged)
        if vault.read_json('legacy-migration')!=staged:raise VaultError('Migration verification failed')
    # Load the original catalog in memory using a synthetic temporary reader that never writes.
    entries={};tombstones={};words=[];mapped=set()
    for name,encoded in staged['files'].items():
        if name.endswith('.json'):
            obj=json.loads(base64.b64decode(encoded))
            if name.endswith('/deleted.json'):tombstones.update(obj)
            elif name.endswith('/words.json'):words=obj.get('words',[])
            elif isinstance(obj,dict) and obj.get('id'):entries[obj['id']]=obj
    store=Store(str(data/'recordings'),vault);store.entries=entries;store.deleted=tombstones;store.gen={id:0 for id in entries};store._words=words
    # Encryption migration is not authority enrollment. The explicit stopped
    # history step must seed epochs/reviews before this imported library starts.
    store.history_enrollment = {}
    for id,entry in entries.items():
        stem=None
        for name,encoded in staged['files'].items():
            if name.endswith('.json'):
                try:obj=json.loads(base64.b64decode(encoded))
                except (ValueError,UnicodeError):continue
                if isinstance(obj,dict) and obj.get('id')==id:stem=name[:-5];break
        audio_name=(stem or '')+'.aac'
        audio=staged['files'].get(audio_name)
        if audio:
            mapped.add(audio_name);raw=base64.b64decode(audio);journal=vault.journal(id)
            if not journal.finalized:
                offset=journal.next_offset
                for start in range(offset,len(raw),65536):
                    chunk=raw[start:start+65536]
                    journal.append(start,[{'seq':0,'captured_at_ms':entry.get('started_at') or 0,'data':base64.b64encode(chunk).decode()}])
                journal.append(len(raw),[],True)
            if journal.audio()!=raw:raise VaultError('Encrypted audio verification failed')
            entry['durable_offset']=len(raw)
            entry['durable_finalized']=True
        metadata=staged['files'].get((stem or '')+'.packets.jsonl')
        if metadata:vault.write('metadata/'+id,base64.b64decode(metadata))
        entry['revision']=revision(entry)
    orphan=[name for name in staged['files'] if name.endswith('.aac') and not name.endswith('.complete.aac') and name not in mapped]
    if orphan:raise VaultError('Unindexed original audio requires an explicit import; originals preserved')
    if any(name.endswith('-wal') and base64.b64decode(value) for name,value in staged['files'].items()):raise VaultError('Legacy SQLite WAL must be checkpointed before migration')
    # Preserve existing encrypted tasks if retrying after completion, otherwise migrate SQLite in memory.
    if not vault.exists('search'):
        for name,encoded in staged['files'].items():
            if name=='search.sqlite3':vault.write('search',base64.b64decode(encoded))
    store.save()
    if vault.read_json('catalog')['entries']!=entries:
        raise VaultError('Encrypted catalog verification failed after migration')
    for name,encoded in staged['files'].items():
        path=data/name
        if path.exists():
            if hashlib.sha256(path.read_bytes()).digest()!=hashlib.sha256(base64.b64decode(encoded)).digest():
                raise VaultError('Legacy data changed during migration; originals preserved')
    for name in staged['files']:
        p=data/name;p.unlink(missing_ok=True)
    # The encrypted staging archive is deliberately removed after authenticated target verification.
    vault.delete('legacy-migration')
    return {'migrated':len(entries),'remaining':len(legacy_inventory(data))}
