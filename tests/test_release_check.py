import base64
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_check", ROOT / "tools/release_check.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def test_artifact_paths_are_blocked_even_if_forced_into_index():
    for path in ("private/anything.txt", "private/nested/info.md", "capture.btsnoop",
                 "base.apk", "Firmware.signed.bin", "phone.zip", "audio.aac", ".env"):
        assert release.blocked(path), path
    for path in ("README.md", "tools/release_check.py", "upstream/beefree/SOURCE_MANIFEST.json"):
        assert not release.blocked(path), path


def test_scanner_finds_synthetic_token_encodings_including_utf8_binary():
    token = b"SKV1" + bytes(range(104))
    for value in (token, token.hex().encode(), base64.b64encode(token)):
        assert release.scan_content(value, [])


def test_android_source_xml_exception_is_narrow_and_still_content_scanned():
    for path in (
        "android/app/src/main/AndroidManifest.xml",
        "android/collector-core/src/main/AndroidManifest.xml",
        "android/app/src/main/res/values/strings.xml",
        "android/app/src/main/res/values-night/themes.xml",
        "android/app/src/main/res/drawable/ic_beeholder.xml",
        "android/app/src/debug/res/values/strings.xml",
    ):
        assert not release.blocked(path), path
    for path in (
        "phone.xml", "private/ui.xml", "android/app/build/AndroidManifest.xml",
        "android/app/src/main/assets/phone.xml", "android/app/src/main/ui.xml",
        "android/app/src/main/res/xml/phone.xml", "android/app/src/main/res/values/../phone.xml",
        "android/unknown/src/main/AndroidManifest.xml",
    ):
        assert release.blocked(path), path
    token = b"SKV1" + bytes(range(104))
    assert release.scan_content(b"<resources>" + base64.b64encode(token) + b"</resources>", [])


def test_fixed_private_values_are_detected_without_echoing_them(tmp_path):
    import subprocess
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True, capture_output=True)
    sentinel = "a1b2c3d4e5f6a7b8"
    release.secret_fingerprints.enroll(tmp_path, [sentinel])
    reasons = release.scan_content(sentinel.encode(), release.secret_fingerprints.load(tmp_path))
    assert reasons and sentinel not in " ".join(reasons)


def test_release_entrypoint_fails_closed_on_invalid_fingerprints(tmp_path, monkeypatch, capsys):
    import subprocess
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True, capture_output=True)
    path = release.secret_fingerprints._locations(tmp_path)[0] / release.secret_fingerprints.NAME
    path.write_text('{"version":1,"records":["synthetic-private-sentinel"]}')
    monkeypatch.setattr(release, "ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(release.sys, "argv", ["release_check.py", "--all"])
    assert release.main() == 1
    output = capsys.readouterr()
    assert "failed" in output.err and "synthetic-private-sentinel" not in output.err


def test_git_hook_runs_without_site_packages_and_scans_fingerprints(tmp_path):
    import subprocess
    import sys
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True, capture_output=True)
    # Copy source only into an isolated repo; never load this checkout's metadata.
    for relative in ("tools/release_check.py", "src/freebee/__init__.py",
                     "src/freebee/secret_fingerprints.py", "upstream/release-the-bee/tools/secret_guard.py"):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / relative).read_bytes())
    sentinel = "synthetic-private-hook-value"
    release.secret_fingerprints.enroll(tmp_path, [sentinel])
    candidate = tmp_path / "example.md"
    candidate.write_text(sentinel.upper())
    def check():
        subprocess.run(["git", "add", "example.md"], cwd=tmp_path, check=True, capture_output=True)
        return subprocess.run([sys.executable, "-S", "tools/release_check.py", "--staged"],
                              cwd=tmp_path, text=True, capture_output=True)
    refused = check()
    assert refused.returncode == 1 and "fingerprint matched" in refused.stderr
    assert sentinel not in refused.stdout.lower() + refused.stderr.lower()
    candidate.write_text("Harmless synthetic example")
    passed = check()
    assert passed.returncode == 0 and "1 file revisions scanned" in passed.stdout
