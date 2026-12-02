#!/usr/bin/env python3
"""Compile the pinned published Gadget watch contract against synthetic Bee receipts.

This reads the exact source archive already selected for research. It neither
downloads software nor connects to a watch or phone. Source headers stay in a
temporary directory; the published archive is not modified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from build_env import build_environment  # noqa: E402

from freebee.integrations import Integrations
from freebee.storage import Store
from freebee.upstream import entries
from freebee.vault import Vault

SOURCE_SHA256 = '42e0c48658f5d172a12a8a9034b59b26d561b4369fefcdc035833da859a62c71'
PREFIX = 'dick-tracy-watch/'
HARNESS = r'''
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "gadget_protocol.h"
int main(int argc, char **argv) {
  assert(argc == 4);
  uint32_t id = (uint32_t)strtoul(argv[1], NULL, 10);
  assert(id > 0 && id < INT32_MAX);
  GadgetState s = {.counter = id - 1};
  assert(gadget_begin(&s, GADGET_ASK, "Find the selected synthetic note"));
  assert(gadget_receive(&s, id, NULL, "A source-linked synthetic result.", NULL) == GADGET_ANSWER);
  gadget_sent(&s, gadget_next_message(&s));
  assert(gadget_begin_handoff(&s));
  GadgetMessage request = gadget_next_message(&s);
  assert(request.kind == GADGET_HANDOFF && request.id == id);
  gadget_sent(&s, request);
  assert(s.handoff_wait_id == id);
  assert(gadget_receive(&s, id + 1, argv[2], NULL, argv[3]) == GADGET_IGNORED);
  assert(s.handoff_wait_id == id);
  assert(gadget_receive(&s, id, argv[2], NULL, argv[3]) == GADGET_PHONE);
  assert(!s.handoff_wait_id && !strcmp(s.phone_hint, argv[3]));
  /* Delayed failures must not erase a matching successful receipt. */
  for (int i = 0; i < 4; ++i) gadget_failed(&s, request);
  assert(!strcmp(s.phone_hint, argv[3]));
  return 0;
}
'''


def run_check(source_kit, compiler='cc'):
    source = Path(source_kit)
    if hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError('Source archive identity differs from the reviewed release')
    if not shutil.which(compiler):
        raise ValueError('Install a C compiler to check the published watch contract')
    with tempfile.TemporaryDirectory(prefix='bee-watch-contract-') as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(source) as archive:
            for name in ('watch/src/c/gadget_protocol.h', 'watch/src/c/gadget_text.h', 'tests/watch/protocol.test.c'):
                target = root / Path(name).name
                target.write_bytes(archive.read(PREFIX + name))
        upstream = root / 'published-watch-tests'
        subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(root),
                        str(root/'protocol.test.c'), '-o', str(upstream)], check=True, capture_output=True,
                       env=build_environment())
        subprocess.run([str(upstream)], check=True, capture_output=True, env=build_environment())
        harness = root / 'bee-receipt.c'; harness.write_text(HARNESS)
        program = root / 'bee-receipt'
        subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(root),
                        str(harness), '-o', str(program)], check=True, capture_output=True,
                       env=build_environment())
        vault = Vault(root/'vault', bytes(range(32))); store = Store(root/'library', vault); store.load()
        entry = entries.new_entry('synthetic-garden', None, started_at=1)
        entry.update(status='done', title='Synthetic garden', duration_s=12,
                     transcript={'segments':[{'start':0, 'end':12, 'text':'Bring the seed packets.'}]})
        store.create(entry)
        service = Integrations(vault, store)
        request = {'request_id':'watch-synthetic-42', 'recording_id':entry['id'],
                   'revision':store.get(entry['id'])['revision'], 'start':6, 'watch_request_id':42}
        receipt = service.handoff(request)
        assert service.handoff(request) == receipt
        assert receipt['state'] == 'prepared' and 'token' not in receipt['source_url']
        reply = receipt['watch_reply']
        subprocess.run([str(program), str(reply['id']), reply['command'], reply['status']],
                       check=True, capture_output=True, env=build_environment())
        return {'source_sha256':SOURCE_SHA256, 'published_watch_lifecycle_tests':True,
                'bee_handoff_receipt_accepted':True, 'stale_identity_ignored':True,
                'late_failure_preserves_receipt':True, 'replayed_request_has_same_receipt':True,
                'handoff_state':'prepared', 'physical_watch_tested':False,
                'phone_opening_tested':False, 'firmware_changed':False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-kit', required=True)
    parser.add_argument('--compiler', default='cc')
    args = parser.parse_args()
    try:
        result = run_check(args.source_kit, args.compiler)
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile, KeyError):
        raise SystemExit('Published watch contract check failed; no device was changed')
    print(json.dumps(result, indent=2))
