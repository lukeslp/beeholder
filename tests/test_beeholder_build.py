"""Offline builder authority/provenance checks; no device or private source access."""
import importlib.util
from pathlib import Path
import json
import shutil
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_beeholder", ROOT / "tools/build_beeholder.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def test_owned_source_verifies_without_private_upstream():
    rows = builder.verify_source()
    assert rows
    assert not any("private/" in row["path"] for row in rows)
    assert any(row["path"].endswith("PlaybackService.kt") for row in rows)


def test_prior_collector_consent_version_cannot_enter_a_new_app_build(tmp_path, monkeypatch):
    android = tmp_path / "android"
    shutil.copytree(builder.ANDROID, android,
                    ignore=shutil.ignore_patterns("build", ".gradle", ".kotlin", "local.properties"))
    core = android / "collector-core/build.gradle.kts"
    core.write_text(core.read_text().replace(builder.VERSION, "synthetic-previous-owned-release"))
    monkeypatch.setattr(builder, "ANDROID", android)
    with pytest.raises(SystemExit, match="Collector consent version differs"):
        builder.verify_source()


def fixture_tree(tmp_path, monkeypatch):
    android = tmp_path / "android"
    android.mkdir()
    (tmp_path / "tools").mkdir()
    for name in ("build_beeholder.py", "build_env.py"):
        (tmp_path / "tools" / name).write_text("# source fixture\n")
    monkeypatch.setattr(builder, "ROOT", tmp_path)
    monkeypatch.setattr(builder, "ANDROID", android)
    return android


def test_source_receipt_ignores_private_signing_inputs_and_build_outputs(tmp_path, monkeypatch):
    android = fixture_tree(tmp_path, monkeypatch)
    (android / "module.gradle.kts").write_text("// source")
    (android / "compatible.keystore").write_bytes(b"synthetic-secret-fixture")
    (android / "local.properties").write_text("sdk.dir=/private/local/sdk")
    output = android / "app/build"
    output.mkdir(parents=True)
    (output / "fixture.apk").write_bytes(b"not source")
    rows = builder.source_manifest()
    assert {row["path"] for row in rows} == {"android/module.gradle.kts", "tools/build_env.py", "tools/build_beeholder.py"}


def test_unrecorded_source_symlink_is_rejected(tmp_path, monkeypatch):
    android = fixture_tree(tmp_path, monkeypatch)
    outside = tmp_path / "outside.kt"
    outside.write_text("// separate source")
    (android / "source.kt").symlink_to(outside)
    with pytest.raises(SystemExit, match="symlinks"):
        builder.source_manifest()


def test_artifacts_cannot_enter_owned_source_receipt(tmp_path, monkeypatch):
    android = fixture_tree(tmp_path, monkeypatch)
    (android / "unreviewed.aar").write_bytes(b"synthetic binary")
    with pytest.raises(SystemExit, match="non-source"):
        builder.source_manifest()


def test_explicit_gradle_path_must_exist_and_be_absolute(tmp_path):
    with pytest.raises(SystemExit, match="absolute"):
        builder.gradle_executable(Path("gradle"))
    with pytest.raises(SystemExit, match="absolute"):
        builder.gradle_executable(tmp_path / "missing")


def test_owned_receipt_uses_existing_artifact_evidence_contract(tmp_path):
    from freebee import artifacts
    identity = dict(sha256="1" * 64, bytes=12, signer_sha256="2" * 64,
                    package=builder.PACKAGE, version_code=builder.VERSION_CODE, version_name=builder.VERSION)
    evidence=tmp_path / "evidence.json"
    evidence.write_text(json.dumps(builder.artifact_evidence(identity)))
    candidate=dict(evidence_path=str(evidence), evidence_sha256=builder.digest(evidence),
                   sha256=identity["sha256"], bytes=12, signers=[identity["signer_sha256"]],
                   package=builder.PACKAGE, version_code=builder.VERSION_CODE, version_name=builder.VERSION,
                   enabled_features={"wake":False})
    artifacts._evidence(candidate)
    candidate["enabled_features"]={"wake":True}
    with pytest.raises(artifacts.ArtifactError,match="Wake feature"):
        artifacts._evidence(candidate)
