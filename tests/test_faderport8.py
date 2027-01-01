import mido
import pytest

from fatcontroller.device import Strip
from fatcontroller.plugins.faderport8 import FaderPort8


class Output:
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)

    def texts(self):
        return [(m.data[5], m.data[6], m.data[7], bytes(m.data[8:]).decode())
                for m in self.sent if m.type == 'sysex' and m.data[4] == 0x12]


@pytest.fixture
def desk():
    events = []
    desk = FaderPort8(lambda *e: events.append(e), {})
    desk.events, desk.output = events, Output()
    return desk


def test_released_fader_is_told_where_it_was_left(desk):
    desk.receive(mido.Message('note_on', note=0x69, velocity=127))
    desk.receive(mido.Message('pitchwheel', channel=1, pitch=8191))
    desk.receive(mido.Message('note_on', note=0x69, velocity=0))
    assert desk.events == [('touch', 'fader.2', True), ('control', 'fader.2', 1),
                           ('touch', 'fader.2', False)]
    assert desk.output.sent == [mido.Message('pitchwheel', channel=1, pitch=8191)]


def test_buttons_and_wheel(desk):
    desk.receive(mido.Message('note_on', note=0x28, velocity=127))
    desk.receive(mido.Message('control_change', control=0x3C, value=0x42))
    assert desk.events == [('button', 'track', True), ('wheel', 'wheel', -2)]


def test_list_and_words_share_a_strip(desk):
    desk.strip('fader.8', Strip(menu=('VOL', 'FAD'), chosen=1, color=(127, 127, 127)))
    assert desk.output.texts() == [(7, 0, 0, 'VOL'), (7, 1, 4, 'FAD')]
    desk.output.sent.clear()
    desk.strip('fader.8', Strip('m8', 'FAD', '80', .5))
    assert desk.output.texts() == [(7, 0, 0, 'm8'), (7, 1, 0, 'FAD'), (7, 2, 0, '80')]
    desk.output.sent.clear()
    desk.strip('fader.8', Strip('m8', 'FAD', '81', .51))
    assert desk.output.texts() == [(7, 2, 0, '81')]
