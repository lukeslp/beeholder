"""Artifact commands run before owner configuration, keys or receiver startup."""
from pathlib import Path

from . import artifacts


def add_commands(subparsers):
    root = subparsers.add_parser('artifacts', help='Inspect explicit private Android upgrade candidates')
    root.add_argument('--sdk', type=Path)
    root.add_argument('--java-home', type=Path)
    sub = root.add_subparsers(dest='artifact_action', required=True)
    create = sub.add_parser('create', help='Create a new manifest from explicit expected identities and build receipts')
    create.add_argument('--spec', type=Path, required=True)
    create.add_argument('--output', type=Path, required=True)
    inspect = sub.add_parser('inspect', help='Offline content, package and signature verification; no device access')
    inspect.add_argument('--manifest', type=Path, required=True)
    inspect.add_argument('--candidate', choices=tuple(artifacts.PACKAGES))
    for name in ('check', 'install'):
        command = sub.add_parser(name, help='Explicit selected-USB-phone compatibility check' if name == 'check' else 'Explicit verified in-place install')
        command.add_argument('--manifest', type=Path, required=True)
        command.add_argument('--candidate', choices=tuple(artifacts.PACKAGES), required=True)
        command.add_argument('--target-file', type=Path, help='Existing private selection made by phone target')
        command.add_argument('--allow-new', action='store_true', help='Permit first installation when the package is absent')
        if name == 'install':
            command.add_argument('--reviewed-manifest', required=True, help='Exact digest returned by offline inspect')


def run(args):
    tools = artifacts.AndroidTools(args.sdk, args.java_home)
    if args.artifact_action == 'create':
        return artifacts.create_manifest(args.spec, args.output, tools=tools)
    if args.artifact_action == 'inspect':
        return artifacts.inspect_manifest(args.manifest, tools=tools, candidate=args.candidate)
    return artifacts.device_operation(args.manifest, args.candidate, tools=tools,
                                     install=args.artifact_action == 'install',
                                     reviewed=getattr(args, 'reviewed_manifest', None),
                                     allow_new=args.allow_new, target=args.target_file)
