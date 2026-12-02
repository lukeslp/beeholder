import asyncio
import base64
import json

from freebee.server import App
from test_composition import cfg,headers,FakeEngine,create


def test_restricted_status_socket_never_receives_library_content(tmp_path):
    class Writer:
        def __init__(self):self.sent=[]
        def is_closing(self):return False
        def write(self,raw):self.sent.append(raw)
    async def run():
        config=cfg();config['collector_token']='synthetic-collector-only'
        app=App(config,tmp_path,engine_factory=FakeEngine)
        writer=Writer();app.clients.add(writer);app.client_roles[writer]='collector'
        create(app,'unrelated-private-record')
        await asyncio.sleep(0)
        assert not writer.sent
        body={'session':{'id':'11111111-1111-4111-8111-111111111111','started_at':1},'offset':0,
              'frames':[{'seq':1,'captured_at_ms':1,'data':base64.b64encode(b'audio').decode()}],'final':False}
        collector_headers=headers(authorization='Bearer synthetic-collector-only')
        assert app.route('POST','/freebee/api/ingest',collector_headers,json.dumps(body).encode()).status==200
        app.store.update('11111111-1111-4111-8111-111111111111',title='Private title never sent',summary='Private words',notify=True)
        await asyncio.sleep(0)
        assert not writer.sent
        app.store.delete('unrelated-private-record');await asyncio.sleep(0)
        assert not writer.sent
        app.store.delete('11111111-1111-4111-8111-111111111111');await asyncio.sleep(0)
        assert len(writer.sent)==1
        # Decode the single unmasked server frame; its exact payload is content-free.
        raw=writer.sent[0];length=raw[1]&127;start=2
        if length==126:start=4
        assert json.loads(raw[start:])=={'type':'entry','id':'11111111-1111-4111-8111-111111111111','status':'deleted'}
        for path in ('/api/entries','/freebee/api/integrations/quotes?q=private','/freebee/api/browser-session'):
            method='POST' if path.endswith('browser-session') else 'GET'
            assert app.route(method,path,collector_headers,b'{}').status==401
    asyncio.run(run())
