"""Dirtywave M8. Settings are changed with MIDI CCs, which have to be mapped once
in each song, and read from its screen. See docs/m8.md.

Run `python -m fatcontroller.plugins.m8 --help` for help with the mapping.
"""
import os
import queue
import sys
import threading
import time

import mido

from ..device import Device, DeviceInfo, Option, Port
from .m8_screen import Lost, Screen, read_filter, read_volumes

PORT = 'M8'
VOLUME_CC, CUTOFF_CC, RESONANCE_CC = 20, 102, 110  # And the seven after each. These have no other meaning
NO_FILTER = 'NO FILT'
ECHO = 0.5  # Seconds for our own change to appear on its screen


def to_cc(value: float) -> int:
    return round(value * 127)


def instruments(settings: dict) -> dict[int, int]:
    """Which instrument each track's filter belongs to."""
    words = settings.get('instruments', '').split()
    return {i: int(w, 16) for i, w in enumerate(words, 1) if w != '--'}


def controls(settings: dict) -> dict[str, int]:
    """The CC for each port. Tracks sharing an instrument share its CC, as the M8
    only lets a setting have one."""
    tracks = instruments(settings)
    first = {}
    for track, number in tracks.items():
        first.setdefault(number, track)
    return {**{f'volume.{i}': VOLUME_CC + i - 1 for i in range(1, 9)},
            **{f'cutoff.{t}': CUTOFF_CC + first[n] - 1 for t, n in tracks.items()},
            **{f'resonance.{t}': RESONANCE_CC + first[n] - 1 for t, n in tracks.items()}}


def channel(settings: dict) -> int:
    return int(settings.get('channel', 16)) - 1


class M8(Device):
    info = DeviceInfo(
        name='Dirtywave M8',
        description='Track volumes, and the filter cutoff and resonance of an instrument '
                    'for each track.',
        ports=(*(Port(f'volume.{i}', f'Track {i} volume', target=True, high=255,
                      readable=True, short='VOL', hexadecimal=True) for i in range(1, 9)),
               *(Port(f'cutoff.{i}', f'Track {i} cutoff', target=True, high=255,
                      readable=True, short='CUTOFF', hexadecimal=True) for i in range(1, 9)),
               *(Port(f'resonance.{i}', f'Track {i} resonance', target=True, high=255,
                      readable=True, short='RES', hexadecimal=True) for i in range(1, 9))),
        quirks=(
            'Each setting needs a CC mapping in the M8 song. See docs/m8.md.',
            'To read its settings we flip through its pages, so its own keys should be '
            'left alone for a moment when a scene is loaded.',
            'A filter belongs to an instrument, so tracks sharing one share its filter.',
            'CCs have 128 steps and the M8 has 256, so a fader moves in steps of two.',
            'Only one program can use its screen, so close m8c and the like.',
            'It does not follow the clock yet.'),
        options={
            'instruments': Option('the instrument each of the 8 tracks plays, or --',
                                  r'(?:(?:[0-7][0-9A-Fa-f]|--)(?: +|$)){8}',
                                  '01 21 32 40 50 -- -- --'),
            'channel': Option('a MIDI channel from 1 to 16', r'[1-9]|1[0-6]', '16')})

    def __init__(self, emit, settings):
        super().__init__(emit, settings)
        self.tracks, self.ccs = instruments(settings), controls(settings)
        self.channel = channel(settings)
        self.output = self.path = self.reader = None

    def find(self, hardware):
        output = next((p for p in hardware.outputs if p.name == PORT), None)
        serial = hardware.serial[0] if hardware.serial else None
        return (output, serial) if output and serial else None

    def open(self, connection):
        output, self.path = connection
        self.output = mido.open_output(output.display)
        self.reader = Reader(self.path, self.tracks, self.emit)
        self.reader.start()

    def close(self):
        reader, self.reader = self.reader, None
        output, self.output = self.output, None
        if reader:
            reader.stop()
        if output:
            output.close()

    def still_there(self):
        return os.path.exists(self.path)  # It goes before the MIDI port does

    def idle(self, now):
        if self.reader.error:
            raise self.reader.error

    def send(self, port_id, value):
        if port_id in self.ccs:
            with self.reader.screen.option_up:  # A wait of a tenth of a second at most
                self.reader.sent[port_id] = time.perf_counter()
                self.output.send(mido.Message(
                    'control_change', channel=self.channel, control=self.ccs[port_id],
                    value=to_cc(value)))

    def capture(self, port_ids):
        self.reader.wanted.put(port_ids)


class Reader(threading.Thread):
    """Watches the screen, and flips through pages when asked."""

    def __init__(self, path, tracks: dict[int, int], emit, screen=None):
        super().__init__(daemon=True)
        self.screen = screen or Screen(path)
        self.tracks, self.emit = tracks, emit
        self.wanted = queue.Queue()
        self.sent: dict[str, float] = {}   # When we last changed each setting
        self.known: dict[str, int | str] = {}
        self.error = None
        self.stopping = False
        self.seen = -1

    def stop(self):
        self.stopping = True
        self.join(4)

    def run(self):
        try:
            self.screen.start()
            while not self.stopping:
                before = self.screen.version
                self.screen.pump(.03)
                try:
                    self.find(self.wanted.get_nowait())
                except queue.Empty:
                    # Only look at a page that has finished drawing
                    if self.screen.version == before != self.seen:
                        self.seen = before
                        self.notice()
        except Exception as error:  # Raised again by `idle`
            self.error = error
        finally:
            try:
                self.screen.close()
            except OSError:
                pass

    def tell(self, port_id, native):
        self.known[port_id] = native
        self.emit('value', port_id, native if native == NO_FILTER else native / 255)

    def notice(self):
        """Something was changed on the M8 itself, or by us."""
        for port_id, native in self.visible().items():
            if native != self.known.get(port_id):
                self.known[port_id] = native
                if time.perf_counter() - self.sent.get(port_id, -ECHO) >= ECHO:
                    self.tell(port_id, native)

    def visible(self) -> dict[str, int | str]:
        rows = self.screen.rows()
        if self.screen.page == 'MIXER':
            return {f'volume.{i}': v for i, v in read_volumes(rows).items()}
        if self.screen.page != 'INSTRUMENT':
            return {}
        return self.filter_ports(self.screen.instrument, read_filter(rows))

    def filter_ports(self, number, values) -> dict[str, int | str]:
        cutoff, resonance = values or (NO_FILTER, NO_FILTER)
        return {f'{kind}.{t}': value for t, n in self.tracks.items() if n == number
                for kind, value in (('cutoff', cutoff), ('resonance', resonance))}

    def find(self, port_ids):
        """Answers for every port, whatever happens."""
        left = set(port_ids)

        def answer(port_id, native):
            if port_id in left:
                left.discard(port_id)
                self.tell(port_id, native)

        def found(number, values):
            for port_id, value in self.filter_ports(number, values).items():
                answer(port_id, value)

        for port_id in port_ids:
            kind, _, track = port_id.partition('.')
            if kind != 'volume' and int(track) not in self.tracks:
                answer(port_id, NO_FILTER)
        try:
            if any(p.startswith('volume') for p in port_ids):
                for i, value in self.screen.volumes().items():
                    answer(f'volume.{i}', value)
            numbers = [n for t, n in self.tracks.items()
                       if left & {f'cutoff.{t}', f'resonance.{t}'}]
            if numbers:
                self.screen.filters(numbers, found)
        except Lost as problem:
            print(f'M8: {problem}', file=sys.stderr)
        finally:
            for port_id in left:
                self.emit('value', port_id, None)


def main():
    """Map the M8's volumes and filters to the CCs we send."""
    import argparse
    import glob

    from .m8_mapping import map_setting

    p = argparse.ArgumentParser(description='Map the volumes and filters in the song that is '
                                            'open on the M8. Save the song afterwards to keep '
                                            'them. Leave its keys alone meanwhile.')
    p.add_argument('instruments', nargs='?', default='-- -- -- -- -- -- -- --',
                   help='as in the patch, such as "01 21 32 40 50 -- -- --"')
    p.add_argument('--channel', type=int, default=16)
    p.add_argument('--only', nargs='*', help='just these, such as volume.1')
    a = p.parse_args()
    settings = {'instruments': a.instruments, 'channel': a.channel}
    tracks, ccs = instruments(settings), controls(settings)
    paths = glob.glob('/dev/cu.usbmodem*')
    if not paths:
        sys.exit('The M8 is not connected')
    failed, done = [], set()
    with mido.open_output(PORT) as output:
        screen = Screen(paths[0])
        try:
            screen.start()
            for port_id, cc in ccs.items():
                if cc in done or a.only and port_id not in a.only:
                    continue
                done.add(cc)
                kind, _, track = port_id.partition('.')
                number = tracks.get(int(track)) if kind != 'volume' else None
                setting = 'CUTOFF' if kind == 'cutoff' else 'RES'
                try:
                    value = map_setting(screen, output, channel(settings), cc,
                                        int(track), number, setting)
                    print(f'{port_id} is CC {cc}. Its value is {value:02X}', flush=True)
                except Lost as problem:
                    failed.append(port_id)
                    print(f'{port_id} was not mapped: {problem}', flush=True)
        finally:
            screen.close()
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
