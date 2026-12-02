"""Authenticated everyday controls; ADB is restricted to explicit bench setup."""
from __future__ import annotations

import json
from functools import partial
import subprocess
import time
from .adb_target import command as adb_command

PKG = "io.github.pablocollantes.releasethebee"


def action(cfg, name, timeout=25):
    """Wait for a matching collector receipt. Intent delivery alone is not success."""
    if name not in ("connect", "stop", "record", "mute", "arm_wake", "disarm_wake"):
        raise ValueError("Unknown collector action")
    from .runtime import request
    # Cleanup may join an owner's already-pending Mute rather than issuing a
    # second command that the single-flight control channel must reject.
    current = ((request('/freebee/api/status', cfg=cfg).get('health') or {}).get('command') or {}) if name == 'mute' else {}
    result = current if current.get('action') == 'mute' and current.get('state') == 'requested' else request("/freebee/api/phone", "POST", {"action": name}, cfg)
    command_id = result.get("id") or result.get("command_id")
    if not isinstance(command_id, str):
        raise RuntimeError("Collector returned no command identity")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = request("/freebee/api/status", cfg=cfg)
        health = status.get('health') or {}
        command = health.get('command') or {}
        superseded = health.get('superseded_command') or {}
        if superseded.get('id') == command_id:
            raise RuntimeError('Requested action was superseded; check the newer command acknowledgement')
        if command.get("id") == command_id:
            if command.get("state") == "acknowledged":
                return command
            if command.get("state") == "failed":
                raise RuntimeError("Collector could not confirm the requested action")
        time.sleep(.2)
    raise RuntimeError("No hardware acknowledgement arrived; capture state is unknown")



def adb(*args, data=None, require_target=True, expected_target=None):
    prefix = adb_command(require_target=require_target)
    if expected_target is not None and tuple(prefix) != expected_target:
        raise RuntimeError('Selected USB phone changed during setup; operation stopped')
    result = subprocess.run([*prefix,*args], input=data, capture_output=True)
    if result.returncode:
        raise RuntimeError("USB phone unavailable or operation refused; reconnect and unlock the Pixel")
    return result.stdout


def bench_action(cfg, name, *, _target=None):
    if name not in ("connect", "stop", "record", "mute", "configure"):
        raise ValueError("Unknown phone action")
    target = tuple(adb_command(require_target=True)) if _target is None else _target
    send = partial(adb, expected_target=target)
    send("shell", "true")
    if name == "connect":
        bench_action(cfg, "stop", _target=target)
        time.sleep(.7)
        send("shell", "am", "force-stop", "com.bee.android")
        send("shell", "am", "start", "-n", PKG + "/.ui.MainActivity")
    before = send("exec-out", "run-as", PKG, "cat", "files/log.txt").decode(errors="replace")
    send("shell", "am", "broadcast", "-n", PKG + "/.service.DebugReceiver", "--es", "freebee_action", name)
    for _ in range(10):
        time.sleep(0.2)
        log = send("exec-out", "run-as", PKG, "cat", "files/log.txt").decode(errors="replace")
        recent = (log[len(before):] if log.startswith(before) else log).splitlines()
        if any("FreeBee bridge: " + name + " applied" in line for line in recent):
            return
        if any("FreeBee bridge: action failed" in line for line in recent):
            raise RuntimeError("Phone bridge refused the action; confirm the collector is stopped and configured")
    raise RuntimeError("FreeBee debug bridge unavailable; build/install the development patch first")


def configure(cfg, private=False):
    from .transport import ListenerPolicy
    policy = ListenerPolicy.from_config(cfg)
    if private and not policy.private_origin:raise ValueError("Configure private access first")
    target = tuple(adb_command(require_target=True))
    send = partial(adb, expected_target=target)
    send("shell", "true")
    # The original unexported service can be stopped as the debug app's own UID.
    send("shell", "run-as", PKG, "am", "start-service", "--user", "0", "-n",
        PKG + "/.service.RtbService", "-a", PKG + ".STOP")
    time.sleep(1)
    send("shell", "am", "force-stop", PKG)
    if not private:send("reverse", f"tcp:{cfg['port']}", f"tcp:{cfg['port']}")
    send("shell", "run-as", PKG, "mkdir", "-p", "files")
    destination = ("wss://" + policy.private_origin.removeprefix("https://") + "/") if private else f"ws://127.0.0.1:{cfg['port']}/"
    payload = json.dumps({"receiver_url": destination, "receiver_token": cfg["collector_token"]}).encode()
    try:
        send("shell", f"run-as {PKG} sh -c 'umask 077; cat > files/freebee-setup.json'", data=payload)
        bench_action(cfg, "configure", _target=target)
    finally:
        send("shell", "run-as", PKG, "rm", "-f", "files/freebee-setup.json")
    # The bootstrap file must have been consumed, never left in shared storage.
    send("shell", "run-as", PKG, "test", "!", "-e", "files/freebee-setup.json")
