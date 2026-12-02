import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from freebee.integrations import Integrations, host_profile_bundle, route_integrations, selected_signal_context
from freebee.memory import find_quotes, recording_url
from freebee.sharing import Shares, write_grant_file
from freebee.storage import Store
from freebee.upstream import entries
from freebee.vault import Vault


@pytest.fixture
def library(tmp_path):
    vault = Vault(tmp_path / 'vault', bytes(range(32)))
    store = Store(tmp_path / 'library', vault);store.load()
    for id, words in [('garden', ['Visit the garden.', 'Bring the seed packets.']), ('other', ['Unselected private room.', 'This must remain private.'])]:
        record=entries.new_entry(id,None,started_at=1)
        record.update(status='done',title=id,duration_s=12,transcript={'audio_timeline':'retained-framed-audio','segments':[
            {'start':0,'end':6,'text':words[0]},{'start':6,'end':12,'text':words[1]}]})
        store.create(record)
    service=Integrations(vault,store,clock=lambda:100)
    shares=Shares(vault,store,clock=lambda:100)
    store.on_change=lambda light:(service.source_changed(light['id']),shares.source_changed(light['id']))
    return SimpleNamespace(vault=vault,store=store,integrations=service,shares=shares)


def select_share(app):
    data={'recording_ids':['garden'],'fields':['title','transcript'],'segment_indexes':{'garden':[1]},'max_characters':8000}
    preview=app.shares.preview(data['recording_ids'],data['fields'],data['max_characters'],data['segment_indexes'])
    result=app.shares.create(dict(data,preview_digest=preview['preview_digest'],reviewed=True,expires_in_seconds=3600))
    return result


def signal_record():
    return {'id':'signal-synthetic','createdAt':1793000000000,'question':'This question is not imported',
        'answer':'This answer is not imported','observations':[
            {'key':'presence.named','source':'My labeled device','value':'Nearby','collectedAt':1793000000000,'measuredAt':None,'status':'unknown'},
            {'key':'weather.temperature','source':'Weather','value':'17','unit':'C','collectedAt':1793000000000,'measuredAt':1792999990000,'status':'available'}],
        'coverage':[{'key':'presence.named','observed':3,'retained':1,'omitted':2,'status':'partial'}]}


def test_quotes_are_verbatim_source_linked_and_only_from_grant(library):
    created=select_share(library);grant=library.shares.authenticate(created['credential']['token'])
    result=find_quotes(library.shares.records(grant),'seed')
    assert len(result['quotes'])==1
    quote=result['quotes'][0]
    assert quote['text']=='Bring the seed packets.' and quote['start']==6 and quote['end']==12
    assert quote['recording_id']=='garden' and quote['revision']==library.store.get('garden')['revision']
    assert '#recording=garden&at=6' in quote['source_url']
    assert not find_quotes(library.shares.records(grant),'private')['quotes']
    library.store.update('garden',transcript={'segments':[{'start':0,'end':6,'text':'Corrected words'}]},notify=True)
    assert find_quotes(library.shares.records(grant),'seed')['quotes']==[]
    with pytest.raises(PermissionError):library.shares.authenticate(created['credential']['token'])


def test_quote_budget_and_missing_evidence_are_explicit(library):
    result=find_quotes([library.store.get('garden')],'seed',max_characters=3)
    assert result['quotes']==[] and result['omitted_matches']==1
    assert find_quotes([library.store.get('garden')],'')['quotes']==[]
    with pytest.raises(ValueError):find_quotes([], 'x'*513)
    with pytest.raises(ValueError):recording_url('https:///missing','garden')
    with pytest.raises(ValueError):recording_url('http://untrusted.example','garden')
    with pytest.raises(ValueError):recording_url('https://host.example#token=unsafe','garden')


def test_legacy_quotes_keep_text_without_asserting_audio_time(library):
    current = library.store.get('garden')
    transcript = dict(current['transcript']); transcript.pop('audio_timeline')
    library.store.update('garden', transcript=transcript)
    created = select_share(library)
    records = library.shares.records(library.shares.authenticate(created['credential']['token']))
    quote = find_quotes(records, 'seed')['quotes'][0]
    assert quote['text'] == 'Bring the seed packets.'
    assert quote['timing_available'] is False and quote['start'] is None and quote['end'] is None
    assert quote['source_url'].endswith('#recording=garden')


def test_bookmark_handoff_replay_revision_and_open_receipt(library):
    source=library.store.get('garden');base={'request_id':'watch-42','recording_id':'garden','revision':source['revision'],'start':6}
    one=library.integrations.bookmark(dict(base,label='Decision',origin='watch'))
    assert library.integrations.bookmark(dict(base,label='Decision',origin='watch'))==one
    with pytest.raises(ValueError):library.integrations.bookmark(dict(base,label='Changed'))
    hand=library.integrations.handoff(dict(base,request_id='handoff-42',watch_request_id=42))
    assert hand['state']=='prepared' and hand['watch_reply']['command']=='handoff' and hand['watch_reply']['id']==42
    assert 'token' not in hand['source_url']
    opened=library.integrations.opened(hand['id'],source['revision'])
    assert opened['state']=='opened' and opened['evidence']=='reported-by-owner-client'
    assert library.integrations.opened(hand['id'],source['revision'])==opened
    # A stale request must not invalidate a current, unrelated bookmark.
    with pytest.raises(PermissionError):library.integrations.handoff(dict(base,request_id='stale',revision='old'))
    assert len(library.integrations.bookmarks('garden'))==1
    library.store.update('garden',title='Changed source',notify=True)
    assert library.integrations.bookmarks('garden')==[]
    with pytest.raises(PermissionError):library.integrations.receipt(hand['id'])
    assert b'Decision' not in b''.join(p.read_bytes() for p in library.vault.root.iterdir())


def test_context_selection_retains_unknowns_and_coverage_without_question(library):
    source=library.store.get('garden')
    payload={'recording_id':'garden','revision':source['revision'],'source_record':signal_record(),'selected_observations':[0]}
    preview=library.integrations.context_preview(payload)
    context=preview['context']
    assert len(context['observations'])==1 and context['observations'][0]['measured_at'] is None
    assert context['observations'][0]['status']=='unknown'
    assert context['coverage'][0]['original']['omitted']==2
    assert 'question' not in context and 'answer' not in context and 'Weather' not in json.dumps(context)
    with pytest.raises(ValueError):library.integrations.context_import({'preview_digest':preview['preview_digest']})
    saved=library.integrations.context_import({'preview_digest':preview['preview_digest'],'reviewed':True})
    assert library.integrations.context_import({'preview_digest':preview['preview_digest'],'reviewed':True})==saved
    assert saved['context']['sharing']=='private-until-separately-reviewed'
    # Context is not among the permitted share fields or implicitly attached.
    shared=select_share(library);assert 'context' not in json.dumps(library.shares.records(library.shares.authenticate(shared['credential']['token'])))
    library.store.delete('garden')
    assert library.integrations.contexts('garden')==[]
    assert not library.vault.read_json('integrations')['contexts']


def test_context_rejects_health_unselected_duplicates_expiry_and_source_change(library):
    health=signal_record();health['observations'][0]['key']='health.steps'
    with pytest.raises(PermissionError):selected_signal_context(health,[0])
    for nested in ('device.health.heart_rate','home.sleep_score','presence.vitals.hr'):
        probe=signal_record();probe['observations'][0]['key']=nested
        with pytest.raises(PermissionError):selected_signal_context(probe,[0])
    # Merely existing in an unselected export does not import a health observation.
    assert selected_signal_context(health,[1])['source_keys']==['weather.temperature']
    with pytest.raises(ValueError):selected_signal_context(signal_record(),[0,0])
    payload={'recording_id':'garden','revision':library.store.get('garden')['revision'],'source_record':signal_record(),'selected_observations':[0]}
    preview=library.integrations.context_preview(payload)
    library.integrations.clock=lambda:161
    with pytest.raises(PermissionError):library.integrations.context_import({'preview_digest':preview['preview_digest'],'reviewed':True})
    assert preview['preview_digest'] not in library.integrations.data['previews']
    library.integrations.clock=lambda:100
    library.store.update('garden',title='Revision changed',notify=True)
    with pytest.raises(PermissionError):library.integrations.context_import({'preview_digest':preview['preview_digest'],'reviewed':True})


def test_expired_context_previews_are_pruned_across_reload(library):
    payload={'recording_id':'garden','revision':library.store.get('garden')['revision'],
             'source_record':signal_record(),'selected_observations':[0]}
    preview=library.integrations.context_preview(payload)
    reloaded=Integrations(library.vault,library.store,clock=lambda:161)
    assert preview['preview_digest'] not in reloaded.data['previews']


def test_owner_route_and_share_route_have_separate_authority(library):
    library.host_ok=lambda h:h.get('host')=='127.0.0.1:8740'
    library.authorized=lambda h:h.get('authorization')=='Bearer synthetic-owner'
    owner={'host':'127.0.0.1:8740','authorization':'Bearer synthetic-owner'}
    assert route_integrations(library,'GET','/freebee/share/quotes?q=seed',owner).status==403
    created=select_share(library)
    scoped={'host':'127.0.0.1:8740','authorization':'Bearer '+created['credential']['token']}
    assert route_integrations(library,'GET','/freebee/share/quotes?q=seed',scoped).status==200
    assert route_integrations(library,'POST','/freebee/api/integrations/bookmarks',scoped,b'{}').status==401
    invalid_host=dict(owner,host='untrusted.example')
    assert route_integrations(library,'GET','/freebee/api/integrations/quotes?q=seed',invalid_host).status==403


def test_host_bundle_selects_only_read_only_scope_without_registration(library,tmp_path):
    import sys
    created=select_share(library);file=tmp_path/'client.json'
    write_grant_file(file,created['credential'],'http://127.0.0.1:8740')
    bundle=host_profile_bundle(file,python=sys.executable,workspace=tmp_path)
    assert bundle['connection']['transport']=='stdio'
    assert bundle['profile']['write'] is False and bundle['profile']['network'] is False
    assert {v['tool'] for v in bundle['profile']['tools']}=={'search_notes','get_recording','find_quotes'}
    assert bundle['scope']['automatic_registration'] is False
    assert created['credential']['token'] not in json.dumps(bundle)
    file.chmod(0o644)
    with pytest.raises(PermissionError):host_profile_bundle(file,python=sys.executable,workspace=tmp_path)


def test_context_and_operations_survive_restart_and_source_change_purges_content(library):
    revision=library.store.get('garden')['revision']
    bookmark=library.integrations.bookmark({'request_id':'saved-bookmark','recording_id':'garden','revision':revision,'start':3,'label':'Selected point'})
    handoff=library.integrations.handoff({'request_id':'saved-handoff','recording_id':'garden','revision':revision,'start':3})
    preview=library.integrations.context_preview({'recording_id':'garden','revision':revision,'source_record':signal_record(),'selected_observations':[0]})
    library.integrations.context_import({'preview_digest':preview['preview_digest'],'reviewed':True})
    restored=Integrations(library.vault,library.store,clock=lambda:100)
    assert restored.bookmarks('garden')==[bookmark]
    assert restored.receipt(handoff['id'])['state']=='prepared'
    assert len(restored.contexts('garden'))==1
    library.store.update('garden',title='A revised source',notify=False)
    # Lazy readers also refuse stale data if the app was offline during a change.
    assert restored.contexts('garden')==[]
    assert restored.bookmarks('garden')==[]
    with pytest.raises(PermissionError):restored.receipt(handoff['id'])
    persisted=library.vault.read_json('integrations')
    assert not persisted['contexts'] and not persisted['previews']
    assert 'Selected point' not in json.dumps(persisted)
    # Superseded imports remain owner-only history; they are absent from every
    # current context/preview read and require explicit selection to inspect.
    assert 'My labeled device' not in json.dumps({k:v for k,v in persisted.items() if k != 'history'})
    versions = restored.history_list('garden', 'context')
    assert len(versions) == 1 and 'payload' not in versions[0]
    assert 'My labeled device' in json.dumps(restored.history_get('garden', versions[0]['version_id']))


def test_pending_context_preview_is_purged_on_revision_without_a_saved_operation(library):
    payload={'recording_id':'garden','revision':library.store.get('garden')['revision'],'source_record':signal_record(),'selected_observations':[0]}
    preview=library.integrations.context_preview(payload)
    library.store.update('garden',title='Changed before review',notify=True)
    assert not library.vault.read_json('integrations')['previews']
    with pytest.raises(PermissionError):library.integrations.context_import({'reviewed':True,'preview_digest':preview['preview_digest']})


def test_bookmark_range_identity_and_open_revision_are_validated(library):
    revision=library.store.get('garden')['revision']
    base={'request_id':'bounds','recording_id':'garden','revision':revision,'start':3}
    for change in ({'start':-1},{'start':13},{'start':float('nan')},{'start':True},{'recording_id':[]},{'revision':None}):
        with pytest.raises(ValueError):library.integrations.bookmark(dict(base,**change))
    handoff=library.integrations.handoff(base)
    with pytest.raises(PermissionError):library.integrations.opened(handoff['id'],'old')
    assert library.integrations.receipt(handoff['id'])['state']=='prepared'
    with pytest.raises(ValueError):library.integrations.handoff(dict(base,watch_request_id=2**31))
    with pytest.raises(ValueError):selected_signal_context(signal_record(),[[0]])


def test_quote_scan_bound_reports_partial_coverage():
    segment={'start':0,'end':1,'text':'The garden is nearby.'}
    record={'id':'synthetic','revision':'v1','transcript':{'segments':[dict(segment,start=i,end=i+1) for i in range(5002)]}}
    result=find_quotes([record],'garden',limit=2)
    assert len(result['quotes'])==2
    assert result['coverage']=={'status':'partial','scanned_lines':5000}
    assert result['omitted_matches']==4998


def test_context_deletion_removes_the_review_copy_and_refuses_old_retry(library):
    preview=library.integrations.context_preview({'recording_id':'garden','revision':library.store.get('garden')['revision'],'source_record':signal_record(),'selected_observations':[0]})
    request={'preview_digest':preview['preview_digest'],'reviewed':True}
    saved=library.integrations.context_import(request)
    library.integrations.delete_context(saved['id'])
    persisted=library.vault.read_json('integrations')
    assert not persisted['contexts'] and not persisted['previews']
    with pytest.raises(PermissionError):library.integrations.context_import(request)


def test_bookmark_delete_is_durable_repeat_safe_and_preserves_other_operations(library):
    service=library.integrations
    base={'recording_id':'garden','revision':library.store.get('garden')['revision'],'start':6}
    request=dict(base,request_id='remove-this',label='A removable private label',origin='watch')
    deleted=service.bookmark(request)
    kept=service.bookmark(dict(base,request_id='keep-this',label='Keep this bookmark'))
    handoff=service.handoff(dict(base,request_id='keep-handoff'))
    other=service.bookmark({'recording_id':'other','revision':library.store.get('other')['revision'],'start':3,'request_id':'other-source'})
    result=service.delete_bookmark(deleted['id'])
    assert result=={'id':deleted['id'],'deleted':True}
    assert service.delete_bookmark(deleted['id'])==result
    assert service.bookmarks('garden')==[kept] and service.bookmarks('other')==[other]
    assert service.receipt(handoff['id'])==handoff
    with pytest.raises(PermissionError):service.bookmark(request)
    with pytest.raises(ValueError):service.bookmark(dict(request,label='Changed replay'))
    with pytest.raises(PermissionError):service.receipt(deleted['id'])
    persisted=library.vault.read_json('integrations')
    operation=next(v for v in persisted['operations'].values() if v['receipt']['id']==deleted['id'])
    assert operation['receipt']=={'id':deleted['id'],'kind':'bookmark','state':'deleted'}
    assert set(operation)=={'fingerprint','receipt'}
    assert 'A removable private label' not in json.dumps(persisted)
    restored=Integrations(library.vault,library.store,clock=lambda:100)
    assert restored.delete_bookmark(deleted['id'])==result
    with pytest.raises(PermissionError):restored.bookmark(request)
    assert restored.bookmarks('garden')==[kept]


def test_deleted_bookmark_replay_cannot_invalidate_a_later_source_revision(library):
    service=library.integrations
    old={'request_id':'old-bookmark','recording_id':'garden','revision':library.store.get('garden')['revision'],'start':3}
    deleted=service.bookmark(old);service.delete_bookmark(deleted['id'])
    library.store.update('garden',title='A later source revision',notify=True)
    current=service.bookmark(dict(old,request_id='new-bookmark',revision=library.store.get('garden')['revision']))
    with pytest.raises(PermissionError):service.bookmark(old)
    assert service.delete_bookmark(deleted['id'])=={'id':deleted['id'],'deleted':True}
    assert service.bookmarks('garden')==[current]
    # Deleting an already source-invalidated bookmark is also repeat-safe.
    library.store.update('garden',title='Another revision',notify=True)
    assert service.delete_bookmark(current['id'])=={'id':current['id'],'deleted':True}


def test_bookmark_delete_route_requires_owner_and_cannot_delete_a_handoff(library):
    library.host_ok=lambda h:h.get('host')=='127.0.0.1:8740'
    library.authorized=lambda h:h.get('authorization')=='Bearer synthetic-owner'
    owner={'host':'127.0.0.1:8740','authorization':'Bearer synthetic-owner'}
    base={'recording_id':'garden','revision':library.store.get('garden')['revision'],'start':6}
    bookmark=library.integrations.bookmark(dict(base,request_id='route-bookmark'))
    path='/freebee/api/integrations/bookmarks/'+bookmark['id']
    created=select_share(library)
    scoped={'host':'127.0.0.1:8740','authorization':'Bearer '+created['credential']['token']}
    assert route_integrations(library,'DELETE',path,scoped).status==401
    assert route_integrations(library,'DELETE',path,dict(owner,host='untrusted.example')).status==403
    assert library.integrations.bookmarks('garden')==[bookmark]
    assert route_integrations(library,'DELETE',path,owner).status==200
    assert route_integrations(library,'DELETE',path,owner).status==200
    assert library.integrations.bookmarks('garden')==[]
    handoff=library.integrations.handoff(dict(base,request_id='not-a-bookmark'))
    with pytest.raises(KeyError):library.integrations.delete_bookmark(handoff['id'])
    assert library.integrations.receipt(handoff['id'])==handoff
    assert route_integrations(library,'DELETE',path+'/extra',owner).status==404


def test_bookmark_delete_retries_an_unconfirmed_persistence_failure(library,monkeypatch):
    service=library.integrations
    request={'request_id':'interrupted-delete','recording_id':'garden','revision':library.store.get('garden')['revision'],'start':6}
    bookmark=service.bookmark(request)
    save=service._save
    def fail(): raise OSError('Synthetic write failure')
    monkeypatch.setattr(service,'_save',fail)
    with pytest.raises(OSError):service.delete_bookmark(bookmark['id'])
    with pytest.raises(PermissionError):service.bookmark(request)
    monkeypatch.setattr(service,'_save',save)
    assert service.delete_bookmark(bookmark['id'])=={'id':bookmark['id'],'deleted':True}
    restored=Integrations(library.vault,library.store,clock=lambda:100)
    assert restored.bookmarks('garden')==[]
    with pytest.raises(PermissionError):restored.bookmark(request)
