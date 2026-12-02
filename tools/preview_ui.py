#!/usr/bin/env python3
"""Serve only the synthetic notebook preview, without opening the real library."""
import argparse
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import urllib.parse
import uuid
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1] / 'src/freebee'
FILES = {'/freebee/': ('web.html', 'text/html; charset=utf-8'),
         '/freebee/assets/web.css': ('web.css', 'text/css; charset=utf-8'),
         '/freebee/assets/native_reader_web.js': ('native_reader_web.js', 'text/javascript; charset=utf-8'),
         '/freebee/assets/native_reader_web.css': ('native_reader_web.css', 'text/css; charset=utf-8'),
         '/freebee/assets/web.js': ('web.js', 'text/javascript; charset=utf-8')}


class Preview(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path not in FILES or (url.path == '/freebee/' and 'demo=1' not in url.query):
            self.send_error(404); return
        name, mime = FILES[url.path]
        body = (ROOT / name).read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Content-Length', str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def log_message(self, *args):
        pass


def seed_review_scenario(app, garden):
    """Three synthetic sessions, five draft tasks and one explicit decision."""
    from freebee.upstream import entries
    garden['duration_s']=18
    garden['transcript']['segments'].append(
        {'start':12,'end':18,'text':'Confirm the volunteer count.'})
    delivery=entries.new_entry('synthetic-delivery-plan',None,started_at=1793469600000)
    delivery.update(status='done',title='Synthetic delivery plan',duration_s=18,audio_expired=True,
        transcript={'audio_timeline':'retained-framed-audio','segments':[
            {'start':0,'end':6,'text':'Print the route map.'},
            {'start':6,'end':12,'text':'Email the venue checklist.'},
            {'start':12,'end':18,'text':'The delivery truck arrives at noon.'}]})
    decision=entries.new_entry('synthetic-arrival-decision',None,started_at=1793473200000)
    decision.update(status='done',title='Synthetic arrival decision',duration_s=18,audio_expired=True,
        transcript={'audio_timeline':'retained-framed-audio','segments':[
            {'start':0,'end':6,'text':'We decided to use the east entrance instead of the west entrance.'},
            {'start':6,'end':12,'text':'Pack the blue signs.'},
            {'start':12,'end':18,'text':'The east entrance has room for the cart.'}]})
    for entry,tasks in [(garden,['Bring the seed packets.','Confirm the volunteer count.']),
                        (delivery,['Print the route map.','Email the venue checklist.']),
                        (decision,['Pack the blue signs.'])]:
        app.store.create(entry)
        app.index.propose(entry['id'],tasks,entry['transcript']['segments'])


def seed_episode_scenario(app, entry):
    """An outing made entirely from fictional labels, text and observations."""
    entry.update(title='Synthetic Saturday errands', duration_s=240, transcript={'audio_timeline':'retained-framed-audio','segments': [
        {'start': 0, 'end': 10, 'text': 'Put the blue notebook in the bag. We will need the list.'},
        {'start': 65, 'end': 80, 'text': 'They do not have the small seed packets. We can come back next week.'},
        {'start': 135, 'end': 145, 'text': 'Keep the receipt. The replacement is the right size.'},
        {'start': 210, 'end': 225, 'text': 'We still need to call about the delivery on Monday.'}]})
    app.store.create(entry)
    current = app.episodes.get(entry['id'])
    app.episodes.save(entry['id'], {'source_revision': current['source_revision'],
        'expected_revision': current['revision'], 'trip_label': 'Saturday errands with Alex', 'episodes': [
            {'id': 'garden-stop', 'start_s': 60, 'end_s': 100, 'label': 'Garden shop',
             'purpose': 'Look for seed packets', 'companions': 'Alex'},
            {'id': 'return-stop', 'start_s': 120, 'end_s': 170, 'label': 'Return counter',
             'purpose': 'Exchange the replacement', 'companions': 'Alex'}]})
    selected = app.integrations.context_preview({'recording_id': entry['id'], 'revision': app.store.get(entry['id'])['revision'],
        'source_record': {'id': 'synthetic-outing-context', 'createdAt': 1793466065000,
            'observations': [{'key': 'presence.nearby_place', 'source': 'Synthetic coarse observation',
                'value': 'Near the garden shop; entry is unconfirmed', 'collectedAt': 1793466065000,
                'measuredAt': 1793466060000, 'status': 'uncertain', 'accuracy': 150}],
            'coverage': [{'key': 'presence.nearby_place', 'status': 'partial'}]}, 'selected_observations': [0]})
    app.integrations.context_import({'preview_digest': selected['preview_digest'], 'reviewed': True})


async def api_fixture(port,session_file,grant_file=None,scenario='watch'):
    """Exercise the normal API/auth/vault with synthetic data and no model or Keychain."""
    sys.path.insert(0,str(ROOT.parent))
    from freebee.server import App
    from freebee.upstream import entries
    from freebee.sharing import write_grant_file
    audit={};audit_path=Path(session_file).with_suffix('.audit.json')
    class FixtureApp(App):
        def route(self,method,target,headers,body,**kwargs):
            response=super().route(method,target,headers,body,**kwargs)
            path=urllib.parse.urlsplit(target).path
            if path in ('/freebee/share/quotes','/freebee/api/integrations/watch/preview','/freebee/api/integrations/watch/confirm'):
                key=f'{method} {path} {response.status}'
                audit[key]=audit.get(key,0)+1
                temporary=audit_path.with_suffix('.tmp')
                temporary.write_text(json.dumps(audit));temporary.chmod(0o600);temporary.replace(audit_path)
            return response
    class FixtureEngine:
        def __init__(self,*args):self.ready=True;self.state='ready';self.live={}
        def deleted(self,*args):pass
        def close(self):pass
    config={'port':port,'token':'synthetic-preview-owner-only','collector_token':'synthetic-preview-collector-only',
            'browser_cookie':secrets.token_hex(32),'browser_cookie_name':'bee_synthetic_session',
            '_vault_key':secrets.token_bytes(32),'speech_model':'synthetic','summary_model':'synthetic'}
    with tempfile.TemporaryDirectory(prefix='bee-synthetic-api-') as temp:
        app=FixtureApp(config,Path(temp),engine_factory=FixtureEngine)
        entry=entries.new_entry('synthetic-watch-source',None,started_at=1793466000000)
        entry.update(status='done',title='Synthetic garden visit',duration_s=12,audio_expired=True,transcript={'audio_timeline':'retained-framed-audio','segments':[
            {'start':0,'end':6,'text':'Visit the community garden on Saturday.'},
            {'start':6,'end':12,'text':'Bring the seed packets.'}]})
        if scenario=='review':seed_review_scenario(app,entry)
        elif scenario=='episodes':seed_episode_scenario(app,entry)
        else:app.store.create(entry)
        fields=['title','transcript'];ids=[entry['id']];selection={entry['id']:[1]}
        preview=app.shares.preview(ids,fields,8000,selection)
        grant=app.shares.create({'recording_ids':ids,'fields':fields,'segment_indexes':selection,'max_characters':8000,
            'preview_digest':preview['preview_digest'],'reviewed':True,'expires_in_seconds':3600,'name':'Synthetic watch scope'})
        base=f'http://127.0.0.1:{port}'
        if grant_file:write_grant_file(grant_file,grant['credential'],base)
        owner={'host':f'127.0.0.1:{port}','authorization':'Bearer '+config['token']}
        ticket=json.loads(app.route('POST','/freebee/api/browser-session',owner,b'{}').body)['ticket']
        binding={'recording':entry['id'],'at':'6','watch_review':'1','grant':grant['share']['id'],
            'revision':app.store.get(entry['id'])['revision'],'request':str(uuid.uuid4()),'watch_request':'42'}
        if scenario == 'episodes':binding = {'recording': entry['id']}
        review_url=base+'/freebee/#'+urllib.parse.urlencode(binding)
        path=Path(session_file);path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as out:
            json.dump({'url':review_url+'&ticket='+urllib.parse.quote(ticket),'auth_url':base+'/freebee/#ticket='+urllib.parse.quote(ticket),
                'review_url':review_url,'base_url':base,'grant_id':grant['share']['id'],'synthetic':True,'scenario':scenario},out)
            out.flush();os.fsync(out.fileno())
        listener=await asyncio.start_server(app.connection,'127.0.0.1',port)
        print(json.dumps({'synthetic_api':base,'session_file':str(path),'grant_file':str(grant_file) if grant_file else None,
            'real_library_opened':False,'models_started':False}),flush=True)
        try:
            await app.stop_event.wait()
        finally:
            listener.close()
            for writer in list(app.connections):writer.close()
            await listener.wait_closed()
            app.backups.close()
            app.close_recall()
            app.engine.close()
            path.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=18740)
    parser.add_argument('--api',action='store_true',help='Use the normal API against an isolated synthetic library')
    parser.add_argument('--session-file',help='New ignored private path for a one-use synthetic browser session')
    parser.add_argument('--grant-file',type=Path,help='Optional new ignored private file for a synthetic read-only phone client')
    parser.add_argument('--scenario',choices=['watch','review','episodes'],default='watch',help='API fixture: watch, task review or episode/context preview')
    args = parser.parse_args()
    if args.api:
        if not args.session_file:parser.error('--api requires a new private --session-file')
        session=Path(args.session_file).resolve()
        private=ROOT.parents[1]/'private'
        if not session.is_relative_to(private):parser.error('Synthetic sessions must stay under ignored private/')
        grant=args.grant_file.resolve() if args.grant_file else None
        if grant and not grant.is_relative_to(private):parser.error('Synthetic grants must stay under ignored private/')
        asyncio.run(api_fixture(args.port,session,grant,args.scenario))
        raise SystemExit(0)
    if args.grant_file:parser.error('--grant-file requires --api')
    if args.scenario!='watch':parser.error('--scenario requires --api')
    print(f'Synthetic preview: http://127.0.0.1:{args.port}/freebee/?demo=1', flush=True)
    ThreadingHTTPServer(('127.0.0.1', args.port), Preview).serve_forever()
