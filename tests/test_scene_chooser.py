import pytest

from fatcontroller import describe, patch
from fatcontroller.device import DeviceInfo, Kind, Option, Port
from fatcontroller.engine import Engine

DESK = DeviceInfo('Desk', '', (
    *(Port(f'fader.{i}', f'Fader {i}', source=True, motorized=True, strip=True)
      for i in (1, 2)),
    Port('track', 'Track', Kind.BUTTON, source=True), Port('read', 'Read', Kind.BUTTON, source=True),
    Port('wheel', 'Wheel', Kind.WHEEL, source=True)))
SYNTH = DeviceInfo('Synth', '', tuple(
    Port(f'{k}.{i}', f'{k} {i}', target=True, readable=True, high=255, hexadecimal=True)
    for k in ('volume', 'cutoff') for i in (1, 2)),
    options={'mode': Option('a or b', '[ab]', 'a')})
PLUGINS = {'desk': DESK, 'synth': SYNTH}
TEXT = '''
devices: {d: desk, m8: {plugin: synth, mode: a}}
scenes:
  VOL: ["d.fader.1..2 -> m8.volume.1..2 as VOL"]
  FAD: ["d.fader.1..2 -> m8.cutoff.1..2 as FAD"]
chooser: {open: d.track, turn: d.wheel, load: d.read, strip: d.fader.2}
'''
T, R, W, F1, F2 = (('d', p) for p in ('track', 'read', 'wheel', 'fader.1', 'fader.2'))


@pytest.fixture
def rig():
    sent, asked = [], []
    e = Engine(patch.parse(TEXT, PLUGINS), lambda a, v: sent.append((a, v)),
               capture=lambda t: asked.append(list(t)))
    e.sent, e.asked = sent, asked
    e.connected('d')
    e.connected('m8')
    for i, v in ((1, .5), (2, .6)):
        e.learned(('m8', f'volume.{i}'), v)
    return e


def test_ranges_labels_and_settings_are_read():
    p = patch.parse(TEXT, PLUGINS)
    assert [(r.source[1], r.target[1], r.label) for r in p.scenes['VOL']] \
        == [('fader.1', 'volume.1', 'VOL'), ('fader.2', 'volume.2', 'VOL')]
    assert p.settings == {'m8': {'mode': 'a'}}


@pytest.mark.parametrize('old, new, words', [
    ('volume.1..2', 'volume.1..3', 'same length'), ('as VOL', 'as VOLUMES!', 'too long'),
    ('mode: a', 'mode: c', 'a or b'), ('mode: a', 'colour: a', 'does not have'),
    ('turn: d.wheel', 'turn: d.read', 'needs a wheel'), ('open: d.track, ', '', 'needs "open"')])
def test_mistakes_are_explained(old, new, words):
    with pytest.raises(patch.PatchError, match=words):
        patch.parse(TEXT.replace(old, new), PLUGINS)


def test_faders_wait_for_captured_values_then_move(rig):
    assert rig.asked == [[('m8', 'volume.1'), ('m8', 'volume.2')]]
    assert (F1, .5) in rig.sent and not [a for a, _ in rig.sent if a[0] == 'm8']
    rig.sent.clear()
    rig.button(T, True), rig.wheel(W, 1), rig.button(R, True)
    assert rig.stack == ['FAD'] and rig.choosing is None
    rig.control(F1, .9)                     # Too soon, so it does nothing
    assert rig.sent == []
    rig.learned(('m8', 'cutoff.1'), .2)
    assert rig.sent == [(F1, .2)]
    rig.control(F1, .3)
    assert rig.sent[-1] == (('m8', 'cutoff.1'), .3)


def test_unreadable_value_lets_the_fader_take_over(rig):
    rig.button(T, True), rig.wheel(W, 1), rig.button(R, True)
    rig.learned(('m8', 'cutoff.1'), None)
    rig.control(F1, .7)
    assert rig.sent[-1] == (('m8', 'cutoff.1'), .7)


def test_loading_the_same_scene_captures_again(rig):
    rig.asked.clear()
    rig.button(T, True), rig.button(R, True)
    assert rig.asked == [[('m8', 'volume.1'), ('m8', 'volume.2')]]


def test_list_borrows_the_fader_and_gives_it_back(rig):
    rig.button(T, True)
    rig.wheel(W, 5)
    shown = describe.strips(rig)
    assert shown[F2].menu == ('VOL', 'FAD') and shown[F2].chosen == 1
    assert shown[F2].color == describe.WHITE and shown[F1].big == 'VOL'
    assert describe.lights(rig)[T]
    rig.sent.clear()
    rig.control(F2, .1)
    assert rig.sent == []
    rig.button(T, True)                     # Changed our mind
    assert rig.stack == ['VOL'] and rig.sent == [(F2, .6)]
    strip = describe.strips(rig)[F2]
    assert (strip.top, strip.big, strip.bottom) == ('m8', 'VOL', '99')
    assert not describe.lights(rig)[T]


def test_wheel_and_read_do_nothing_when_the_list_is_closed(rig):
    rig.wheel(W, 1), rig.button(R, True)
    assert rig.stack == ['VOL']


def test_change_on_the_device_moves_the_fader_unless_held(rig):
    rig.sent.clear()
    rig.learned(('m8', 'volume.1'), .8)
    assert rig.sent == [(F1, .8)]
    rig.touch(F1, True)
    rig.learned(('m8', 'volume.1'), .4)
    rig.control(F1, .81)
    assert rig.sent[-1] == (('m8', 'volume.1'), .81)


def test_losing_the_device_while_waiting(rig):
    rig.button(T, True), rig.wheel(W, 1), rig.button(R, True)
    rig.disconnected('m8')
    assert not rig.pending
    rig.sent.clear()
    rig.connected('m8')
    assert rig.pending and not rig.sent     # It keeps its own values


def test_target_without_effect_says_why_and_its_fader_rests(rig):
    rig.learned(('m8', 'volume.1'), 'NO FILT')
    rig.sent.clear()
    strip = describe.strips(rig)[F1]
    assert (strip.big, strip.bottom, strip.color, strip.unusable) \
        == ('VOL', 'NO FILT', describe.RED, True)
    rig.control(F1, .2)
    assert rig.sent == []
    rig.learned(('m8', 'volume.1'), .7)     # It was switched on, so it works again
    assert rig.sent == [(F1, .7)] and describe.strips(rig)[F1].big == 'VOL'


def test_fader_does_something_else_while_a_button_is_down():
    sent, asked, other = [], [], ('d', 'read')
    text = TEXT.replace('as FAD"', 'as FAD", "d.fader.1 while d.read -> m8.cutoff.2 as RES"') \
        .replace('scenes:', 'start: FAD\nscenes:')
    e = Engine(patch.parse(text, PLUGINS), lambda a, v: sent.append((a, v)),
               capture=lambda t: asked.extend(t))
    e.connected('d'), e.connected('m8')
    assert asked == [('m8', 'cutoff.1'), ('m8', 'cutoff.2')]   # Both, before it's pressed
    e.learned(('m8', 'cutoff.1'), .2), e.learned(('m8', 'cutoff.2'), .7)
    sent.clear()
    e.button(other, True)
    assert sent == [(F1, .7)] and describe.strips(e)[F1].big == 'RES'
    e.control(F1, .8)
    assert (('m8', 'cutoff.2'), .8) in sent and e.values['m8', 'cutoff.1'] == .2
    e.touch(F1, True)
    sent.clear()
    e.button(other, False)                  # Let go of the button before the fader
    e.control(F1, .85)                      # A quarter of the way to the top
    assert sent == [(('m8', 'cutoff.1'), pytest.approx(.4))]
    e.control(F1, 0)                        # The ends can be reached
    assert sent[-1] == (('m8', 'cutoff.1'), 0)
    e.control(F1, .5)
    assert sent[-1] == (('m8', 'cutoff.1'), .5)


def test_held_fader_goes_to_the_true_value_when_let_go(rig):
    rig.touch(F1, True)
    rig.control(F1, .51)
    rig.load('FAD')
    rig.learned(('m8', 'cutoff.1'), .2)
    rig.sent.clear()
    rig.control(F1, .255)
    assert rig.sent == [(('m8', 'cutoff.1'), pytest.approx(.1))]
    rig.touch(F1, False)
    assert rig.sent[-1] == (F1, pytest.approx(.1))


def test_catching_a_fader_while_its_motor_moves_does_not_jump(rig):
    rig.load('FAD')
    rig.learned(('m8', 'cutoff.1'), .9)     # It sets off from .5
    rig.sent.clear()
    rig.touch(F1, True)
    rig.control(F1, .6)                     # Caught on its way
    assert rig.sent == [(('m8', 'cutoff.1'), .9)]
    rig.control(F1, .3)
    assert rig.sent[-1] == (('m8', 'cutoff.1'), pytest.approx(.45))


def test_while_needs_a_button():
    with pytest.raises(patch.PatchError, match='needs a button'):
        patch.parse(TEXT.replace('1..2 -> m8.cutoff', '1..2 while d.wheel -> m8.cutoff'), PLUGINS)
