#!/usr/bin/env python3
"""Build the tracked owned Beeholder Android project and retain exact offline evidence.

No install, device access, provisioning, model download or private upstream checkout.
Gradle itself must already exist; dependency resolution may use its normal repositories.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android"
sys.path.insert(0, str(ROOT / "tools"))
from build_env import build_environment, git_environment

PACKAGE = "io.github.pablocollantes.releasethebee"
NAMESPACE = "com.lukesteuber.beeholder"
VERSION = "0.7.2-beeholder.1"
VERSION_CODE = 35
GRADLE = "8.14.3"
ATTR = "{http://schemas.android.com/apk/res/android}"


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            value.update(block)
    return value.hexdigest()


def source_manifest():
    paths = []
    for path in ANDROID.rglob("*"):
        relative = path.relative_to(ANDROID)
        if any(part in {"build", ".gradle", ".kotlin"} for part in relative.parts):
            continue
        if path.name == "local.properties" or path.suffix in {".keystore", ".jks"}:
            continue
        if path.is_symlink():
            raise SystemExit("Android build source may not contain symlinks")
        if not path.is_file():
            continue
        if path.suffix not in {".kt", ".kts", ".properties", ".xml", ".json", ".md", ".txt", ".lockfile"} and path.name not in {"LICENSE", ".gitignore"}:
            raise SystemExit("Unexpected non-source input in the owned Android project")
        paths.append(path)
    paths.extend([ROOT / "tools/build_beeholder.py", ROOT / "tools/build_env.py"])
    return [{"path": str(path.relative_to(ROOT)), "sha256": digest(path), "bytes": path.stat().st_size}
            for path in sorted(paths)]


def verify_source():
    app = (ANDROID / "app/build.gradle.kts").read_text()
    for expected in [f'namespace = "{NAMESPACE}"', f'applicationId = "{PACKAGE}"',
                     f'versionCode = {VERSION_CODE}', f'versionName = "{VERSION}"',
                     'minSdk = 33', 'targetSdk = 36', 'compileSdk = 36']:
        if expected not in app:
            raise SystemExit("Owned Android application identity/toolchain differs")
    consent_version = 'buildConfigField("String", "VERSION_NAME", "\\\"' + VERSION + '\\\"")'
    if consent_version not in (ANDROID / "collector-core/build.gradle.kts").read_text():
        raise SystemExit("Collector consent version differs from the owning application release")
    core = ANDROID / "collector-core/src/main"
    if any((core / "kotlin").rglob("ui")) or any(core.rglob("FileSink.kt")):
        raise SystemExit("Inherited UI or plaintext recording sinks entered collector-core")
    manifest = ET.parse(ANDROID / "app/src/main/AndroidManifest.xml").getroot()
    application = manifest.find("application")
    if application is None or application.get(ATTR + "allowBackup") != "false":
        raise SystemExit("Owned app must disable backup of Keystore-bound data")
    if application.get(ATTR + "name") != NAMESPACE + ".BeeholderApplication":
        raise SystemExit("Unexpected application class")
    provenance = json.loads((ANDROID / "collector-core/SOURCE_MANIFEST.json").read_text())
    if provenance["upstream"]["commit"] != "2cf054485c2b59e735cf82bb79ca6b54ee65047a":
        raise SystemExit("Collector upstream provenance differs")
    notice = core / "assets/licenses/release-the-bee-LICENSE.txt"
    if notice.read_bytes() != (ANDROID / "collector-core/LICENSE").read_bytes():
        raise SystemExit("Packaged collector license differs")
    return source_manifest()


def tool_environment():
    env = build_environment()
    if not env.get("JAVA_HOME"):
        for major in (21, 17):
            candidate = Path(f"/opt/homebrew/opt/openjdk@{major}/libexec/openjdk.jdk/Contents/Home")
            if candidate.is_dir():
                env["JAVA_HOME"] = str(candidate)
                break
    env.setdefault("ANDROID_HOME", str(Path.home() / "Library/Android/sdk"))
    if not Path(env["ANDROID_HOME"]).is_dir():
        raise SystemExit("Set ANDROID_HOME to an installed SDK with platform android-36")
    return env


def gradle_executable(explicit):
    if explicit is not None:
        if not explicit.is_absolute() or not explicit.is_file():
            raise SystemExit("--gradle requires an existing absolute executable path")
        return explicit
    candidates = sorted((Path.home() / ".gradle/wrapper/dists" / f"gradle-{GRADLE}-bin").glob(
        f"*/gradle-{GRADLE}/bin/gradle"))
    if len(candidates) != 1:
        raise SystemExit(f"Supply --gradle /absolute/path/to/gradle-{GRADLE}/bin/gradle; no tool installation is implicit")
    return candidates[0]


def run(command, env, **kwargs):
    return subprocess.run([str(item) for item in command], env=env, check=True, **kwargs)


def built_identity(apk, env):
    analyzer = Path(env["ANDROID_HOME"]) / "cmdline-tools/latest/bin/apkanalyzer"
    if not analyzer.is_file():
        raise SystemExit("apkanalyzer is required to inspect the built APK")
    value = run([analyzer, "manifest", "print", apk], env, capture_output=True, text=True).stdout
    manifest = ET.fromstring(value)
    if (manifest.get("package") != PACKAGE or manifest.get(ATTR + "versionCode") != str(VERSION_CODE)
            or manifest.get(ATTR + "versionName") != VERSION):
        raise SystemExit("Built package/version differs from owned source")
    application = manifest.find("application")
    if application is None or application.get(ATTR + "allowBackup") != "false":
        raise SystemExit("Built application backup policy differs")
    if application.get(ATTR + "name") != NAMESPACE + ".BeeholderApplication":
        raise SystemExit("Built application class differs")
    if application.get(ATTR + "debuggable") != "true":
        raise SystemExit("Built debug candidate identity differs")
    activities = application.findall("activity")
    if not any(node.get(ATTR + "name") == NAMESPACE + ".MainActivity" for node in activities):
        raise SystemExit("Owned launcher is absent from built APK")
    if any("releasethebee.ui." in node.get(ATTR + "name", "") for node in activities):
        raise SystemExit("Inherited product screens are present")
    for name in (PACKAGE + ".service.RtbService", NAMESPACE + ".playback.PlaybackService"):
        services = [node for node in application.findall("service") if node.get(ATTR + "name") == name]
        if len(services) != 1 or services[0].get(ATTR + "exported") != "false":
            raise SystemExit("Expected private capture/playback service differs")
    tools = sorted((Path(env["ANDROID_HOME"]) / "build-tools").glob("*/apksigner"), reverse=True)
    if not tools:
        raise SystemExit("apksigner is required to verify the built APK")
    signer = run([tools[0], "verify", "--print-certs", apk], env, capture_output=True, text=True).stdout
    matches = re.findall(r"Signer #1 certificate SHA-256 digest: ([0-9a-f]{64})", signer)
    if len(matches) != 1:
        raise SystemExit("Expected exactly one APK signer")
    with zipfile.ZipFile(apk) as archive:
        names = archive.namelist()
        if any(name.endswith((".onnx", ".tflite")) or "sherpa" in name.lower() for name in names):
            raise SystemExit("Disabled wake model/runtime unexpectedly entered APK")
        if "assets/licenses/release-the-bee-LICENSE.txt" not in names:
            raise SystemExit("Collector license is missing from APK")
    return {"package": PACKAGE, "version_code": VERSION_CODE, "version_name": VERSION,
            "signer_sha256": matches[0], "sha256": digest(apk), "bytes": apk.stat().st_size,
            "wake_activation": False, "installed": False}


def check_reports():
    counts = dict(tests=0, failures=0, errors=0, skipped=0)
    lint = dict(errors=0, warnings=0)
    reports = []
    for module in ("app", "collector-core"):
        junit = list((ANDROID / module / "build/test-results/testDebugUnitTest").glob("TEST-*.xml"))
        if not junit:
            raise SystemExit(f"Missing {module} unit-test reports")
        for path in sorted(junit):
            root = ET.parse(path).getroot()
            for key in counts:
                counts[key] += int(root.get(key, "0"))
            reports.append({"path": str(path.relative_to(ROOT)), "sha256": digest(path)})
        path = ANDROID / module / "build/reports/lint-results-debug.xml"
        root = ET.parse(path).getroot()
        lint["errors"] += sum(node.get("severity") in {"Error", "Fatal"} for node in root)
        lint["warnings"] += sum(node.get("severity") == "Warning" for node in root)
        reports.append({"path": str(path.relative_to(ROOT)), "sha256": digest(path)})
    if counts["failures"] or counts["errors"] or lint["errors"]:
        raise SystemExit("Tests or lint report failures")
    return counts, lint, reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-source", action="store_true")
    parser.add_argument("--gradle", type=Path)
    parser.add_argument("--offline", action="store_true", help="Use only already cached dependencies")
    parser.add_argument("--receipt", type=Path, default=ROOT / "private/builds/beeholder/build-receipt.json")
    parser.add_argument("--signing-store", type=Path, help="Explicit existing compatible keystore; passwords are read only from named environment variables")
    parser.add_argument("--expected-signer", help="Expected compatible certificate SHA-256")
    args = parser.parse_args()
    before = verify_source()
    if args.verify_source:
        print(f"Owned source verified: {len(before)} files; no device access.")
        return
    env = tool_environment()
    gradle = gradle_executable(args.gradle)
    version = run([gradle, "--version"], env, capture_output=True, text=True).stdout
    if f"Gradle {GRADLE}\n" not in version:
        raise SystemExit(f"Use pinned Gradle {GRADLE}")
    properties = []
    if args.signing_store:
        if not args.signing_store.is_absolute() or not args.signing_store.is_file() or not args.expected_signer:
            raise SystemExit("Compatible signing requires an existing absolute --signing-store and --expected-signer")
        for name in ("BEEHOLDER_STORE_PASSWORD", "BEEHOLDER_KEY_ALIAS", "BEEHOLDER_KEY_PASSWORD"):
            if not os.environ.get(name):
                raise SystemExit(f"Set {name} in the local build environment")
            env[name] = os.environ[name]
        properties.append("-PbeeholderSigningStore=" + str(args.signing_store))
    command = [gradle, "--no-daemon", *properties]
    if args.offline:
        command.append("--offline")
    run(command + ["testDebugUnitTest", "assembleDebug", "lintDebug"], env, cwd=ANDROID)
    after = verify_source()
    if before != after:
        raise SystemExit("Android source changed during build; no receipt published")
    apk = ANDROID / "app/build/outputs/apk/debug/app-debug.apk"
    identity = built_identity(apk, env)
    if args.expected_signer and identity["signer_sha256"] != args.expected_signer.lower():
        raise SystemExit("Built signer differs from the required compatible signer")
    tests, lint, reports = check_reports()
    head = run(["git", "rev-parse", "HEAD"], git_environment(), cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(run(["git", "status", "--porcelain"], git_environment(), cwd=ROOT, capture_output=True, text=True).stdout.strip())
    receipt = {"schema": 1, "product": "Beeholder", "git_commit": head, "worktree_dirty": dirty,
               "source": after, "source_manifest_sha256": hashlib.sha256(json.dumps(after, sort_keys=True).encode()).hexdigest(),
               "gradle": GRADLE, "apk": identity, "tests": tests, "lint": lint, "reports": reports,
               "limits": "Build evidence only. No installed package, UID, provisioning, hardware, audio intelligibility or assistive-input acceptance is asserted."}
    # Feed the existing reviewed private artifact workflow. The functional role
    # remains collector; product/version identify this owned Beeholder application.
    receipt.update(artifact_evidence(identity))
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.receipt.with_suffix(".tmp")
    temporary.write_text(json.dumps(receipt, indent=2) + "\n")
    temporary.chmod(0o600)
    temporary.replace(args.receipt)
    print(json.dumps({"apk": str(apk), "receipt": str(args.receipt), "identity": identity, "tests": tests, "lint": lint}, indent=2))


def artifact_evidence(identity):
    return {"apk_sha256": identity["sha256"], "apk_bytes": identity["bytes"],
            "signer_sha256": identity["signer_sha256"], "package": identity["package"],
            "version_code": identity["version_code"], "android_version": identity["version_name"],
            "wake": {"activation_approved": False}}


if __name__ == "__main__":
    main()
