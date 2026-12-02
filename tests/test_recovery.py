"""Synthetic encrypted recovery; no live keys, captures, services or external disk."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from freebee import recovery, backup_schedule as schedules
from freebee.snapshot import capture_live, capture_stopped, SnapshotDeferred
from freebee.vault import Vault, CorruptVault
from freebee.storage import Store
from freebee.library import Index
from freebee.lifecycle import ReceiverLease


@pytest.fixture
def crypto(tmp_path):
    if not shutil.which('age') or not shutil.which('age-keygen'): pytest.skip('age and age-keygen required')
    identities = []
    for n in range(3):
        path = tmp_path / f'identity-{n}.txt'
        result = subprocess.run(['age-keygen', '-o', str(path)], capture_output=True)
        assert result.returncode == 0
        path.chmod(0o600); identities.append(path)
    recipients = tmp_path / 'recipients.txt'
    recipients.write_bytes(b'\n'.join(subprocess.run(['age-keygen','-y',str(path)],capture_output=True,check=True).stdout.strip() for path in identities[:2]))
    return recipients, identities


@pytest.fixture
def app(tmp_path):
    data = tmp_path / 'source'; data.mkdir()
    vault = Vault(data / 'library/vault', key=bytes(range(32)))
    store = Store(data / 'library/recordings', vault)
    entry = {'id':'synthetic-source','kind':'summary','status':'recording','started_at':1,
             'durable_offset':3,'durable_finalized':False,
             'inference_permissions':{'synthetic':'permitted'}, 'device':'synthetic-device',
             'transcript':{'segments':[{'start':0,'end':1,'text':'Synthetic retained history'}]}}
    store.create(entry)
    vault.journal(entry['id']).append(0,[{'seq':1,'captured_at_ms':1,'data':base64.b64encode(b'abc').decode()}])
    index = Index(data/'library/search.sqlite3', vault); index.sync(store.get(entry['id']))
    index.propose(entry['id'],['Synthetic task'],[{'start':0,'text':'Synthetic task'}])
    config = data / 'app-config.json'; config.write_text(json.dumps({'port':8740,'inference':{'speech':{'backend':'openai'}}}))
    config_vault = Vault(data/'config-vault',key=b'X'*32)
    config_vault.write_json('runtime-auth',{'token':'synthetic-old-authority','collector_token':'synthetic-collector','browser_cookie':'synthetic-browser'})
    config_vault.write_json('inference-keys',{'speech':{'key':'synthetic-provider','base_url':'https://example.invalid'}})
    vault.write_json('shares',{'synthetic-grant':{'token_hash':'old'}})
    vault.write_json('integrations',{'operations':{'old':{}},'previews':{'old':{}},'contexts':{'context':{'synthetic':True}},'history':{'version':1,'snapshots':{},'references':{}}})
    vault.write_json('recall',{'version':1,'jobs':{'job':{'status':'queued'}},'answers':{'answer':{'text':'Synthetic answer'}},'quality_gates':{}})
    return SimpleNamespace(store=store,index=index,vault=vault,config_path=config,data=data/'library')


@pytest.fixture
def policy(tmp_path):
    volume = tmp_path/'disk'; volume.mkdir()
    return recovery.StoragePolicy(volume/'bee',volume,quota_bytes=128*1024**2,reserve_bytes=0,volume_check=lambda:None)


def backup(app, policy, crypto, **options):
    recipients, identities = crypto
    with capture_live(app, app.config_path, config_key=b'X'*32) as snapshot:
        return recovery.create(snapshot, policy.root, recipients, identities[0],
                               storage_policy=policy,recovery_identity=identities[1],receipt_directory=app.config_path.parent/'receipts',**options)


def payload(policy, receipt): return policy.root/'snapshots'/receipt['snapshot']/'payload.tar.age'


def test_live_capture_pins_old_objects_and_committed_journal_bound(app, policy, crypto):
    recipients, identities = crypto
    with capture_live(app, app.config_path, config_key=b'X'*32) as snapshot:
        app.vault.journal('synthetic-source').append(3,[{'seq':2,'captured_at_ms':2,'data':base64.b64encode(b'def').decode()}])
        app.store.update('synthetic-source',title='Changed after snapshot',durable_offset=6)
        receipt = recovery.create(snapshot,policy.root,recipients,identities[0],storage_policy=policy,recovery_identity=identities[1],receipt_directory=app.config_path.parent/'receipts')
    with recovery.verified_tree(payload(policy,receipt),identities[1],receipt['ciphertext_sha256']) as (tree, manifest, keys, details):
        vault = Vault(tree/'library/vault', keys['library'])
        assert vault.journal('synthetic-source').audio() == b'abc'
        assert vault.read_json('catalog')['entries']['synthetic-source']['durable_offset'] == 3
        assert manifest['mode'] == 'cooperative' and details['all_file_hashes_match']
    assert app.vault.journal('synthetic-source').audio() == b'abcdef'


def test_restore_cross_identity_sanitizes_authority_and_enrolls_new_paths(app, policy, crypto, tmp_path):
    receipt = backup(app,policy,crypto); out = tmp_path/'recovered'
    result = recovery.restore(payload(policy,receipt),crypto[1][1],receipt['ciphertext_sha256'],out)
    assert result['recovery_mode'] and not (out/'INCOMPLETE.json').exists()
    public = json.loads((out/'app-config.json').read_text()); assert public['recovery_mode'] and public['inference'] == {}
    library = Vault(out/'library/vault', bytes(range(32))); auth = Vault(out/'config-vault',b'X'*32)
    entry = library.read_json('catalog')['entries']['synthetic-source']
    assert entry['status'] == 'done' and entry['recovery_incomplete'] and entry['inference_permissions'] == {}
    assert 'device' not in entry and entry['transcript']['segments']
    assert library.read_json('shares') == {}
    integrations = library.read_json('integrations')
    assert integrations['contexts'] and integrations['history'] and not integrations['operations']
    recall = library.read_json('recall'); assert recall['answers'] == {} and recall['recovery_archive']['answers']
    assert auth.read_json('runtime-auth')['token'] != 'synthetic-old-authority' and auth.read_json('inference-keys') == {}
    calls = []
    enrolled = recovery.enroll(out,crypto[1][1],key_enroller=lambda path,key:calls.append((path,len(key))))
    assert enrolled == {'enrolled':True,'recovery_mode':True,'services_started':False}
    assert calls == [(str((out/'library/vault').resolve()),32),(str((out/'config-vault').resolve()),32)]
    with pytest.raises(recovery.RecoveryError): recovery.restore(payload(policy,receipt),crypto[1][1],receipt['ciphertext_sha256'],out)
    assert app.store.get('synthetic-source')['status'] == 'recording'
    for path in policy.root.rglob('*'):
        if path.is_file(): assert b'synthetic-old-authority' not in path.read_bytes() and bytes(range(32)) not in path.read_bytes()


def test_native_reader_registry_is_snapshotted_but_restored_without_authority(app,policy,crypto,tmp_path):
    from freebee.native_readers import NativeReaders,NativeReadDenied
    app.store.create({'id':'selected-recovery-source','kind':'summary','status':'done',
                      'started_at':2,'title':'Synthetic recovery selection','transcript':{'segments':[]}})
    readers=NativeReaders(app.vault,app.store,None,base_url='http://127.0.0.1:8740')
    preview=readers.preview({'recording_ids':['selected-recovery-source'],'fields':['title'],
                            'audio':False,'expires_in_seconds':3600,'label':'Recovery test phone'})
    created=readers.create({'preview_id':preview['preview_id'],'preview_digest':preview['preview_digest'],'reviewed':True})
    token=created['credential']['token']
    assert readers.catalog(readers.authenticate(token))['recordings'][0]['id']=='selected-recovery-source'
    receipt=backup(app,policy,crypto);out=tmp_path/'native-reader-restored'
    recovery.restore(payload(policy,receipt),crypto[1][1],receipt['ciphertext_sha256'],out)
    vault=Vault(out/'library/vault',bytes(range(32)))
    assert vault.read_json('native-readers')=={'version':1,'readers':{}}
    restored=NativeReaders(vault,Store(out/'library/recordings',vault),None,base_url='http://127.0.0.1:8740')
    with pytest.raises(NativeReadDenied):restored.authenticate(token)


def test_native_reviewer_registry_and_operation_receipts_do_not_restore_authority(app,policy,crypto,tmp_path):
    from freebee.native_review import NativeReviewers
    from freebee.native_readers import NativeReadDenied
    from types import SimpleNamespace
    app.store.create({'id':'reviewer-recovery-source','kind':'summary','status':'done',
                      'started_at':2,'title':'Synthetic reviewer recovery','transcript':{'segments':[]}})
    reviewers=NativeReviewers(app,base_url='http://127.0.0.1:8740')
    preview=reviewers.preview({'recording_ids':['reviewer-recovery-source'],'fields':['title','summary','transcript'],
        'audio':False,'expires_in_seconds':3600,'label':'Synthetic review device','capabilities':['history','corrections']})
    created=reviewers.create({'preview_id':preview['preview_id'],'preview_digest':preview['preview_digest'],'reviewed':True})
    token=created['credential']['token']
    assert reviewers.catalog(reviewers.authenticate(token))['recordings'][0]['id']=='reviewer-recovery-source'
    receipt=backup(app,policy,crypto);out=tmp_path/'native-reviewer-restored'
    recovery.restore(payload(policy,receipt),crypto[1][1],receipt['ciphertext_sha256'],out)
    vault=Vault(out/'library/vault',bytes(range(32)))
    assert vault.read_json('native-reviewers')=={'version':1,'reviewers':{},'operations':{}}
    restored=NativeReviewers(SimpleNamespace(vault=vault,store=Store(out/'library/recordings',vault)),base_url='http://127.0.0.1:8740')
    with pytest.raises(NativeReadDenied):restored.authenticate(token)


def test_wrong_identity_tamper_and_failed_backup_never_prune(app,policy,crypto,monkeypatch,tmp_path):
    receipt = backup(app,policy,crypto)
    with pytest.raises(recovery.RecoveryError):
        recovery.verify(payload(policy,receipt),crypto[1][2],receipt['ciphertext_sha256'])
    source = payload(policy,receipt); damaged = tmp_path/'damaged.age'; damaged.write_bytes(source.read_bytes()[:-5]+b'wrong')
    with pytest.raises(recovery.RecoveryError): recovery.verify(damaged,crypto[1][0],receipt['ciphertext_sha256'])
    with pytest.raises(recovery.RecoveryError): recovery.verify(damaged,crypto[1][0],recovery.sha(damaged))
    monkeypatch.setattr(schedules,'prune_verified',lambda *a,**k:pytest.fail('Failure attempted pruning'))
    with pytest.raises(recovery.RecoveryError): backup(app,policy,(crypto[0],[crypto[1][0],crypto[1][2]]),prune=True)
    assert json.loads((policy.root/'latest.json').read_text())['snapshot'] == receipt['snapshot']


def test_stopped_snapshot_requires_lease_and_does_not_recover_torn_raw(app):
    with ReceiverLease(app.data):
        with pytest.raises(RuntimeError): capture_stopped(app.data,app.config_path,injected_keys={'library':bytes(range(32)),'config':b'X'*32})
    journal = app.vault.journal('synthetic-source')
    with journal.path.open('ab') as out: out.write(b'torn')
    before = journal.path.read_bytes()
    with pytest.raises(CorruptVault): capture_stopped(app.data,app.config_path,injected_keys={'library':bytes(range(32)),'config':b'X'*32})
    assert journal.path.read_bytes() == before


def test_unknown_objects_and_missing_disk_defer_without_touching_source(app,policy,crypto):
    app.vault.write_json('unregistered',{'synthetic':True})
    with pytest.raises(SnapshotDeferred): capture_live(app,app.config_path,config_key=b'X'*32)
    app.vault.delete('unregistered')
    shutil.rmtree(policy.volume)
    with pytest.raises(recovery.RecoveryError): backup(app,policy,crypto)
    assert not policy.volume.exists() and app.store.get('synthetic-source')['status']=='recording'


def test_enrollment_verifies_all_journals_before_first_key(app,policy,crypto,tmp_path):
    receipt=backup(app,policy,crypto);out=tmp_path/'recovered'
    recovery.restore(payload(policy,receipt),crypto[1][0],receipt['ciphertext_sha256'],out)
    path=Vault(out/'library/vault',bytes(range(32))).path('audio/synthetic-source')
    raw=bytearray(path.read_bytes());raw[-1]^=1;path.write_bytes(raw)
    with pytest.raises(recovery.RecoveryError): recovery.enroll(out,crypto[1][0],key_enroller=lambda *a:pytest.fail('Invalid recovery enrolled key'))


def test_interrupted_restore_is_private_and_cannot_enroll(app,policy,crypto,tmp_path,monkeypatch):
    receipt=backup(app,policy,crypto);out=tmp_path/'recovered'
    monkeypatch.setattr(recovery.shutil,'move',lambda *a:(_ for _ in ()).throw(OSError('Synthetic interrupted restore')))
    with pytest.raises(OSError): recovery.restore(payload(policy,receipt),crypto[1][0],receipt['ciphertext_sha256'],out)
    assert (out/'INCOMPLETE.json').exists() and out.stat().st_mode&0o777==0o700
    with pytest.raises(recovery.RecoveryError): recovery.enroll(out,crypto[1][0],key_enroller=lambda *a:pytest.fail('Incomplete restore enrolled'))


def test_capacity_limits_fail_without_deletion(app,policy,crypto):
    receipt=backup(app,policy,crypto)
    policy.quota_bytes=1
    with pytest.raises(recovery.RecoveryError): backup(app,policy,crypto,prune=True)
    assert payload(policy,receipt).exists()


def test_retention_union_keeps_daily_weekly_monthly_latest_pins_active():
    end=datetime(2026,11,4,12,tzinfo=timezone.utc)
    rows=[{'snapshot':str(i),'created_at':(end-timedelta(days=i)).isoformat()} for i in range(500)]
    keep=schedules.keep_snapshots(rows,pins=['499'],active=['498'])
    assert {str(i) for i in range(14)}<=keep
    assert {'0','499','498'}<=keep and len(keep)<45
    assert '100' not in keep
    for month in range(12):
        expected={i for i in range(500) if (end-timedelta(days=i)).strftime('%Y-%m') == (end.replace(day=1)-timedelta(days=month*30)).strftime('%Y-%m')}
        if expected: assert str(min(expected)) in keep


def test_schedule_dst_hourly_retry_warning_and_failed_callback(tmp_path):
    settings=dict(schedules.DEFAULTS,enabled=True,enabled_at='2026-11-01T00:00:00+00:00')
    state={'enabled_at':settings['enabled_at'],'last_attempt':'2026-11-01T10:00:00+00:00','last_result':'deferred'}
    assert not schedules.status(settings,state,at=datetime(2026,11,1,10,30,tzinfo=timezone.utc))['due']
    assert schedules.status(settings,state,at=datetime(2026,11,1,11,tzinfo=timezone.utc))['due']
    assert schedules.status(settings,state,at=datetime(2026,11,2,9,tzinfo=timezone.utc))['warning']
    settings_path=tmp_path/'schedule.json';state_path=tmp_path/'state.json'
    recovery.write_json(settings_path,settings);recovery.write_json(state_path,state)
    called=[]
    def fail(settings):called.append(1);raise SnapshotDeferred('Missing disk')
    value=schedules.run_due(settings_path,state_path,fail,at=datetime(2026,11,1,11,tzinfo=timezone.utc))
    assert value['last_result']=='deferred' and value['last_success'] is None and called==[1]
    schedules.run_due(settings_path,state_path,fail,at=datetime(2026,11,1,11,30,tzinfo=timezone.utc))
    assert called==[1]


def test_failed_manifest_publication_does_not_advance_latest(app,policy,crypto,monkeypatch):
    before=backup(app,policy,crypto)
    write=recovery.write_json
    def interrupted(path,value):
        if Path(path).name=='receipt.json':raise OSError('Synthetic interrupted receipt')
        return write(path,value)
    monkeypatch.setattr(recovery,'write_json',interrupted)
    with pytest.raises(OSError): backup(app,policy,crypto,prune=True)
    assert json.loads((policy.root/'latest.json').read_text())['snapshot']==before['snapshot']
    assert payload(policy,before).exists()


def test_prune_protects_active_run_pins_latest_and_foreign_files(policy):
    with policy.locked():
        end=datetime(2026,11,4,12,tzinfo=timezone.utc);rows=[]
        receipts=policy.volume.parent/'receipts';receipts.mkdir()
        for days in range(500):
            stamp=end-timedelta(days=days);identity=stamp.strftime('%Y%m%dT%H%M%S-')+f'{days:08x}'
            path=policy.root/'snapshots'/identity;path.mkdir()
            (path/'payload.tar.age').write_bytes(b'age-encryption.org/v1\nsynthetic encrypted placeholder')
            row={'format':recovery.FORMAT,'snapshot':identity,'created_at':stamp.isoformat(),'verified':True,
                 'independent_keys_verified':True,'ciphertext_sha256':recovery.sha(path/'payload.tar.age')}
            recovery.write_json(path/'receipt.json',row);recovery.write_json(receipts/(identity+'.json'),row);rows.append(row)
        latest=rows[0]['snapshot'];pin=rows[-1]['snapshot']
        recovery.write_json(policy.root/'latest.json',{'snapshot':latest})
        recovery.write_json(policy.root/'pins.json',{'snapshots':[pin]})
        foreign=policy.root/'snapshots'/'foreign';foreign.mkdir();(foreign/'precious').write_bytes(b'untouched')
        recovery.write_json(policy.root/'active-run.json',{'active':True})
        assert schedules.prune_verified(policy.root,latest,receipt_directory=receipts)==[]
        recovery.write_json(policy.root/'active-run.json',{'active':False})
        removed=schedules.prune_verified(policy.root,latest,receipt_directory=receipts)
        assert len(removed)>400 and latest not in removed and pin not in removed
        assert (foreign/'precious').read_bytes()==b'untouched'


def test_locked_or_wrong_injected_key_and_legacy_plaintext_config_are_refused(app):
    with pytest.raises(CorruptVault): capture_live(app,app.config_path,config_key=b'Y'*32)
    app.config_path.write_text(json.dumps({'token':'synthetic-legacy-key'}))
    with pytest.raises(SnapshotDeferred): capture_live(app,app.config_path,config_key=b'X'*32)


def test_v1_payload_remains_verifiable(app,policy,crypto,tmp_path):
    import io,tarfile
    receipt=backup(app,policy,crypto)
    decoded=recovery.age_bytes(['-d','-i',crypto[1][0]],payload(policy,receipt).read_bytes())
    output=io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(decoded),mode='r:*') as original,tarfile.open(fileobj=output,mode='w') as converted:
        for member in original:
            data=original.extractfile(member).read()
            if member.name=='manifest.json':
                value=json.loads(data);value['format']='bee-vault-backup-v1';value.pop('objects');data=json.dumps(value).encode()
            recovery._tar_bytes(converted,member.name,data)
    legacy=tmp_path/'v1.age';legacy.write_bytes(recovery.age_bytes(['-e','-R',crypto[0]],output.getvalue()))
    result=recovery.verify(legacy,crypto[1][1],recovery.sha(legacy))
    assert result['format']=='bee-vault-backup-v1' and result['all_file_hashes_match']


def test_scheduler_recovers_success_and_does_not_repeat_same_day(tmp_path):
    settings=dict(schedules.DEFAULTS,enabled=True,enabled_at='2026-11-01T00:00:00+00:00')
    path=tmp_path/'settings.json';state=tmp_path/'state.json';recovery.write_json(path,settings)
    calls=[]
    def complete(_):calls.append(1);return {'verified':True,'independent_keys_verified':True,'snapshot':'synthetic'}
    first=schedules.run_due(path,state,complete,at=datetime(2026,11,1,11,tzinfo=timezone.utc))
    assert first['last_result']=='verified' and not first['due']
    schedules.run_due(path,state,complete,at=datetime(2026,11,1,23,tzinfo=timezone.utc))
    assert calls==[1]
    import plistlib
    job=plistlib.loads(schedules.launchd_job(['/usr/bin/python3','-m','freebee.cli','backup','run-due']))
    assert job['StartInterval']==60 and job['StartCalendarInterval']=={'Hour':3,'Minute':0} and job['Umask']==0o077


def test_same_identity_copy_is_not_independent(app,policy,crypto,tmp_path):
    copied=tmp_path/'copied-identity';copied.write_bytes(crypto[1][0].read_bytes()+b'\n# Different comments do not make a new recovery identity\n')
    with pytest.raises(recovery.RecoveryError,match='independent'):
        backup(app,policy,(crypto[0],[crypto[1][0],copied]))
    assert not (policy.root/'latest.json').exists()


def test_independent_receipt_failure_prevents_latest_and_pruning(app,policy,crypto):
    receipt=backup(app,policy,crypto)
    retained=app.config_path.parent/'receipts'/(receipt['snapshot']+'.json')
    assert json.loads(retained.read_text())['ciphertext_sha256']==receipt['ciphertext_sha256']
    with pytest.raises(recovery.RecoveryError,match='receipt'):
        backup(app,policy,crypto,receipt_sink=lambda receipt:False,prune=True)
    assert json.loads((policy.root/'latest.json').read_text())['snapshot']==receipt['snapshot']


def test_concurrent_config_commit_defers_even_with_distinct_vault_locks(app,monkeypatch):
    from freebee import snapshot as snapshots
    pin=snapshots._pin;changed=[]
    def race(path,**fields):
        result=pin(path,**fields)
        if str(path)==str(app.config_path) and not changed:
            changed.append(1)
            Vault(app.config_path.parent/'config-vault',b'X'*32).write_json('runtime-auth',{'token':'synthetic-updated'})
        return result
    monkeypatch.setattr(snapshots,'_pin',race)
    with pytest.raises(SnapshotDeferred,match='Configuration changed'):
        snapshots.capture_live(app,app.config_path,config_key=b'X'*32)


def test_schedule_persists_independent_script_receipts_and_active_run(tmp_path):
    value=schedules.schedule(tmp_path/'settings.json',enabled=True,destination='/selected/bee',
             recipients='/selected/recipients',identity='/selected/identity',independent_verifier='/selected/reviewed-verifier',
             volume='/selected',volume_uuid='synthetic-volume',config_path='/source/config.json',data_path='/source/library',
             receipt_directory='/independent/receipts',active_run=True,pins=['20261104T030000-00000001'])
    assert value['active_run'] and value['receipt_directory']=='/independent/receipts'
    assert value['independent_verifier']=='/selected/reviewed-verifier' and not value['scheduler_installed']
    with pytest.raises(recovery.RecoveryError):
        schedules.schedule(tmp_path/'other.json',recovery_identity='/identity',independent_verifier='/verifier')


def test_restored_backup_jobs_are_inert(app,policy,crypto,tmp_path):
    app.vault.write_json('backup-status',{'jobs':{'old':{'status':'running'}},'last_result':'running'})
    receipt=backup(app,policy,crypto);output=tmp_path/'recovered'
    recovery.restore(payload(policy,receipt),crypto[1][0],receipt['ciphertext_sha256'],output)
    result=Vault(output/'library/vault',bytes(range(32))).read_json('backup-status')
    assert result['jobs']=={} and result['recovery_mode'] and result['last_result']=='restored'
    assert result['recovery_archive']['jobs']['old']['status']=='running'


@pytest.mark.parametrize('missing', ['audio/synthetic-source', 'runtime-auth'])
def test_missing_whole_object_prevents_any_key_enrollment(app,policy,crypto,tmp_path,missing):
    receipt=backup(app,policy,crypto);out=tmp_path/'recovered'
    recovery.restore(payload(policy,receipt),crypto[1][0],receipt['ciphertext_sha256'],out)
    root,key=(out/'library/vault',bytes(range(32))) if missing.startswith('audio/') else (out/'config-vault',b'X'*32)
    Vault(root,key).path(missing).unlink()
    with pytest.raises(recovery.RecoveryError,match='missing or changed'):
        recovery.enroll(out,crypto[1][0],key_enroller=lambda *a:pytest.fail('Incomplete recovery enrolled a key'))



def test_recovery_vault_symlink_cannot_enroll_original_path(app,policy,crypto,tmp_path):
    receipt=backup(app,policy,crypto);out=tmp_path/'recovered'
    recovery.restore(payload(policy,receipt),crypto[1][0],receipt['ciphertext_sha256'],out)
    shutil.rmtree(out/'library/vault');(out/'library/vault').symlink_to(app.data/'vault')
    with pytest.raises(SnapshotDeferred,match='symlink'):
        recovery.enroll(out,crypto[1][0],key_enroller=lambda *a:pytest.fail('Symlink enrolled original path'))



def test_shared_quota_counts_sibling_data_without_mutating_it(tmp_path):
    volume=tmp_path/'disk';namespace=volume/'shared';namespace.mkdir(parents=True)
    sibling=namespace/'other-backup';sibling.write_bytes(b'precious'*100)
    policy=recovery.StoragePolicy(namespace/'bee',volume,quota_root=namespace,quota_bytes=100,reserve_bytes=0,volume_check=lambda:None)
    with pytest.raises(recovery.RecoveryError,match='capacity'): policy.check()
    assert sibling.read_bytes()==b'precious'*100 and not policy.root.exists()
