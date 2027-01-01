"""Maps a setting on the M8 to a CC, by holding OPTION on it while sending one."""
import re

import mido

from .m8_screen import (DOWN, LEFT, MIDDLE, OPTION, RIGHT, UP, VOLUMES, Lost, Screen, read_setting,
                        read_volumes)

MESSAGE = 22  # The row where the M8 says what it has done


def accent(screen: Screen) -> bytes:
    """The color of what the cursor is on, which depends on the theme."""
    trail = []
    try:
        while screen.page != 'SONG':
            key = LEFT if screen.page in MIDDLE else \
                UP if screen.page == 'MIXER' or screen.page.startswith('EFFECT') else DOWN
            if not screen.turn(key):
                raise Lost('could not get to the song page')
            trail.append((key, 0x10))
        return screen.cells[5, 1 + 3 * screen.song_track()][1]
    finally:
        screen.back(trail)


def cursor(screen: Screen, color: bytes) -> list[tuple[int, int]]:
    return sorted(place for place, (char, ink, _) in screen.cells.items()
                  if ink == color and char != ' ' and 4 < place[0] < MESSAGE and place[1] < 34)


def move_to(screen: Screen, color: bytes, row: int, column: int):
    """Press arrows until the cursor is on the value at a place on the screen."""
    for _ in range(40):
        here = cursor(screen, color)
        if (row, column) in here:
            return
        if not here:
            raise Lost('could not find the cursor')
        y, x = here[-1]
        key = (DOWN if y < row else UP) if y != row else (RIGHT if x < column else LEFT)
        screen.press(key)
        screen.wait(lambda: cursor(screen, color) != here, .2)
    raise Lost('could not reach it with the cursor')


def map_setting(screen: Screen, output, channel: int, cc: int, track: int,
                instrument: int | None, name: str = 'CUTOFF') -> int:
    """Map a track's volume, or a named setting of an instrument if given one. Returns
    the value afterwards, which should be within a step of what it was."""
    color = accent(screen)
    if instrument is None:
        screen.go('MIXER', [])
        row, column = VOLUMES, 1 + 3 * (track - 1)
        read = lambda: read_volumes(screen.rows()).get(track)
    else:
        screen.go('INSTRUMENT', [])
        screen.select(instrument)
        places = {y: m.start(1) for y, text in screen.rows().items()
                  if (m := re.search(rf'\b{name} +([0-9A-F]{{2}})\b', text))}
        if not places:
            raise Lost(f'instrument {instrument:02X} has no {name}')
        row, column = next(iter(places.items()))
        read = lambda: read_setting(screen.rows(), name)
    screen.wait(lambda: read() is not None, .5)
    before = read()
    if before is None:
        raise Lost('could not read its value')
    move_to(screen, color, row, column)
    said = lambda: 'ASSIGNED' in screen.rows()[MESSAGE]
    screen.wait(lambda: not said(), 6)  # It may still be showing the last one
    for _ in range(3):  # It sometimes ignores the first try
        try:
            screen.hold(OPTION, .15)
            output.send(mido.Message('control_change', channel=channel, control=cc,
                                     value=round(before * 127 / 255)))
            if screen.wait(said, .7):
                return read()
        finally:
            screen.hold(0, .2)
    raise Lost('the M8 did not confirm it. It may already be mapped: look for it in '
               'Project > MIDI mappings, and delete it there')
