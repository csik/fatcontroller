"""The fatcontroller command."""
import argparse
import json
import sys

from . import describe, patch
from .device import find_plugins


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='fatcontroller', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    devices = commands.add_parser('devices', help='list the device plugins')
    devices.add_argument('--json', action='store_true', help='full details, as data')
    for name, words in (('check', 'look for problems in a patch'),
                        ('show', 'print a cue sheet for a patch')):
        commands.add_parser(name, help=words).add_argument('patch')
    args = parser.parse_args(argv)

    plugins, broken = find_plugins()
    for name, reason in broken.items():
        print(f'The {name} plugin did not load. {reason}', file=sys.stderr)
    if args.command == 'devices':
        if args.json:
            print(json.dumps(describe.devices_as_data(plugins), indent=2))
        else:
            for name, info in sorted(plugins.items()):
                print(f'{name}: {info.description}')
        return 0
    try:
        loaded = patch.load(args.patch, plugins)
    except OSError as error:
        print(f'Could not read {args.patch}: {error.strerror}', file=sys.stderr)
        return 1
    except patch.PatchError as error:
        print(f'{args.patch} has {len(error.problems)} problem(s):', file=sys.stderr)
        for problem in error.problems:
            print(f'  {problem}', file=sys.stderr)
        return 1
    if args.command == 'check':
        print(f'{args.patch} is fine: {len(loaded.scenes)} scenes, {len(loaded.cues)} cues')
    else:
        print(describe.cue_sheet(loaded))
    return 0
