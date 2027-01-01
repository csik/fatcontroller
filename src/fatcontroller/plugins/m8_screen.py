"""Reads a Dirtywave M8's screen over USB, and presses its keys to change page.

The M8 doesn't send its settings as MIDI, so this is how we find them out. It
only sends characters that have changed, so we keep a copy of the whole screen.

`EDIT` changes the song, so nothing here ever presses it.
"""
import re
import threading
import time

import serial

LEFT, UP, DOWN, SHIFT, RIGHT, OPTION = 0x80, 0x40, 0x20, 0x10, 0x04, 0x02
OPPOSITE = {LEFT: RIGHT, RIGHT: LEFT, UP: DOWN, DOWN: UP}
CHAR_W, CHAR_H = 12, 14   # Pixels, on a Model:02
TITLE, VOLUMES = 3, 12    # Rows of text
MIDDLE = ('SONG', 'CHAIN', 'PHRASE', 'INSTRUMENT', 'TABLE')  # Left to right


class Lost(Exception):
    """We couldn't get to a page."""


def read_volumes(rows: dict[int, str]) -> dict[int, int]:
    """Track volumes from the text of the mixer page."""
    found = re.findall(r'\b[0-9A-F]{2}\b', rows.get(VOLUMES, '')[:25])
    return {i: int(v, 16) for i, v in enumerate(found, 1)} if len(found) == 8 else {}


def read_setting(rows: dict[int, str], name: str) -> int | None:
    """A setting from the text of an instrument's page."""
    for text in rows.values():
        if match := re.search(rf'\b{name} +([0-9A-F]{{2}})\b', text):
            return int(match[1], 16)
    return None


def read_filter(rows: dict[int, str]) -> tuple[int, int] | None:
    """Cutoff and resonance, or None if the filter is off or there isn't one."""
    on = any(re.search(r'\bFILTER +[0-9A-F]{2}(?!OFF)\S', text) for text in rows.values())
    values = read_setting(rows, 'CUTOFF'), read_setting(rows, 'RES')
    return values if on and None not in values else None


def page_name(title: str) -> str:
    if re.match(r'INST\. ?[0-9A-F]{2}\b', title):
        return 'INSTRUMENT'
    return title.split()[0] if title else ''


class Screen:
    """Not for use by several threads at once, except for `option_up`."""

    def __init__(self, path: str, port=None):
        self.port = port or serial.Serial(path, 115200, timeout=.005, write_timeout=1,
                                          exclusive=True)
        self.buffer, self.escaped = bytearray(), False
        self.cells: dict[tuple[int, int], tuple[str, bytes, bytes]] = {}
        # Hold this while sending CCs. One that arrives while OPTION is down gets
        # mapped to whatever the cursor is on
        self.option_up = threading.Lock()
        self.version = 0  # Goes up when the text changes

    def start(self):
        """Ask for the whole screen. The M8 sometimes ignores the first request."""
        self.port.write(b'D')
        self.pump(.05)
        self.cells.clear()
        self.port.write(b'E')
        for _ in range(8):
            self.pump(.05)
            self.port.write(b'R')
            if self.wait(lambda: len(self.cells) >= 800 and self.title, .5):
                return
        raise Lost('the M8 did not send its screen')

    def close(self):
        try:
            self.port.write(b'C\0')
            self.port.write(b'D')
        finally:
            self.port.close()

    # Reading

    def pump(self, seconds: float = 0):
        """Take in what the M8 sends, for at least this long."""
        end = time.perf_counter() + seconds
        while True:
            self.feed(self.port.read(max(1, min(4096, self.port.in_waiting))))
            if time.perf_counter() >= end:
                return

    def feed(self, data: bytes):
        for byte in data:  # SLIP framing
            if byte == 0xC0:
                self.packet(bytes(self.buffer))
                self.buffer.clear()
                self.escaped = False
            elif byte == 0xDB:
                self.escaped = True
            else:
                self.buffer.append({0xDC: 0xC0, 0xDD: 0xDB}.get(byte, byte)
                                   if self.escaped else byte)
                self.escaped = False

    def packet(self, p: bytes):
        if len(p) == 12 and p[0] == 0xFD:  # Draw a character
            place = (p[4] | p[5] << 8) // CHAR_H, (p[2] | p[3] << 8) // CHAR_W
            cell = chr(p[1]).replace('}', '0'), p[6:9], p[9:12]
            if self.cells.get(place) != cell:
                self.cells[place] = cell
                if place[0] < 19 and place[1] < 30:  # Not the notes being played
                    self.version += 1

    def rows(self) -> dict[int, str]:
        return {y: ''.join(self.cells.get((y, x), ' ')[0] for x in range(40)).rstrip()
                for y in range(24)}

    @property
    def title(self) -> str:
        return ''.join(self.cells.get((TITLE, x), ' ')[0] for x in range(26)).strip()

    @property
    def page(self) -> str:
        return page_name(self.title)

    def wait(self, condition, seconds: float) -> bool:
        end = time.perf_counter() + seconds
        while not condition():
            if time.perf_counter() > end:
                return False
            self.pump()
        return True

    def settle(self, quiet: float = .025, limit: float = .3):
        """Wait for a page to finish drawing."""
        end = time.perf_counter() + limit
        while time.perf_counter() < end:
            before = self.version
            self.pump(quiet)
            if self.version == before:
                return

    # Keys

    def hold(self, keys: int, seconds: float):
        self.port.write(bytes((0x43, keys)))
        self.pump(seconds)

    def press(self, key: int, with_key: int = 0):
        """The M8 misses an arrow pressed at the same moment as its shift key."""
        if with_key & OPTION:
            with self.option_up:
                self.pump(.01)  # For the last CC to arrive
                self._press(key, with_key)
        else:
            self._press(key, with_key)

    def _press(self, key: int, with_key: int):
        if with_key:
            self.hold(with_key, .02)
        self.hold(with_key | key, .05)
        if with_key:
            self.hold(with_key, .02)
        self.hold(0, .02)

    def turn(self, key: int, with_key: int = SHIFT) -> bool:
        """Press something that should change the title. True if it did."""
        for _ in range(3):
            before = self.title
            self.press(key, with_key)
            if self.wait(lambda: self.title != before, .5):
                self.settle()
                return True
        return False

    def go(self, page: str, trail: list):
        """Walk to the mixer or instrument page, adding each step to `trail`."""
        for _ in range(10):
            here = self.page
            if here == page:
                return
            if page == 'MIXER':
                key = UP if here.startswith('EFFECT') else DOWN
            elif here in MIDDLE:
                key = RIGHT if MIDDLE.index(here) < MIDDLE.index(page) else LEFT
            else:
                key = UP if here == 'MIXER' or here.startswith('EFFECT') else DOWN
            if here == 'CHAIN' and key == RIGHT and self.empty_chain():
                self.find_chain(trail)
                continue
            if not self.turn(key):
                break
            trail.append((key, SHIFT))
        raise Lost(f'could not get from the {self.title or "unknown"} page to {page.lower()}')

    def back(self, trail: list):
        while trail:
            key, with_key = trail.pop()
            if with_key:
                self.turn(OPPOSITE[key], with_key)
            else:
                self.press(OPPOSITE[key])

    def empty_chain(self) -> bool:
        rows = self.rows()
        return all(rows[y][3:5] in ('--', '') for y in range(6, 22))

    def find_chain(self, trail: list):
        """The M8 won't go right from an empty chain, so find another track whose
        chain has something in it. From the chain page, and back to it."""
        self.turn(LEFT)
        trail.append((LEFT, SHIFT))
        track = self.song_track()
        for key, count in ((RIGHT, 8 - track), (LEFT, 7)):
            for _ in range(count):
                self.press(key)
                trail.append((key, 0))
                if self.turn(RIGHT):
                    trail.append((RIGHT, SHIFT))
                    if not self.empty_chain():
                        return
                    self.turn(LEFT)
                    trail.append((LEFT, SHIFT))
        raise Lost('the song is empty here, so there is no way to the instrument page')

    def song_track(self) -> int:
        """The track the cursor is on. Its number is a different color."""
        numbers = {t: self.cells[5, 1 + 3 * t][1] for t in range(1, 9)}
        odd = [t for t, color in numbers.items()
               if list(numbers.values()).count(color) == 1]
        if len(odd) != 1:
            raise Lost('could not find the cursor on the song page')
        return odd[0]

    # Settings

    def volumes(self) -> dict[int, int]:
        """All eight track volumes. Goes to the mixer and back."""
        trail = []
        try:
            self.go('MIXER', trail)
            self.wait(lambda: read_volumes(self.rows()), .3)
            return read_volumes(self.rows())
        finally:
            self.back(trail)

    @property
    def instrument(self) -> int | None:
        match = re.match(r'INST\. ?([0-9A-F]{2})\b', self.title)
        return int(match[1], 16) if match else None

    def select(self, number: int):
        """Show another instrument, from the instrument page."""
        for _ in range(40):
            # The title can be half drawn
            self.wait(lambda: self.instrument is not None, .3)
            here = self.instrument
            if here == number:
                return
            if here is None:
                break
            away = number - here
            if abs(away) > 8 and 0 <= here + (16 if away > 0 else -16) <= 0x7F:
                key = UP if away > 0 else DOWN  # 16 at a time
            else:
                key = RIGHT if away > 0 else LEFT
            if not self.turn(key, OPTION):
                break
        raise Lost(f'could not show instrument {number:02X}')

    def filters(self, instruments, found=lambda number, values: None) -> dict:
        """Cutoff and resonance by instrument, or None if its filter is off or
        missing. Visits each page, and goes back. Calls `found` as soon as it has
        each one, as this takes a while."""
        trail, values, first = [], {}, None
        try:
            self.go('INSTRUMENT', trail)
            self.wait(lambda: self.instrument is not None, .3)
            first = self.instrument
            order = sorted(set(instruments))
            if order and abs(order[-1] - first) < abs(order[0] - first):
                order.reverse()
            for number in order:
                self.select(number)
                values[number] = read_filter(self.rows())
                found(number, values[number])
            return values
        finally:
            if first is not None:
                self.select(first)
            self.back(trail)
