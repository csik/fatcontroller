import pytest

from fatcontroller import patch
from fatcontroller.device import find_plugins
from fatcontroller.engine import Engine
from fatcontroller.timeline import Timeline

PLUGINS, _ = find_plugins()
PATCH = '''
devices: {desk: fake-controller, knobs: fake-knobs, synth: fake-synth}
names: {volume: synth.volume, cutoff: synth.cutoff, resonance: synth.resonance}
values: {volume: 80%, cutoff: 50%}
scenes:
  base:
    - desk.fader.1 -> volume
    - desk.fader.2 -> resonance
    - knobs.knob.1 -> volume
    - desk.button.1 -> toggle squeeze
    - desk.button.2 -> next cue
    - desk.button.3 -> freeze
    - desk.button.4 -> panic
  squeeze:
    - desk.fader.1 -> [cutoff, resonance | invert]
    - knobs.knob.1 -> cutoff | scale 0%..50%
cues:
  - {at: bar 33, push: squeeze}
  - {at: bar 49, pop: squeeze}
  - {at: go, push: squeeze}
  - {at: bar 65, pop: squeeze}
'''
FADER, FADER2, KNOB = ('desk', 'fader.1'), ('desk', 'fader.2'), ('knobs', 'knob.1')
VOLUME, CUTOFF, RESONANCE = (('synth', p) for p in ('volume', 'cutoff', 'resonance'))


class Rig:
    def __init__(self):
        self.sent, self.panics = [], 0
        self.engine = Engine(patch.parse(PATCH, PLUGINS),
                             lambda a, v: self.sent.append((a, round(v, 3))), self.panic)
        for device in ('desk', 'knobs', 'synth'):
            self.engine.connected(device)
        self.sent.clear()

    def panic(self):
        self.panics += 1

    def take(self):
        sent, self.sent = self.sent, []
        return sent

    def press(self, number):
        self.engine.button(('desk', f'button.{number}'), True)
        self.engine.button(('desk', f'button.{number}'), False)


@pytest.fixture
def rig():
    return Rig()


def test_fader_has_a_new_job_for_a_while_then_returns(rig):
    e = rig.engine
    e.control(FADER, .7)
    assert rig.take() == [(VOLUME, .7)]
    e.at_bar(32.9)
    assert rig.take() == []
    e.at_bar(33)
    assert (FADER, .5) in rig.take()      # Moves to show the cutoff
    e.control(FADER, .2)
    assert rig.take() == [(CUTOFF, .2), (RESONANCE, .8), (FADER2, .8)]
    e.at_bar(49)
    assert rig.take() == [(FADER, .7)]    # Back to the volume, which never changed


def test_scene_change_never_changes_the_sound(rig):
    rig.engine.at_bar(33)
    rig.engine.at_bar(49)
    assert all(address[0] != 'synth' for address, _ in rig.take())


def test_controls_a_scene_does_not_mention_are_left_alone(rig):
    rig.engine.at_bar(33)
    assert FADER2 not in dict(rig.take())
    rig.engine.control(FADER2, .4)
    assert (RESONANCE, .4) in rig.take()


def test_knob_waits_until_it_reaches_the_value(rig):
    e = rig.engine
    for x in (.1, .5, .7):
        e.control(KNOB, x)
    assert rig.take() == []
    e.control(KNOB, .9)                   # Passes 0.8
    assert (VOLUME, .9) in rig.take()
    e.at_bar(33)                          # Cutoff is at 50%, the top of its scale
    e.control(KNOB, .95)
    assert rig.take()[-1] != (CUTOFF, .475)
    e.control(KNOB, 1)
    assert (CUTOFF, .5) in rig.take()


def test_moving_a_fader_makes_a_knob_with_the_same_job_wait(rig):
    e = rig.engine
    e.control(KNOB, .8)
    e.control(FADER, .2)
    rig.take()
    e.control(KNOB, .81)
    assert rig.take() == []


def test_fader_held_during_a_change_nudges_then_moves_when_released(rig):
    e = rig.engine
    e.control(FADER, .8)
    e.touch(FADER, True)
    e.control(FADER, .8)
    rig.take()
    e.at_bar(33)
    assert rig.take() == []               # No fighting the hand, and no jump
    e.control(FADER, .76)                 # A twentieth of the way down
    value = pytest.approx(.5 * .95)
    assert (('synth', 'cutoff'), value) in rig.take()
    e.touch(FADER, False)
    assert rig.take() == [(FADER, value)]


def test_buttons(rig):
    rig.press(1)
    assert rig.engine.stack == ['base', 'squeeze']
    rig.press(1)
    assert rig.engine.stack == ['base']
    rig.press(4)
    assert rig.panics == 1


def test_freeze_stops_bars_but_not_the_performer(rig):
    e = rig.engine
    rig.press(3)
    e.at_bar(40)
    assert e.stack == ['base']
    rig.press(2)
    assert e.stack == ['base', 'squeeze']


def test_cue_done_early_by_hand_does_not_repeat(rig):
    rig.press(2)
    rig.press(1)
    rig.engine.at_bar(33)
    assert rig.engine.stack == ['base']


def test_go_holds_back_later_cues(rig):
    e = rig.engine
    e.at_bar(64)
    assert (e.stack, e.next_cue) == (['base'], 2)
    rig.press(2)
    assert e.stack == ['base', 'squeeze']
    e.at_bar(65)
    assert e.stack == ['base']


@pytest.mark.parametrize('bar, stack, next_cue', [
    (1, ['base'], 0), (40, ['base', 'squeeze'], 1), (50, ['base'], 2), (70, ['base'], 4)])
def test_jump_gives_the_right_scenes(rig, bar, stack, next_cue):
    rig.press(1)
    rig.engine.jump(bar)
    assert (rig.engine.stack, rig.engine.next_cue) == (stack, next_cue)


def test_returning_device_gets_the_present(rig):
    e = rig.engine
    e.disconnected('desk')
    e.disconnected('synth')
    assert e.missing() == {'desk', 'synth'}
    e.at_bar(33)
    rig.take()
    e.connected('desk')
    assert (FADER, .5) in rig.take()
    e.connected('synth')
    assert dict(rig.take())[VOLUME] == .8


def test_unplugged_while_touched_is_not_stuck(rig):
    e = rig.engine
    e.touch(FADER, True)
    e.disconnected('desk')
    e.connected('desk')
    assert (FADER, .8) in rig.take()


def test_timeline_keeps_its_place_when_the_speed_changes():
    t = Timeline(120, at_time=10)
    assert t.bar(10) == 1 and t.bar(12) == 2
    faster = t.with_bpm(240, 12)
    assert faster.bar(12) == 2 and faster.bar(13) == 3
    assert faster.time_of_bar(3) == 13
