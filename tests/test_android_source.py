"""Source upgrades must preserve work outside an exact known adaptation."""
import difflib
import hashlib
import importlib.util
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_android", ROOT / "tools/build_android.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def test_exact_v7_predecessor_is_retained_for_upgrade():
    previous = ROOT / "patches/release-the-bee/freebee-debug-bridge-v7.patch"
    assert previous in build.LEGACY
    assert hashlib.sha256(previous.read_bytes()).hexdigest() == (
        "9c47de57d3e108d3dd14f3dca66132e68acd4a0ff78097ae4bc2ba2e6c972e6d"
    )


def test_exact_v9_predecessor_is_retained_for_in_place_upgrade():
    previous = ROOT / 'patches/release-the-bee/freebee-debug-bridge-v9.patch'
    assert previous in build.LEGACY
    assert hashlib.sha256(previous.read_bytes()).hexdigest() == (
        '579e73e6f8e2f4e865daac38b507e487a178924c97b57f9cc797278286aaa837'
    )


def git(source, *args):
    return subprocess.run(["git", *args], cwd=source, capture_output=True, check=True).stdout


@pytest.fixture
def source(tmp_path, monkeypatch):
    folder = tmp_path / "source"
    folder.mkdir()
    git(folder, "init", "-q")
    (folder / "android").mkdir()
    file = folder / "android/collector.txt"
    file.write_text("original collector\n")
    git(folder, "add", ".")
    git(folder, "-c", "user.name=Synthetic Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Synthetic source")
    commit = git(folder, "rev-parse", "HEAD").decode().strip()
    patches = []
    for label in ("previous-one", "previous-two", "previous-three", "previous-four", "previous-five", "previous-six", "previous-seven", "previous-eight", "current"):
        patch = tmp_path / (label + ".patch")
        patch.write_text("".join(difflib.unified_diff(
            ["original collector\n"], [label + " collector\n"],
            fromfile="a/android/collector.txt", tofile="b/android/collector.txt")))
        patches.append(patch)
    monkeypatch.setattr(build, "SOURCE", folder)
    monkeypatch.setattr(build, "COMMIT", commit)
    monkeypatch.setattr(build, "LEGACY", tuple(patches[:8]))
    monkeypatch.setattr(build, "PATCH", patches[8])
    return folder, file, patches


@pytest.mark.parametrize("previous", [0, 1, 2, 3, 4, 5, 6, 7])
def test_exact_previous_adaptations_upgrade_and_verify_complete_source(source, previous):
    folder, file, patches = source
    git(folder, "apply", str(patches[previous]))
    build.prepare_source()
    build.verify_source()
    assert file.read_text() == "current collector\n"


def test_clean_source_applies_once_and_rechecking_is_idempotent(source):
    folder, file, _ = source
    build.prepare_source()
    before = git(folder, "status", "--porcelain")
    build.prepare_source()
    assert file.read_text() == "current collector\n"
    assert git(folder, "status", "--porcelain") == before


@pytest.mark.parametrize("extra", ["known-file", "untracked-file"])
def test_previous_adaptation_with_local_work_is_refused_without_mutation(source, extra):
    folder, file, patches = source
    git(folder, "apply", str(patches[1]))
    if extra == "known-file":
        file.write_text(file.read_text() + "owner local work\n")
    else:
        (folder / "owner-notes.txt").write_text("owner local work\n")
    before = {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file() and ".git" not in p.parts}
    status = git(folder, "status", "--porcelain")
    with pytest.raises(SystemExit):
        build.prepare_source()
    assert {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file() and ".git" not in p.parts} == before
    assert git(folder, "status", "--porcelain") == status


def test_exact_v8_predecessor_is_retained_for_upgrade():
    previous = ROOT / "patches/release-the-bee/freebee-debug-bridge-v8.patch"
    assert previous in build.LEGACY
    assert hashlib.sha256(previous.read_bytes()).hexdigest() == (
        "182fa1b621e448d55ccf454c5871565cf8dee3706821bb5c1b290e57ddecec1b"
    )


def test_wake_runtime_is_explicit_and_hash_pinned(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="Supply"):
        build.wake_inputs()
    aar = tmp_path / "runtime.aar"
    aar.write_bytes(b"synthetic runtime")
    with pytest.raises(SystemExit, match="differs"):
        build.wake_inputs(aar=aar)
    monkeypatch.setattr(build, "WAKE_RUNTIME_SHA256", hashlib.sha256(aar.read_bytes()).hexdigest())
    assert build.wake_inputs(aar=aar) == (aar, None, None)


def test_packaged_wake_assets_cannot_differ_or_survive_model_less_build(tmp_path):
    import zipfile
    apk = tmp_path / "synthetic.apk"
    assets = tmp_path / "model"
    assets.mkdir()
    (assets / "manifest.json").write_bytes(b"synthetic model profile")
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("assets/manifest.json", b"synthetic model profile")
    with pytest.raises(SystemExit, match="Unexpected"):
        build.verify_packaged_wake(apk, None, None)
    profile = dict(model_id="synthetic", profile_sha256="0" * 64, activation_approved=False, evaluation_sha256="1" * 64)
    assert build.verify_packaged_wake(apk, assets, profile)["activation_approved"] is False
    (assets / "manifest.json").write_bytes(b"changed after packaging")
    with pytest.raises(SystemExit, match="differs"):
        build.verify_packaged_wake(apk, assets, profile)


def test_model_less_build_reports_unavailable(tmp_path):
    import zipfile
    apk = tmp_path / "synthetic.apk"
    with zipfile.ZipFile(apk, "w"):
        pass
    assert build.verify_packaged_wake(apk, None, None) == dict(activation_approved=False, reason="model_unavailable")
