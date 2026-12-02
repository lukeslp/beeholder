"""Private inference forwarding, restricted to a named direct-link interface.

Resolve the existing peer name, consider only IPv4 link-local addresses whose
current route uses that interface, and pin SSH authentication to its known name.
No LAN/tailnet/provider fallback and no network configuration changes.
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import re
import socket
import subprocess


def bridge_source(interface, output):
    if not re.fullmatch(r'[a-z][a-z0-9]{0,15}', interface):
        raise ValueError('Invalid interface')
    if not output.startswith(interface + ':') or not re.search(r'^\s*status: active\s*$', output, re.M):
        raise ValueError('Direct link is inactive')
    addresses = re.findall(r'^\s*inet (\S+) ', output, re.M)
    local = [value for value in addresses if ipaddress.ip_address(value).version == 4
             and ipaddress.ip_address(value).is_link_local]
    if len(local) != 1:
        raise ValueError('Direct link needs one IPv4 link-local address')
    return local[0]


def direct_candidates(addresses, interface, route):
    result = []
    for address in sorted(set(addresses)):
        ip = ipaddress.ip_address(address)
        if ip.version != 4 or not ip.is_link_local:
            continue
        found = re.search(r'^\s*interface: (\S+)\s*$', route(address), re.M)
        if found and found[1] == interface:
            result.append(address)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--peer', required=True, help='Existing DNS/known-host name')
    parser.add_argument('--user', required=True)
    parser.add_argument('--identity', required=True)
    parser.add_argument('--interface', default='bridge0')
    parser.add_argument('--speech-port', type=int, default=18451)
    parser.add_argument('--summary-port', type=int, default=11435)
    parser.add_argument('--remote-speech-port', type=int, default=18452)
    args = parser.parse_args()
    if (not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}', args.peer)
            or not re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_-]{0,63}', args.user)
            or any(not 1024 <= p <= 65535 for p in (args.speech_port, args.summary_port, args.remote_speech_port))
            or args.speech_port == args.summary_port):
        parser.error('Invalid tunnel configuration')
    try:
        if not re.fullmatch(r'[a-z][a-z0-9]{0,15}', args.interface):
            raise ValueError('Invalid interface')
        source = bridge_source(args.interface, subprocess.check_output(
            ['/sbin/ifconfig', args.interface], text=True, stderr=subprocess.DEVNULL, timeout=5))
        addresses = [item[4][0] for item in socket.getaddrinfo(args.peer, 22, socket.AF_INET, socket.SOCK_STREAM)]
        def route(address):
            return subprocess.run(['/sbin/route', '-n', 'get', address], capture_output=True,
                                  text=True, timeout=5).stdout
        for address in direct_candidates(addresses, args.interface, route):
            ssh = ['/usr/bin/ssh', '-F', '/dev/null', '-i', os.path.expanduser(args.identity),
                   '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                   '-o', 'ConnectTimeout=8', '-o', 'HostKeyAlias=' + args.peer,
                   '-b', source, '-l', args.user]
            probe = subprocess.run([*ssh, address, 'true'], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)
            if probe.returncode:
                continue
            if address not in direct_candidates([address], args.interface, route):
                raise ValueError('Direct route changed')
            os.execv(ssh[0], [*ssh, '-N', '-T', '-o', 'ExitOnForwardFailure=yes',
                             '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=3',
                             '-L', f'127.0.0.1:{args.speech_port}:127.0.0.1:{args.remote_speech_port}',
                             '-L', f'127.0.0.1:{args.summary_port}:127.0.0.1:11434', address])
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    raise SystemExit('Direct inference link unavailable; no alternative route selected')


if __name__ == '__main__':
    main()
