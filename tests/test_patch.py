from pathlib import Path

import pytest

from fatcontroller import describe, patch
from fatcontroller.device import find_plugins

PLUGINS, BROKEN = find_plugins()
EXAMPLE = Path(__file__).parent.parent / 'examples/squeeze.yaml'
HEAD = '''devices:
  desk: fake-controller
  synth: fake-synth
scenes:
  base:
'''


def problems(text):
    with pytest.raises(patch.PatchError) as caught:
        patch.parse(text, PLUGINS)
    return caught.value.problems


def test_plugins_load():
    assert not BROKEN
    assert 'fake-synth' in PLUGINS


def test_example_reads_as_sentences():
    sheet = describe.cue_sheet(patch.load(EXAMPLE, PLUGINS))
    assert 'Fader 1: volume, until bar 33' in sheet
    assert ('Fader 1: bass cutoff + lead resonance (invert) + '
            'reface cutoff (scale 20..90), until bar 49') in sheet
    assert sheet.rstrip().endswith('Fader 1: volume')


@pytest.mark.parametrize('line, expected', [
    ('desk.fader.1 synth.volume', 'a route looks like'),
    ('desk.fader.99 -> synth.volume', 'desk has no "fader.99"'),
    ('mixer.fader.1 -> synth.volume', 'no device called "mixer"'),
    ('desk.fader.1 -> loudness', '"loudness" is not in "names"'),
    ('synth.volume -> synth.cutoff', 'only receives'),
    ('desk.fader.1 -> desk.fader.2', 'only sends'),
    ('desk.fader.1 -> synth.volume | wobble', 'there is no "wobble"'),
    ('desk.fader.1 -> synth.volume | scale 20..200', 'does not work for Volume'),
    ('desk.fader.1 -> [synth.volume, synth.volume]', 'already sets synth.volume, on line 6'),
    ('desk.fader.1 -> panic', 'needs a button'),
    ('desk.button.1 -> push nowhere', 'no scene called "nowhere"'),
])
def test_route_problems_say_what_and_where(line, expected):
    found = problems(HEAD + f'    - {line}\n')
    assert len(found) == 1
    assert found[0].startswith('line 6: ') and expected in found[0]


def test_every_problem_is_reported_at_once():
    assert len(problems(HEAD + '    - desk.fader.1 -> nope\n    - a\n'
                               'bpm: fast\nsenes: {}\n')) == 4


@pytest.mark.parametrize('text, expected', [
    ('', 'empty'),
    ('a: [', 'not valid YAML'),
    (HEAD + '  base:\n', 'line 6: "base" is here twice'),
    (HEAD + 'cues:\n  - at: bar 9\n    push: x\n', 'no scene called "x"'),
    (HEAD + 'cues:\n  - at: bar 9\n  \n', 'does nothing'),
    (HEAD + 'cues:\n  - {at: bar 9, pop: base}\n  - {at: bar 5, pop: base}\n', 'in order'),
    (HEAD + 'values:\n  synth.volume: 200\n', 'goes from 0 to 127'),
    (HEAD.replace('fake-synth', 'moog'), 'no "moog" plugin'),
])
def test_other_problems(text, expected):
    assert any(expected in p for p in problems(text))


def test_plugin_data_is_complete():
    data = {d['plugin']: d for d in describe.devices_as_data(PLUGINS)}
    detune = data['fake-synth']['ports'][3]
    assert detune['range'] == [-50, 50] and detune['use_as'] == ['target']
