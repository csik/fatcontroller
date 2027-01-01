"""PreSonus FaderPort 8, in its native "Studio One" mode.

It doesn't report its own motors moving, so everything a fader sends was done by
hand. It does expect its host to confirm where a fader was left, and to say
something every second.

It can miss a message when many arrive at once, as when a scene changes. So we
keep repeating what each strip and light should show, a little at a time.
"""
import mido

from ..device import Device, DeviceInfo, Kind, Port, Strip

PORT = 'PreSonus FP8'  # What it calls itself, even if it was renamed
SYSEX = (0x00, 0x01, 0x06, 0x02)
WORDS, MENU = 0x06, 0x09  # Screen layouts: small, large, small; and seven small lines
CLEAR, INVERTED = 0x10, 0x04
BAR_FILL, BAR_OFF = 2, 4
TOUCH = 0x68
WHEELS = {0x3C: 'wheel', 0x10: 'pan-knob'}
COLORED = {'select', 'bypass', 'macro', 'link', 'audio', 'vi', 'bus', 'vca', 'all', 'read',
           'write', 'trim', 'touch', 'latch', 'off'}
BUTTONS = {
    'arm': 0x00, 'solo-clear': 0x01, 'mute-clear': 0x02, 'bypass': 0x03, 'macro': 0x04,
    'link': 0x05, 'shift-left': 0x06, 'pan-press': 0x20,
    **{f'{kind}.{i + 1}': first + i for kind, first in
       (('solo', 0x08), ('mute', 0x10), ('select', 0x18)) for i in range(8)},
    'track': 0x28, 'send': 0x29, 'pan': 0x2A, 'edit-plugins': 0x2B, 'prev': 0x2E,
    'next': 0x2F, 'channel': 0x36, 'zoom': 0x37, 'scroll': 0x38, 'bank': 0x39,
    'master': 0x3A, 'click': 0x3B, 'section': 0x3C, 'marker': 0x3D, 'audio': 0x3E,
    'vi': 0x3F, 'bus': 0x40, 'vca': 0x41, 'all': 0x42, 'shift-right': 0x46, 'read': 0x4A,
    'write': 0x4B, 'trim': 0x4C, 'touch': 0x4D, 'latch': 0x4E, 'off': 0x4F,
    'wheel-press': 0x53, 'loop': 0x56, 'rewind': 0x5B, 'fast-forward': 0x5C, 'stop': 0x5D,
    'play': 0x5E, 'record': 0x5F, 'footswitch': 0x66,
}
NAMES = {note: name for name, note in BUTTONS.items()}


def _label(name):
    return name.replace('-', ' ').replace('.', ' ').capitalize()


class FaderPort8(Device):
    info = DeviceInfo(
        name='PreSonus FaderPort 8',
        description='Eight motorized, touch sensitive faders with screens, and many buttons.',
        ports=(*(Port(f'fader.{i}', f'Fader {i}', source=True, motorized=True, strip=True)
                 for i in range(1, 9)),
               *(Port(name, _label(name), Kind.BUTTON, source=True) for name in BUTTONS),
               Port('wheel', 'Wheel', Kind.WHEEL, source=True),
               Port('pan-knob', 'Pan knob', Kind.WHEEL, source=True)),
        quirks=('It has to be in Studio One mode: hold the first two Select buttons while '
                'switching it on to choose.',
                'Each Select button shows the color of what its fader controls.'))

    def __init__(self, emit, settings):
        super().__init__(emit, settings)
        self.input = self.output = None
        self.pitch = {}
        self.layout = {}
        self.strips = {}
        self.lit = {}
        self.used = set()  # Buttons we have lit at some time
        self.repeat = 0  # The strip whose turn it is
        self.next_alive = 0

    def find(self, hardware):
        found = tuple(next((p for p in ports if p.name == PORT), None)
                      for ports in (hardware.inputs, hardware.outputs))
        return None if None in found else found

    def open(self, connection):
        source, target = connection
        self.layout.clear()
        self.strips.clear()
        self.lit.clear()
        self.output = mido.open_output(target.display)
        self.idle(0)
        self.blank()
        self.input = mido.open_input(source.display, callback=self.receive)

    def close(self):
        source, self.input = self.input, None
        target, self.output = self.output, None
        if source:
            source.close()
        if target:
            self.output = target
            try:
                self.blank()
            finally:
                self.output = None
                target.close()

    def blank(self):
        for i in range(8):
            self.strip(f'fader.{i + 1}', Strip())
        for name in BUTTONS:
            self.light(name, None)

    def idle(self, now):
        if now >= self.next_alive:
            self.next_alive = now + 1
            self.tell('polytouch', note=0, value=0)
        self.repeat_one()

    def repeat_one(self):
        i = self.repeat = (self.repeat + 1) % 8
        if i in self.strips:
            for line, (text, flags) in self.lines(self.strips[i]).items():
                self.write(i, line, text, flags)
            self.light(f'select.{i + 1}', self.strips[i].color)
        if i == 0:
            for name in sorted(self.used):
                if not name.startswith('select.'):  # Those go with their strips
                    self.light(name, self.lit.get(name))

    def write(self, i, line, text, flags):
        self.sysex(0x12, i, line, flags, *text.encode('ascii', 'replace'))

    def tell(self, kind, **details):
        if self.output:
            self.output.send(mido.Message(kind, **details))

    def sysex(self, *data):
        self.tell('sysex', data=SYSEX + data)

    # From the FaderPort, on the MIDI thread

    def receive(self, m):
        if m.type == 'pitchwheel' and m.channel < 8:
            self.pitch[m.channel] = m.pitch
            self.emit('control', f'fader.{m.channel + 1}', (m.pitch + 8192) / 16383)
        elif m.type in ('note_on', 'note_off'):
            down = m.type == 'note_on' and m.velocity > 0
            fader = m.note - TOUCH
            if 0 <= fader < 8:
                if not down and fader in self.pitch:  # Or it goes back where it was
                    self.tell('pitchwheel', channel=fader, pitch=self.pitch[fader])
                self.emit('touch', f'fader.{fader + 1}', down)
            elif m.note in NAMES:
                self.emit('button', NAMES[m.note], down)
        elif m.type == 'control_change' and m.control in WHEELS:
            steps = m.value & 0x3F
            self.emit('wheel', WHEELS[m.control], -steps if m.value & 0x40 else steps)

    # To the FaderPort

    def send(self, port_id, value):
        fader = int(port_id.rpartition('.')[2]) - 1
        self.pitch[fader] = round(value * 16383) - 8192
        self.tell('pitchwheel', channel=fader, pitch=self.pitch[fader])

    def strip(self, port_id, strip):
        i = int(port_id.rpartition('.')[2]) - 1
        layout = MENU if strip.menu else WORDS
        before = self.strips.get(i, Strip())
        if self.layout.get(i) != layout:
            self.layout[i] = layout
            self.sysex(0x13, i, layout | CLEAR)
            self.tell('control_change', control=0x38 + i,
                      value=BAR_OFF if strip.menu or strip.bar is None else BAR_FILL)
            before = None
        old = self.lines(before) if before else {}
        for line, (text, flags) in self.lines(strip).items():
            if old.get(line, ('', 0)) != (text, flags):
                self.write(i, line, text, flags)
        if before and (before.bar is None) != (strip.bar is None):
            self.tell('control_change', control=0x38 + i,
                      value=BAR_OFF if strip.bar is None else BAR_FILL)
        if strip.bar is not None:
            self.tell('control_change', control=0x30 + i, value=round(strip.bar * 127))
        if not before or before.color != strip.color:
            self.light(f'select.{i + 1}', strip.color)
        self.strips[i] = strip

    @staticmethod
    def lines(strip: Strip) -> dict:
        if strip.menu:
            return {n: (text, INVERTED if n == strip.chosen else 0)
                    for n, text in enumerate(strip.menu)}
        return {0: (strip.top, 0), 1: (strip.big, INVERTED if strip.unusable else 0),
                2: (strip.bottom, 0)}  # There is no strike-through

    def light(self, port_id, color):
        note = BUTTONS[port_id]
        self.lit[port_id] = color
        if color:
            self.used.add(port_id)
        if color and port_id.partition('.')[0] in COLORED:
            for channel, amount in enumerate(color, 1):
                self.tell('note_on', channel=channel, note=note, velocity=amount)
        self.tell('note_on', note=note, velocity=127 if color else 0)
