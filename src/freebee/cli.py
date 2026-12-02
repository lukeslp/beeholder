"""Owner commands. Credentials stay out of command output and persistent plaintext."""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import socket
import sys
import time
import urllib.parse

from .runtime import config, request, DATA, CONFIG
from .upstream import ROOT


def browser_url(cfg, private=False):
    from .transport import ListenerPolicy
    policy = ListenerPolicy.from_config(cfg)
    if private and not policy.private_origin:raise ValueError('Configure private access first')
    origin = policy.private_origin if private else policy.local_origin
    body = {'origin': origin} if private else {}
    ticket = request('/freebee/api/browser-session', 'POST', body, cfg)['ticket']
    return origin + '/freebee/#ticket=' + ticket


def receiver_listening(cfg):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(('127.0.0.1',cfg['port'])) == 0


def stop_receiver(cfg, timeout=5, data=None):
    """A failed request is not proof that the receiver stopped."""
    from .lifecycle import receiver_busy
    if receiver_listening(cfg):request('/freebee/api/shutdown','POST',{},cfg)
    deadline = time.monotonic() + timeout
    while receiver_listening(cfg) or receiver_busy(data if data is not None else DATA):
        if time.monotonic() >= deadline:
            raise RuntimeError('Receiver shutdown was not confirmed')
        time.sleep(.1)


def import_recording(source, cfg):
    """Commit bounded batches directly to the vault; never create a plaintext inbox."""
    if source.suffix.lower() != '.aac' or not source.is_file():
        raise ValueError('Choose an AAC recording')
    stat = source.stat()
    digest = hashlib.sha256()
    with source.open('rb') as file:
        while block := file.read(1024 * 1024): digest.update(block)
    identity = digest.hexdigest()
    session = {'id':'import-' + identity[:40], 'started_at':int(stat.st_mtime * 1000),
               'kind':'summary', 'trigger':'import', 'parent':None}
    offset = sequence = 0
    sent = hashlib.sha256()
    with source.open('rb') as file:
        while block := file.read(491 * 128):
            frames = []
            for pos in range(0, len(block), 491):
                payload = block[pos:pos + 491]
                frames.append({'seq':sequence, 'captured_at_ms':session['started_at'],
                               'data':base64.b64encode(payload).decode()})
                sequence += 1
            result = request('/freebee/api/ingest','POST',{'session':session,'offset':offset,'frames':frames,'final':False},cfg)
            if result.get('deleted'): raise PermissionError('The recording was deleted or its audio expired')
            expected = offset + len(block)
            if result.get('next_offset') != expected: raise RuntimeError('The stored offset was not confirmed')
            offset = expected; sent.update(block)
    if sent.hexdigest() != identity or source.stat().st_size != stat.st_size:
        raise RuntimeError('The source changed during import')
    result = request('/freebee/api/ingest','POST',{'session':session,'offset':offset,'frames':[],'final':True},cfg)
    if result.get('deleted') or not result.get('finalized'): raise RuntimeError('Import completion was not confirmed')
    return {'id':session['id'],'status':'queued','bytes':offset}


def parser():
    p=argparse.ArgumentParser(prog='freebee')
    p.add_argument('--config', type=Path, help='Explicit private configuration file')
    p.add_argument('--data-dir', type=Path, default=DATA, help='Explicit encrypted library directory')
    sub=p.add_subparsers(dest='command',required=True)
    for name in ('start','stop','status','serve'): sub.add_parser(name)
    opening=sub.add_parser('open');opening.add_argument('--private', action='store_true')
    transport=sub.add_parser('private-access');transport.add_argument('action', choices=['status','configure','disable'])
    transport.add_argument('--origin');transport.add_argument('--ingress-port', type=int, default=8741)
    imp=sub.add_parser('import');imp.add_argument('audio',type=Path)
    retry=sub.add_parser('reprocess');retry.add_argument('recording',help='Explicit retained recording ID; uses the active receiver profile')
    search=sub.add_parser('search');search.add_argument('query')
    mcp=sub.add_parser('mcp');mcp.add_argument('--grant-file',type=Path)
    phone=sub.add_parser('phone');phone.add_argument('action',choices=['target','tunnel','setup','connect','stop','record','mute','arm_wake','disarm_wake','dashboard'])
    phone.add_argument('--private', action='store_true', help='Use the configured private HTTPS origin for setup or dashboard')
    phone.add_argument('--model',help='Exact USB ADB model label for target selection, such as Pixel_10')
    phone.add_argument('--seconds',type=float,help='Bound an acknowledged recording, then request mute')
    vault=sub.add_parser('vault');vault.add_argument('action',choices=['status','migrate','enroll-history'])
    sharing=sub.add_parser('sharing');sharing.add_argument('action',choices=['list','preview','create','revoke','install'])
    sharing.add_argument('--record',action='append',default=[]);sharing.add_argument('--name',default='My assistant')
    sharing.add_argument('--expires',type=int,default=86400,help='Expiry in seconds, 60 to 2592000')
    sharing.add_argument('--reviewed',action='store_true');sharing.add_argument('--id');sharing.add_argument('--file',type=Path)
    sharing.add_argument('--preview-digest',help='Digest returned by the exact preview you reviewed')
    inference=sub.add_parser('inference',help='Configure backends and private keys; model downloads are explicit')
    inf=inference.add_subparsers(dest='inference_action',required=True)
    inf.add_parser('status')
    prepare=inf.add_parser('prepare',help='Explicitly download/cache model weights; uses the network, no inference')
    prepare.add_argument('role',choices=['speech'])
    setup=inf.add_parser('set');setup.add_argument('role',choices=['speech','summary'])
    setup.add_argument('--backend',required=True,choices=['mlx','ollama','openai','none'])
    setup.add_argument('--model');setup.add_argument('--base-url');setup.add_argument('--key-env')
    setup.add_argument('--allow-remote',action='store_true',help='Permit this destination/model for new recordings; existing recordings are excluded')
    setup.add_argument('--live',action='store_true',default=None,help='Also upload live speech windows; final transcription is a separate pass')
    for name in ('key','remove-key'):
        key=inf.add_parser(name);key.add_argument('role',choices=['speech','summary'])
        if name=='key':key.add_argument('--stdin',action='store_true',help='Read a key from stdin instead of a hidden prompt')
    from .backup_commands import add_commands
    add_commands(sub)
    from .artifact_commands import add_commands as add_artifact_commands
    add_artifact_commands(sub)
    return p


def main():
    os.umask(0o077)
    args=parser().parse_args()
    config_options = {'path':args.config} if args.config is not None else {}
    config_path = (args.config or CONFIG).expanduser().resolve()
    data_dir=args.data_dir.expanduser().resolve()
    try:
        if args.command=='artifacts':
            from .artifact_commands import run
            print(json.dumps(run(args),indent=2));return
        if args.command=='vault' and args.action=='enroll-history':
            from .history_migration import enroll
            print(json.dumps(enroll(args.data_dir.expanduser().absolute(),(args.config or CONFIG).expanduser().absolute()),indent=2));return
        if args.command=='backup':
            from .backup_commands import run
            print(json.dumps(run(args,config_path,data_dir),indent=2));return
        # A scoped MCP process never loads owner credentials or opens the owner vault.
        if args.command=='mcp':
            from .mcp_server import run
            run(args.grant_file);return
        if args.command=='phone' and args.action=='target':
            from .adb_target import select_model
            if not args.model:raise ValueError('Choose an exact USB model')
            select_model(args.model);print('Selected the authorized USB '+args.model+'; its identifier stays private.');return
        if args.command=='inference':
            from .inference import DEFAULTS, describe, InferenceConfigError
            from .runtime import configure_inference, inference_key
            if args.inference_action=='prepare':
                from .inference import prepare_speech
                prepare_speech(config(**config_options))
                print('Speech model prepared. No inference was performed; ordinary loading is cache-only.')
            elif args.inference_action=='set':
                backend=args.backend
                if backend=='openai' and (not args.model or not args.base_url):
                    raise InferenceConfigError('Choose both a model and base URL for OpenAI-compatible inference')
                settings={'backend':backend,'allow_remote':args.allow_remote}
                if args.model:settings['model']=args.model
                elif backend in ('mlx','ollama'):settings['model']=DEFAULTS[args.role][1]
                for name,value in (('base_url',args.base_url),('key_env',args.key_env),('live',args.live)):
                    if value is not None:settings[name]=value
                configure_inference(args.role,settings,**config_options)
                print('Inference profile saved. Restart the receiver deliberately to apply it; no provider request was made.')
            elif args.inference_action in ('key','remove-key'):
                if args.inference_action=='remove-key':inference_key(args.role,remove=True,**config_options)
                else:
                    import getpass
                    if args.stdin:
                        value=sys.stdin.read(4099)
                        if len(value)>4098:raise InferenceConfigError('API key input is too long')
                        value=value.rstrip('\r\n')
                    else:
                        if not sys.stdin.isatty():raise InferenceConfigError('Use --stdin for explicit noninteractive key input')
                        import warnings
                        with warnings.catch_warnings():
                            warnings.simplefilter('error',getpass.GetPassWarning)
                            try:value=getpass.getpass('API key (hidden): ')
                            except getpass.GetPassWarning:
                                raise InferenceConfigError('Hidden input is unavailable. Use explicit --stdin from a private source.') from None
                    inference_key(args.role,value,**config_options)
                print('Encrypted key store updated. Restart the receiver to apply it; named environment keys are separate.')
            else:print(json.dumps(describe(config(**config_options)),indent=2))
            return
        cfg=config(**config_options)
        if args.command=='private-access':
            from .transport import ListenerPolicy
            from .runtime import configure_transport
            if args.action=='configure':
                if not args.origin:raise ValueError('Choose an exact HTTPS origin')
                configure_transport(args.origin,args.ingress_port,**config_options)
                print('Private listener configuration saved. Restart deliberately; existing Serve configuration is unchanged.')
            elif args.action=='disable':
                configure_transport(None,None,**config_options)
                print('Private listener disabled for the next receiver start. Existing Serve configuration is unchanged.')
            else:
                policy=ListenerPolicy.from_config(cfg)
                print(json.dumps({'origin':policy.private_origin,'ingress_port':policy.ingress_port,'local_origin':policy.local_origin}))
            return
        if args.command=='serve':
            cfg['_config_path']=str(config_path)
            cfg['_data_path']=str(data_dir)
            from .server import serve
            asyncio.run(serve(cfg,data_dir))
        elif args.command=='start':
            try:
                request('/freebee/api/status',cfg=cfg);print('Bee notebook is already running.');return
            except Exception: pass
            from .lifecycle import receiver_busy
            if receiver_busy(data_dir):raise RuntimeError('Receiver shutdown is still in progress')
            log=config_path.parent/'receiver.log'
            with log.open('ab') as out:
                child=subprocess.Popen([sys.executable,'-m','freebee.cli','--config',str(config_path),'--data-dir',str(data_dir),'serve'],stdout=out,stderr=out,stdin=subprocess.DEVNULL,start_new_session=True,cwd=ROOT)
            log.chmod(0o600)
            for _ in range(75):
                if child.poll() is not None: break
                try:
                    request('/freebee/api/status',cfg=cfg)
                    print('Bee notebook ready. Use freebee open for private access.');return
                except Exception: time.sleep(.2)
            raise RuntimeError('Receiver did not start')
        elif args.command=='stop':
            confirmed=False
            try:
                from .phone import action
                result=action(cfg,'stop');confirmed=bool(result and result.get('state')=='acknowledged')
            except Exception: pass
            stop_receiver(cfg,data=data_dir)
            print('Mac receiver stopped. '+('Phone disconnect confirmed.' if confirmed else 'Phone capture stop is unconfirmed. Use Bee’s button if the mic may be on.'))
        elif args.command=='status':
            print(json.dumps(request('/freebee/api/status',cfg=cfg),indent=2))
        elif args.command=='open':
            subprocess.run(['/usr/bin/open',browser_url(cfg,args.private)],capture_output=True,check=True)
            print('Opened the private notebook with a one-use ticket.')
        elif args.command=='import':
            print(json.dumps(import_recording(args.audio,cfg)))
        elif args.command=='reprocess':
            if not __import__('re').fullmatch('[A-Za-z0-9_-]{1,64}',args.recording):raise ValueError('Invalid recording ID')
            result=request('/api/entries/'+args.recording+'/reprocess','POST',{},cfg)
            print(json.dumps(result))
        elif args.command=='search':
            print(json.dumps(request('/freebee/api/search?q='+urllib.parse.quote(args.query),cfg=cfg),indent=2,ensure_ascii=False))
        elif args.command=='phone':
            from .phone import configure,action,adb
            if args.seconds is not None and (args.action!='record' or not 0<args.seconds<=120):
                raise ValueError('A bounded recording needs 0 to120 seconds')
            if args.action=='setup': configure(cfg,private=args.private);print('Bench phone setup finished. Existing audio provisioning is preserved.')
            elif args.action=='tunnel':
                adb('reverse',f"tcp:{cfg['port']}",f"tcp:{cfg['port']}");print('Restored the selected phone’s USB receiver tunnel.')
            elif args.action=='dashboard':
                from .adb_target import command as adb_command
                target=tuple(adb_command(require_target=True))
                if not args.private:adb('reverse',f"tcp:{cfg['port']}",f"tcp:{cfg['port']}",expected_target=target)
                adb('shell','am','start','-a','android.intent.action.VIEW','-d',browser_url(cfg,args.private),'-p','com.android.chrome',expected_target=target)
                print('Opened the phone notebook with a one-use ticket.')
            elif args.action=='record' and args.seconds is not None:
                try:
                    action(cfg,'record');time.sleep(args.seconds)
                finally: action(cfg,'mute')
                print('Bounded recording finished; mute acknowledgement received.')
            else:
                result=action(cfg,args.action)
                print(json.dumps({k:result.get(k) for k in ('id','action','state')}) if result else 'Phone request completed.')
        elif args.command=='vault':
            if args.action=='status':
                print(json.dumps(request('/freebee/api/privacy',cfg=cfg),indent=2))
            else:
                from .storage import migrate_legacy
                from .vault import Vault
                from .lifecycle import receiver_busy
                if receiver_listening(cfg) or receiver_busy(data_dir):raise RuntimeError('Stop the receiver before migration')
                print(json.dumps(migrate_legacy(data_dir,Vault(data_dir/'vault')),indent=2))
        elif args.command=='sharing':
            from .sharing import write_grant_file
            if args.action=='list': print(json.dumps(request('/freebee/api/shares',cfg=cfg),indent=2))
            elif args.action=='revoke':
                if not args.id: raise ValueError('Choose a share id')
                request('/freebee/api/shares/'+urllib.parse.quote(args.id,safe=''),'DELETE',cfg=cfg);print('Shared access stopped. Already received copies are separate.')
            elif args.action=='install':
                if not args.file: raise ValueError('Choose the reviewed client file')
                grant=json.loads(args.file.read_text())
                path=ROOT/'private/shares'/(str(grant['id'])+'.json')
                # Validate credential/endpoint through the MCP helper before enrollment.
                from .transport import ListenerPolicy, valid_grant_origin
                base=valid_grant_origin(grant['base_url'])
                policy=ListenerPolicy.from_config(cfg)
                if base not in {policy.local_origin, f"http://localhost:{cfg['port']}", policy.private_origin}:
                    raise ValueError('Client file destination differs from the configured notebook')
                if not isinstance(grant['id'],str) or not __import__('re').fullmatch('[A-Za-z0-9_-]{1,80}',grant['id']):raise ValueError('Invalid share identity')
                if not isinstance(grant.get('token'),str) or not __import__('re').fullmatch('[A-Za-z0-9_-]{1,512}',grant['token']):raise ValueError('Invalid share credential')
                write_grant_file(path,{'id':grant['id'],'token':grant['token']},grant['base_url']);print('Private client file installed: '+str(path))
            else:
                if not args.record:raise ValueError('Choose explicit recording IDs')
                selection={'recording_ids':args.record,'fields':['title','transcript'],'max_characters':16000}
                if args.action=='preview':
                    print(json.dumps(request('/freebee/api/shares/preview','POST',selection,cfg),indent=2,ensure_ascii=False));return
                if not args.reviewed or not args.preview_digest:raise PermissionError('Preview the selection, then pass --reviewed and its --preview-digest')
                result=request('/freebee/api/shares','POST',dict(selection,name=args.name,expires_in_seconds=args.expires,reviewed=True,preview_digest=args.preview_digest),cfg)
                path=args.file or ROOT/'private/shares'/(result['share']['id']+'.json')
                from .transport import ListenerPolicy
                write_grant_file(path,result['credential'],ListenerPolicy.from_config(cfg).public_origin)
                print('Private client file created: '+str(path))
    except (Exception,KeyboardInterrupt) as exc:
        if args.command=='artifacts':
            print('Android artifact operation failed ('+type(exc).__name__+'). Check the reviewed manifest, candidate identity and selected phone. Preserve existing app data; do not uninstall to resolve an upgrade conflict.',file=sys.stderr)
            raise SystemExit(1)
        if args.command=='backup':
            print('Backup operation did not complete ('+type(exc).__name__+'). Capture was not stopped. Check the selected paths, storage, keys and independent verifier; incomplete restores require a new output directory.',file=sys.stderr)
            raise SystemExit(1)
        if args.command=='inference':
            from .inference import InferenceConfigError,InferenceError
            safe=isinstance(exc,(InferenceConfigError,InferenceError))
        else:safe=False
        print(str(exc) if safe else 'Bee notebook operation failed ('+type(exc).__name__+'). Check connection state, unlock the Mac credential store, or inspect the private diagnostic log. Legacy libraries require freebee vault migrate after stopping the receiver.',file=sys.stderr)
        raise SystemExit(1)


if __name__=='__main__':main()
