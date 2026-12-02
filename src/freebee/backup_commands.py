"""Explicit backup CLI and reusable orchestration; recovery never loads live auth."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

from . import backup_schedule, recovery, snapshot
from .lifecycle import receiver_busy

MAX_SETTINGS = 65536
PATH_FIELDS = ('config_path','data_path','destination','volume','quota_root','recipients','identity',
               'recovery_identity','independent_verifier','receipt_directory','receipt_sink')
SETTINGS_FIELDS = set(backup_schedule.DEFAULTS) | set(PATH_FIELDS) | {
    'enabled','enabled_at','volume_uuid','quota_bytes','reserve_bytes','active_run','pins',
    'independent_verifier_sha256','receipt_sink_sha256','state_path'}


class BackupCommandError(recovery.RecoveryError): pass


def absolute(path):
    return snapshot.safe_path(Path(path).expanduser())


def adjacent_state(settings_path):
    path = absolute(settings_path)
    return path.with_name(path.stem + '.state.json')


def _read_json(path):
    path = absolute(path)
    with path.open('rb') as stream: raw = stream.read(MAX_SETTINGS + 1)
    if len(raw) > MAX_SETTINGS: raise BackupCommandError('Backup settings exceed their bound')
    value = json.loads(raw)
    if not isinstance(value, dict): raise BackupCommandError('Backup settings must be an object')
    return value


def read_settings(path, *, verify_script=True, verify_receipt_sink=True):
    return _validated_settings(_read_json(path), verify_script=verify_script, verify_receipt_sink=verify_receipt_sink)


def _validated_settings(value, *, verify_script=True, verify_receipt_sink=True):
    """Validate a complete in-memory candidate before its single atomic write."""
    settings = dict(value)
    if set(settings) - SETTINGS_FIELDS: raise BackupCommandError('Unrecognized backup settings')
    required = ('config_path','data_path','destination','volume','recipients','identity','receipt_directory','volume_uuid')
    if not all(settings.get(key) for key in required): raise BackupCommandError('Backup settings need explicit source, destination and recovery paths')
    if bool(settings.get('recovery_identity')) == bool(settings.get('independent_verifier')):
        raise BackupCommandError('Choose exactly one independent recovery verification method')
    for key in PATH_FIELDS + ('state_path',):
        if settings.get(key):
            if not isinstance(settings[key], str) or not Path(settings[key]).is_absolute():
                raise BackupCommandError('Backup settings paths must be absolute')
            settings[key] = str(absolute(settings[key]))
    for key, default in (('quota_bytes',500*1024**3),('reserve_bytes',200*1024**3)):
        value = settings.get(key, default)
        if type(value) is not int or value < 0 or key == 'quota_bytes' and value == 0:
            raise BackupCommandError('Invalid backup capacity policy')
        settings[key] = value
    for key in ('enabled','active_run'):
        if key in settings and type(settings[key]) is not bool: raise BackupCommandError('Invalid backup switch')
    pins = settings.get('pins', [])
    if not isinstance(pins,list) or any(not isinstance(v,str) or not recovery.ID.fullmatch(v) for v in pins):
        raise BackupCommandError('Invalid pinned recovery point')
    settings['pins'] = pins
    if settings.get('independent_verifier') and verify_script:
        script = Path(settings['independent_verifier'])
        if not script.is_file() or not os.access(script, os.X_OK):
            raise BackupCommandError('Independent verifier must be an explicitly selected executable')
        fingerprint = settings.get('independent_verifier_sha256')
        if fingerprint and recovery.sha(script) != fingerprint:
            raise BackupCommandError('Independent verifier changed; review and configure it again')
    if settings.get('receipt_sink') and verify_receipt_sink:
        script = Path(settings['receipt_sink'])
        fingerprint = settings.get('receipt_sink_sha256')
        if (not script.is_file() or not os.access(script, os.X_OK)
                or not isinstance(fingerprint, str) or not re.fullmatch('[0-9a-f]{64}', fingerprint)
                or recovery.sha(script) != fingerprint):
            raise BackupCommandError('Receipt sink changed or lacks its reviewed digest')
    if settings.get('receipt_sink_sha256') and not settings.get('receipt_sink'):
        raise BackupCommandError('Receipt sink digest needs its executable path')
    # Validate schedule values without invoking a provider or writing a schedule.
    from zoneinfo import ZoneInfo
    ZoneInfo(settings.get('timezone', backup_schedule.DEFAULTS['timezone']))
    if type(settings.get('hour',3)) is not int or not 0 <= settings.get('hour',3) <= 23:
        raise BackupCommandError('Invalid backup schedule hour')
    if len(json.dumps(settings, sort_keys=True).encode()) > MAX_SETTINGS:
        raise BackupCommandError('Backup settings exceed their bound')
    return settings


def safe_environment():
    return {'PATH':'/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin',
            'HOME':str(Path.home()), 'LANG':'C.UTF-8', 'LC_ALL':'C.UTF-8',
            'PYTHONNOUSERSITE':'1', 'PYTHONSAFEPATH':'1'}


def verifier_callback(script, expected_sha256=None):
    script = absolute(script)
    fingerprint = expected_sha256 or recovery.sha(script)
    def verify(capsule):
        if recovery.sha(script) != fingerprint or not os.access(script, os.X_OK):
            raise BackupCommandError('Independent verifier changed before execution')
        try:
            result = subprocess.run([str(script)], input=capsule, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, env=safe_environment(),
                                    cwd=script.parent, timeout=120, check=False)
        except (OSError, subprocess.SubprocessError):
            raise BackupCommandError('Independent verification was unavailable') from None
        if result.returncode != 0 or not re.fullmatch(rb'[0-9a-f]{64}\n?', result.stdout):
            raise BackupCommandError('Independent verification returned an invalid receipt')
        return result.stdout.decode().strip()
    return verify


def policy_for(settings):
    return recovery.StoragePolicy(settings['destination'], settings['volume'], settings['volume_uuid'],
                    quota_bytes=settings['quota_bytes'], reserve_bytes=settings['reserve_bytes'],
                    quota_root=settings.get('quota_root'))


def check_app_sources(app, settings):
    config_path = app.config.get('_config_path')
    data_path = app.config.get('_data_path')
    if not config_path or not data_path:
        raise BackupCommandError('Receiver source paths are unavailable; restart with explicit paths')
    if (absolute(settings['config_path']) != absolute(config_path)
            or absolute(settings['data_path']) != absolute(data_path)
            or absolute(settings['data_path']) != absolute(app.data)):
        raise BackupCommandError('Backup source paths differ from this receiver')
    if app.config.get('recovery_mode'):
        raise BackupCommandError('Recovered libraries remain inactive until authority is re-established')


def create_from_settings(settings, app=None):
    """Worker-only: capture and create without muting/stopping/starting a receiver."""
    policy = policy_for(settings); policy.check()
    options = {'storage_policy':policy, 'recovery_identity':settings.get('recovery_identity'),
               'receipt_directory':settings['receipt_directory'], 'active_run':settings.get('active_run',False),
               'pins':settings.get('pins',()), 'prune':True}
    if settings.get('independent_verifier'):
        options['independent_verify'] = verifier_callback(settings['independent_verifier'], settings.get('independent_verifier_sha256'))
    if settings.get('receipt_sink'):
        from .recovery_receipts import callback
        options['receipt_sink'] = callback(settings['receipt_sink'], settings.get('receipt_sink_sha256'), safe_environment())
    if app is not None:
        check_app_sources(app, settings)
        selected = snapshot.capture_live(app, absolute(app.config['_config_path']), extra_names=('recall','backup-status'))
    else:
        selected = snapshot.capture_stopped(settings['data_path'],settings['config_path'], extra_names=('recall','backup-status'))
    with selected:
        return recovery.create(selected,settings['destination'],settings['recipients'],settings['identity'],**options)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs): return None


def local_request(cfg, path, method='GET', body=None):
    """Fixed loopback, no proxy or redirects; only live-create loads owner auth."""
    port = cfg.get('port')
    if type(port) is not int or not 1024 <= port <= 65535: raise BackupCommandError('Invalid receiver port')
    if not path.startswith('/freebee/api/backup/') or '?' in path: raise BackupCommandError('Invalid backup request')
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f'http://127.0.0.1:{port}' + path, data=data, method=method,
                headers={'Authorization':'Bearer '+cfg['token'],'Content-Type':'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request,timeout=30) as response:
            raw = response.read(2*1024*1024 + 1)
            if len(raw) > 2*1024*1024: raise BackupCommandError('Receiver backup response exceeds its bound')
            return response.status, json.loads(raw)
    except (urllib.error.URLError, ValueError, KeyError):
        raise BackupCommandError('The local receiver backup request failed; capture was not stopped') from None


def create_selected(settings_path, *, timeout=7200, poll_seconds=1):
    settings_path = absolute(settings_path); settings = read_settings(settings_path)
    if not Path(settings['config_path']).is_file() or not Path(settings['data_path']).is_dir():
        raise BackupCommandError('Backup source is unavailable; no library was created')
    if not receiver_busy(settings['data_path']):
        return create_from_settings(settings)
    from .runtime import config
    cfg = config(settings['config_path'])
    code, accepted = local_request(cfg,'/freebee/api/backup/create','POST',{'settings':str(settings_path)})
    identity = accepted.get('id') if isinstance(accepted,dict) else None
    if code != 202 or not isinstance(identity,str) or not re.fullmatch('[0-9a-f]{32}',identity):
        raise BackupCommandError('Receiver did not accept a backup job')
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        code, job = local_request(cfg,'/freebee/api/backup/jobs/'+identity)
        if code != 200 or not isinstance(job,dict): raise BackupCommandError('Receiver backup status is unavailable')
        if job.get('status') == 'verified':
            receipt = job.get('receipt', {})
            if receipt.get('verified') is not True or receipt.get('independent_keys_verified') is not True:
                raise BackupCommandError('Receiver did not verify the recovery point')
            return receipt
        if job.get('status') in ('deferred','interrupted'):
            raise BackupCommandError('Backup deferred; capture is unchanged and a later retry is required')
        time.sleep(poll_seconds)
    raise BackupCommandError('Backup is still running; check backup status before retrying')


def record_result(settings_path, receipt=None, *, result='deferred', state_path=None):
    """Best-effort shared status; run_due already owns this lock while polling."""
    if state_path is None:
        configured = _read_json(settings_path).get('state_path')
        state_path = configured or adjacent_state(settings_path)
    state_path = absolute(state_path)
    fd = os.open(state_path.with_name(state_path.name+'.lock'),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return False
        state = _read_json(state_path) if state_path.exists() else {}
        stamp = datetime.now(timezone.utc).isoformat()
        state.update(last_attempt=stamp,last_result=result)
        if receipt:
            state.update(last_success=stamp,snapshot=receipt['snapshot'])
        recovery.write_json(state_path,state)
        return True
    finally: os.close(fd)


def _label(settings_path):
    return 'org.freebee.backup.' + hashlib.sha256(str(absolute(settings_path)).encode()).hexdigest()[:12]


def _validate_owned_plist(path, settings_path):
    path = absolute(path)
    if path.exists():
        try:
            if path.stat().st_size > MAX_SETTINGS: raise ValueError('Oversized LaunchAgent')
            old = plistlib.loads(path.read_bytes())
        except Exception: raise BackupCommandError('Refusing to replace an unrelated LaunchAgent') from None
        if (old.get('Label') != _label(settings_path) or old.get('FreeBeeBackupFormat') != 1
                or old.get('FreeBeeBackupSettings') != str(absolute(settings_path))):
            raise BackupCommandError('Refusing to replace an unrelated LaunchAgent')
    if not path.parent.is_dir(): raise BackupCommandError('LaunchAgent parent directory must already exist')
    return path


def install_schedule(plist_path, settings_path, state_path, settings):
    """Explicit --install only. Replace/load solely this settings-bound job."""
    path = _validate_owned_plist(plist_path,settings_path)
    # Keep the venv interpreter path (resolving its symlink would lose site-packages).
    python = str(Path(sys.executable).absolute())
    if not Path(python).is_absolute() or not Path(python).is_file(): raise BackupCommandError('A supported absolute Python interpreter is required')
    command = [python,'-m','freebee.cli','--config',settings['config_path'],'--data-dir',settings['data_path'],
               'backup','run-due','--settings',str(absolute(settings_path)),'--state',str(absolute(state_path))]
    value = plistlib.loads(backup_schedule.launchd_job(command,label=_label(settings_path)))
    environment = safe_environment()
    environment['PYTHONPATH'] = str(Path(__file__).resolve().parents[1])
    value.update(FreeBeeBackupFormat=1,FreeBeeBackupSettings=str(absolute(settings_path)),
                 EnvironmentVariables=environment,WorkingDirectory=str(Path(__file__).resolve().parents[2]))
    encoded = plistlib.dumps(value)
    temporary = path.with_name(path.name+'.tmp-'+os.urandom(4).hex())
    fd = os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,'wb') as stream: stream.write(encoded);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
        from .vault import fsync_dir
        fsync_dir(path.parent)
    finally: temporary.unlink(missing_ok=True)
    domain = 'gui/' + str(os.getuid()); target = domain + '/' + value['Label']
    env = safe_environment()
    existing = subprocess.run(['/bin/launchctl','print',target],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,timeout=15)
    if existing.returncode == 0:
        stopped = subprocess.run(['/bin/launchctl','bootout',target],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,timeout=15)
        if stopped.returncode: raise BackupCommandError('Could not unload this backup job; other jobs were untouched')
    loaded = subprocess.run(['/bin/launchctl','bootstrap',domain,str(path)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,timeout=15)
    if loaded.returncode: raise BackupCommandError('Backup LaunchAgent was written but could not be loaded')
    return {'scheduler_installed':True,'label':value['Label'],'plist':str(path)}


def add_commands(subparsers):
    root = subparsers.add_parser('backup',help='Explicit encrypted backup and isolated recovery')
    sub = root.add_subparsers(dest='backup_action',required=True)
    create = sub.add_parser('create');create.add_argument('--settings',type=Path,required=True)
    for action in ('verify','restore'):
        parser = sub.add_parser(action);parser.add_argument('--archive',type=Path,required=True)
        parser.add_argument('--identity',type=Path,required=True);parser.add_argument('--sha256',required=True)
        if action == 'restore': parser.add_argument('--output',type=Path,required=True)
    enroll = sub.add_parser('enroll-keychain');enroll.add_argument('--output',type=Path,required=True);enroll.add_argument('--identity',type=Path,required=True)
    kit = sub.add_parser('kit-create',help='Assemble a recovery-only kit from an exact application wheel and offline locked dependency wheels')
    kit.add_argument('--wheel',type=Path,required=True);kit.add_argument('--wheelhouse',type=Path,required=True);kit.add_argument('--output',type=Path,required=True)
    for action in ('kit-verify','kit-install'):
        kit = sub.add_parser(action);kit.add_argument('--kit',type=Path,required=True);kit.add_argument('--sha256',required=True)
        if action == 'kit-install':kit.add_argument('--output',type=Path,required=True)
    status = sub.add_parser('status');status.add_argument('--settings',type=Path,required=True);status.add_argument('--state',type=Path)
    due = sub.add_parser('run-due');due.add_argument('--settings',type=Path,required=True);due.add_argument('--state',type=Path,required=True)
    schedule = sub.add_parser('schedule');schedule.add_argument('--settings',type=Path,required=True);schedule.add_argument('--state',type=Path)
    for flag in ('destination','volume','quota-root','recipients','identity','receipts','source-config','source-data'):
        schedule.add_argument('--'+flag,type=Path)
    schedule.add_argument('--volume-uuid');schedule.add_argument('--quota-gib',type=int);schedule.add_argument('--reserve-gib',type=int)
    independent = schedule.add_mutually_exclusive_group()
    independent.add_argument('--recovery-identity',type=Path);independent.add_argument('--independent-verifier',type=Path)
    receipts = schedule.add_mutually_exclusive_group()
    receipts.add_argument('--receipt-sink',type=Path,help='Reviewed executable retaining exact receipt JSON and returning its JSON readback acknowledgement')
    receipts.add_argument('--no-receipt-sink',action='store_true',help='Explicitly remove independent receipt replication')
    schedule.add_argument('--enabled',action=argparse.BooleanOptionalAction,default=None)
    schedule.add_argument('--active-run',action=argparse.BooleanOptionalAction,default=None)
    schedule.add_argument('--pin',action='append',default=None)
    schedule.add_argument('--install',type=Path,metavar='PLIST',help='Explicitly write/load only this backup LaunchAgent')


def run(args, config_path, data_path):
    """Return JSON-safe results. Parent calls before runtime.config() for backup."""
    action = args.backup_action
    if action in ('kit-create','kit-verify','kit-install'):
        from . import recovery_kit
        try:
            if action == 'kit-create':return recovery_kit.create(absolute(args.wheel),absolute(args.wheelhouse),absolute(args.output))
            if action == 'kit-install':return recovery_kit.install(absolute(args.kit),args.sha256,absolute(args.output))
            return recovery_kit.verify(absolute(args.kit),args.sha256)
        except (OSError, ValueError) as error:
            raise BackupCommandError(str(error)) from None
    if action in ('verify','restore'):
        parameters = (absolute(args.archive),absolute(args.identity),args.sha256)
        return recovery.verify(*parameters) if action == 'verify' else recovery.restore(*parameters,absolute(args.output))
    if action == 'enroll-keychain': return recovery.enroll(absolute(args.output),absolute(args.identity))
    settings_path = absolute(args.settings)
    if action == 'create':
        read_settings(settings_path)
        try: receipt = create_selected(settings_path)
        except Exception:
            record_result(settings_path,result='deferred');raise
        record_result(settings_path,receipt,result='verified')
        return receipt
    if action in ('status','run-due'):
        settings = read_settings(settings_path)
        state_path = absolute(args.state or settings.get('state_path') or adjacent_state(settings_path))
        if action == 'run-due':
            if settings.get('state_path') and state_path != absolute(settings['state_path']):
                raise BackupCommandError('Scheduler state differs from the configured state path')
            return backup_schedule.run_due(settings_path,state_path,lambda _:create_selected(settings_path))
        state = _read_json(state_path) if state_path.exists() else {}
        return dict(backup_schedule.status(settings,state),active_run=settings.get('active_run',False),
                    snapshot=state.get('snapshot'),receipt_replication_configured=bool(settings.get('receipt_sink')),
                    retention={'daily':14,'weekly':8,'monthly':12})
    if action != 'schedule': raise BackupCommandError('Unknown backup action')
    existing = read_settings(settings_path,verify_script=not (args.independent_verifier or args.recovery_identity),
                             verify_receipt_sink=not (args.receipt_sink or args.no_receipt_sink)) if settings_path.exists() else {}
    values = {key:existing.get(key) for key in PATH_FIELDS}
    for flag, field in [('destination','destination'),('volume','volume'),('quota_root','quota_root'),('recipients','recipients'),
                        ('identity','identity'),('receipts','receipt_directory'),('source_config','config_path'),('source_data','data_path'),
                        ('recovery_identity','recovery_identity'),('independent_verifier','independent_verifier'),
                        ('receipt_sink','receipt_sink')]:
        value = getattr(args,flag)
        if value is not None: values[field] = str(absolute(value))
    values['config_path'] = values.get('config_path') or str(absolute(config_path))
    values['data_path'] = values.get('data_path') or str(absolute(data_path))
    if args.recovery_identity: values['independent_verifier'] = None
    if args.independent_verifier: values['recovery_identity'] = None
    if args.no_receipt_sink: values['receipt_sink'] = None
    if values.get('independent_verifier'):
        script = Path(values['independent_verifier'])
        if not script.is_file() or not os.access(script,os.X_OK): raise BackupCommandError('Select a reviewed executable verifier')
    receipt_sink = values.pop('receipt_sink', None)
    if receipt_sink:
        script = Path(receipt_sink)
        if not script.is_file() or not os.access(script,os.X_OK): raise BackupCommandError('Select a reviewed executable receipt sink')
        receipt_sink_digest = recovery.sha(script) if args.receipt_sink else existing['receipt_sink_sha256']
    enabled = args.enabled if args.enabled is not None else existing.get('enabled',False)
    if args.install:
        if not enabled: raise BackupCommandError('Enable the schedule explicitly before installing its job')
        _validate_owned_plist(args.install,settings_path)
    values.update(enabled=enabled,volume_uuid=args.volume_uuid or existing.get('volume_uuid'),
                  quota_bytes=args.quota_gib*1024**3 if args.quota_gib is not None else existing.get('quota_bytes',500*1024**3),
                  reserve_bytes=args.reserve_gib*1024**3 if args.reserve_gib is not None else existing.get('reserve_bytes',200*1024**3),
                  active_run=args.active_run if args.active_run is not None else existing.get('active_run',False),
                  pins=args.pin if args.pin is not None else existing.get('pins',[]))
    if not all(values.get(key) for key in ('config_path','data_path','destination','volume','recipients','identity','receipt_directory','volume_uuid')):
        raise BackupCommandError('Schedule needs explicit source, destination, volume and recovery paths')
    if bool(values.get('recovery_identity')) == bool(values.get('independent_verifier')):
        raise BackupCommandError('Select exactly one independent recovery verification method')
    if values['quota_bytes'] <= 0 or values['reserve_bytes'] < 0: raise BackupCommandError('Invalid backup capacity policy')
    settings = backup_schedule.schedule_settings(**values)
    # Non-timing edits must not reset an existing schedule or its warning and
    # retention defaults. Re-enabling a disabled schedule starts a new anchor.
    settings.update({key:existing[key] for key in backup_schedule.DEFAULTS if key in existing})
    if existing.get('enabled_at') and not (enabled and not existing.get('enabled')):
        settings['enabled_at'] = existing['enabled_at']
    if receipt_sink:
        settings.update(receipt_sink=receipt_sink,receipt_sink_sha256=receipt_sink_digest)
    settings['state_path'] = str(absolute(args.state or existing.get('state_path') or adjacent_state(settings_path)))
    if settings.get('independent_verifier'):
        if args.independent_verifier:
            settings['independent_verifier_sha256'] = recovery.sha(settings['independent_verifier'])
        elif 'independent_verifier_sha256' in existing:
            settings['independent_verifier_sha256'] = existing['independent_verifier_sha256']
    # Recheck preserved pins after construction. If a reviewed script changed
    # during an ordinary edit, reject it rather than silently pinning new bytes.
    settings = _validated_settings(settings)
    if not settings_path.parent.is_dir(): raise BackupCommandError('Schedule state parent is missing')
    recovery.write_json(settings_path,settings)
    result = {'enabled':enabled,'scheduler_installed':False,'active_run':settings['active_run'],
              'timezone':settings['timezone'],'hour':settings['hour'],
              'receipt_replication_configured':bool(settings.get('receipt_sink'))}
    if args.install:
        result.update(install_schedule(args.install,settings_path,settings['state_path'],settings))
    return result
