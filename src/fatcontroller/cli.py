"""The fatcontroller command."""
import argparse
import json
import sys
import time
from pathlib import Path

from . import describe, patch
from .device import find_plugins
from .realtime import go_realtime
from .show import Show


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='fatcontroller', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    devices = commands.add_parser('devices', help='list the device plugins')
    devices.add_argument('--json', action='store_true', help='full details, as data')
    for name, words in (('check', 'look for problems in a patch'),
                        ('show', 'print a cue sheet for a patch')):
        commands.add_parser(name, help=words).add_argument('patch')
    runner = commands.add_parser('run', help='perform a patch. Ctrl-C stops it')
    runner.add_argument('patch')
    runner.add_argument('--play', action='store_true', help='start playing once every required device is ready')
    runner.add_argument('--bar', type=int, default=1, help='where play starts from')
    runner.add_argument('--log', type=Path, help='add what happens to this file')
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
    elif args.command == 'show':
        print(describe.cue_sheet(loaded))
    else:
        run(loaded, args)
    return 0


def run(loaded, args):
    log = args.log.open('a') if args.log else None
    with Show(loaded, log) as show:
        show.start_bar = args.bar
        go_realtime(0.005)
        try:
            waiting = args.play
            while True:
                show.step()
                if waiting and not show.engine.missing():
                    waiting = False
                    show.transport('play')
                time.sleep(0.002)
        except KeyboardInterrupt:
            print('\nStopping')
