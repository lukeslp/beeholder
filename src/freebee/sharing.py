"""Explicit, expiring, revocable recording grants. Sharing is closed by default."""
from __future__ import annotations
import hashlib
import hmac
import json
import secrets
import time
import uuid
from functools import wraps
from pathlib import Path
from .storage import revision

ALLOWED_FIELDS={'title','summary','transcript'}

class ShareDenied(PermissionError): pass


def source_locked(method):
    @wraps(method)
    def call(self,*args,**kwargs):
        with self.store.lock:return method(self,*args,**kwargs)
    return call


class Shares:
    def __init__(self,vault,store,clock=time.time):
        self.vault,self.store,self.clock=vault,store,clock
        self.grants=vault.read_json('shares',{})
        self._pending_save=False
        if self._prune_expired():self._save()
    def _save(self):
        self._pending_save=True
        self.vault.write_json('shares',self.grants)
        self._pending_save=False
    def _prune_expired(self):
        """Expired grants keep no frozen excerpt, revisions or recording identities."""
        now=self.clock();changed=False
        for grant in self.grants.values():
            if grant.get('expires_at',0)<=now and (grant.get('snapshot') or grant.get('revisions') or grant.get('recording_ids')):
                grant['snapshot']=[];grant['revisions']={};grant['recording_ids']=[]
                changed=True
        # Keep suppression in RAM on failure, but retry the durable cleanup before
        # a later request can report success without a new expiry transition.
        return changed or self._pending_save
    @source_locked
    def preview(self,ids,fields,max_characters=8000,segment_indexes=None):
        if not isinstance(ids,list) or not 1<=len(ids)<=100 or any(not isinstance(i,str) for i in ids):raise ValueError('Select recordings')
        if not isinstance(fields,list) or not fields or not set(fields)<=ALLOWED_FIELDS:raise ValueError('Invalid shared fields')
        if isinstance(max_characters,bool) or not isinstance(max_characters,int) or not 1<=max_characters<=16000:raise ValueError('Invalid excerpt limit')
        segment_indexes={} if segment_indexes is None else segment_indexes
        if not isinstance(segment_indexes,dict) or not set(segment_indexes)<=set(ids):raise ValueError('Invalid line selection')
        if segment_indexes and ('summary' in fields or 'transcript' not in fields):raise ValueError('Selected lines can share title and transcript only')
        records=[];remaining=max_characters
        for id in dict.fromkeys(ids):
            entry=self.store.get(id)
            if not entry or entry.get('status')=='recording':raise ValueError('Choose a saved recording')
            record={'id':id,'revision':revision(entry)}
            for field in fields:
                value=entry.get(field)
                if field=='transcript':
                    segments=[]
                    source=(value or {}).get('segments',[])
                    selected=segment_indexes.get(id)
                    if selected is not None:
                        if not isinstance(selected,list) or not selected or len(set(selected))!=len(selected) or any(isinstance(i,bool) or not isinstance(i,int) or not 0<=i<len(source) for i in selected):raise ValueError('Invalid selected transcript lines')
                        source=[source[i] for i in sorted(selected)]
                    elif segment_indexes:raise ValueError('Every selected recording needs exact line selection')
                    for s in source:
                        text=s['text'][:remaining];remaining-=len(text)
                        if text:segments.append({'start':s['start'],'end':s['end'],'text':text})
                    record[field]={'segments':segments,'audio_timeline':(value or {}).get('audio_timeline')}
                else:
                    text=str(value or '')[:remaining];remaining-=len(text);record[field]=text
            records.append(record)
        return {'records':records,'characters':max_characters-remaining,'max_characters':max_characters,'preview_digest':hashlib.sha256(json.dumps(records,sort_keys=True,ensure_ascii=False).encode()).hexdigest()}
    @source_locked
    def create(self,data):
        if data.get('reviewed') is not True:raise ValueError('Review the exact shared content first')
        ids=data.get('recording_ids');fields=data.get('fields',['title','summary']);maximum=data.get('max_characters',8000)
        preview=self.preview(ids,fields,maximum,data.get("segment_indexes"))
        if data.get('preview_digest')!=preview['preview_digest']:raise ValueError('Shared content changed; preview it again')
        seconds=data.get('expires_in_seconds',86400)
        if isinstance(seconds,bool) or not isinstance(seconds,int) or not 60<=seconds<=2592000:raise ValueError('Invalid expiry')
        id=str(uuid.uuid4());token=secrets.token_urlsafe(32)
        grant={'id':id,'name':str(data.get('name') or 'Selected recordings')[:100],
            'recording_ids':list(dict.fromkeys(ids)),'fields':fields,'max_characters':maximum,
            'expires_at':self.clock()+seconds,'revoked':False,
            'revisions':{r['id']:r['revision'] for r in preview['records']},
            'token_hash':hashlib.sha256(token.encode()).hexdigest(),'created_at':self.clock(),'snapshot':preview['records']}
        if not self.vault.injected:
            from .vault import enroll_secret
            enroll_secret(token)
        self.grants[id]=grant;self._save()
        return {'share':self.public(grant),'credential':{'id':id,'token':token}}
    def public(self,g):return {k:v for k,v in g.items() if k not in ('token_hash','revisions','snapshot')}
    @source_locked
    def list(self):
        if self._prune_expired():self._save()
        return [dict(self.public(g),active=not g['revoked'] and g['expires_at']>self.clock()) for g in self.grants.values()]
    @source_locked
    def source_changed(self,id):
        if self._prune_expired():self._save()
        entry=self.store.get(id);current=revision(entry) if entry else None;changed=False
        for grant in self.grants.values():
            if id in grant['recording_ids'] and current!=grant['revisions'].get(id):
                grant['recording_ids'].remove(id);grant['revisions'].pop(id,None)
                grant['snapshot']=[r for r in grant['snapshot'] if r['id']!=id]
                if not grant['recording_ids']:grant['revoked']=True
                changed=True
        if changed:self._save()
    @source_locked
    def revoke(self,id):
        if id not in self.grants:raise KeyError(id)
        self.grants[id]['revoked']=True;self.grants[id]['snapshot']=[];self._save()
    @source_locked
    def authenticate(self,token):
        if self._prune_expired():self._save()
        digest=hashlib.sha256(token.encode()).hexdigest()
        for grant in self.grants.values():
            if hmac.compare_digest(digest,grant['token_hash']) and not grant['revoked'] and grant['expires_at']>self.clock():return grant
        raise ShareDenied('Share unavailable or expired')
    @source_locked
    def records(self,grant):
        if self._prune_expired():self._save()
        if grant.get('revoked') or grant.get('expires_at',0)<=self.clock():return []
        ids=[]
        for id in grant['recording_ids']:
            entry=self.store.get(id)
            if entry and revision(entry)==grant['revisions'].get(id):ids.append(id)
        return json.loads(json.dumps([record for record in grant['snapshot'] if record['id'] in ids]))
    @source_locked
    def search(self,grant,query):
        terms=str(query).casefold().split()[:20]
        if not terms:return {'results':[]}
        records=[r for r in self.records(grant) if all(t in json.dumps(r,ensure_ascii=False).casefold() for t in terms)]
        return {'results':records,'scope':grant['id']}
    @source_locked
    def get(self,grant,id):
        for record in self.records(grant):
            if record['id']==id:return record
        raise ShareDenied('Recording unavailable in this share; review source changes before sharing again')


def write_grant_file(path,credential,base_url):
    """Called by owner CLI; never print the token or register a client."""
    path=Path(path);path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    import os
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:json.dump(dict(credential,base_url=base_url),f);f.flush();os.fsync(f.fileno())
    return path
