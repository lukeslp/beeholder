"""The exposure proof can only operate on a selected private endpoint/fixture."""
import importlib.util
from pathlib import Path
import pytest

spec = importlib.util.spec_from_file_location('owned_ollama_audit', Path(__file__).parents[1]/'tools/audit_owned_ollama.py')
audit = importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)


@pytest.mark.parametrize('url', [
    'http://8.8.8.8:11434', 'http://0.0.0.0:11434', 'http://224.0.0.1:11434',
    'http://user:credential@127.0.0.1:11434', 'http://127.0.0.1:11434?x=1',
    'http://127.0.0.1:11434/path', 'https://127.0.0.1:11434',
])
def test_nonprivate_or_ambiguous_targets_are_rejected_before_contact(url):
    with pytest.raises(ValueError): audit.audit(url)


def test_read_only_is_default_and_fixture_has_cleanup_on_failed_configuration(monkeypatch):
    import json
    from contextlib import contextmanager
    calls = []; models = [{'name':'qwen3:8b','size':2000000,'digest':'synthetic'}]
    class Response:
        status = 200
        def __init__(self, value): self.value=value
        def read(self, limit): return json.dumps(self.value).encode()
        def __enter__(self): return self
        def __exit__(self,*a): return None
    class Opener:
        def open(self, request, timeout):
            path=request.full_url.split(':11434')[-1]
            body=json.loads(request.data) if request.data else None
            calls.append((request.method,path,body))
            assert not request.has_header('Authorization')
            if path=='/api/version':return Response({'version':'synthetic'})
            if path=='/api/tags':return Response({'models':models})
            if path=='/api/copy':
                models.append({'name':body['destination'],'size':2000000,'digest':'synthetic'})
                return Response({})
            if path=='/api/create':raise RuntimeError('Synthetic configuration failure')
            if path=='/api/delete':
                assert body['model'].startswith('freebee-security-fixture-')
                models[:]=[m for m in models if m['name']!=body['model']]
                return Response({})
            pytest.fail('Unexpected endpoint')
    monkeypatch.setattr(audit.urllib.request,'build_opener',lambda *a:Opener())
    result=audit.audit('http://127.0.0.1:11434')
    assert not result['fixture_write_requested'] and all(x[0]=='GET' for x in calls)
    with pytest.raises(RuntimeError,match='Synthetic configuration'):
        audit.audit('http://127.0.0.1:11434',fixture_write=True)
    assert [m['name'] for m in models]==['qwen3:8b']
    assert calls[-1][0]=='DELETE'
