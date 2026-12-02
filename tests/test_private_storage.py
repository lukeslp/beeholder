import asyncio
import base64
import json
import os
import struct
from pathlib import Path
import pytest
from freebee.vault import Vault,CorruptVault
from freebee.storage import Store,migrate_legacy,legacy_inventory
from freebee.library import Index
from freebee.sharing import Shares,ShareDenied
from freebee.server import App
from freebee.upstream import entries
from freebee.runtime import config
from test_composition import FakeEngine,cfg,headers

KEY=bytes(range(32))
SECRET='Synthetic private orchard sentinel'


def frame(raw=b'synthetic audio',seq=1):
    return {'seq':seq,'captured_at_ms':100,'data':base64.b64encode(raw).decode()}


def saved(vault,id='one'):
    store=Store('unused',vault);store.load()
    if not store.get(id):
        e=entries.new_entry(id,None,started_at=1)
        e.update(status='done',title='Garden',summary=SECRET,duration_s=10,
            transcript={'segments':[{'start':0,'end':5,'text':SECRET},{'start':5,'end':10,'text':'Another line'}]})
        store.create(e);vault.journal(id).append(0,[frame()],True)
    return store


def selection(shares,ids=['one'],**extra):
    data={'recording_ids':ids,'fields':['title','transcript'],'max_characters':8000,**extra}
    preview=shares.preview(data['recording_ids'],data['fields'],data['max_characters'],data.get('segment_indexes'))
    return dict(data,preview_digest=preview['preview_digest'],reviewed=True)


def test_aead_authentication_context_and_no_plaintext_key(tmp_path):
    vault=Vault(tmp_path,KEY);vault.write('note',SECRET.encode())
    raw=vault.path('note').read_bytes()
    assert SECRET.encode() not in raw and KEY not in raw
    with pytest.raises(CorruptVault):vault.unseal('different',raw)
    altered=bytearray(raw);altered[-1]^=1;vault.path('note').write_bytes(altered)
    with pytest.raises(CorruptVault):vault.read('note')
    before={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(CorruptVault):Vault(tmp_path,b'X'*32)
    assert before=={p.name:p.read_bytes() for p in tmp_path.iterdir()}


def test_audio_torn_append_recovers_without_plaintext(tmp_path):
    vault=Vault(tmp_path,KEY);j=vault.journal('one')
    assert j.append(0,[frame(SECRET.encode())])
    offset=j.next_offset
    assert not j.append(0,[frame(SECRET.encode())])
    with pytest.raises(ValueError):j.append(0,[frame(b'conflict')])
    with j.path.open('ab') as f:f.write(struct.pack('>I',100)+b'partial')
    restarted=Vault(tmp_path,KEY).journal('one')
    assert restarted.next_offset==offset and restarted.audio()==SECRET.encode()
    assert SECRET.encode() not in restarted.path.read_bytes()
    assert restarted.append(offset,[],True)
    assert not restarted.append(offset,[],True)
    with pytest.raises(ValueError):restarted.append(offset,[frame(b'after end')])


def test_audio_authenticated_complete_record_tamper_is_not_tail_recovery(tmp_path):
    vault=Vault(tmp_path,KEY);j=vault.journal('one');j.append(0,[frame()])
    raw=bytearray(j.path.read_bytes());raw[-1]^=1;j.path.write_bytes(raw)
    with pytest.raises(CorruptVault):Vault(tmp_path,KEY).journal('one')


def test_acknowledged_missing_audio_fails_closed(tmp_path):
    vault=Vault(tmp_path,KEY);store=saved(vault)
    store.update('one',durable_offset=vault.journal('one').next_offset)
    vault.path('audio/one').write_bytes(b'')
    with pytest.raises(CorruptVault):Store('unused',Vault(tmp_path,KEY)).load()


def test_index_entries_tasks_restart_encrypted_and_delete(tmp_path):
    vault=Vault(tmp_path/'vault',KEY);store=saved(vault)
    index=Index(tmp_path/'search.sqlite3',vault);index.sync(store.get('one'))
    index.propose('one',[SECRET],[{'text':SECRET,'start':2}]);task=index.tasks()[0]
    index.review(task['id'],SECRET,True)
    assert not (tmp_path/'search.sqlite3').exists()
    for path in tmp_path.rglob('*'):
        if path.is_file():assert SECRET.encode() not in path.read_bytes()
    v2=Vault(tmp_path/'vault',KEY);s2=Store('unused',v2);s2.load();i2=Index(tmp_path/'search.sqlite3',v2)
    assert s2.get('one')['summary']==SECRET and i2.search('orchard') and i2.tasks()[0]['approved']
    s2.delete('one');i2.sync({'id':'one','status':'deleted'})
    s3=Store('unused',Vault(tmp_path/'vault',KEY));s3.load()
    assert s3.is_deleted('one') and not s3.get('one')
    assert not Index(tmp_path/'search.sqlite3',v2).tasks()
    assert not vault.path('audio/one').exists()


def test_shared_preview_is_exact_and_partial_selection_never_includes_summary(tmp_path):
    vault=Vault(tmp_path,KEY);store=saved(vault);shares=Shares(vault,store)
    data=selection(shares,segment_indexes={'one':[1]})
    preview=shares.preview(data['recording_ids'],data['fields'],8000,data['segment_indexes'])
    assert preview['records'][0]['transcript']['segments'][0]['text']=='Another line'
    assert SECRET not in json.dumps(preview)
    created=shares.create(data);grant=shares.authenticate(created['credential']['token'])
    assert shares.records(grant)==preview['records']
    for invalid in ({'one':[2]},{'one':[0,0]},{'one':[-1]},{'one':[True]}):
        with pytest.raises(ValueError):shares.preview(['one'],['transcript'],segment_indexes=invalid)
    with pytest.raises(ValueError):shares.preview(['one'],['summary','transcript'],segment_indexes={'one':[0]})


def test_shares_default_closed_expire_revoke_and_revisions(tmp_path):
    vault=Vault(tmp_path,KEY);store=saved(vault);clock=[1000.0];shares=Shares(vault,store,lambda:clock[0])
    with pytest.raises(ShareDenied):shares.authenticate('owner-token-is-not-a-share')
    data=selection(shares);created=shares.create(dict(data,expires_in_seconds=60));token=created['credential']['token']
    first_id=created['share']['id']
    assert 'token' not in json.dumps(shares.list()) and shares.get(shares.authenticate(token),'one')
    clock[0]+=61
    with pytest.raises(ShareDenied):shares.authenticate(token)
    assert shares.grants[first_id]['snapshot']==[] and shares.grants[first_id]['revisions']=={}
    assert shares.grants[first_id]['recording_ids']==[]
    reloaded=Shares(vault,store,lambda:clock[0])
    assert reloaded.grants[first_id]['snapshot']==[] and reloaded.grants[first_id]['revisions']=={}
    created=shares.create(selection(shares));token=created['credential']['token']
    shares.revoke(created['share']['id'])
    with pytest.raises(ShareDenied):shares.authenticate(token)
    created=shares.create(selection(shares));token=created['credential']['token'];grant=shares.authenticate(token)
    store.update('one',summary='Corrected source',notify=True)
    assert shares.records(grant)==[]
    shares.source_changed('one')
    assert SECRET not in json.dumps(shares.grants)
    with pytest.raises(ShareDenied):shares.authenticate(token)


def test_preview_change_race_requires_re_review(tmp_path):
    vault=Vault(tmp_path,KEY);store=saved(vault);shares=Shares(vault,store)
    data=selection(shares);store.update('one',summary='Source changed')
    with pytest.raises(ValueError):shares.create(data)
    with pytest.raises(ValueError):shares.create(dict(selection(shares),reviewed=False))


def test_removing_other_record_does_not_expand_remaining_excerpt(tmp_path):
    vault=Vault(tmp_path,KEY);store=saved(vault);other=entries.new_entry('two',None,started_at=2)
    other.update(status='done',title='Second',summary='A long second summary')
    store.create(other);shares=Shares(vault,store)
    data=selection(shares,['one','two'],fields=['summary'],max_characters=len(SECRET)+5)
    grant=shares.authenticate(shares.create(data)['credential']['token'])
    before=shares.get(grant,'two')
    store.delete('one');shares.source_changed('one')
    assert shares.get(grant,'two')==before


def test_task_dismissal_is_durable_and_undo_restores_review(tmp_path):
    vault=Vault(tmp_path/'vault',KEY);index=Index(tmp_path/'search.sqlite3',vault)
    index.propose('one',['Water plants'],[]);task=index.tasks()[0]
    index.review(task['id'],'Water plants',True)
    index.dismiss(task['id'],True);assert not index.tasks(approved_only=True)
    restarted=Index(tmp_path/'search.sqlite3',Vault(tmp_path/'vault',KEY));assert not restarted.tasks()
    restarted.dismiss(task['id'],False)
    assert restarted.tasks()[0]['approved']==1


def test_runtime_auth_migration_preserves_values_without_plaintext(tmp_path):
    path=tmp_path/'config.json';path.write_text(json.dumps({'token':'synthetic-master-value','browser_cookie':'synthetic-cookie-value','port':8740}))
    result=config(path,KEY)
    assert result['token']=='synthetic-master-value'
    assert config(path,KEY)==result
    for p in tmp_path.rglob('*'):
        if p.is_file():assert b'synthetic-master-value' not in p.read_bytes() and b'synthetic-cookie-value' not in p.read_bytes()


def test_ingest_replay_final_restart_conflict_and_tombstone(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        body={'session':{'id':'one','started_at':1,'kind':'summary','parent':None},'offset':0,'frames':[frame(SECRET.encode())],'final':False}
        call=lambda b:app.route('POST','/freebee/api/ingest',headers(),json.dumps(b).encode())
        response=call(body);assert response.status==200
        size=json.loads(response.body)['next_offset'];assert size==len(SECRET.encode())
        assert call(body).status==200 and app.store.audio_bytes('one')==SECRET.encode()
        assert call(dict(body,frames=[frame(b'wrong')])).status==409
        final=dict(body,offset=size,frames=[],final=True)
        assert json.loads(call(final).body)['finalized']
        assert len(app.engine.finished)==1
        assert call(final).status==200 and len(app.engine.finished)==1
        restarted=App(cfg(),tmp_path,engine_factory=FakeEngine)
        assert restarted.store.audio_bytes('one')==SECRET.encode()
        restarted.store.delete('one')
        response=restarted.route('POST','/freebee/api/ingest',headers(),json.dumps(body).encode())
        assert json.loads(response.body)['deleted']
        await asyncio.sleep(0)
    asyncio.run(run())


def test_ingest_discard_unknown_session_is_durable(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        body={'session':{'id':'gone','started_at':1},'offset':123,'frames':[],'final':True,'discard':True}
        response=app.route('POST','/freebee/api/ingest',headers(),json.dumps(body).encode())
        assert response.status==200 and json.loads(response.body)['deleted']
        assert Store('unused',Vault(tmp_path/'vault',KEY)).load()==[]
        assert app.store.is_deleted('gone')
        await asyncio.sleep(0)
    asyncio.run(run())


def test_browser_ticket_one_use_and_no_master_login(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        ticket=json.loads(app.route('POST','/freebee/api/browser-session',headers(),b'{}').body)['ticket']
        body=json.dumps({'ticket':ticket}).encode()
        assert app.route('POST','/freebee/login',headers(False),body).status==200
        assert app.route('POST','/freebee/login',headers(False),body).status==401
        assert app.route('POST','/freebee/login',headers(False),json.dumps({'token':cfg()['token']}).encode()).status==401
    asyncio.run(run())


def test_owner_sharing_api_never_accepts_grant_as_owner_auth(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        entry=entries.new_entry('one',None,started_at=1);entry.update(status='done',title=SECRET)
        app.store.create(entry)
        data={'recording_ids':['one'],'fields':['title']}
        preview=json.loads(app.route('POST','/freebee/api/shares/preview',headers(),json.dumps(data).encode()).body)
        data.update(preview_digest=preview['preview_digest'],reviewed=True)
        created=json.loads(app.route('POST','/freebee/api/shares',headers(),json.dumps(data).encode()).body)
        token=created['credential']['token'];scoped=headers(False,authorization='Bearer '+token)
        assert app.route('GET','/api/entries',scoped,b'').status==401
        assert app.route('GET','/freebee/share/entries/one',scoped,b'').status==200
        assert app.route('GET','/freebee/share/entries/other',scoped,b'').status==403
        app.store.delete('one')
        assert app.route('GET','/freebee/share/entries/one',scoped,b'').status==403
        await asyncio.sleep(0)
    asyncio.run(run())


def test_retention_deletion_propagates_tombstone(tmp_path):
    vault=Vault(tmp_path,KEY);store=saved(vault);store.set_retention(days=1)
    assert store.expire(now=172800000)==['one']
    restarted=Store('unused',Vault(tmp_path,KEY));restarted.load();assert restarted.is_deleted('one')


def test_legacy_migration_verifies_large_original_and_restarts(tmp_path):
    data=tmp_path/'library';root=data/'recordings';root.mkdir(parents=True)
    raw=(b'original-audio-pattern'*20000)
    entry=entries.new_entry('one',None,started_at=1);entry.update(status='done',summary=SECRET)
    (root/'one.aac').write_bytes(raw);(root/'one.json').write_text(json.dumps(entry))
    index=Index(data/'search.sqlite3');index.sync(entry);index.propose('one',[SECRET],[]);index.db.close()
    vault=Vault(data/'vault',KEY)
    assert migrate_legacy(data,vault)=={'migrated':1,'remaining':0}
    store=Store(str(root),Vault(data/'vault',KEY));store.load()
    assert store.audio_bytes('one')==raw and store.get('one')['summary']==SECRET
    assert Index(data/'search.sqlite3',vault).tasks()[0]['text']==SECRET
    for path in data.rglob('*'):
        if path.is_file():assert SECRET.encode() not in path.read_bytes() and b'original-audio-pattern' not in path.read_bytes()


def test_failed_migration_keeps_originals_and_resumes(tmp_path,monkeypatch):
    root=tmp_path/'recordings';root.mkdir()
    raw=b'original intact';entry=entries.new_entry('one',None,started_at=1);entry['status']='done'
    (root/'one.aac').write_bytes(raw);(root/'one.json').write_text(json.dumps(entry))
    vault=Vault(tmp_path/'vault',KEY);write=vault.write_json
    def fail(name,value):
        if name=='catalog':raise OSError('synthetic interrupted migration')
        return write(name,value)
    monkeypatch.setattr(vault,'write_json',fail)
    with pytest.raises(OSError):migrate_legacy(tmp_path,vault)
    assert (root/'one.aac').read_bytes()==raw
    monkeypatch.setattr(vault,'write_json',write)
    assert migrate_legacy(tmp_path,vault)['migrated']==1
    assert vault.journal('one').audio()==raw


def test_unindexed_original_is_preserved_instead_of_silently_deleted(tmp_path):
    root=tmp_path/'recordings';root.mkdir();(root/'unknown.aac').write_bytes(b'original')
    vault=Vault(tmp_path/'vault',KEY)
    with pytest.raises(Exception):migrate_legacy(tmp_path,vault)
    assert (root/'unknown.aac').read_bytes()==b'original'


def test_retention_preview_is_exact_and_changed_source_rejected(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        entry=entries.new_entry('one',None,started_at=1);entry['status']='done';app.store.create(entry)
        app.store.set_retention(days=1)
        preview=json.loads(app.route('POST','/freebee/api/privacy/retention/preview',headers(),b'{}').body)
        assert preview['records']==1
        app.store.update('one',summary='Edited after preview')
        with pytest.raises(ValueError):app.route('POST','/freebee/api/privacy/retention/apply',headers(),json.dumps({'preview_digest':preview['preview_digest']}).encode())
        assert app.store.get('one')
        preview=json.loads(app.route('POST','/freebee/api/privacy/retention/preview',headers(),b'{}').body)
        response=app.route('POST','/freebee/api/privacy/retention/apply',headers(),json.dumps({'preview_digest':preview['preview_digest']}).encode())
        assert json.loads(response.body)['deleted']==['one']
        await asyncio.sleep(0)
    asyncio.run(run())


def test_empty_start_does_not_consume_first_audio_offset(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        body={'session':{'id':'one','started_at':1},'offset':0,'frames':[],'final':False}
        request=lambda b:app.route('POST','/freebee/api/ingest',headers(),json.dumps(b).encode())
        assert request(body).status==200
        assert request(dict(body,frames=[frame()])).status==200
        assert app.store.audio_bytes('one')==b'synthetic audio'
        await asyncio.sleep(0)
    asyncio.run(run())


def test_collector_credential_cannot_read_library_or_create_shares(tmp_path):
    async def run():
        configuration=dict(cfg(),collector_token='synthetic-collector-only-credential')
        app=App(configuration,tmp_path,engine_factory=FakeEngine)
        collector=headers(False,authorization='Bearer '+configuration['collector_token'])
        body={'session':{'id':'11111111-1111-4111-8111-111111111111','started_at':1},'offset':0,'frames':[frame()],'final':True}
        assert app.route('POST','/freebee/api/ingest',collector,json.dumps(body).encode()).status==200
        for method,path in [('GET','/api/entries'),('POST','/freebee/api/browser-session'),('POST','/freebee/api/shares')]:
            assert app.route(method,path,collector,b'{}').status==401
        assert app.route('POST','/freebee/api/ingest',headers(False),json.dumps(body).encode()).status==401
        await asyncio.sleep(0)
    asyncio.run(run())


def test_corrected_source_marks_tasks_and_drops_stale_summary_from_search(tmp_path):
    vault=Vault(tmp_path/'vault',KEY);store=saved(vault);index=Index(tmp_path/'index',vault)
    index.sync(store.get('one'));index.propose('one',['Water garden'],[])
    task=index.tasks()[0];index.review(task['id'],task['text'],True)
    entry=store.get('one');entry['transcript']={'segments':[{'start':0,'end':1,'text':'Corrected content'}]};entry['summary_stale']=True
    store.update('one',**{k:entry[k] for k in ('transcript','summary_stale')});index.sync(store.get('one'))
    assert not index.search('orchard') and index.search('Corrected')
    assert index.tasks()[0]['source_changed']
    index.review(task['id'],task['text'],True)
    assert not index.tasks()[0]['source_changed']


def test_failed_fsync_retry_reestablishes_durable_receipt(tmp_path,monkeypatch):
    import freebee.vault as module
    vault=Vault(tmp_path,KEY);journal=vault.journal('one');real=module.os.fsync;failed=[False]
    def once(fd):
        if not failed[0]:failed[0]=True;raise OSError('synthetic fsync interruption')
        return real(fd)
    monkeypatch.setattr(module.os,'fsync',once)
    with pytest.raises(OSError):journal.append(0,[frame()])
    assert journal.next_offset==len(b'synthetic audio')
    assert journal.append(0,[frame()]) is False
    assert Vault(tmp_path,KEY).journal('one').audio()==b'synthetic audio'


def test_old_batch_retry_ack_is_exact_after_later_batches(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        body={'session':{'id':'one','started_at':1},'offset':0,'frames':[frame(b'first')],'final':False}
        request=lambda b:json.loads(app.route('POST','/freebee/api/ingest',headers(),json.dumps(b).encode()).body)
        assert request(body)['next_offset']==5
        assert request(dict(body,offset=5,frames=[frame(b'second',2)],final=True))['next_offset']==11
        result=request(body)
        assert result['next_offset']==5 and not result['finalized']
        assert app.store.audio_bytes('one')==b'firstsecond'
        await asyncio.sleep(0)
    asyncio.run(run())


def test_restart_reconciles_catalog_delete_with_stale_index_and_shares(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        entry=entries.new_entry('one',None,started_at=1);entry.update(status='done',summary=SECRET)
        app.store.create(entry);app.index.propose('one',[SECRET],[])
        created=app.shares.create(selection(app.shares,fields=['summary']))
        # Simulate catalog commit followed by crash before derived-data notification.
        app.store.on_change=None;app.store.delete('one')
        restarted=App(cfg(),tmp_path,engine_factory=FakeEngine)
        assert not restarted.index.search('orchard') and not restarted.index.tasks()
        with pytest.raises(ShareDenied):restarted.shares.authenticate(created['credential']['token'])
        assert SECRET not in json.dumps(restarted.shares.grants)
        await asyncio.sleep(0)
    asyncio.run(run())


def test_complete_encrypted_audio_decodes_in_memory_with_real_aac_codec(tmp_path):
    import av,io,numpy as np
    from freebee.audio import complete_bytes,Speech
    output=io.BytesIO()
    with av.open(output,'w',format='adts') as container:
        stream=container.add_stream('aac',rate=16000);stream.layout='mono'
        tone=(0.2*np.sin(2*np.pi*440*np.arange(48000)/16000)).astype(np.float32)
        source=av.AudioFrame.from_ndarray(tone.reshape(1,-1),format='fltp',layout='mono');source.sample_rate=16000
        for packet in stream.encode(source):container.mux(packet)
        for packet in stream.encode(None):container.mux(packet)
    raw=output.getvalue();vault=Vault(tmp_path,KEY);vault.journal('one').append(0,[frame(raw)],True)
    clean,metrics=complete_bytes(vault.journal('one').audio());assert metrics['complete_frames']>0
    speech=Speech.__new__(Speech);counts=[]
    speech.pcm=lambda pcm,offset:counts.append(len(pcm)) or []
    speech.bytes(clean)
    assert 48000<=sum(counts)<=50048
    assert not list(tmp_path.glob('*.aac'))


def test_audio_only_expiry_survives_restart_and_retains_notes_search_tasks_shares(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        entry=entries.new_entry('one',None,started_at=1)
        entry.update(status='done',title='Garden',summary=SECRET,duration_s=10,
            transcript={'segments':[{'start':0,'end':5,'text':SECRET}]})
        app.store.create(entry);app.vault.journal('one').append(0,[frame()],True)
        app.store.update('one',durable_offset=len(b'synthetic audio'))
        app.index.propose('one',['Water garden'],[]);task=app.index.tasks()[0]
        app.index.review(task['id'],task['text'],True)
        token=app.shares.create(selection(app.shares))['credential']['token']
        app.store.set_retention(audio_days=1)
        result=app.store.apply_expiration(app.store.expiration_plan(now=172800000))
        assert result=={'deleted':[],'audio_removed':['one']}
        restarted=App(cfg(),tmp_path,engine_factory=FakeEngine)
        assert restarted.store.get('one')['summary']==SECRET
        assert restarted.store.get('one')['audio_expired'] is True
        assert restarted.index.search('orchard') and restarted.index.tasks(approved_only=True)
        assert restarted.shares.get(restarted.shares.authenticate(token),'one')['transcript']['segments']
        assert restarted.audio_response('one').status==404
        assert not restarted.vault.path('audio/one').exists()
        await asyncio.sleep(0)
    asyncio.run(run())


def test_expired_audio_late_ingest_is_discarded_without_erasing_text(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        body={'session':{'id':'one','started_at':1},'offset':0,'frames':[frame()],'final':True}
        app.ingest(body);app.store.update('one',status='done',summary=SECRET)
        app.store.set_retention(audio_days=1)
        app.store.apply_expiration(app.store.expiration_plan(now=172800000))
        response=app.ingest(body)
        assert json.loads(response.body)=={'next_offset':0,'deleted':True,'finalized':True,'audio_expired':True}
        assert app.store.get('one')['summary']==SECRET and app.index.search('orchard')
        assert not app.store.is_deleted('one')
        assert not app.vault.path('audio/one').exists()
        await asyncio.sleep(0)
    asyncio.run(run())


def test_expired_audio_legacy_websocket_cannot_reopen_or_recreate_journal(tmp_path):
    from freebee.server import Stream
    from freebee.upstream import receiver
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        entry=entries.new_entry('one',None,started_at=1);entry.update(status='done',summary=SECRET)
        app.store.create(entry);app.vault.journal('one').append(0,[frame()],True)
        app.store.set_retention(audio_days=1);app.store.apply_expiration(app.store.expiration_plan(now=172800000))
        before=app.store.get('one');stream=Stream(app)
        stream.session_start({'session':'one','started_at':1})
        stream.audio(receiver.AUDIO_HEADER.pack(1,1)+b'late audio')
        stream.session_end({'session':'one','reason':'muted'})
        assert app.store.get('one')==before
        assert not app.vault.path('audio/one').exists()
        assert 'one' not in app.engine.live
        await asyncio.sleep(0)
    asyncio.run(run())


def test_audio_expiry_commit_precedes_unlink_and_restart_completes_cleanup(tmp_path,monkeypatch):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        entry=entries.new_entry('one',None,started_at=1);entry.update(status='done',summary=SECRET)
        app.store.create(entry);app.vault.journal('one').append(0,[frame()],True)
        app.store.update('one',durable_offset=len(b'synthetic audio'))
        app.store.set_retention(audio_days=1)
        def interrupted(id):raise OSError('synthetic crash between tombstone and unlink')
        monkeypatch.setattr(app.vault,'delete_audio',interrupted)
        with pytest.raises(OSError):app.store.apply_expiration(app.store.expiration_plan(now=172800000))
        assert app.store.get('one')['audio_expired']
        assert app.store.audio_bytes('one')==b''
        assert app.vault.path('audio/one').exists()
        restarted=App(cfg(),tmp_path,engine_factory=FakeEngine)
        assert restarted.store.get('one')['summary']==SECRET and restarted.index.search('orchard')
        assert not restarted.vault.path('audio/one').exists()
        assert not restarted.store.reprocess('one')
        await asyncio.sleep(0)
    asyncio.run(run())


def test_full_retention_propagates_through_text_sharing_tasks_and_restart(tmp_path):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        entry=entries.new_entry('one',None,started_at=1);entry.update(status='done',summary=SECRET)
        app.store.create(entry);app.vault.journal('one').append(0,[frame()],True)
        app.index.propose('one',[SECRET],[])
        token=app.shares.create(selection(app.shares,fields=['summary']))['credential']['token']
        app.store.set_retention(days=1)
        assert app.store.apply_expiration(app.store.expiration_plan(now=172800000))['deleted']==['one']
        assert not app.index.search('orchard') and not app.index.tasks()
        with pytest.raises(ShareDenied):app.shares.authenticate(token)
        assert SECRET not in json.dumps(app.shares.grants)
        restarted=App(cfg(),tmp_path,engine_factory=FakeEngine)
        assert restarted.store.is_deleted('one') and not restarted.index.search('orchard')
        assert not restarted.vault.path('audio/one').exists()
        await asyncio.sleep(0)
    asyncio.run(run())


def test_full_delete_restart_completes_unlink_after_catalog_tombstone(tmp_path,monkeypatch):
    async def run():
        app=App(cfg(),tmp_path,engine_factory=FakeEngine)
        entry=entries.new_entry('one',None,started_at=1);entry.update(status='done',summary=SECRET)
        app.store.create(entry);app.vault.journal('one').append(0,[frame()],True)
        app.vault.write('metadata/one',b'synthetic packet metadata')
        def interrupted(id):raise OSError('synthetic deletion interruption')
        monkeypatch.setattr(app.vault,'delete_audio',interrupted)
        with pytest.raises(OSError):app.store.delete('one')
        assert app.store.is_deleted('one') and app.vault.path('audio/one').exists()
        restarted=App(cfg(),tmp_path,engine_factory=FakeEngine)
        assert restarted.store.is_deleted('one') and not restarted.store.get('one')
        assert not restarted.vault.path('audio/one').exists()
        assert not restarted.vault.path('metadata/one').exists()
        assert not restarted.index.search('orchard')
        await asyncio.sleep(0)
    asyncio.run(run())
