"""Opt-in backup timing and Bee-only verified retention. No scheduler is installed."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import json
import fcntl
import os
from pathlib import Path
import shutil
from zoneinfo import ZoneInfo
from .recovery import FORMAT, ID, RecoveryError, require, sha, write_json
from .snapshot import safe_path

DEFAULTS = {'timezone': 'America/Los_Angeles', 'hour': 3, 'retry_seconds': 3600,
            'warning_seconds': 86400, 'daily': 14, 'weekly': 8, 'monthly': 12}


def schedule_settings(*, enabled=False, timezone_name=DEFAULTS['timezone'], hour=3,
             destination=None, recipients=None, identity=None, recovery_identity=None,
             volume=None, volume_uuid=None, quota_bytes=500 * 1024**3, reserve_bytes=200 * 1024**3,
             config_path=None, data_path=None, receipt_directory=None, active_run=False, pins=(),
             independent_verifier=None, quota_root=None):
    """Build validated schedule fields without publishing an incomplete file."""
    ZoneInfo(timezone_name)
    require(type(hour) is int and 0 <= hour <= 23, 'Invalid backup hour')
    require(not (recovery_identity and independent_verifier), 'Select one independent recovery verification method')
    require(isinstance(pins, (list, tuple)) and all(isinstance(v, str) and ID.fullmatch(v) for v in pins), 'Invalid pinned backup identity')
    value = dict(DEFAULTS, enabled=bool(enabled), enabled_at=datetime.now(timezone.utc).isoformat(), timezone=timezone_name, hour=hour,
                 destination=str(destination) if destination else None, recipients=str(recipients) if recipients else None,
                 identity=str(identity) if identity else None, recovery_identity=str(recovery_identity) if recovery_identity else None,
                 independent_verifier=str(independent_verifier) if independent_verifier else None,
                 receipt_directory=str(receipt_directory) if receipt_directory else None, active_run=bool(active_run), pins=list(pins),
                 volume=str(volume) if volume else None, volume_uuid=volume_uuid,
                 quota_bytes=quota_bytes, reserve_bytes=reserve_bytes, quota_root=str(quota_root) if quota_root else None,
                 config_path=str(config_path) if config_path else None, data_path=str(data_path) if data_path else None)
    require(not enabled or all(value[key] for key in ('destination','recipients','identity','volume','volume_uuid','config_path','data_path','receipt_directory')), 'Enabled schedule needs explicit source, destination and recovery identity settings')
    require(not enabled or recovery_identity or independent_verifier, 'Enabled schedule needs independent recovery verification')
    return value


def schedule(path, **options):
    """Write the standalone schedule API; command-specific hooks are added first elsewhere."""
    value = schedule_settings(**options)
    path = safe_path(path); require(path.parent.is_dir(), 'Schedule state parent is missing')
    write_json(path, value)
    return dict(value, scheduler_installed=False)


def _date(value): return datetime.fromisoformat(value).astimezone(timezone.utc)


def status(settings, state=None, *, at=None):
    state = state or {}; at = at or datetime.now(timezone.utc)
    at = at.astimezone(timezone.utc); local = at.astimezone(ZoneInfo(settings.get('timezone', DEFAULTS['timezone'])))
    due_today = local.replace(hour=settings.get('hour', 3), minute=0, second=0, microsecond=0)
    last_success = _date(state['last_success']) if state.get('last_success') else None
    last_attempt = _date(state['last_attempt']) if state.get('last_attempt') else None
    enabled_at = _date(state.get('enabled_at') or settings.get('enabled_at') or at.isoformat())
    anchor = last_success or enabled_at
    warning = bool(settings.get('enabled') and (at - anchor).total_seconds() >= settings.get('warning_seconds', 86400))
    slot = due_today if local >= due_today else due_today - timedelta(days=1)
    due = bool(settings.get('enabled') and slot >= enabled_at and
               (last_success is None or last_success < slot) and
               (last_attempt is None or (at-last_attempt).total_seconds() >= settings.get('retry_seconds', 3600)))
    return {'enabled': bool(settings.get('enabled')), 'due': due, 'warning': warning,
            'last_success': state.get('last_success'), 'last_attempt': state.get('last_attempt'),
            'last_result': state.get('last_result'), 'next_daily_at': (due_today if local < due_today else due_today + timedelta(days=1)).isoformat()}


def keep_snapshots(receipts, *, pins=(), active=(), daily=14, weekly=8, monthly=12):
    ordered = sorted(receipts, key=lambda item: (_date(item['created_at']), item['snapshot']), reverse=True)
    keep = set(pins) | set(active)
    if ordered: keep.add(ordered[0]['snapshot'])
    for limit, bucket in [(daily, lambda t: t.date()), (weekly, lambda t: t.isocalendar()[:2]),
                          (monthly, lambda t: (t.year, t.month))]:
        seen = set()
        for receipt in ordered:
            stamp = _date(receipt['created_at']).astimezone(ZoneInfo(DEFAULTS['timezone']))
            key = bucket(stamp)
            if key not in seen and len(seen) < limit:
                seen.add(key); keep.add(receipt['snapshot'])
    return keep


def inventory(root):
    root = safe_path(root); result = []
    directory = root / 'snapshots'
    if not directory.exists(): return result
    for path in directory.iterdir():
        if not ID.fullmatch(path.name) or not path.is_dir() or path.is_symlink(): continue
        if {p.name for p in path.iterdir()} != {'payload.tar.age', 'receipt.json'}: continue
        if any(p.is_symlink() or not p.is_file() for p in path.iterdir()): continue
        with (path / 'payload.tar.age').open('rb') as stream:
            if not stream.read(23).startswith(b'age-encryption.org/v1'): continue
        try: receipt = json.loads((path / 'receipt.json').read_text())
        except (OSError, ValueError): continue
        if receipt.get('format') != FORMAT or receipt.get('snapshot') != path.name: continue
        if receipt.get('verified') is not True or receipt.get('independent_keys_verified') is not True: continue
        result.append(receipt)
    return result


def prune_verified(root, newly_verified, *, pins=(), active=(), receipt_directory=None):
    """Caller holds namespace lock. Prune only after a new verified Bee point."""
    root = safe_path(root)
    require(json.loads((root / '.bee-backup-v2.json').read_text()).get('format') == FORMAT, 'Unrecognized backup namespace')
    active_file = root / 'active-run.json'
    if active_file.exists() and json.loads(active_file.read_text()).get('active') is True: return []
    require(receipt_directory is not None, 'Independent receipts are required before pruning')
    receipt_directory = safe_path(receipt_directory)
    require(not receipt_directory.is_relative_to(root), 'Pruning receipts must be independent of the backup namespace')
    receipts = []
    for item in inventory(root):
        path = receipt_directory / (item['snapshot'] + '.json')
        if not path.is_file() or path.is_symlink(): continue
        saved = json.loads(path.read_text())
        if all(saved.get(key) == item.get(key) for key in ('format','snapshot','ciphertext_sha256','verified','independent_keys_verified')):
            receipts.append(item)
    by_id = {item['snapshot']: item for item in receipts}
    require(newly_verified in by_id, 'Pruning requires a newly verified Bee backup')
    latest = json.loads((root / 'latest.json').read_text())
    require(latest.get('snapshot') == newly_verified, 'Pruning is bound to the newly promoted point')
    require(sha(root / 'snapshots' / newly_verified / 'payload.tar.age') == by_id[newly_verified]['ciphertext_sha256'], 'New backup changed; nothing pruned')
    pin_file = root / 'pins.json'
    retained_pins = json.loads(pin_file.read_text()).get('snapshots', []) if pin_file.exists() else []
    keep = keep_snapshots(receipts, pins=set(pins) | set(retained_pins), active=active) | {newly_verified}
    removable = [item for item in receipts if item['snapshot'] not in keep]
    # Check every candidate before deleting any; unrelated directories stay intact.
    for item in removable:
        require(sha(root / 'snapshots' / item['snapshot'] / 'payload.tar.age') == item['ciphertext_sha256'], 'Old backup changed; nothing pruned')
    removed = []
    for item in removable:
        shutil.rmtree(root / 'snapshots' / item['snapshot']); removed.append(item['snapshot'])
    from .vault import fsync_dir
    fsync_dir(root / 'snapshots')
    return removed


def _run_due(settings_path, state_path, callback, *, at=None):
    """The owner opts in; callback captures live or stopped state, never mutes it."""
    at = at or datetime.now(timezone.utc)
    settings = json.loads(safe_path(settings_path).read_text())
    state_path = safe_path(state_path)
    state = json.loads(state_path.read_text()) if state_path.exists() else {'enabled_at': settings.get('enabled_at', at.isoformat())}
    before = status(settings, state, at=at)
    if not before['due']: return before
    state['last_attempt'] = at.isoformat(); write_json(state_path, state)
    try:
        receipt = callback(settings)
        require(receipt.get('verified') is True and receipt.get('independent_keys_verified') is True, 'Scheduled backup was not verified')
    except Exception:
        state['last_result'] = 'deferred'; write_json(state_path, state)
        return status(settings, state, at=at)
    state.update(last_success=at.isoformat(), last_result='verified', snapshot=receipt['snapshot'])
    write_json(state_path, state)
    return status(settings, state, at=at)


def launchd_job(command, *, label='org.freebee.backup'):
    """Return an installable job; installing/loading it is a separate owner action.

    Minute polling is timezone/DST-safe because run_due evaluates the explicit
    IANA timezone, missed daily slots and retry deadline rather than launchd time.
    """
    import plistlib
    require(isinstance(command, list) and command and all(isinstance(v, str) and v for v in command), 'Provide an explicit backup command')
    return plistlib.dumps({'Label': label, 'ProgramArguments': command, 'RunAtLoad': True,
                          'StartInterval': 60, 'StartCalendarInterval': {'Hour': 3, 'Minute': 0}, 'ProcessType': 'Background', 'Umask': 0o077})


def run_due(settings_path, state_path, callback, *, at=None):
    state_path = safe_path(state_path)
    fd = os.open(state_path.with_name(state_path.name + '.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: return {'running': True, 'due': False, 'last_result': 'in_progress'}
        return _run_due(settings_path, state_path, callback, at=at)
    finally: os.close(fd)
