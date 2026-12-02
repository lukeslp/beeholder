import pytest

from freebee.integrations import Integrations
from test_integrations import library,signal_record


def fail_once(service,monkeypatch):
    original=service._save;calls=[0]
    def save():
        calls[0]+=1
        if calls[0]==1:raise OSError('Synthetic persistence failure')
        original()
    monkeypatch.setattr(service,'_save',save)
    return calls


def context(service,store):
    return service.context_preview({'recording_id':'garden','revision':store.get('garden')['revision'],
        'source_record':signal_record(),'selected_observations':[0]})


def test_opened_retry_commits_after_initial_write_failure(library,monkeypatch):
    service=library.integrations
    revision=library.store.get('garden')['revision']
    receipt=service.handoff({'request_id':'retry-open','recording_id':'garden','revision':revision,'start':6})
    calls=fail_once(service,monkeypatch)
    with pytest.raises(OSError):service.opened(receipt['id'],revision)
    opened=service.opened(receipt['id'],revision)
    restored=Integrations(library.vault,library.store)
    assert calls[0]==2 and restored.receipt(receipt['id'])==opened and opened['state']=='opened'


def test_context_import_retry_commits_after_initial_write_failure(library,monkeypatch):
    service=library.integrations;preview=context(service,library.store)
    calls=fail_once(service,monkeypatch)
    request={'preview_digest':preview['preview_digest'],'reviewed':True}
    with pytest.raises(OSError):service.context_import(request)
    saved=service.context_import(request)
    restored=Integrations(library.vault,library.store)
    assert calls[0]==2 and restored.contexts('garden')==[saved]


def test_context_delete_retry_commits_absence_after_write_failure(library,monkeypatch):
    service=library.integrations;preview=context(service,library.store)
    saved=service.context_import({'preview_digest':preview['preview_digest'],'reviewed':True})
    calls=fail_once(service,monkeypatch)
    with pytest.raises(OSError):service.delete_context(saved['id'])
    service.delete_context(saved['id'])
    restored=Integrations(library.vault,library.store)
    assert calls[0]==2 and restored.contexts('garden')==[]
    with pytest.raises(PermissionError):restored.context_import({'preview_digest':preview['preview_digest'],'reviewed':True})
    restored.delete_context(saved['id'])


def test_fresh_review_after_delete_does_not_reauthorize_old_import(library):
    service=library.integrations;first=context(service,library.store)
    old={'preview_digest':first['preview_digest'],'reviewed':True}
    saved=service.context_import(old);service.delete_context(saved['id'])
    fresh=context(service,library.store)
    assert fresh['preview_digest']!=first['preview_digest']
    with pytest.raises(PermissionError):service.context_import(old)
    current=service.context_import({'preview_digest':fresh['preview_digest'],'reviewed':True})
    assert current['id']!=saved['id'] and len(service.contexts('garden'))==1
