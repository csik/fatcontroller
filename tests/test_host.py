"""These use real processes, so they take a few seconds."""
import json
import time
from types import SimpleNamespace

import pytest

import misbehaving
from fatcontroller import patch
from fatcontroller.host import Host
from fatcontroller.show import Show
from fatcontroller.timeline import Timeline


class Rig:
    def __init__(self, folder, *names, **settings):
        self.folder, self.news, self.events = folder, [], []
        self.options = dict(
            plugins={n: 'misbehaving:Awkward' for n in names}, watch=misbehaving.watch,
            settings={n: {'cable': str(folder / n), 'diary': str(folder / f'{n}.txt'),
                          **settings} for n in names})
        for n in names:
            self.plug(n)
        self.longest = 0

    def host(self):
        self.driver = Host(on_event=lambda *e: self.events.append(e),
                           on_state=lambda *s: self.news.append(s), **self.options)
        self.poll = self.driver.poll
        return self.driver

    def plug(self, name, text=''):
        (self.folder / name).write_text(text)

    def unplug(self, name):
        (self.folder / name).unlink()

    def until(self, condition, limit=6):
        """Keep things running until something is true. Notes the longest pause."""
        end = time.perf_counter() + limit
        while not condition():
            began = time.perf_counter()
            assert began < end, f'it never happened. News: {self.news}'
            self.poll()
            self.longest = max(self.longest, time.perf_counter() - began)
            time.sleep(.002)

    def run_for(self, seconds):
        end = time.perf_counter() + seconds
        self.until(lambda: time.perf_counter() > end, seconds + 1)

    def states(self, name):
        return [s[1] for s in self.news if s[0] == name]

    def diary(self, name, what=None):
        path = self.folder / f'{name}.txt'
        lines = [json.loads(line) for line in path.read_text().splitlines()] \
            if path.exists() else []
        return [line for line in lines if what in (None, line[1])]


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv('FC_TEST', str(tmp_path))
    return lambda *names, **settings: Rig(tmp_path, *names, **settings)


def all_ready(rig, host):
    return lambda: all(s == 'ready' for s in host.states.values())


def test_unplug_and_return(rig):
    r = rig('a')
    with r.host() as host:
        r.until(all_ready(r, host))
        r.until(lambda: ('a', 'control', 'x', .25) in r.events)
        r.unplug('a')
        r.until(lambda: host.states['a'] == 'absent')
        host.set('a', 'x', .5, True)      # Nowhere to go
        r.plug('a')
        r.until(all_ready(r, host))
        r.run_for(.2)
    assert r.states('a') == ['ready', 'absent', 'ready']
    assert r.diary('a', 'send') == []
    assert r.diary('a')[-1][1] == 'close'


def test_quick_swap_is_noticed(rig):
    r = rig('a')
    with r.host() as host:
        r.until(all_ready(r, host))
        r.unplug('a')
        (r.folder / 'spare').write_text('')  # So the new file can't reuse the old ID
        r.plug('a')
        r.until(lambda: r.states('a') == ['ready', 'absent', 'ready'])


def test_stuck_device_holds_up_nobody_and_gets_the_latest_value(rig):
    r = rig('stuck', 'fine')
    with r.host() as host:
        r.until(all_ready(r, host))
        host.set_timeline(Timeline(120, time.perf_counter() + .1))
        r.longest = 0
        host.set('stuck', 'y', .1, True)
        r.run_for(.1)
        for i in range(100):
            host.set('stuck', 'x', i / 100, True)
        r.until(lambda: host.states['stuck'] == 'stuck')
        r.until(lambda: host.states['stuck'] == 'ready')
        r.run_for(.3)
        late = host.late['fine']
    assert r.longest < .05
    assert late < .005
    assert [line[3] for line in r.diary('stuck', 'send')] == [.1, .99]
    ticks = [line[2] for line in r.diary('fine', 'tick')]
    assert ticks == list(range(len(ticks))) and len(ticks) > 90


def test_crash_starts_again_without_disturbing_others(rig):
    r = rig('bad', 'fine')
    with r.host() as host:
        r.until(all_ready(r, host))
        host.set('bad', 'y', .2, True)
        r.until(lambda: r.states('bad') == ['ready', 'crashed', 'absent', 'ready']
                or r.states('bad') == ['ready', 'crashed', 'ready'])
    assert r.states('fine') == ['ready']


def test_error_closes_the_device_and_tries_again(rig):
    r = rig('a')
    with r.host() as host:
        r.until(all_ready(r, host))
        host.set('a', 'y', .3, True)
        r.until(lambda: r.states('a') == ['ready', 'failed', 'ready'])
    why = next(n[2] for n in r.news if n[1] == 'failed')
    assert 'bad value' in why and 'misbehaving.py:' in why
    assert [line[1] for line in r.diary('a')] == ['open', 'send', 'close', 'open', 'close']


def test_device_that_will_not_open_is_retried(rig):
    r = rig('a')
    r.plug('a', 'broken')
    with r.host() as host:
        r.until(lambda: host.states['a'] == 'failed')
        r.plug('a', 'ok')
        r.until(all_ready(r, host))


def test_sleep_lets_go_and_sets_up_again(rig):
    r = rig('a')
    with r.host() as host:
        r.until(all_ready(r, host))
        (r.folder / 'asleep').write_text('')
        r.until(lambda: host.states['a'] == 'absent')
        r.run_for(.8)
        assert host.states['a'] == 'absent'
        (r.folder / 'asleep').unlink()
        r.until(all_ready(r, host))


def test_clock_is_steady_and_a_late_device_joins_in_place(rig):
    r = rig('a', 'b', notices=True)
    with r.host() as host:
        r.until(all_ready(r, host))
        start = time.perf_counter() + .1
        host.set_timeline(Timeline(120, start))
        r.run_for(.6)
        r.unplug('b')
        r.run_for(.3)
        r.plug('b')
        r.until(all_ready(r, host))
        r.run_for(.5)
        host.set_timeline(None)
        r.run_for(.2)
    a, b = r.diary('a', 'tick'), r.diary('b', 'tick')
    assert [t[2] for t in a] == list(range(len(a)))
    for ticks in (a, b):
        assert max(abs(t[0] - (start + t[2] / 48)) for t in ticks) < .01
    missed = set(range(b[-1][2])) - {t[2] for t in b}
    assert 30 < len(missed) < 70           # Nothing was sent late to make up for it
    assert r.diary('a')[-2][1] == 'stopped'


def test_show_joins_it_all_together(rig, tmp_path):
    r = rig('synth', 'desk')
    info = {'awkward': misbehaving.Awkward.info}
    loaded = patch.parse('''
bpm: 240
devices: {synth: awkward, desk: awkward}
values: {synth.x: 40%}
scenes: {base: [], other: []}
cues: [{at: bar 2, push: other}]
''', info)
    said, log = [], SimpleNamespace(lines=[], flush=lambda: None)
    log.write = log.lines.append
    with Show(loaded, log, said.append, **r.options) as show:
        r.poll = show.step
        r.until(lambda: show.engine.ready == {'synth', 'desk'})
        show.transport('play')
        r.until(lambda: show.engine.stack == ['base', 'other'], 3)
        show.panic()
        show.transport('stop')
        r.unplug('synth')
        r.until(lambda: show.engine.missing() == {'synth'})
    assert ('x', .4) in [tuple(line[2:]) for line in r.diary('synth', 'send')]
    assert r.diary('desk', 'panic')
    assert any('bar 2' in s.lower() and 'other' in s for s in said)
    assert any(json.loads(line)['event'] == 'panic' for line in log.lines)
