import asyncio
import json

from test_composition import make_app, create, headers


def test_history_owner_only_read_only_and_deletion_purges(tmp_path):
    async def run():
        app=make_app(tmp_path);create(app)
        base='/freebee/api/entries/recording-1/history'
        for h in (headers(False),headers(authorization='Bearer scoped'),headers(authorization='Bearer collector')):
            assert app.route('GET',base,h,b'').status==401
        response=app.route('GET',base,headers(),b'')
        listing=json.loads(response.body)
        assert response.status==200 and listing['versions']
        assert 'payload' not in listing['versions'][0]
        identity=listing['versions'][0]['version_id']
        detail=app.route('GET',base+'/'+identity,headers(),b'')
        assert detail.status==200 and 'payload' in json.loads(detail.body)
        assert app.route('POST',base+'/'+identity,headers(),b'{}').status==405
        assert app.route('GET','/freebee/api/entries/other/history/'+identity,headers(),b'').status==404
        app.store.delete('recording-1')
        assert app.route('GET',base+'/'+identity,headers(),b'').status==404
        await asyncio.sleep(0)
    asyncio.run(run())


def test_corrections_preserve_source_clock_and_selected_reprocess_is_revision_bound(tmp_path):
    async def run():
        app=make_app(tmp_path);create(app)
        prior=app.store.get('recording-1')['transcript']
        app.store.update('recording-1',transcript=dict(prior,audio_timeline='retained-framed-audio',decoder_version='synthetic-decoder'))
        revision=app.store.get('recording-1')['revision']
        correction={'revision':revision,'segments':[{'start':0,'end':5,'text':'Edited seed plan'}]}
        response=app.route('POST','/freebee/api/entries/recording-1/correct',headers(),json.dumps(correction).encode())
        assert response.status==200
        current=app.store.get('recording-1')
        assert current['transcript']['audio_timeline']=='retained-framed-audio'
        assert current['transcript']['decoder_version']=='synthetic-decoder'
        old=json.dumps({'revision':revision}).encode()
        assert app.route('POST','/api/entries/recording-1/reprocess',headers(),old).status==409
        history=app.history.list('recording-1','transcript')
        assert len(history)>=3
        assert any(app.history.get('recording-1',v['version_id'])['payload']['transcript']['segments'][0]['text']=='Bring seeds to the garden' for v in history)
        await asyncio.sleep(0)
    asyncio.run(run())
