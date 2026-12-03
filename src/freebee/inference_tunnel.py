"""Private inference forwarding over a chosen route to the inference Mac.

The default `direct` route resolves the existing peer name, considers only IPv4
link-local addresses whose current route uses the named direct-link interface
(Thunderbolt `bridge0`), and binds SSH to that interface's address.

`lan` is an explicit opt-in for when the direct link is unavailable. It considers
only private IPv4 LAN addresses whose route stays off tunnel interfaces, so it never
selects tailnet, VPN or public addresses. `prefer-direct` tries the direct link
first and the LAN second. Every route pins SSH host-key checking to the peer's
known name. There is no provider fallback and no network configuration change.
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import re
import socket
import subprocess

ROUTES = ('direct', 'lan', 'prefer-direct')
SHARED_ADDRESS_SPACE = ipaddress.ip_network('100.64.0.0/10')
TUNNEL_INTERFACE = re.compile(r'(utun|ipsec|ppp|gif|stf|tun|tap|wg)\d*$')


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


def _route_interface(address, route):
    found = re.search(r'^\s*interface: (\S+)\s*$', route(address), re.M)
    return found[1] if found else None


def direct_candidates(addresses, interface, route):
    result = []
    for address in sorted(set(addresses)):
        ip = ipaddress.ip_address(address)
        if ip.version != 4 or not ip.is_link_local:
            continue
        if _route_interface(address, route) == interface:
            result.append(address)
    return result


def lan_candidates(addresses, route):
    """Private IPv4 LAN addresses whose route does not use a tunnel interface."""
    result = []
    for address in sorted(set(addresses)):
        ip = ipaddress.ip_address(address)
        if (ip.version != 4 or not ip.is_private or ip.is_link_local or ip.is_loopback
                or ip.is_unspecified or ip in SHARED_ADDRESS_SPACE):
            continue
        interface = _route_interface(address, route)
        if interface and not TUNNEL_INTERFACE.match(interface):
            result.append(address)
    return result


def _ssh(args, source=None):
    command = ['/usr/bin/ssh', '-F', '/dev/null', '-i', os.path.expanduser(args.identity),
               '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', 'ConnectTimeout=8', '-o', 'HostKeyAlias=' + args.peer]
    if source is not None:
        command += ['-b', source]
    return command + ['-l', args.user]


def _probe(ssh, address):
    return subprocess.run([*ssh, address, 'true'], stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12).returncode == 0


def _forward(ssh, address, args):
    os.execv(ssh[0], [*ssh, '-N', '-T', '-o', 'ExitOnForwardFailure=yes',
                      '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=3',
                      '-L', f'127.0.0.1:{args.speech_port}:127.0.0.1:{args.remote_speech_port}',
                      '-L', f'127.0.0.1:{args.summary_port}:127.0.0.1:11434', address])


def _try_direct(args, addresses, route):
    if not re.fullmatch(r'[a-z][a-z0-9]{0,15}', args.interface):
        raise ValueError('Invalid interface')
    source = bridge_source(args.interface, subprocess.check_output(
        ['/sbin/ifconfig', args.interface], text=True, stderr=subprocess.DEVNULL, timeout=5))
    for address in direct_candidates(addresses, args.interface, route):
        ssh = _ssh(args, source)
        if not _probe(ssh, address):
            continue
        if address not in direct_candidates([address], args.interface, route):
            raise ValueError('Direct route changed')
        _forward(ssh, address, args)


def _try_lan(args, addresses, route):
    for address in lan_candidates(addresses, route):
        ssh = _ssh(args)
        if not _probe(ssh, address):
            continue
        if address not in lan_candidates([address], route):
            raise ValueError('LAN route changed')
        _forward(ssh, address, args)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--peer', required=True, help='Existing DNS/known-host name')
    parser.add_argument('--user', required=True)
    parser.add_argument('--identity', required=True)
    parser.add_argument('--interface', default='bridge0')
    parser.add_argument('--route', choices=ROUTES, default='direct',
                        help='direct (default): direct link only; lan: private LAN only; '
                             'prefer-direct: direct link when present, otherwise private LAN')
    parser.add_argument('--speech-port', type=int, default=18451)
    parser.add_argument('--summary-port', type=int, default=11435)
    parser.add_argument('--remote-speech-port', type=int, default=18452)
    args = parser.parse_args(argv)
    if (not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}', args.peer)
            or not re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_-]{0,63}', args.user)
            or any(not 1024 <= p <= 65535 for p in (args.speech_port, args.summary_port, args.remote_speech_port))
            or args.speech_port == args.summary_port):
        parser.error('Invalid tunnel configuration')
    attempts = {'direct': (_try_direct,), 'lan': (_try_lan,),
                'prefer-direct': (_try_direct, _try_lan)}[args.route]

    def route(address):
        return subprocess.run(['/sbin/route', '-n', 'get', address], capture_output=True,
                              text=True, timeout=5).stdout

    try:
        addresses = [item[4][0] for item in socket.getaddrinfo(args.peer, 22, socket.AF_INET, socket.SOCK_STREAM)]
    except OSError:
        addresses = []
    for attempt in attempts:
        try:
            attempt(args, addresses, route)
        except (ValueError, OSError, subprocess.SubprocessError):
            continue
    if args.route == 'direct':
        raise SystemExit('Direct inference link unavailable; no alternative route selected')
    raise SystemExit(f'Inference link unavailable on route {args.route}; no other route selected')


if __name__ == '__main__':
    main()
