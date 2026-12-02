"""A bounded, explicitly configured receipt transport; no built-in network policy."""
from __future__ import annotations

import hashlib
import json
import os
import selectors
import signal
import subprocess
import time
import re

from . import recovery

MAX_RECEIPT = 65536
MAX_ACK = 4096


def encoded_receipt(receipt):
    """Stable bytes for an idempotent independent copy and its readback digest."""
    if (not isinstance(receipt, dict) or receipt.get('format') != recovery.FORMAT
            or not isinstance(receipt.get('snapshot'), str)
            or not recovery.ID.fullmatch(receipt['snapshot'])
            or receipt.get('verified') is not True
            or receipt.get('independent_keys_verified') is not True):
        raise recovery.RecoveryError('Only verified recovery receipts may be retained')
    fields = {'format', 'snapshot', 'created_at', 'ciphertext_sha256', 'ciphertext_bytes',
              'verified', 'independent_keys_verified', 'details'}
    details = receipt.get('details')
    detail_fields = {'entries_verified', 'audio_journals_authenticated', 'objects_authenticated',
                     'all_file_hashes_match', 'format', 'snapshot', 'ciphertext_sha256'}
    if (set(receipt) != fields or not isinstance(details, dict) or set(details) != detail_fields
            or not isinstance(receipt.get('created_at'), str) or len(receipt['created_at']) > 128
            or not isinstance(receipt.get('ciphertext_sha256'), str)
            or not re.fullmatch('[a-f0-9]{64}', receipt['ciphertext_sha256'])
            or type(receipt.get('ciphertext_bytes')) is not int or receipt['ciphertext_bytes'] <= 0
            or details.get('all_file_hashes_match') is not True
            or any(type(details.get(k)) is not int or details[k] < 0 for k in
                   ('entries_verified', 'audio_journals_authenticated', 'objects_authenticated'))
            or any(details.get(k) != receipt[k] for k in ('format', 'snapshot', 'ciphertext_sha256'))):
        raise recovery.RecoveryError('Recovery receipt has unsupported or unbounded fields')
    # Match recovery.write_json exactly so independent and local receipt bytes
    # agree, including idempotent copies of a milestone retained by hand.
    raw = json.dumps(receipt, sort_keys=True, allow_nan=False).encode()
    if len(raw) > MAX_RECEIPT:
        raise recovery.RecoveryError('Recovery receipt exceeds its bound')
    return raw


def _exchange(argv, raw, environment, cwd, timeout):
    """Bound both pipes, wall time and the subprocess group, including stuck SSH."""
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, env=environment, cwd=cwd,
                               start_new_session=True, umask=0o077)
    result = bytearray()
    deadline = time.monotonic() + timeout
    pending = memoryview(raw)
    try:
        with selectors.DefaultSelector() as selected:
            for pipe, event in ((process.stdin, selectors.EVENT_WRITE),
                                (process.stdout, selectors.EVENT_READ)):
                os.set_blocking(pipe.fileno(), False)
                selected.register(pipe, event)
            while selected.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise recovery.RecoveryError('Independent receipt retention timed out')
                for key, event in selected.select(min(remaining, .2)):
                    if event == selectors.EVENT_WRITE:
                        try:
                            count = os.write(key.fd, pending[:8192])
                        except BrokenPipeError:
                            raise recovery.RecoveryError('Receipt sink closed its input') from None
                        pending = pending[count:]
                        if not pending:
                            selected.unregister(key.fileobj)
                            key.fileobj.close()
                    else:
                        block = os.read(key.fd, MAX_ACK + 1 - len(result))
                        if not block:
                            selected.unregister(key.fileobj)
                            key.fileobj.close()
                        else:
                            result.extend(block)
                            if len(result) > MAX_ACK:
                                raise recovery.RecoveryError('Receipt sink acknowledgement exceeds its bound')
        code = process.wait(timeout=max(.001, deadline - time.monotonic()))
        if code:
            raise recovery.RecoveryError('Independent receipt retention failed')
        return bytes(result)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        for pipe in (process.stdin, process.stdout):
            if not pipe.closed:
                pipe.close()


def callback(script, fingerprint, environment, *, timeout=120):
    """A sink must copy exact stdin and ACK its snapshot and SHA-256 as JSON."""
    script = recovery.safe_path(script)
    if not isinstance(fingerprint, str) or len(fingerprint) != 64:
        raise recovery.RecoveryError('A reviewed receipt sink digest is required')
    environment = dict(environment)

    def retain(receipt):
        if recovery.sha(script) != fingerprint or not os.access(script, os.X_OK):
            raise recovery.RecoveryError('Receipt sink changed before execution')
        raw = encoded_receipt(receipt)
        try:
            output = _exchange([str(script)], raw, environment, script.parent, timeout)
            ack = json.loads(output)
        except (OSError, subprocess.SubprocessError, ValueError):
            raise recovery.RecoveryError('Independent receipt retention was unavailable') from None
        expected = {'snapshot': receipt['snapshot'],
                    'receipt_sha256': hashlib.sha256(raw).hexdigest(), 'retained': True}
        if ack != expected or type(ack.get('retained')) is not bool:
            raise recovery.RecoveryError('Independent receipt readback did not match')
        return True
    return retain
