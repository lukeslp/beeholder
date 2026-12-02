"""Owner/local-only backup jobs. The router supplies immutable listener authority.

No constructor, restart or status read dispatches a backup. One active job owns
one worker; shutdown waits for that job before the receiver lease can be released.
"""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import copy
import json
import re
import secrets
import threading
import time

from .upstream import receiver as r

PREFIX = '/freebee/api/backup'
TERMINAL = {'verified','deferred','interrupted'}


def public_receipt(value):
    from .recovery import FORMAT, ID
    if (not isinstance(value, dict) or value.get('format') != FORMAT
            or not isinstance(value.get('snapshot'), str) or not ID.fullmatch(value['snapshot'])
            or value.get('verified') is not True or value.get('independent_keys_verified') is not True
            or not isinstance(value.get('ciphertext_sha256'), str)
            or not re.fullmatch('[0-9a-f]{64}', value['ciphertext_sha256'])
            or type(value.get('ciphertext_bytes')) is not int or value['ciphertext_bytes'] < 0):
        raise ValueError('Invalid backup receipt')
    datetime.fromisoformat(value['created_at'])
    result = {key:value[key] for key in ('format','snapshot','created_at','ciphertext_sha256',
                                       'ciphertext_bytes','verified','independent_keys_verified')}
    details = value.get('details', {})
    result['details'] = {key:details[key] for key in ('entries_verified','audio_journals_authenticated',
                         'objects_authenticated','all_file_hashes_match')
                         if key in details and type(details[key]) in (int, bool)}
    if isinstance(value.get('pruned'), list): result['pruned_count'] = len(value['pruned'])
    return result


class BackupCoordinator:
    def __init__(self, app, *, work=None, clock=time.time, executor_factory=ThreadPoolExecutor):
        self.app, self.clock, self.work, self.executor_factory = app, clock, work, executor_factory
        self.lock = threading.RLock(); self.executor = None; self.active = None; self.closed = False
        self.metadata_persisted = True
        saved = app.vault.read_json('backup-status', {})
        if not isinstance(saved,dict): raise ValueError('Invalid backup status')
        self.state = {'version':1,'created_at':saved.get('created_at') or self._now(),
                      'last_result':saved.get('last_result') or 'not_started',
                      'last_verified_at':saved.get('last_verified_at'),
                      'last_snapshot':saved.get('last_snapshot'), 'jobs':{}}
        for identity, value in list(saved.get('jobs',{}).items())[-20:]:
            if not re.fullmatch('[0-9a-f]{32}',identity) or not isinstance(value,dict): continue
            # Persisted jobs have only these content-free fields. Unknown stored
            # data, including an inert recovery archive, never becomes dispatch.
            job = {key:value[key] for key in ('id','status','created_at','finished_at','error','receipt') if key in value}
            if job.get('status') in ('queued','running'):
                job.update(status='interrupted',finished_at=self._now(),error='receiver_restarted')
                self.state['last_result'] = 'interrupted'
            if job.get('status') == 'verified':
                try: job['receipt'] = public_receipt(job.get('receipt'))
                except (TypeError,ValueError,KeyError): job.update(status='interrupted',error='receiver_restarted');job.pop('receipt',None)
            if job.get('status') in TERMINAL: self.state['jobs'][identity] = job
        self._persist()

    def _now(self): return datetime.fromtimestamp(self.clock(),timezone.utc).isoformat()

    def _persist(self):
        self.app.vault.write_json('backup-status', self.state)
        self.metadata_persisted = True

    def public_status(self):
        with self.lock:
            anchor = self.state.get('last_verified_at') or self.state['created_at']
            stale = self.clock() - datetime.fromisoformat(anchor).timestamp() >= 86400
            return {'running': self.active is not None,'job_id':self.active,
                    'last_result':self.state['last_result'],'last_verified_at':self.state.get('last_verified_at'),
                    'last_snapshot':self.state.get('last_snapshot'),'warning':stale,
                    'metadata_persisted':self.metadata_persisted}

    def _job(self, identity):
        with self.lock:
            value = self.state['jobs'].get(identity)
            return copy.deepcopy(value) if value is not None else None

    def _submit(self, settings_path):
        from .backup_commands import absolute, read_settings, check_app_sources
        path = absolute(settings_path); settings = read_settings(path)
        check_app_sources(self.app,settings)
        with self.lock:
            if self.closed: return r.json_response(503,{'error':'backup_closing'})
            if self.active: return r.json_response(409,{'error':'backup_in_progress','id':self.active})
            identity = secrets.token_hex(16)
            previous = copy.deepcopy(self.state)
            self.state['jobs'][identity] = {'id':identity,'status':'queued','created_at':self._now()}
            while len(self.state['jobs']) > 20: self.state['jobs'].pop(next(iter(self.state['jobs'])))
            self.state['last_result'] = 'queued'; self.active = identity
            try:
                self._persist()
                if self.executor is None:
                    self.executor = self.executor_factory(max_workers=1,thread_name_prefix='freebee-backup')
                self.executor.submit(self._execute,identity,path,settings)
            except Exception:
                self.state = previous;self.active = None
                try:self._persist()
                except Exception:self.metadata_persisted=False
                return r.json_response(503,{'error':'backup_unavailable'})
            return r.json_response(202,{'id':identity,'status':'queued'})

    def _execute(self, identity, path, settings):
        from .backup_commands import create_from_settings, record_result, check_app_sources
        receipt = None
        try:
            with self.lock:
                self.state['jobs'][identity]['status'] = 'running';self.state['last_result'] = 'running'
                self._persist()
            check_app_sources(self.app,settings)
            receipt = self.work(settings) if self.work is not None else create_from_settings(settings,self.app)
            receipt = public_receipt(receipt)
            with self.lock:
                self.state['jobs'][identity].update(status='verified',receipt=receipt,finished_at=self._now())
                self.state.update(last_result='verified',last_verified_at=self._now(),last_snapshot=receipt['snapshot'])
        except Exception:
            receipt = None
            with self.lock:
                self.state['jobs'][identity].pop('receipt',None)
                self.state['jobs'][identity].update(status='deferred',error='backup_deferred',finished_at=self._now())
                self.state['last_result'] = 'deferred'
        finally:
            with self.lock:
                self.active = None
                try:self._persist()
                except Exception:self.metadata_persisted=False
            try: record_result(path,receipt,result='verified' if receipt else 'deferred')
            except Exception: pass  # The durable recovery receipt remains authoritative.

    def route(self, method, path, data=None, *, listener='local'):
        """Internal hook after owner auth; immutable listener must remain local."""
        if not path.startswith(PREFIX + '/'): return None
        if listener != 'local': return r.json_response(403,{'error':'local_interface_required'})
        if method == 'GET' and path == PREFIX + '/status': return r.json_response(200,self.public_status())
        if method == 'GET' and path.startswith(PREFIX + '/jobs/'):
            identity = path[len(PREFIX + '/jobs/'):]
            if not re.fullmatch('[0-9a-f]{32}',identity):return r.json_response(404,{'error':'backup_job_unavailable'})
            job = self._job(identity)
            return r.json_response(200,job) if job else r.json_response(404,{'error':'backup_job_unavailable'})
        if method == 'POST' and path == PREFIX + '/create':
            if not isinstance(data,dict) or set(data) != {'settings'} or not isinstance(data.get('settings'),str):
                return r.json_response(400,{'error':'explicit_backup_settings_required'})
            from pathlib import Path
            if not Path(data['settings']).is_absolute():return r.json_response(400,{'error':'absolute_backup_settings_required'})
            try:return self._submit(data['settings'])
            except Exception:return r.json_response(400,{'error':'backup_settings_unavailable_or_source_mismatch'})
        return r.json_response(404,{'error':'backup_route_unavailable'})

    def close(self):
        with self.lock:
            self.closed = True; executor = self.executor
        if executor is not None: executor.shutdown(wait=True,cancel_futures=False)
