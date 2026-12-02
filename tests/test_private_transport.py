import asyncio
import json
from functools import partial

import pytest

from freebee.server import App
from freebee.transport import ListenerPolicy, https_origin, valid_grant_origin
from test_composition import FakeEngine, cfg, headers, create

ORIGIN = 'https://bee.example.test'


def remote(**extra):
    return headers(host='bee.example.test', **extra)


def test_origins_are_exact_and_listener_identity_ignores_proxy_headers():
    policy=ListenerPolicy.from_config(dict(cfg(),private_origin=ORIGIN,ingress_port=8741))
    assert policy.accepts(remote(), 'ingress')
    assert not policy.accepts(remote(), 'local')
    assert not policy.accepts(headers(**{'x-forwarded-host':'bee.example.test'}), 'ingress')
    assert not policy.accepts(remote(origin='http://bee.example.test'), 'ingress')
    for value in (ORIGIN+'/',ORIGIN+':443',ORIGIN+'/path','http://bee.example.test',
                  'https://user@bee.example.test','https://BEE.example.test','https://bee.example.test#x'):
        with pytest.raises(ValueError):https_origin(value)
    assert valid_grant_origin(ORIGIN)==ORIGIN
    assert valid_grant_origin('http://127.0.0.1:8740')
    with pytest.raises(ValueError):valid_grant_origin('http://bee.example.test:8740')


def test_private_console_ticket_audience_secure_cookie_and_admin_denial(tmp_path):
    async def run():
        app=App(dict(cfg(),private_origin=ORIGIN,ingress_port=8741),tmp_path,engine_factory=FakeEngine)
        create(app)
        def call(method,path,body=None,h=None,listener='ingress'):
            return app.route(method,path,h or remote(),json.dumps(body).encode() if body else b'',listener=listener)
        for path in ('/freebee/api/shutdown','/freebee/api/browser-session','/freebee/api/import',
                     '/freebee/api/preferences','/freebee/api/privacy/retention','/freebee/api/backup'):
            assert call('POST',path,{},h=remote(**{'x-forwarded-host':'127.0.0.1:8740'})).status==403
        assert not app.stop_event.is_set()
        def mint(origin=None):
            return json.loads(call('POST','/freebee/api/browser-session',{'origin':origin} if origin else {},headers(),'local').body)['ticket']
        local=mint()
        assert call('POST','/freebee/login',{'ticket':local},remote(origin=ORIGIN)).status==401
        ticket=mint(ORIGIN)
        assert call('POST','/freebee/login',{'ticket':ticket}).status==403
        result=call('POST','/freebee/login',{'ticket':ticket},remote(origin=ORIGIN))
        assert result.status==200
        cookie=result.headers['Set-Cookie']
        assert 'Secure' in cookie and 'HttpOnly' in cookie and 'SameSite=Strict' in cookie and 'Domain=' not in cookie
        assert call('POST','/freebee/login',{'ticket':ticket},remote(origin=ORIGIN)).status==401
        h={'host':'bee.example.test','cookie':'freebee_session='+cfg()['browser_cookie']}
        assert call('GET','/api/entries',h=h).status==200
        assert call('DELETE','/api/entries/recording-1',h=h).status==403
        assert call('GET','/api/entries',h=dict(h,origin='https://other.test')).status==403
        assert call('GET','/api/entries',h={'host':'bee.example.test','authorization':'Bearer scoped'}).status==401
        assert call('GET','/api/entries',h=remote(),listener='local').status==403
        await asyncio.sleep(0)
    asyncio.run(run())


def test_private_collector_keeps_its_upload_only_authority(tmp_path):
    async def run():
        app=App(dict(cfg(),collector_token='synthetic-collector',private_origin=ORIGIN,ingress_port=8741),tmp_path,engine_factory=FakeEngine)
        h=remote(authorization='Bearer synthetic-collector')
        assert app.route('GET','/api/entries',h,b'',listener='ingress').status==401
        assert app.route('POST','/freebee/api/phone',h,b'{"action":"mute"}',listener='ingress').status==401
        data={'session':{'id':'11111111-1111-4111-8111-111111111111','started_at':1},'offset':0,'frames':[],'final':True}
        assert app.route('POST','/freebee/api/ingest',h,json.dumps(data).encode(),listener='ingress').status==200
        await asyncio.sleep(0)
    asyncio.run(run())


def test_real_ingress_socket_cannot_mint_or_shutdown_with_local_host(tmp_path):
    async def run():
        app=App(dict(cfg(),private_origin=ORIGIN,ingress_port=8741),tmp_path,engine_factory=FakeEngine)
        server=await asyncio.start_server(partial(app.connection,listener='ingress'),'127.0.0.1',0)
        port=server.sockets[0].getsockname()[1]
        for host in ('bee.example.test','127.0.0.1:8740'):
            reader,writer=await asyncio.open_connection('127.0.0.1',port)
            writer.write((f'POST /freebee/api/shutdown HTTP/1.1\r\nHost: {host}\r\nAuthorization: Bearer {cfg()["token"]}\r\nContent-Length: 2\r\n\r\n{{}}').encode())
            await writer.drain()
            assert (await reader.read()).startswith(b'HTTP/1.1 403')
            writer.close();await writer.wait_closed()
        assert not app.stop_event.is_set()
        server.close();await server.wait_closed()
    asyncio.run(run())


def test_private_scoped_quotes_and_watch_handoff_use_same_origin(tmp_path):
    from test_watch_review import setup
    async def run():
        app,grant,binding,_=setup(tmp_path)
        app.transport=ListenerPolicy.from_config(dict(app.config,private_origin=ORIGIN,ingress_port=8741))
        app.public_origin=app.integrations.base_url=ORIGIN
        scoped=remote(authorization='Bearer '+grant['credential']['token'])
        response=app.route('GET','/freebee/share/quotes?q=seed',scoped,b'',listener='ingress')
        assert response.status==200
        assert ORIGIN.encode() in response.body and b'Unselected private' not in response.body
        owner={'host':'bee.example.test','origin':ORIGIN,'cookie':'freebee_session='+cfg()['browser_cookie']}
        def post(operation,body,h=owner):
            return app.route('POST','/freebee/api/integrations/watch/'+operation,h,json.dumps(body).encode(),listener='ingress')
        assert post('preview',binding,scoped).status==401
        preview=post('preview',binding)
        assert preview.status==200
        result=post('confirm',{'preview_digest':json.loads(preview.body)['preview_digest'],'reviewed':True,'action':'open'})
        assert result.status==200 and json.loads(result.body)['receipt']['source_url'].startswith(ORIGIN+'/')
        app.shares.revoke(grant['share']['id'])
        assert app.route('GET','/freebee/share/quotes?q=seed',scoped,b'',listener='ingress').status==403
        assert post('preview',binding).status==403
    asyncio.run(run())
