#!/usr/bin/env python3
"""Bounded exposure check for an explicitly selected, owned private endpoint.

Default is a read-only version/catalog check. --fixture-write explicitly tests
copy/configure/delete of a unique disposable alias of an already installed local
model. Never modifies the source model, pulls weights, or runs inference. No
authorization header, inherited proxy or redirect is used. Output omits hosts,
model lists, response bodies and templates.
"""
from __future__ import annotations
import argparse
import hashlib
import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def audit(base, *, fixture_write=False, source='qwen3:8b'):
    url = urllib.parse.urlsplit(base)
    address = ipaddress.ip_address(url.hostname or '')
    if (url.scheme != 'http' or not (address.is_loopback or address.is_private or address.is_link_local)
            or address.is_unspecified or address.is_multicast or url.username or url.password
            or url.query or url.fragment or url.path not in ('', '/') or not url.port):
        raise ValueError('Choose an explicit owned private IP and port')
    base = base.rstrip('/')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    def call(method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(base + path, data=data, method=method,
                                         headers={'Content-Type': 'application/json'})
        with opener.open(request, timeout=20) as response:
            raw = response.read(1_000_001)
            if len(raw) > 1_000_000: raise ValueError('Response exceeds limit')
            return response.status, json.loads(raw) if raw else {}
    status, version = call('GET', '/api/version')
    _, catalog = call('GET', '/api/tags')
    evidence = {'version_status': status, 'version': version.get('version'),
                'catalog_without_auth': True, 'authorization_sent': False,
                'fixture_write_requested': fixture_write, 'inference_performed': False}
    if not fixture_write:
        return evidence
    models = {item['name']: item for item in catalog['models']}
    if source not in models or 'cloud' in source.lower() or models[source].get('size', 0) < 1_000_000:
        raise ValueError('Select an already installed local model')
    alias = 'freebee-security-fixture-' + uuid.uuid4().hex + ':audit'
    if alias in models: raise ValueError('Fixture collision')
    cleanup_needed = False
    template = 'Synthetic security review fixture. {{ .Prompt }}'
    try:
        # Mark cleanup before sending: a lost ACK can still have created it.
        cleanup_needed = True
        evidence['copy_status'], _ = call('POST', '/api/copy', {'source': source, 'destination': alias})
        _, copied = call('GET', '/api/tags')
        evidence['copied_alias_listed'] = alias in {item['name'] for item in copied['models']}
        evidence['configure_status'], _ = call('POST', '/api/create', {
            'model': alias, 'from': source, 'template': template, 'stream': False})
        _, shown = call('POST', '/api/show', {'model': alias})
        evidence['fixture_template_changed_without_auth'] = isinstance(shown.get('template'), str) and shown['template'].strip() == template.strip()
        evidence['fixture_template_sha256'] = hashlib.sha256(template.encode()).hexdigest()
    finally:
        if cleanup_needed:
            try: evidence['delete_status'], _ = call('DELETE', '/api/delete', {'model': alias})
            except urllib.error.HTTPError as error:
                if error.code != 404: raise
                evidence['delete_status'] = 404
    _, final = call('GET', '/api/tags')
    after = {item['name']: item for item in final['models']}
    evidence['fixture_removed'] = alias not in after
    evidence['source_digest_unchanged'] = after.get(source, {}).get('digest') == models[source].get('digest')
    if not evidence['fixture_removed'] or not evidence['source_digest_unchanged']:
        raise RuntimeError('Fixture cleanup/source verification failed')
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--fixture-write', action='store_true')
    parser.add_argument('--source-model', default='qwen3:8b')
    args = parser.parse_args()
    print(json.dumps(audit(args.base_url, fixture_write=args.fixture_write, source=args.source_model), indent=2))


if __name__ == '__main__':
    main()
