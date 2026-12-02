"""Local inference initialization cannot silently download or refresh weights."""
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

from freebee.audio import cached_speech_model, Speech
from freebee.inference import prepare_speech, InferenceConfigError


def weights(tmp_path):
    (tmp_path/'config.json').write_text('{}')
    (tmp_path/'weights.safetensors').write_bytes(b'synthetic weight fixture')
    return tmp_path


def test_repository_resolution_is_cache_only_and_transcriber_receives_a_directory(tmp_path,monkeypatch):
    model=weights(tmp_path);seen=[]
    def snapshot(**options):
        seen.append(options);assert options=={'repo_id':'test/model','local_files_only':True}
        return str(model)
    monkeypatch.setitem(sys.modules,'huggingface_hub',SimpleNamespace(snapshot_download=snapshot))
    monkeypatch.setattr('beekit.transcribe.Transcriber',lambda path,language:(path,language))
    speech=Speech('test/model','en')
    assert speech.transcriber==(str(model),'en') and speech.model=='test/model' and len(seen)==1


def test_local_directory_never_calls_the_hub(tmp_path,monkeypatch):
    model=weights(tmp_path)
    monkeypatch.setitem(sys.modules,'huggingface_hub',SimpleNamespace(snapshot_download=lambda **kwargs:pytest.fail('Hub called')))
    assert cached_speech_model(str(model))==str(model)


def test_missing_or_incomplete_cache_fails_without_online_fallback(tmp_path,monkeypatch):
    seen=[]
    def missing(**options):
        seen.append(options);raise RuntimeError('synthetic cache miss')
    monkeypatch.setitem(sys.modules,'huggingface_hub',SimpleNamespace(snapshot_download=missing))
    with pytest.raises(RuntimeError,match='unavailable locally'):cached_speech_model('test/missing')
    assert seen==[{'repo_id':'test/missing','local_files_only':True}]
    with pytest.raises(RuntimeError,match='incomplete'):cached_speech_model(str(tmp_path))


def test_only_explicit_prepare_permits_a_download(tmp_path,monkeypatch):
    model=weights(tmp_path);seen=[]
    monkeypatch.setitem(sys.modules,'huggingface_hub',SimpleNamespace(snapshot_download=lambda **options:(seen.append(options) or str(model))))
    prepare_speech({'speech_model':'test/model'})
    assert seen==[{'repo_id':'test/model'},{'repo_id':'test/model','local_files_only':True}]
    with pytest.raises(InferenceConfigError):prepare_speech({'inference':{'speech':{'backend':'openai','model':'test','base_url':'http://localhost:8000/v1'}}})
    assert len(seen)==2


def test_prepare_cli_is_separate_from_settings_and_status(monkeypatch,capsys):
    from freebee import cli, inference
    calls=[];monkeypatch.setattr(cli,'config',lambda:{'speech_model':'test/model'})
    monkeypatch.setattr(inference,'prepare_speech',lambda config:calls.append(config))
    monkeypatch.setattr('sys.argv',['freebee','inference','prepare','speech']);cli.main()
    assert len(calls)==1 and 'cache-only' in capsys.readouterr().out
