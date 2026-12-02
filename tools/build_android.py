#!/usr/bin/env python3
"""Build and verify the pinned collector plus the separate private companion adaptation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
import zipfile
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'tools'))
from freebee.adb_target import command as adb_command
from build_env import build_environment, git_environment
COMMIT = "2cf054485c2b59e735cf82bb79ca6b54ee65047a"
SOURCE = ROOT / "private/worktrees/rtb"
PATCH = ROOT / "patches/release-the-bee/freebee-debug-bridge.patch"
LEGACY = tuple(ROOT / f"patches/release-the-bee/freebee-debug-bridge-v{version}.patch" for version in range(1, 10))
PACKAGE = "io.github.pablocollantes.releasethebee"
DEBUG_RECEIVER = PACKAGE + ".service.DebugReceiver"
ANDROID = "{http://schemas.android.com/apk/res/android}"


def run(args, **kw):
    kw.setdefault("env", build_environment())
    return subprocess.run(args, check=True, **kw)


def no_replace_refs(repo):
    """Refuse a checkout whose pinned commit can be substituted by a replace ref."""
    refs = subprocess.run(["git", "for-each-ref", "--format=%(refname)", "refs/replace"],
                          cwd=repo, env=git_environment(), capture_output=True, text=True, check=True).stdout.strip()
    if refs:
        raise SystemExit("Repository replace refs are not allowed; preserve/review it before building")


def verify_source(patch=None):
    """Compare complete patched files, not just the hunks needed to reverse them."""
    no_replace_refs(SOURCE)
    patch = patch or PATCH
    paths = [line[6:] for line in patch.read_text().splitlines() if line.startswith("+++ b/")]
    with tempfile.TemporaryDirectory(prefix="freebee-provenance-") as temp:
        expected = Path(temp)
        for path in paths:
            original = subprocess.run(["git", "show", COMMIT + ":" + path], cwd=SOURCE, capture_output=True,
                                      env=git_environment())
            if original.returncode == 0:
                target = expected / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(original.stdout)
        run(["git", "apply", "--unidiff-zero", str(patch)], cwd=expected, capture_output=True,
            env=git_environment())
        if any(not (SOURCE / p).exists() or (SOURCE / p).read_bytes() != (expected / p).read_bytes() for p in paths):
            raise SystemExit("Collector files differ from the exact pinned source plus patch; preserved for review")
    changes = subprocess.run(["git", "diff", "--name-only", "HEAD"], cwd=SOURCE, capture_output=True, text=True,
                             check=True, env=git_environment()).stdout.splitlines()
    untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=SOURCE, capture_output=True,
                               text=True, check=True, env=git_environment()).stdout.splitlines()
    if set(changes + untracked) - set(paths):
        raise SystemExit("Unrelated collector work exists; preserved for review before building")


def prepare_source():
    """Apply or upgrade only exact, known source adaptations."""
    no_replace_refs(SOURCE)
    check = subprocess.run(["git", "apply", "--unidiff-zero", "--check", str(PATCH)], cwd=SOURCE,
                           capture_output=True, env=git_environment())
    if check.returncode == 0:
        dirty=subprocess.run(["git","status","--porcelain","--untracked-files=all"],cwd=SOURCE,capture_output=True,
                             text=True,check=True,env=git_environment()).stdout
        if dirty:
            raise SystemExit("Collector has local work; preserved before applying the adaptation")
        run(["git", "apply", "--unidiff-zero", str(PATCH)], cwd=SOURCE, env=git_environment())
    elif subprocess.run(["git", "apply", "--unidiff-zero", "--reverse", "--check", str(PATCH)], cwd=SOURCE,
                        capture_output=True, env=git_environment()).returncode:
        # Upgrade only an exact previous adaptation; unrelated local source remains intact.
        previous=None
        for candidate in LEGACY:
            try:
                verify_source(candidate)
            except SystemExit:
                continue
            previous=candidate
            break
        if previous is None:
            raise SystemExit("Collector differs from every exact known adaptation; local work preserved")
        run(["git", "apply", "--unidiff-zero", "--reverse", str(previous)], cwd=SOURCE, env=git_environment())
        try:
            run(["git", "apply", "--unidiff-zero", str(PATCH)], cwd=SOURCE, env=git_environment())
        except subprocess.SubprocessError:
            run(["git", "apply", "--unidiff-zero", str(previous)], cwd=SOURCE, env=git_environment())
            raise
    verify_source()


def validate_debug_manifest(xml):
    """Validate the actual receiver and its effective application/receiver settings."""
    try:
        if len(xml) > 2 * 1024 * 1024:
            raise ValueError("Manifest too large")
        manifest = ET.fromstring(xml)
        if manifest.tag != "manifest" or manifest.get("package") != PACKAGE:
            raise ValueError("Unexpected package")
        applications = manifest.findall("application")
        if len(applications) != 1:
            raise ValueError("Expected one application")
        application = applications[0]

        def enabled(node):
            value = node.get(ANDROID + "enabled", "true")
            if value not in ("true", "false"):
                raise ValueError("Unresolved enabled state")
            return value == "true"

        def qualified(name):
            if name.startswith("."):
                return PACKAGE + name
            return name if "." in name else PACKAGE + "." + name

        receivers = [node for node in application.findall("receiver")
                     if qualified(node.get(ANDROID + "name", "")) == DEBUG_RECEIVER]
        if len(receivers) != 1:
            raise ValueError("Expected one exact debug receiver")
        receiver = receivers[0]
        permission = receiver.get(ANDROID + "permission",
                                  application.get(ANDROID + "permission"))
        if (permission != "android.permission.DUMP" or not enabled(application)
                or not enabled(receiver) or receiver.get(ANDROID + "exported") != "true"):
            raise ValueError("Debug receiver policy differs")
    except (ET.ParseError, ValueError, TypeError, AttributeError):
        raise SystemExit("Built manifest does not prove the expected enabled, exported, DUMP-protected debug receiver") from None
    return {"package": PACKAGE, "receiver": DEBUG_RECEIVER,
            "effective_permission": permission, "enabled": True, "exported": True}


def verify_debug_manifest(apk, env):
    """Read the built APK, then check the exact receiver's effective permission."""
    analyzer = Path(env.get("ANDROID_HOME", "")) / "cmdline-tools/latest/bin/apkanalyzer"
    if not analyzer.is_file():
        raise SystemExit("apkanalyzer is required to verify the debug receiver permission")
    try:
        result = subprocess.run([str(analyzer), "manifest", "print", str(apk)], env=env,
                                capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        raise SystemExit("Could not read the built Android manifest") from None
    if result.returncode:
        raise SystemExit("Could not read the built Android manifest")
    return validate_debug_manifest(result.stdout)



WAKE_RUNTIME_SHA256 = "a8d09d1d32f3eb8520482c6d3d43fae674681c5b050385967c70a3c2c9bf0ee7"


def wake_inputs(bundle=None, aar=None, assets=None):
    """Only externally prepared, catalog-verified public assets enter the APK."""
    if assets is not None:
        if bundle is not None or assets.name != "model":
            raise SystemExit("Use --wake-bundle or its model directory via --wake-assets")
        bundle = assets.parent
    profile = None
    if bundle is not None:
        if not bundle.is_absolute(): raise SystemExit("Wake bundle path must be absolute")
        try:
            from prepare_wake_model import verify, CATALOG
            catalog = json.loads(CATALOG.read_text())
            profile = verify(bundle, catalog)
        except (ImportError, OSError, ValueError, KeyError, TypeError):
            raise SystemExit("Wake bundle failed pinned model/runtime/evaluation verification") from None
        bundled_aar = bundle / "runtime" / catalog["runtime"]["name"]
        if aar is not None and aar.absolute() != bundled_aar.absolute():
            raise SystemExit("Explicit runtime differs from the verified bundle")
        aar, assets = bundled_aar, bundle / "model"
    if aar is None or not aar.is_absolute() or aar.is_symlink() or not aar.is_file():
        raise SystemExit("Supply --wake-bundle or the pinned runtime with --wake-aar; no runtime download is implicit")
    if hashlib.sha256(aar.read_bytes()).hexdigest() != WAKE_RUNTIME_SHA256:
        raise SystemExit("Wake runtime differs from pinned sherpa-onnx 2.0.1")
    if assets is not None and not assets.is_absolute():
        raise SystemExit("Wake asset paths must be absolute")
    return aar, assets, profile


def verify_packaged_wake(apk, assets, profile):
    with zipfile.ZipFile(apk) as archive:
        if assets is None:
            if "assets/manifest.json" in archive.namelist():
                raise SystemExit("Unexpected wake model in APK built without assets")
            return {"activation_approved": False, "reason": "model_unavailable"}
        for path in assets.iterdir():
            try:
                actual = archive.read("assets/" + path.name)
            except KeyError:
                raise SystemExit("Built APK is missing verified wake assets") from None
            if actual != path.read_bytes():
                raise SystemExit("Built APK wake asset differs from verified input")
        return {"model_id": profile["model_id"], "profile_sha256": profile["profile_sha256"],
                "activation_approved": profile["activation_approved"], "evaluation_sha256": profile["evaluation_sha256"],
                "runtime_sha256": WAKE_RUNTIME_SHA256}


def signing_digest(apk, env):
    candidates = sorted((Path(env["ANDROID_HOME"]) / "build-tools").glob("*/apksigner"), reverse=True)
    if not candidates:
        raise SystemExit("apksigner is required to verify the built collector")
    result = subprocess.run([str(candidates[0]), "verify", "--print-certs", str(apk)],
                            env=env, capture_output=True, text=True, check=True)
    matches = re.findall(r"Signer #1 certificate SHA-256 digest: ([0-9a-f]{64})", result.stdout)
    if len(matches) != 1:
        raise SystemExit("Could not establish one collector signing certificate")
    return matches[0]


def main():
    global SOURCE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--verify-source", action="store_true", help="Verify the pinned patched source without building")
    parser.add_argument("--source", type=Path, help="Explicit isolated pinned collector checkout")
    parser.add_argument("--wake-bundle", type=Path, help="Verified preparation directory containing model and runtime")
    parser.add_argument("--wake-assets", type=Path, help="Verified bundle model directory (alias for --wake-bundle parent)")
    parser.add_argument("--wake-aar", type=Path, help="Pinned runtime AAR; allows a build with model unavailable")
    parser.add_argument("--expected-signer", help="Required SHA-256 certificate digest for an in-place-compatible build")
    parser.add_argument("--abi", action="append", choices=("arm64-v8a", "armeabi-v7a", "x86", "x86_64"),
                        help="Package only the selected native ABIs; repeat for more than one")
    args = parser.parse_args()
    if args.source is not None:
        if not args.source.is_absolute(): raise SystemExit("Collector source path must be absolute")
        SOURCE = args.source
    if not (SOURCE / ".git").exists():
        SOURCE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        run(["git", "clone", "--filter=blob:none", "--no-checkout", "https://github.com/pablo-collantes/Release-the-Bee.git", str(SOURCE)],
            env=git_environment())
        run(["git", "checkout", "--detach", COMMIT], cwd=SOURCE, env=git_environment())
    no_replace_refs(SOURCE)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=SOURCE, capture_output=True, text=True,
                          check=True, env=git_environment()).stdout.strip()
    if head != COMMIT:
        raise SystemExit("Collector checkout differs from the pinned revision; preserve/review it before building")
    prepare_source()
    if args.verify_source:
        print("Exact pinned collector plus FreeBee patch verified.")
        return
    env = build_environment()
    if not env.get("JAVA_HOME"):
        java = Path("/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home")
        if java.exists(): env["JAVA_HOME"] = str(java)
    env.setdefault("ANDROID_HOME", str(Path.home() / "Library/Android/sdk"))
    if not Path(env["ANDROID_HOME"]).is_dir():
        raise SystemExit("Set ANDROID_HOME to the installed Android SDK")
    aar, assets, profile = wake_inputs(args.wake_bundle, args.wake_aar, args.wake_assets)
    properties = ["-PfreebeeWakeAar=" + str(aar)]
    if args.abi: properties.append("-PfreebeeAbis=" + ",".join(sorted(set(args.abi))))
    if assets is not None: properties.append("-PfreebeeWakeAssets=" + str(assets))
    run(["./gradlew", "--no-daemon", *properties, "testDebugUnitTest", "assembleDebug", "lintDebug"], cwd=SOURCE / "android", env=env)
    verify_source()
    wake_inputs(args.wake_bundle, args.wake_aar, args.wake_assets)
    apk = SOURCE / "android/app/build/outputs/apk/debug/app-debug.apk"
    with zipfile.ZipFile(apk) as archive:
        abis = sorted({name.split('/')[1] for name in archive.namelist() if name.startswith('lib/') and len(name.split('/')) > 2})
    if args.abi and abis != sorted(set(args.abi)):
        raise SystemExit("Packaged native ABIs differ from the selected build")
    manifest_evidence = verify_debug_manifest(apk, env)
    wake_evidence = verify_packaged_wake(apk, assets, profile)
    signer = signing_digest(apk, env)
    if args.expected_signer and signer != args.expected_signer.lower():
        raise SystemExit("Collector signing identity differs; existing installation is untouched")
    result = {"upstream_commit": COMMIT, "patch_sha256": hashlib.sha256(PATCH.read_bytes()).hexdigest(),
              "apk_sha256": hashlib.sha256(apk.read_bytes()).hexdigest(), "apk_bytes": apk.stat().st_size,
              "debug_manifest_verified": True, "debug_receiver": manifest_evidence,
              "signer_sha256": signer, "wake": wake_evidence}
    result['abis'] = abis
    info = ROOT / "private/android-build-evidence/freebee-build.json"
    info.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info.write_text(json.dumps(result, indent=2) + "\n"); info.chmod(0o600)
    if args.install:
        # An incompatible signing key fails safely. Never uninstall or clear app data.
        run(adb_command("install", "-r", str(apk), require_target=True))
    print("Development collector built and verified; wake activation " + ("approved by local benchmark." if wake_evidence["activation_approved"] else "disabled."))


if __name__ == "__main__":
    main()
