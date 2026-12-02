#!/usr/bin/env python3
"""Exercise a published Agent Command broker against synthetic scoped Bee notes.

Pass the Python from an explicitly installed Agent Command 0.1.1 source kit. No
live host configuration, provider credential, CLI model turn or actual note is used.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from build_env import build_environment  # noqa: E402

from freebee.integrations import host_profile_bundle, route_integrations
from freebee.sharing import Shares, write_grant_file
from freebee.storage import Store
from freebee.upstream import entries
from freebee.vault import Vault

SOURCE_SHA256 = '42e0c48658f5d172a12a8a9034b59b26d561b4369fefcdc035833da859a62c71'

HOST_CHECK = r'''
import asyncio,hashlib,json,sys,urllib.request
from importlib.metadata import version
from pathlib import Path
from agent_command_host.store import Store
from agent_command_host.broker import Broker,identity,revision
bundle=json.loads(Path(sys.argv[1]).read_text());root=Path(sys.argv[2])
import agent_command_host
source_root=Path(agent_command_host.__file__).parent
expected=json.loads(Path(sys.argv[4]).read_text())
assert expected and all(hashlib.sha256((source_root/name).read_bytes()).hexdigest()==sha for name,sha in expected.items())
async def check():
    store=Store(root);owner=store.pair(store.pair_code(),'Synthetic Bee acceptance')['deviceId']
    store.put('connections',owner,bundle['connection'])
    broker=Broker(store)
    discovered=await broker.discover(owner,bundle['connection']['id'])
    assert {t['name'] for t in discovered['tools']}=={'search_notes','get_recording','find_quotes'}
    assert all(t.get('annotations',{}).get('readOnlyHint') is True for t in discovered['tools'])
    profile=bundle['profile']
    for selection in profile['tools']:
        tool=next(t for t in discovered['tools'] if t['name']==selection['tool'])
        selection.update(connectionIdentity=identity(discovered),revision=revision(tool))
    store.put('profiles',owner,profile)
    task=store.submit(owner,profile,'Find a permitted seed quote','synthetic-request')
    async def allow(*args):return {'choice':'allow_once'}
    async def deny(*args):return {'choice':'deny'}
    name='mcp_'+discovered['id']+'_find_quotes'
    blocked=False
    try:await broker.call(owner,task,name,{'query':'seed'},deny)
    except PermissionError:blocked=True
    assert blocked
    result=await broker.call(owner,task,name,{'query':'seed'},allow)
    assert not result.get('isError')
    encoded=json.dumps(result)
    assert 'Bring the seed packets.' in encoded and 'Unselected private' not in encoded
    forbidden=await broker.call(owner,task,'mcp_'+discovered['id']+'_get_recording',{'recording_id':'other'},allow)
    assert forbidden.get('isError')
    req=urllib.request.Request(sys.argv[3]+'/fixture/revoke',data=b'{}',method='POST')
    urllib.request.urlopen(req).close()
    revoked=await broker.call(owner,task,name,{'query':'seed'},allow)
    assert revoked.get('isError')
    report={'host_version':version('agent-command-host'),'mcp_client_version':version('mcp'),
      'discovered_read_only_tools':len(discovered['tools']),'denied_before_dispatch':blocked,
      'selected_quote_received':True,'other_recording_refused':True,'revoked_scope_refused':True,
      'published_source_files_verified':len(expected),'model_turns':0,'live_host_configuration_changed':False}
    store.close();print(json.dumps(report))
asyncio.run(check())
'''


def run_check(host_python, source_kit):
    host_python=Path(os.path.abspath(host_python))
    if not host_python.is_file():raise ValueError('Choose the installed host Python')
    source_kit=Path(source_kit)
    if hashlib.sha256(source_kit.read_bytes()).hexdigest()!=SOURCE_SHA256:
        raise ValueError('Source archive identity differs from the reviewed release')
    with zipfile.ZipFile(source_kit) as archive:
        prefix='dick-tracy-watch/host/src/agent_command_host/'
        expected={name[len(prefix):]:hashlib.sha256(archive.read(name)).hexdigest()
                  for name in archive.namelist() if name.startswith(prefix) and name.endswith('.py')}
    with tempfile.TemporaryDirectory(prefix='bee-host-acceptance-') as tmp:
        root=Path(tmp);vault=Vault(root/'vault',bytes(range(32)));store=Store(root/'library',vault);store.load()
        for id,words in [('garden','Bring the seed packets.'),('other','Unselected private synthetic text.')]:
            e=entries.new_entry(id,None,started_at=1)
            e.update(status='done',title=id,duration_s=10,transcript={'segments':[{'start':0,'end':10,'text':words}]})
            store.create(e)
        shares=Shares(vault,store)
        selection={'recording_ids':['garden'],'fields':['title','transcript'],'max_characters':8000}
        preview=shares.preview(selection['recording_ids'],selection['fields'],selection['max_characters'])
        created=shares.create(dict(selection,reviewed=True,preview_digest=preview['preview_digest'],expires_in_seconds=3600))
        class App:
            def host_ok(self,h):return h.get('host')==f'127.0.0.1:{server.server_port}'
            def authorized(self,h):return False
        app=App();app.shares=shares
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                split=urlsplit(self.path);auth=self.headers.get('Authorization','')
                try:
                    if not auth.startswith('Bearer '):raise PermissionError()
                    grant=shares.authenticate(auth[7:])
                    if split.path=='/freebee/share/quotes':
                        response=route_integrations(app,'GET',self.path,{k.lower():v for k,v in self.headers.items()})
                        code,payload=response.status,response.body
                    elif split.path=='/freebee/share/search':
                        code,payload=200,json.dumps(shares.search(grant,parse_qs(split.query).get('q',[''])[0])).encode()
                    elif split.path.startswith('/freebee/share/entries/'):
                        code,payload=200,json.dumps(shares.get(grant,split.path.rsplit('/',1)[-1])).encode()
                    else:code,payload=404,b'{}'
                except PermissionError:code,payload=403,b'{"error":"Scope unavailable"}'
                self.send_response(code);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(payload)
            def do_POST(self):
                if self.path!='/fixture/revoke':self.send_error(404);return
                shares.revoke(created['share']['id']);self.send_response(200);self.end_headers();self.wfile.write(b'{}')
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            base=f'http://127.0.0.1:{server.server_port}'
            grant_file=write_grant_file(root/'client.json',created['credential'],base)
            workspace=root/'workspace';workspace.mkdir()
            bundle=host_profile_bundle(grant_file,python=sys.executable,workspace=workspace)
            path=root/'bundle.json';path.write_text(json.dumps(bundle));path.chmod(0o600)
            manifest=root/'source-manifest.json';manifest.write_text(json.dumps(expected))
            env=build_environment(CONSENSUS_DISABLED='1')
            result=subprocess.run([str(host_python),'-c',HOST_CHECK,str(path),str(root/'host-state'),base,str(manifest)],capture_output=True,text=True,timeout=90,env=env)
            if result.returncode:
                # Synthetic-only diagnostic; do not echo subprocess logs that may include grant paths.
                diagnostic=Path('private/host-integration-check.stderr');diagnostic.parent.mkdir(mode=0o700,parents=True,exist_ok=True);diagnostic.write_text(result.stderr);diagnostic.chmod(0o600)
                raise RuntimeError('Published host scoped-MCP acceptance failed; no live host was changed')
            return json.loads(result.stdout.strip().splitlines()[-1])
        finally:
            server.shutdown();server.server_close();thread.join(timeout=5)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--host-python',required=True)
    parser.add_argument('--source-kit',required=True)
    args=parser.parse_args();print(json.dumps(run_check(args.host_python,args.source_kit),indent=2))
