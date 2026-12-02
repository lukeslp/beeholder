"""Owner review of an untrusted watch intent, within an existing read-only grant.

The phone supplies identities, never owner authority. Opening a review creates no
bookmark or handoff. Only an explicit owner confirmation can do that.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import uuid


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


class WatchReview:
    def __init__(self,app):
        self.app=app
        self.clock=app.shares.clock
        self.previews={}

    def _source(self,data):
        fields={'grant_id','recording_id','revision','start','request_id','watch_request_id'}
        if not isinstance(data,dict) or set(data)!=fields:raise ValueError('Invalid watch source fields')
        recording=data['recording_id'];revision=data['revision'];start=data['start'];watch=data['watch_request_id']
        if not isinstance(recording,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',recording):raise ValueError('Invalid recording identity')
        if not isinstance(revision,str) or not 1<=len(revision)<=128:raise ValueError('Invalid source revision')
        if isinstance(start,bool) or not isinstance(start,(int,float)) or not math.isfinite(start) or start<0:raise ValueError('Invalid source time')
        if isinstance(watch,bool) or not isinstance(watch,int) or not 1<=watch<2**31:raise ValueError('Invalid watch request identity')
        for field in ('grant_id','request_id'):
            value=data[field]
            if not isinstance(value,str) or len(value)!=36:raise ValueError('Invalid watch review identity')
            try:parsed=uuid.UUID(value)
            except ValueError:raise ValueError('Invalid watch review identity') from None
            if parsed.version!=4 or str(parsed)!=value:raise ValueError('Invalid watch review identity')
        grant=self.app.shares.grants.get(data['grant_id'])
        if not grant:raise PermissionError('Grant unavailable; review the source again')
        record=self.app.shares.get(grant,recording)
        if record.get('revision')!=revision:raise PermissionError('Source changed; select it again')
        # Bind to the exact quote start offered under the selected grant. A valid
        # record ID alone cannot turn an unshared range into a watch source.
        transcript=record.get('transcript') or {}
        if transcript.get('audio_timeline') != 'retained-framed-audio':
            raise PermissionError('Source timing is unavailable; deliberately reprocess this recording first')
        segments=transcript.get('segments',[])
        segment=next((s for s in segments if s.get('start')==start and s.get('text')),None)
        if segment is None:raise PermissionError('Source time is outside the selected excerpt')
        return {**data,'start':float(start),'title':str(record.get('title') or 'Recording'),
                'text':segment['text'],'end':segment['end'],'grant_name':str(grant.get('name') or 'Grant'),
                'grant_expires_at':grant['expires_at']}

    def _prune(self):
        now=self.clock()
        self.previews={k:v for k,v in self.previews.items() if v['expires_at']>now}

    def preview(self,data):
        with self.app.store.lock:
            source=self._source(data)
            self._prune()
            if len(self.previews)>=100:raise ValueError('Too many pending watch reviews')
            key=secrets.token_hex(32)
            expires=min(self.clock()+60,source['grant_expires_at'])
            # Cache only identities and a content hash. No quote or credential is
            # retained here; confirmation reads and validates the grant again.
            self.previews[key]={'binding':dict(data),'content_digest':_digest(source),'expires_at':expires}
            return dict(source,preview_digest=key,expires_in_seconds=max(0,expires-self.clock()))

    def confirm(self,data):
        if not isinstance(data,dict) or set(data)!={'preview_digest','action','reviewed'}:raise ValueError('Invalid watch confirmation fields')
        if data['reviewed'] is not True:raise ValueError('Review the source first')
        action=data['action']
        if action not in ('open','bookmark'):raise ValueError('Invalid watch action')
        if not isinstance(data['preview_digest'],str):raise ValueError('Invalid watch preview')
        with self.app.store.lock:
            self._prune()
            preview=self.previews.get(data['preview_digest'])
            if not preview:raise PermissionError('Watch review expired; reopen it')
            source=self._source(preview['binding'])
            if _digest(source)!=preview['content_digest']:raise PermissionError('Source changed; review it again')
            args={'recording_id':source['recording_id'],'revision':source['revision'],'start':source['start'],
                  'request_id':source['request_id']+('-handoff' if action=='open' else '-bookmark')}
            actor='watch-review:'+source['grant_id']
            if action=='open':
                args['watch_request_id']=source['watch_request_id']
                receipt=self.app.integrations.handoff(args,actor)
            else:
                args['origin']='watch-review'
                receipt=self.app.integrations.bookmark(args,actor)
            return {'action':action,'receipt':receipt}

    def source_changed(self,recording_id):
        with self.app.store.lock:
            self.previews={k:v for k,v in self.previews.items() if v['binding']['recording_id']!=recording_id}
