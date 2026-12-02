#!/usr/bin/env python3
"""Run only the permission-free collector status fixture on its dedicated emulator.

Build tools/collector-ui-fixture first. This never starts a production collector,
requests a permission, or accepts a physical-device serial.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "dev.lukesteuber.freebee.compactfixture"
ACTIVITY = PACKAGE + "/dev.lukesteuber.freebee.fixture.CollectorFixtureActivity"
ANDROID = "{http://schemas.android.com/apk/res/android}"
IMAGES = ["status-320-2.0-light-0.png", "status-379-1.0-dark-0.png", "status-598-1.0-light-6.png"]


def fixture_manifest(xml):
    root = ET.fromstring(xml)
    app = root.find("application")
    if (root.get("package") != PACKAGE or root.findall("uses-permission") or
            root.findall("uses-permission-sdk-23") or app is None or
            app.get(ANDROID + "name") or app.findall("service") or
            app.findall("receiver") or app.findall("provider")):
        raise ValueError("Refusing an APK with production identity, Application, permission or background components")
    activities = app.findall("activity")
    if len(activities) != 1 or activities[0].get(ANDROID + "name") != ACTIVITY.split("/", 1)[1]:
        raise ValueError("Unexpected fixture Activity")


def short_journey(command, adb, apk, output, avd):
    """Observe actual framework scroll/focus/key dispatch in the permission-free fixture."""
    output.mkdir(parents=True)
    results = []
    patch_hash = hashlib.sha256((ROOT / "patches/release-the-bee/freebee-debug-bridge.patch").read_bytes()).hexdigest()
    for width in (320, 379):
        run_id = str(uuid.uuid4())
        command(adb + ["shell", "am", "force-stop", PACKAGE])
        command(adb + ["shell", "am", "start", "-W", "-n", ACTIVITY, "--es", "fixtureRun", run_id,
                       "--ez", "shortJourney", "true", "--ei", "widthDp", str(width)])

        def snapshot():
            result = json.loads(command(adb + ["exec-out", "run-as", PACKAGE, "cat", "files/compact-ui/journey.json"]))
            if result.get("runId") != run_id or result.get("compiledPatchSha256") != patch_hash:
                raise ValueError("Stale journey result or APK")
            return result

        def settle(predicate):
            deadline = time.monotonic() + 5
            last = None
            while time.monotonic() < deadline:
                last = snapshot()
                if predicate(last):
                    return last
                time.sleep(.1)
            raise AssertionError(f"Journey did not settle: {last}")

        initial = settle(lambda r: r["viewportWidthPx"] == width and r["viewportHeightPx"] == 240 and r["contentHeightPx"] > 240)
        x = initial["viewportLeft"] + width // 2
        y = initial["viewportTop"]
        command(adb + ["shell", "input", "swipe", str(x), str(y + 220), str(x), str(y + 30), "450"])
        scrolled = settle(lambda r: r["scrollY"] > 0)
        (output / f"scrolled-{width}.png").write_bytes(command(adb + ["exec-out", "screencap", "-p"]))
        # DPAD input genuinely reaches the native hierarchy; never call requestFocus/performClick on its action.
        for _ in range(12):
            command(adb + ["shell", "input", "keyevent", "KEYCODE_DPAD_UP"])
        focused = settle(lambda r: r["actionFocused"])
        command(adb + ["shell", "input", "keyevent", "KEYCODE_ENTER"])
        activated = settle(lambda r: r["clicks"] == 1)
        (output / f"focused-{width}.png").write_bytes(command(adb + ["exec-out", "screencap", "-p"]))
        results.append({"widthDp": width, "initial": initial, "afterTouchScroll": scrolled,
                        "afterKeyboardFocus": focused, "afterEnter": activated})
        (output / "result.json").write_text(json.dumps({"kind": "native_short_scroll_keyboard_fixture", "cases": len(results),
            "results": results, "avd": avd, "patchSha256": patch_hash,
            "fixtureApkSha256": hashlib.sha256(apk.read_bytes()).hexdigest(),
            "limits": ["Production component and Home ScrollView/page arrangement only; no production Home Activity or Settings destination.",
                       "Actual touch-scroll and DPAD/Enter dispatch; synthetic Settings callback only. No TalkBack, physical cover, fold or collector operation."]}, indent=2) + "\n")
    print(f"On-screen native fixture: {len(results)} short-window keyboard journeys passed; {output}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--output", type=Path, required=True, help="New evidence directory")
    parser.add_argument("--short-journey", action="store_true", help="On-screen ScrollView + real keyboard input, synthetic Settings callback only")
    args = parser.parse_args()
    if not re.fullmatch(r"emulator-\d+", args.serial):
        parser.error("Only a dedicated emulator serial is accepted")
    if args.output.exists():
        parser.error("Evidence directory already exists; preserve it and choose a new path")
    sdk = Path(os.environ.get("ANDROID_HOME", Path.home() / "Library/Android/sdk"))
    adb = [str(sdk / "platform-tools/adb"), "-s", args.serial]

    def command(parts, timeout=60):
        return subprocess.check_output(parts, stderr=subprocess.PIPE, timeout=timeout)

    avd = command(adb + ["emu", "avd", "name"]).decode().splitlines()[0]
    if not avd.startswith("FreeBee_Compact_"):
        parser.error("The emulator must be a dedicated FreeBee_Compact_ AVD")
    apk = ROOT / "tools/collector-ui-fixture/build/outputs/apk/debug/freebee-collector-ui-fixture-debug.apk"
    xml = command([str(sdk / "cmdline-tools/latest/bin/apkanalyzer"), "manifest", "print", str(apk)])
    fixture_manifest(xml)
    command(adb + ["install", "-r", str(apk)])
    if args.short_journey:
        return short_journey(command, adb, apk, args.output, avd)
    command(adb + ["shell", "am", "force-stop", PACKAGE])
    run_id = str(uuid.uuid4())
    command(adb + ["shell", "am", "start", "-W", "-n", ACTIVITY, "--es", "fixtureRun", run_id])
    report = json.loads(command(adb + ["exec-out", "run-as", PACKAGE, "cat", "files/compact-ui/result.json"]))
    patch_hash = hashlib.sha256((ROOT / "patches/release-the-bee/freebee-debug-bridge.patch").read_bytes()).hexdigest()
    if report.get("runId") != run_id or report.get("compiledPatchSha256") != patch_hash:
        raise ValueError("Stale fixture result or APK; rebuild the exact source")
    if report.get("cases") != 84 or len(report.get("results", [])) != 84:
        raise ValueError("Fixture did not complete its expected matrix")
    args.output.mkdir(parents=True)
    for name in IMAGES:
        (args.output / name).write_bytes(command(adb + ["exec-out", "run-as", PACKAGE, "cat", "files/compact-ui/" + name]))
    report["fixtureApkSha256"] = hashlib.sha256(apk.read_bytes()).hexdigest()
    report["patchSha256"] = patch_hash
    report["avd"] = avd
    report["api"] = command(adb + ["shell", "getprop", "ro.build.version.sdk"]).decode().strip()
    report["limits"] = ["Offscreen native component measurements, not a physical cover or full Activity journey.",
                         "Focusable/clickable nodes, not keyboard traversal or TalkBack acceptance."]
    (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Native fixture: {report['cases']} cases, {report['failures']} failures; {args.output}")
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
