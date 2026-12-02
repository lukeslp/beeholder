"""Explicit backup command paths and local-only job orchestration; no live services."""
import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import plistlib
import subprocess
import threading
from types import SimpleNamespace

import pytest

from freebee import backup_commands as commands
from freebee.backup_api import BackupCoordinator
from freebee import recovery, runtime
from freebee.vault import Vault


@pytest.fixture
def selected(tmp_path):
    source=tmp_path/'source';source.mkdir();data=source/'library';data.mkdir()
    config=source/'config.json';config.write_text('{}')
    settings={'enabled':True,'enabled_at':'2026-01-01T00:00:00+00:00','config_path':str(config),'data_path':str(data),
              'destination':str(tmp_path/'disk/bee'),'volume':str(tmp_path/'disk'),'volume_uuid':'synthetic-volume',
              'recipients':str(tmp_path/'recipients.txt'),'identity':str(tmp_path/'identity.txt'),
              'recovery_identity':str(tmp_path/'recovery.txt'),'receipt_directory':str(tmp_path/'receipts'),
              'quota_bytes':500*1024**3,'reserve_bytes':200*1024**3,'active_run':True,'pins':[]}
    path=tmp_path/'backup.json';recovery.write_json(path,settings)
    return path,settings


def receipt():
    return {'format':recovery.FORMAT,'snapshot':'20261104T030000-00000001','created_at':'2026-11-04T03:00:00+00:00',
            'ciphertext_sha256':'0'*64,'ciphertext_bytes':100,'verified':True,'independent_keys_verified':True,
            'details':{'all_file_hashes_match':True}}


def parse(arguments):
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='command',required=True)
    commands.add_commands(sub)
    return parser.parse_args(['backup',*arguments])


@pytest.mark.parametrize('action',['verify','restore','enroll-keychain'])
def test_recovery_cli_never_loads_active_config(action,tmp_path,monkeypatch):
    monkeypatch.setattr(runtime,'config',lambda *a,**k:pytest.fail('Recovery loaded active owner credentials'))
    seen=[]
    method='enroll' if action=='enroll-keychain' else action
    monkeypatch.setattr(recovery,method,lambda *a,**k:seen.append(a) or {'ok':True})
    argv=[action,'--identity',str(tmp_path/'identity')]
    if action!='enroll-keychain':argv+=['--archive',str(tmp_path/'payload.age'),'--sha256','0'*64]
    if action!='verify':argv+=['--output',str(tmp_path/'new')]
    assert commands.run(parse(argv),None,None)=={'ok':True}
    assert seen and all(not isinstance(v,Path) or v.is_absolute() for v in seen[0])


def test_live_create_uses_selected_config_and_polls_without_opening_vault(selected,monkeypatch):
    path,settings=selected;calls=[]
    monkeypatch.setattr(commands,'receiver_busy',lambda data:True)
    monkeypatch.setattr(runtime,'config',lambda path:calls.append(('config',str(path))) or {'port':8740,'token':'synthetic'})
    monkeypatch.setattr(commands,'create_from_settings',lambda *a,**k:pytest.fail('Active library opened outside receiver'))
    def request(cfg,path,method='GET',body=None):
        calls.append((method,path,body))
        return (202,{'id':'a'*32}) if method=='POST' else (200,{'status':'verified','receipt':receipt()})
    monkeypatch.setattr(commands,'local_request',request)
    assert commands.create_selected(path)==receipt()
    assert calls[0]==('config',settings['config_path']) and calls[1][2]=={'settings':str(path)}
    assert calls[2][1].endswith('/jobs/'+'a'*32)


def test_live_old_receiver_refusal_never_falls_back_to_stopped_capture(selected,monkeypatch):
    path,_=selected
    monkeypatch.setattr(commands,'receiver_busy',lambda data:True)
    monkeypatch.setattr(runtime,'config',lambda *a:{'port':8740,'token':'synthetic'})
    monkeypatch.setattr(commands,'local_request',lambda *a,**k:(404,{'error':'old receiver'}))
    monkeypatch.setattr(commands,'create_from_settings',lambda *a,**k:pytest.fail('Refusal bypassed live lease'))
    with pytest.raises(commands.BackupCommandError):commands.create_selected(path)


def test_stopped_create_loads_no_runtime_credentials_and_honors_late_lease(selected,monkeypatch):
    path,settings=selected;calls=[]
    monkeypatch.setattr(commands,'receiver_busy',lambda data:False)
    monkeypatch.setattr(runtime,'config',lambda *a:pytest.fail('Stopped backup loaded runtime credentials'))
    monkeypatch.setattr(commands,'create_from_settings',lambda selected:calls.append(selected) or receipt())
    assert commands.create_selected(path)==receipt() and calls[0]['data_path']==settings['data_path']
    def busy(_):raise RuntimeError('Receiver acquired lease after check')
    monkeypatch.setattr(commands,'create_from_settings',busy)
    with pytest.raises(RuntimeError):commands.create_selected(path)


def test_missing_source_is_not_created_by_receiver_lease_probe(selected,monkeypatch,tmp_path):
    path,settings=selected;settings['data_path']=str(tmp_path/'absent');recovery.write_json(path,settings)
    monkeypatch.setattr(commands,'receiver_busy',lambda *a:pytest.fail('Missing library was probed/created'))
    with pytest.raises(commands.BackupCommandError):commands.create_selected(path)
    assert not (tmp_path/'absent').exists()


def test_worker_preflights_storage_before_key_access(selected,monkeypatch):
    _,settings=selected
    def missing():raise recovery.RecoveryError('Missing disk')
    monkeypatch.setattr(commands,'policy_for',lambda *a:SimpleNamespace(check=missing))
    monkeypatch.setattr(commands.snapshot,'capture_stopped',lambda *a,**k:pytest.fail('Key access before disk check'))
    with pytest.raises(recovery.RecoveryError):commands.create_from_settings(settings)


def test_stopped_worker_uses_explicit_paths_and_preserves_retention_options(selected,monkeypatch):
    _,settings=selected;seen=[]
    policy=SimpleNamespace(check=lambda:None)
    monkeypatch.setattr(commands,'policy_for',lambda *a:policy)
    @contextmanager
    def capture(data,config,**options):
        seen.append((data,config,options));yield 'pinned'
    monkeypatch.setattr(commands.snapshot,'capture_stopped',capture)
    monkeypatch.setattr(recovery,'create',lambda *a,**k:seen.append((a,k)) or receipt())
    assert commands.create_from_settings(settings)==receipt()
    assert seen[0][:2]==(settings['data_path'],settings['config_path'])
    assert seen[1][1]['active_run'] is True and seen[1][1]['prune'] is True
    assert seen[1][1]['receipt_directory']==settings['receipt_directory']


def test_verifier_is_exact_argv_stdin_sanitized_env_and_rejects_extra_output(tmp_path,monkeypatch):
    script=tmp_path/'reviewed-verifier';script.write_text('#!/bin/sh\nexit 0\n');script.chmod(0o700)
    monkeypatch.setenv('OPENAI_API_KEY','synthetic-cloud-secret');monkeypatch.setenv('BASH_ENV','untrusted')
    seen=[]
    def command(argv,**options):
        seen.append((argv,options));return SimpleNamespace(returncode=0,stdout=b'a'*64+b'\n')
    monkeypatch.setattr(commands.subprocess,'run',command)
    verify=commands.verifier_callback(script)
    assert verify(b'encrypted capsule')=='a'*64
    argv,options=seen[0]
    assert argv==[str(script)] and options['input']==b'encrypted capsule' and 'shell' not in options
    assert 'OPENAI_API_KEY' not in options['env'] and 'BASH_ENV' not in options['env']
    monkeypatch.setattr(commands.subprocess,'run',lambda *a,**k:SimpleNamespace(returncode=0,stdout=b'private diagnostic '+b'a'*64))
    with pytest.raises(commands.BackupCommandError):verify(b'encrypted')
    script.write_text('#!/bin/sh\nexit 1\n')
    with pytest.raises(commands.BackupCommandError,match='changed'):verify(b'encrypted')


def test_schedule_pins_receipt_sink_and_requires_explicit_reconfiguration(selected,tmp_path):
    path,settings=selected;sink=tmp_path/'sink';sink.write_text('#!/bin/sh\nexit 0\n');sink.chmod(0o700)
    commands.run(parse(['schedule','--settings',str(path),'--receipt-sink',str(sink)]),settings['config_path'],settings['data_path'])
    configured=commands.read_settings(path)
    assert configured['receipt_sink']==str(sink) and configured['receipt_sink_sha256']==recovery.sha(sink)
    sink.write_text('#!/bin/sh\nexit 1\n')
    with pytest.raises(commands.BackupCommandError,match='Receipt sink changed'):
        commands.read_settings(path)
    commands.run(parse(['schedule','--settings',str(path),'--receipt-sink',str(sink)]),settings['config_path'],settings['data_path'])
    assert commands.read_settings(path)['receipt_sink_sha256']==recovery.sha(sink)
    commands.run(parse(['schedule','--settings',str(path),'--no-receipt-sink']),settings['config_path'],settings['data_path'])
    assert not commands.read_settings(path).get('receipt_sink')


def test_worker_wires_independent_receipt_ack_as_a_publication_gate(selected,tmp_path,monkeypatch):
    from freebee import recovery_receipts
    _,settings=selected;sink=tmp_path/'sink';sink.write_text('#!/bin/sh\nexit 0\n');sink.chmod(0o700)
    settings.update(receipt_sink=str(sink),receipt_sink_sha256=recovery.sha(sink))
    policy=SimpleNamespace(check=lambda:None);seen=[]
    monkeypatch.setattr(commands,'policy_for',lambda _:policy)
    @contextmanager
    def capture(*a,**k):yield 'pinned'
    monkeypatch.setattr(commands.snapshot,'capture_stopped',capture)
    def callback(path,digest,env):
        seen.append((path,digest,env));return lambda _:False
    monkeypatch.setattr(recovery_receipts,'callback',callback)
    def create(*a,**k):
        recovery.require(k['receipt_sink'](receipt()),'Independent receipt verification failed')
        pytest.fail('Failed independent copy must not publish/prune')
    monkeypatch.setattr(recovery,'create',create)
    with pytest.raises(recovery.RecoveryError,match='Independent receipt'):
        commands.create_from_settings(settings)
    assert seen[0][:2]==(str(sink),recovery.sha(sink))
    assert set(seen[0][2])==set(commands.safe_environment())


def test_schedule_is_explicit_and_install_refuses_unrelated_launchagent(selected,tmp_path,monkeypatch):
    path,settings=selected;foreign=tmp_path/'foreign.plist';foreign.write_bytes(plistlib.dumps({'Label':'unrelated.job'}))
    monkeypatch.setattr(commands.subprocess,'run',lambda *a,**k:pytest.fail('Schedule touched a service'))
    result=commands.run(parse(['schedule','--settings',str(path),'--enabled']),settings['config_path'],settings['data_path'])
    assert result['enabled'] and not result['scheduler_installed']
    before=foreign.read_bytes()
    with pytest.raises(commands.BackupCommandError,match='unrelated'):
        commands.run(parse(['schedule','--settings',str(path),'--enabled','--install',str(foreign)]),settings['config_path'],settings['data_path'])
    assert foreign.read_bytes()==before


def test_install_binds_own_job_absolute_source_paths_and_module_interpreter(selected,tmp_path,monkeypatch):
    path,settings=selected;target=tmp_path/'bee.plist';calls=[]
    def launch(argv,**options):calls.append(argv);return SimpleNamespace(returncode=1 if argv[1]=='print' else 0)
    monkeypatch.setattr(commands.subprocess,'run',launch)
    result=commands.install_schedule(target,path,commands.adjacent_state(path),settings)
    assert result['scheduler_installed']
    value=plistlib.loads(target.read_bytes());argv=value['ProgramArguments']
    assert Path(argv[0]).is_absolute() and argv[1:3]==['-m','freebee.cli']
    assert argv[argv.index('--config')+1]==settings['config_path']
    assert argv[argv.index('--data-dir')+1]==settings['data_path']
    assert value['StartInterval']==60 and value['StartCalendarInterval']=={'Hour':3,'Minute':0}
    assert Path(value['EnvironmentVariables']['PYTHONPATH']).is_absolute()
    assert calls[1]==['/bin/launchctl','bootstrap','gui/'+str(os.getuid()),str(target)]
    assert target.stat().st_mode&0o777==0o600


def test_status_and_run_due_do_not_load_active_credentials(selected,monkeypatch):
    path,settings=selected;state=commands.adjacent_state(path)
    monkeypatch.setattr(runtime,'config',lambda *a,**k:pytest.fail('Status loaded active credentials'))
    assert commands.run(parse(['status','--settings',str(path)]),None,None)['enabled']
    called=[]
    monkeypatch.setattr(commands.backup_schedule,'run_due',lambda p,s,callback:called.append((p,s)) or {'due':False})
    assert commands.run(parse(['run-due','--settings',str(path),'--state',str(state)]),None,None)=={'due':False}
    assert called==[(path,state)]


@pytest.fixture
def coordinator_app(selected,tmp_path):
    _,settings=selected
    return SimpleNamespace(vault=Vault(tmp_path/'vault',bytes(range(32))),data=Path(settings['data_path']),
              config={'_config_path':settings['config_path'],'_data_path':settings['data_path']})


def test_coordinator_one_worker_source_gate_and_close_waits(selected,coordinator_app):
    path,settings=selected;entered=threading.Event();release=threading.Event();closed=threading.Event();calls=[]
    def work(selected):calls.append(1);entered.set();assert release.wait(3);return receipt()
    manager=BackupCoordinator(coordinator_app,work=work)
    assert manager.executor is None
    accepted=manager.route('POST','/freebee/api/backup/create',{'settings':str(path)})
    assert accepted.status==202;identity=json.loads(accepted.body)['id'];assert entered.wait(3)
    assert manager.route('POST','/freebee/api/backup/create',{'settings':str(path)}).status==409
    assert manager.route('POST','/freebee/api/backup/create',{'settings':str(path)},listener='ingress').status==403
    closer=threading.Thread(target=lambda:(manager.close(),closed.set()));closer.start()
    assert not closed.wait(.03)
    release.set();closer.join(3);assert closed.is_set() and calls==[1]
    job=json.loads(manager.route('GET','/freebee/api/backup/jobs/'+identity).body)
    assert job['status']=='verified' and job['receipt']['verified']
    assert manager.route('POST','/freebee/api/backup/create',{'settings':str(path)}).status==503


def test_coordinator_rejects_source_mismatch_before_any_dispatch(selected,coordinator_app,tmp_path):
    path,settings=selected;settings['data_path']=str(tmp_path/'different');recovery.write_json(path,settings)
    manager=BackupCoordinator(coordinator_app,work=lambda _:pytest.fail('Mismatched library dispatched'))
    try:
        assert manager.route('POST','/freebee/api/backup/create',{'settings':str(path)}).status==400
        assert manager.executor is None
    finally:manager.close()


def test_restart_interrupts_jobs_without_dispatch_and_warning_is_content_free(coordinator_app):
    identity='a'*32
    coordinator_app.vault.write_json('backup-status',{'created_at':'2026-01-01T00:00:00+00:00',
             'jobs':{identity:{'id':identity,'status':'running','created_at':'2026-01-01T00:00:00+00:00'}}})
    manager=BackupCoordinator(coordinator_app,work=lambda _:pytest.fail('Restart resumed old authority'))
    try:
        status=manager.public_status();assert status['warning'] and status['last_result']=='interrupted'
        assert manager.executor is None and not status['running']
        assert json.loads(manager.route('GET','/freebee/api/backup/jobs/'+identity).body)['status']=='interrupted'
        assert 'config_path' not in json.dumps(status) and str(coordinator_app.data) not in json.dumps(status)
    finally:manager.close()


def test_failed_job_redacts_errors_and_does_not_change_capture(selected,coordinator_app):
    path,_=selected
    def fail(_):raise RuntimeError('synthetic private path and key must not be returned')
    manager=BackupCoordinator(coordinator_app,work=fail)
    accepted=manager.route('POST','/freebee/api/backup/create',{'settings':str(path)})
    identity=json.loads(accepted.body)['id'];manager.close()
    job=json.loads(manager.route('GET','/freebee/api/backup/jobs/'+identity).body)
    assert job['status']=='deferred' and job['error']=='backup_deferred'
    assert 'private path' not in json.dumps(job)


def test_existing_router_rejects_remote_and_nonowner_backup_routes(tmp_path):
    from freebee.server import App
    from test_composition import FakeEngine,cfg,headers
    async def run():
        config=dict(cfg(),private_origin='https://bee.example.test',ingress_port=8741,collector_token='synthetic-collector')
        app=App(config,tmp_path,engine_factory=FakeEngine)
        for path in ('/freebee/api/backup/create','/freebee/api/backup/status','/freebee/api/backup/jobs/'+'a'*32):
            method='POST' if path.endswith('/create') else 'GET'
            assert app.route(method,path,headers(False),b'{}').status==401
            assert app.route(method,path,headers(False,authorization='Bearer synthetic-collector'),b'{}').status==401
            remote=headers(host='bee.example.test',origin='https://bee.example.test')
            assert app.route(method,path,remote,b'{}',listener='ingress').status==403
    asyncio.run(run())


def test_custom_state_path_is_persisted_and_scheduler_mismatch_refused(selected,tmp_path):
    path,settings=selected;state=tmp_path/'selected-status.json'
    commands.run(parse(['schedule','--settings',str(path),'--state',str(state),'--enabled']),settings['config_path'],settings['data_path'])
    assert commands.read_settings(path)['state_path']==str(state)
    assert commands.record_result(path,receipt(),result='verified')
    assert state.exists() and not commands.adjacent_state(path).exists()
    assert commands.run(parse(['status','--settings',str(path)]),None,None)['last_result']=='verified'
    with pytest.raises(commands.BackupCommandError,match='state differs'):
        commands.run(parse(['run-due','--settings',str(path),'--state',str(tmp_path/'wrong.json')]),None,None)



def test_job_receipt_never_exposes_unknown_details_or_unbounded_prune_list(selected,coordinator_app):
    path,_=selected;value=receipt()
    value['details']['private_path']='/synthetic/private';value['unexpected']='synthetic-secret'
    value['pruned']=['synthetic']*10000
    manager=BackupCoordinator(coordinator_app,work=lambda _:value)
    accepted=manager.route('POST','/freebee/api/backup/create',{'settings':str(path)})
    identity=json.loads(accepted.body)['id'];manager.close()
    result=manager.route('GET','/freebee/api/backup/jobs/'+identity).body
    assert len(result)<2000 and b'private_path' not in result and b'synthetic-secret' not in result
    assert json.loads(result)['receipt']['pruned_count']==10000
