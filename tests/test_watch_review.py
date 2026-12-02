import asyncio
import json
import uuid

import pytest

from freebee.integrations import Integrations
from freebee.server import App
from freebee.upstream import entries
from test_composition import FakeEngine,cfg,headers


def setup(tmp_path):
    config=cfg();config['collector_token']='synthetic-collector-only'
    app=App(config,tmp_path,engine_factory=FakeEngine)
    now=[100.]
    app.shares.clock=lambda:now[0]
    entry=entries.new_entry('watch-source',None,started_at=1)
    entry.update(status='done',title='Synthetic source',duration_s=12,transcript={'audio_timeline':'retained-framed-audio','segments':[
        {'start':0,'end':6,'text':'Unselected private line.'},
        {'start':6,'end':12,'text':'Selected seed packets.'}]})
    app.store.create(entry)
    request={'recording_ids':['watch-source'],'fields':['title','transcript'],
             'segment_indexes':{'watch-source':[1]},'max_characters':8000}
    preview=app.shares.preview(request['recording_ids'],request['fields'],request['max_characters'],request['segment_indexes'])
    grant=app.shares.create(dict(request,preview_digest=preview['preview_digest'],reviewed=True,expires_in_seconds=3600))
    binding={'grant_id':grant['share']['id'],'recording_id':'watch-source','revision':app.store.get('watch-source')['revision'],
             'start':6,'request_id':str(uuid.uuid4()),'watch_request_id':42}
    return app,grant,binding,now


def post(app,operation,body,auth=None):
    response=app.route('POST','/freebee/api/integrations/watch/'+operation,auth or headers(),json.dumps(body).encode())
    return response,json.loads(response.body)


def test_legacy_source_cannot_create_a_timed_watch_operation(tmp_path):
    async def run():
        app, _, binding, _ = setup(tmp_path)
        # Model an older already-reviewed snapshot with unverified timestamps.
        grant = app.shares.grants[binding['grant_id']]
        for record in grant['snapshot']:
            record['transcript'].pop('audio_timeline', None)
        response, _ = post(app, 'preview', binding)
        assert response.status == 403
        assert not app.integrations.data['operations']
    asyncio.run(run())


def test_integration_route_matrix_keeps_owner_and_share_authority_separate(tmp_path):
    async def run():
        app,grant,_,_=setup(tmp_path)
        routes=[
            ('GET','quotes'),('GET','bookmarks'),('POST','bookmarks'),
            ('DELETE','bookmarks/synthetic'),('POST','handoffs'),
            ('GET','handoffs/synthetic'),('POST','handoffs/synthetic/opened'),
            ('POST','context/preview'),('GET','context'),('POST','context'),
            ('DELETE','context/synthetic'),('POST','watch/preview'),
            ('POST','watch/confirm'),('GET','unknown'),
        ]
        principals=[headers(False),headers(authorization='Bearer synthetic-collector-only'),
                    headers(authorization='Bearer '+grant['credential']['token'])]
        try:
            for method,suffix in routes:
                for principal in principals:
                    response=app.route(method,'/freebee/api/integrations/'+suffix,principal,b'{}')
                    assert response.status==401,(method,suffix)
            for principal in (headers(False),headers(),
                              headers(False,cookie='freebee_session='+cfg()['browser_cookie']),
                              headers(authorization='Bearer synthetic-collector-only')):
                assert app.route('GET','/freebee/share/quotes?q=seed',principal,b'').status==403
            scoped=headers(authorization='Bearer '+grant['credential']['token'])
            assert app.route('GET','/freebee/share/quotes?q=seed',scoped,b'').status==200
            assert not app.integrations.data['operations']
        finally:
            app.engine.close()
    asyncio.run(run())


def test_preview_has_no_mutation_and_share_or_collector_cannot_confirm(tmp_path):
    async def run():
        app,grant,binding,_=setup(tmp_path)
        response,preview=post(app,'preview',binding)
        assert response.status==200 and preview['text']=='Selected seed packets.'
        assert 'Unselected' not in json.dumps(preview) and 'token' not in preview
        assert not app.integrations.data['operations']
        assert 'Selected seed packets.' not in repr(app.watch_review.previews)
        body={'preview_digest':preview['preview_digest'],'action':'bookmark','reviewed':True}
        for token in (grant['credential']['token'],'synthetic-collector-only','invalid'):
            assert post(app,'preview',binding,headers(authorization='Bearer '+token))[0].status==401
            assert post(app,'confirm',body,headers(authorization='Bearer '+token))[0].status==401
        result=json.loads(app.route('GET','/freebee/share/quotes?q=seed',headers(authorization='Bearer '+grant['credential']['token']),b'').body)
        assert result['scope']==grant['share']['id']
        assert not app.integrations.data['operations']
        await asyncio.sleep(0)
    asyncio.run(run())


def test_confirm_requires_review_then_is_idempotent_for_bookmark_and_open(tmp_path):
    async def run():
        app,_,binding,_=setup(tmp_path)
        _,preview=post(app,'preview',binding)
        body={'preview_digest':preview['preview_digest'],'action':'bookmark','reviewed':False}
        assert post(app,'confirm',body)[0].status==400
        body['reviewed']=True
        _,one=post(app,'confirm',body);_,two=post(app,'confirm',body)
        assert one==two and one['receipt']['start']==6
        assert len(app.integrations.bookmarks('watch-source'))==1
        body['action']='open'
        _,handoff=post(app,'confirm',body)
        assert handoff['receipt']['state']=='prepared' and 'opened_at' not in handoff['receipt']
        assert handoff['receipt']['watch_reply']['id']==42
        assert '#recording=watch-source&at=6&handoff=' in handoff['receipt']['source_url']
        assert len(app.integrations.data['operations'])==2
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.parametrize('change',['revoke','expire-grant','expire-preview','correct','delete'])
def test_confirmation_revalidates_grant_source_and_expiry(tmp_path,change):
    async def run():
        app,grant,binding,now=setup(tmp_path)
        _,preview=post(app,'preview',binding)
        if change=='revoke':app.shares.revoke(grant['share']['id'])
        elif change=='expire-grant':app.shares.grants[grant['share']['id']]['expires_at']=99
        elif change=='expire-preview':now[0]+=61
        elif change=='correct':
            app.store.update('watch-source',transcript={'segments':[{'start':6,'end':12,'text':'Changed source'}]},notify=True)
        else:app.store.delete('watch-source')
        response,error=post(app,'confirm',{'preview_digest':preview['preview_digest'],'action':'bookmark','reviewed':True})
        assert response.status==403 and error['code']=='watch_source_unavailable' and 'USB' not in error['error']
        assert not app.integrations.data['operations']
        if change in ('correct','delete'):assert not app.watch_review.previews
        await asyncio.sleep(0)
    asyncio.run(run())


@pytest.mark.parametrize('field,value',[('start',0),('start',7),('start',True),('start',float('nan')),
    ('revision','old'),('request_id','not-a-uuid'),('watch_request_id',True),('watch_request_id',2**31),
    ('grant_id','missing'),('recording_id','outside')])
def test_cannot_review_unshared_time_or_invalid_binding(tmp_path,field,value):
    async def run():
        app,_,binding,_=setup(tmp_path)
        assert post(app,'preview',dict(binding,**{field:value}))[0].status in (400,403)
        assert not app.integrations.data['operations']
        await asyncio.sleep(0)
    asyncio.run(run())


def test_duplicate_confirmation_retries_the_commit_after_a_write_failure(tmp_path,monkeypatch):
    async def run():
        app,_,binding,_=setup(tmp_path)
        _,preview=post(app,'preview',binding)
        original=app.integrations._save;calls=[0]
        def save():
            calls[0]+=1
            if calls[0]==1:raise OSError('Synthetic persistence failure')
            return original()
        monkeypatch.setattr(app.integrations,'_save',save)
        body={'preview_digest':preview['preview_digest'],'action':'bookmark','reviewed':True}
        with pytest.raises(OSError):post(app,'confirm',body)
        id=next(iter(app.integrations.data['operations'].values()))['receipt']['id']
        _,result=post(app,'confirm',body)
        assert result['receipt']['id']==id and calls[0]==2
        restarted=Integrations(app.vault,app.store)
        assert restarted.bookmarks('watch-source')[0]['id']==id
        await asyncio.sleep(0)
    asyncio.run(run())
