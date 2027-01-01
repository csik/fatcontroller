import queue

import pytest

from fatcontroller.plugins import m8
from fatcontroller.plugins.m8_screen import (DOWN, LEFT, OPTION, RIGHT, SHIFT, UP, Lost, Screen,
                                             read_filter, read_volumes)

COLUMNS = ['SONG', 'CHAIN', 'PHRASE', 'INST', 'TABLE']


class FakePort:
    """An M8 that, like the real one, only sends what has changed and misses an
    arrow pressed at the same moment as its shift key."""

    def __init__(self, at='SONG', track=1, empty=(6, 7, 8), ignore=1):
        self.at, self.track, self.empty, self.ignore = at, track, empty, ignore
        self.column, self.number, self.keys = 0 if at == 'MIXER' else COLUMNS.index(at), 5, 0
        self.values = {1: 0x5F, 0x21: 0xC0, 0x50: 0xDB}
        self.out, self.drawn, self.pressed = bytearray(), {}, []

    in_waiting = property(lambda self: len(self.out))

    def read(self, n):
        data, self.out = bytes(self.out[:n]), self.out[n:]
        return data

    def close(self):
        pass

    def write(self, data):
        if data == b'R':
            if self.ignore:
                self.ignore -= 1
            else:
                self.drawn = {}
                self.draw()
        elif data[:1] == b'C':
            before, self.keys = self.keys, data[1]
            self.pressed.append(self.keys)
            arrow = self.keys & (LEFT | RIGHT | UP | DOWN)
            held = self.keys & (SHIFT | OPTION)
            if arrow and not before & arrow and (not held or before & held):
                self.press(arrow, held)
                self.draw()

    def press(self, arrow, held):
        side = {LEFT: -1, RIGHT: 1}.get(arrow, 0)
        if held == OPTION and self.at == 'INST':
            self.number = max(0, min(127, self.number + (side or {UP: 16, DOWN: -16}[arrow])))
        elif held == SHIFT:
            if arrow == DOWN and self.at != 'MIXER':
                self.at = 'MIXER'
            elif arrow == UP and self.at == 'MIXER':
                self.at = COLUMNS[self.column]
            elif side and self.at != 'MIXER' \
                    and not (self.at == 'CHAIN' and side == 1 and self.track in self.empty):
                self.column = max(0, min(4, self.column + side))
                self.at = COLUMNS[self.column]
        elif not held and self.at == 'SONG':
            self.track = max(1, min(8, self.track + side))

    def draw(self):
        rows = {y: '' for y in range(24)}
        title = {'CHAIN': 'CHAIN 10*', 'INST': f'INST. {self.number:02X}'}
        rows[3] = ' ' + title.get(self.at, self.at)
        if self.at == 'SONG':
            rows[5] = '    1  2  3  4  5  6  7  8'
        if self.at == 'CHAIN':
            for y in range(6, 22):
                rows[y] = f' {y - 6:X} ' + ('10 00' if y == 6 and self.track not in self.empty
                                            else '-- 00')
        if self.at == 'MIXER':
            rows[12] = ' E0 FF E0 FF BB E0 C0 DB'
        if self.at == 'INST' and self.number in self.values:
            rows[18] = ' FILTER  ' + ('00OFF' if self.number == 0x21 else '05LP>HP')
            rows[19] = f' CUTOFF  {self.values[self.number]:02X}'
            rows[20] = ' RES     20'
        for y, text in rows.items():
            for x, char in enumerate(text.ljust(40)):
                odd = self.at == 'SONG' and y == 5 and x == 1 + 3 * self.track
                cell = '}' if char == '0' else char, b'\xC0\xDB\x01' if odd else b'\1\2\3'
                if self.drawn.get((y, x)) != cell:
                    self.drawn[y, x] = cell
                    px, py = x * 12, y * 14
                    packet = bytes((0xFD, ord(cell[0]), px & 255, px >> 8, py & 255, py >> 8)) \
                        + cell[1] + bytes(3)
                    self.out += packet.replace(b'\xDB', b'\xDB\xDD') \
                        .replace(b'\xC0', b'\xDB\xDC') + b'\xC0'


def started(**options):
    screen = Screen('', FakePort(**options))
    screen.start()
    return screen, screen.port


@pytest.mark.parametrize('at', ['SONG', 'CHAIN', 'PHRASE', 'INST', 'TABLE', 'MIXER'])
def test_captures_from_any_page_and_goes_back(at):
    screen, port = started(at=at)
    assert list(screen.volumes().values()) == [0xE0, 0xFF, 0xE0, 0xFF, 0xBB, 0xE0, 0xC0, 0xDB]
    assert screen.filters([1, 0x21, 0x50, 0x60]) \
        == {1: (0x5F, 0x20), 0x21: None, 0x50: (0xDB, 0x20), 0x60: None}
    assert (port.at, port.number, port.track, port.keys) == (at, 5, 1, 0)


def test_goes_round_an_empty_chain():
    screen, port = started(track=7)
    assert screen.filters([1]) == {1: (0x5F, 0x20)}
    assert (port.at, port.track) == ('SONG', 7)


def test_never_presses_edit():
    screen, port = started(track=7)
    screen.filters([1, 0x50]), screen.volumes()
    assert not any(keys & 1 for keys in port.pressed)


def test_an_empty_song_is_reported_and_left_as_it_was():
    screen, port = started(track=3, empty=range(1, 9))
    with pytest.raises(Lost):
        screen.filters([1])
    assert port.at == 'SONG'


def test_reading_other_pages_finds_nothing():
    assert read_volumes({12: '05 12 -- 00 -- -- -- -- --'}) == {}
    assert read_filter({5: 'TYPE    MIDI OUT'}) is None


def test_tracks_sharing_an_instrument_share_a_cc():
    ccs = m8.controls({'instruments': '01 21 01 -- -- -- -- --'})
    assert ccs['cutoff.1'] == ccs['cutoff.3'] == 102 and ccs['cutoff.2'] == 103
    assert 'cutoff.4' not in ccs and ccs['volume.8'] == 27


def test_every_captured_port_gets_an_answer():
    said = []
    reader = m8.Reader('', {1: 1, 2: 0x60}, lambda *e: said.append(e), Screen('', FakePort()))
    reader.screen.start()
    reader.find(('resonance.1', 'cutoff.1', 'cutoff.2', 'cutoff.8', 'volume.1'))
    assert dict((p, v) for _, p, v in said) == {
        'resonance.1': 0x20 / 255, 'cutoff.1': 0x5F / 255,
        'cutoff.2': 'NO FILT', 'cutoff.8': 'NO FILT',
        'volume.1': 0xE0 / 255}
    with pytest.raises(queue.Empty):
        reader.wanted.get_nowait()


def test_no_cc_is_sent_while_option_is_down():
    """The M8 would map it to whatever the cursor is on."""
    screen, port = started()
    seen, write = [], port.write

    def spy(data):
        if data[:1] == b'C' and data[1] & OPTION:
            seen.append(screen.option_up.locked())
        write(data)

    port.write = spy
    screen.filters([1, 0x21])
    assert seen and all(seen) and not screen.option_up.locked()
