"""Build children must not inherit credentials or Git repository redirection."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_env", ROOT / "tools/build_env.py")
envmod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(envmod)

SECRETS = (
    "GITHUB_TOKEN", "HF_TOKEN", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "GRADLE_OPTS", "GIT_DIR",
    "GIT_WORK_TREE", "SSH_AUTH_SOCK", "OPENAI_API_KEY",
)


def test_build_environment_keeps_only_allowlisted_variables(monkeypatch):
    for name in SECRETS:
        monkeypatch.setenv(name, "synthetic-value")
    monkeypatch.setenv("PATH", "/usr/bin")
    environment = envmod.build_environment()
    assert environment["PATH"] == "/usr/bin"
    for name in SECRETS:
        assert name not in environment


def test_explicit_overrides_and_git_replace_ref_guard(monkeypatch):
    monkeypatch.setenv("GIT_DIR", "synthetic")
    environment = envmod.build_environment(JAVA_HOME="/jdk", CONSENSUS_DISABLED="1")
    assert environment["JAVA_HOME"] == "/jdk"
    assert environment["CONSENSUS_DISABLED"] == "1"
    assert "GIT_DIR" not in environment
    assert envmod.git_environment()["GIT_NO_REPLACE_OBJECTS"] == "1"
    assert envmod.git_environment()["GIT_CONFIG_NOSYSTEM"] == "1"


def test_actual_child_receives_no_inherited_injection_or_credentials(monkeypatch):
    for name in SECRETS:
        monkeypatch.setenv(name, 'synthetic-value')
    # An ordinary Python child must receive neither Python path injection nor
    # cloud/JVM/Git credentials, rather than merely passing a dictionary assertion.
    monkeypatch.setenv('PYTHONPATH', '/synthetic-injection')
    names = [*SECRETS, 'PYTHONPATH']
    program = 'import os,json,sys; print(json.dumps([x for x in sys.argv[1:] if x in os.environ]))'
    result = subprocess.run([sys.executable, '-c', program, *names], env=envmod.build_environment(),
                            capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == []


def test_real_git_replace_objects_and_inherited_repository_are_rejected(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('provenance_builder', ROOT / 'tools/build_android.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    repo = tmp_path / 'source'; repo.mkdir()
    decoy = tmp_path / 'decoy'; decoy.mkdir()

    def git(folder, *args, env=None):
        return subprocess.run(['git', *args], cwd=folder, env=env or envmod.git_environment(),
                              capture_output=True, text=True, check=True).stdout.strip()

    for folder in (repo, decoy):
        git(folder, 'init', '-q')
    file = repo / 'source.txt'; file.write_text('original pinned bytes\n')
    git(repo, 'add', 'source.txt')
    git(repo, '-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.test', 'commit', '-qm', 'first')
    original = git(repo, 'rev-parse', 'HEAD')
    file.write_text('replacement bytes\n'); git(repo, 'add', 'source.txt')
    git(repo, '-c', 'user.name=Synthetic', '-c', 'user.email=synthetic@example.test', 'commit', '-qm', 'second')
    replacement = git(repo, 'rev-parse', 'HEAD')
    git(repo, 'replace', original, replacement)
    unsafe = envmod.build_environment()
    assert git(repo, 'show', original + ':source.txt', env=unsafe) == 'replacement bytes'
    monkeypatch.setenv('GIT_DIR', str(decoy / '.git'))
    monkeypatch.setenv('GIT_WORK_TREE', str(decoy))
    monkeypatch.setenv('GIT_CONFIG_COUNT', '1')
    monkeypatch.setenv('GIT_CONFIG_KEY_0', 'core.bare')
    monkeypatch.setenv('GIT_CONFIG_VALUE_0', 'true')
    assert git(repo, 'show', original + ':source.txt') == 'original pinned bytes'
    # The guard must inspect this source repo's replace refs, not the empty decoy.
    with pytest.raises(SystemExit, match='replace refs'):
        builder.no_replace_refs(repo)
    builder.no_replace_refs(decoy)
