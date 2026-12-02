"""Listener-bound private ingress. Proxy headers never establish authority."""
from __future__ import annotations

from dataclasses import dataclass
import re
from urllib.parse import urlsplit


def https_origin(value):
    if not isinstance(value, str) or len(value) > 253:
        raise ValueError('Choose an exact private HTTPS origin')
    parsed = urlsplit(value)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment or parsed.port not in (None, 443)
            or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', parsed.hostname)
            or value != 'https://' + parsed.hostname):
        raise ValueError('Choose an exact private HTTPS origin without a path or port')
    return value


def valid_grant_origin(value):
    """An explicit grant file chooses one immutable local or HTTPS destination."""
    if not isinstance(value, str):raise ValueError('Invalid scoped origin')
    parsed = urlsplit(value)
    if parsed.scheme == 'https':return https_origin(value)
    if (parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost')
            and not parsed.username and not parsed.password and not parsed.path
            and not parsed.query and not parsed.fragment and parsed.port
            and 1024 <= parsed.port <= 65535):
        return value
    raise ValueError('Choose an exact HTTPS or loopback origin')


@dataclass(frozen=True)
class ListenerPolicy:
    local_port: int
    private_origin: str | None = None
    ingress_port: int | None = None

    @classmethod
    def from_config(cls, config):
        port = config['port']
        if type(port) is not int or not (1024 <= port <= 65535 or port == 0 and config.get('_vault_key')):
            raise ValueError('Invalid local listener port')
        origin, ingress = config.get('private_origin'), config.get('ingress_port')
        if bool(origin) != bool(ingress):
            raise ValueError('Private origin and ingress port must be configured together')
        if origin:
            https_origin(origin)
            if type(ingress) is not int or not 1024 <= ingress <= 65535 or ingress == port:
                raise ValueError('Private ingress needs a separate loopback port')
        return cls(port, origin, ingress)

    @property
    def local_origin(self):
        return f'http://127.0.0.1:{self.local_port}'

    @property
    def public_origin(self):
        return self.private_origin or self.local_origin

    def origin(self, listener):
        if listener == 'local':
            return self.local_origin
        if listener == 'ingress' and self.private_origin:
            return self.private_origin
        raise ValueError('Unknown listener')

    def accepts(self, headers, listener='local'):
        if listener == 'local':
            hosts = {f'127.0.0.1:{self.local_port}', f'localhost:{self.local_port}'}
            origins = {'http://' + host for host in hosts}
        elif listener == 'ingress' and self.private_origin:
            hosts = {urlsplit(self.private_origin).netloc}
            origins = {self.private_origin}
        else:
            return False
        return headers.get('host') in hosts and (not headers.get('origin') or headers['origin'] in origins)

    def remote_route(self, method, path):
        """Explicit route families; local administration is never proxied."""
        if method in ('GET', 'HEAD') and path in ('/', '/freebee', '/freebee/', '/freebee/ready',
                '/freebee/assets/web.js', '/freebee/assets/web.css',
                '/freebee/assets/native_reader_web.js', '/freebee/assets/native_reader_web.css'):
            return True
        if method == 'GET' and path in ('/freebee/api/privacy', '/freebee/api/preferences'):
            return True
        if method == 'POST' and path == '/freebee/login':
            return True
        if path == '/freebee/api/native-readers':
            return method in ('GET','POST')
        if path == '/freebee/api/native-readers/preview':
            return method == 'POST'
        if re.fullmatch(r'/freebee/api/native-readers/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',path):
            return method in ('GET','DELETE')
        if path == '/freebee/api/native-reviewers':
            return method in ('GET','POST')
        if path == '/freebee/api/native-reviewers/preview':
            return method == 'POST'
        if re.fullmatch(r'/freebee/api/native-reviewers/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',path):
            return method in ('GET','DELETE')
        if path == '/freebee/native/review/v1/catalog' or re.fullmatch(r'/freebee/native/review/v1/operations/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',path):
            return method == 'GET'
        if re.fullmatch(r'/freebee/native/review/v1/recordings/[A-Za-z0-9_-]{1,64}(?:/(?:transcript|tasks|history|episodes|contexts)|/history/[0-9a-f-]{36})?',path):
            return method == 'GET'
        if re.fullmatch(r'/freebee/native/review/v1/recordings/[A-Za-z0-9_-]{1,64}/(?:corrections|tasks/[A-Za-z0-9_-]{1,128}|episodes|context/preview|contexts|evidence-preview|watch/(?:preview|confirm|opened))',path):
            return method == 'POST'
        if re.fullmatch(r'/freebee/native/review/v1/recordings/[A-Za-z0-9_-]{1,64}/contexts/[0-9a-f]{64}',path):
            return method == 'DELETE'
        if path == '/freebee/native/v1/catalog':
            return method == 'GET'
        if re.fullmatch(r'/freebee/native/v1/recordings/[A-Za-z0-9_-]{1,64}(?:/(?:transcript|audio-manifest))?',path):
            return method == 'GET'
        if re.fullmatch(r'/freebee/native/v1/recordings/[A-Za-z0-9_-]{1,64}/playback\.wav',path):
            return method in ('GET','HEAD')
        if method not in ('GET', 'HEAD', 'POST', 'PATCH', 'PUT', 'DELETE'):
            return False
        # Anchored families exclude imports, shutdown, tickets, configuration and backup.
        return bool(re.fullmatch(
            r'/(?:api/entries(?:/[A-Za-z0-9_-]+(?:/(?:audio|playback\.wav|reprocess|history)(?:/[A-Za-z0-9_-]+)?)?)?'
            r'|freebee/share/(?:search|quotes|entries/[A-Za-z0-9_-]+)'
            r'|freebee/export/tasks\.(?:json|ics|md)'
            r'|freebee/api/(?:status|events|search|tasks(?:/[A-Za-z0-9_-]+)?|phone|delivery/retry'
            r'|entries/[A-Za-z0-9_-]+/(?:correct|summarize|note\.md|history)(?:/[A-Za-z0-9_-]+)?'
            r'|episodes/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*'
            r'|integrations(?:/[A-Za-z0-9_-]+)*|shares(?:/[A-Za-z0-9_-]+)*|ingest))', path))

    def browser_mutation_ok(self, headers, method, path, listener):
        if listener != 'ingress' or method in ('GET', 'HEAD'):
            return True
        # Browser cookies and login need an exact Origin. Native bearer clients
        # (collector / scoped host) do not rely on ambient browser credentials.
        if 'cookie' in headers or path == '/freebee/login':
            return headers.get('origin') == self.private_origin
        return True
