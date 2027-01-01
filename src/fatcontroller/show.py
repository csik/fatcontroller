"""Performs a patch: joins the engine, the devices and time."""
import json
import time

from . import describe
from .device import Kind, plugin_path
from .engine import Engine
from .host import Host
from .patch import Patch
from .timeline import Timeline


SCREENS = 0.03  # How often to update small screens, in seconds


class Show:
    def __init__(self, patch: Patch, log=None, say=print, **host_options):
        self.patch, self.logfile, self.say = patch, log, say
        self.engine = Engine(patch, self.send, self.panic, self.transport, self.capture)
        host_options.setdefault('settings', patch.settings)
        self.shown = {}  # What each small screen and light has been told
        self.next_look = 0
        if 'plugins' not in host_options:
            host_options['plugins'] = {name: plugin_path(plugin)
                                       for name, plugin in patch.plugins.items()}
        self.host = Host(on_event=self.event, on_state=self.state, **host_options)
        self.timeline: Timeline | None = None
        self.start_bar = 1
        self.said = None
        self.began = time.perf_counter()

    def __enter__(self):
        self.host.__enter__()
        return self

    def __exit__(self, *details):
        self.host.__exit__(*details)

    def step(self):
        """Call this often."""
        self.host.poll()
        if self.timeline:
            self.engine.at_bar(self.timeline.bar(time.perf_counter()))
        if time.perf_counter() >= self.next_look:
            self.next_look = time.perf_counter() + SCREENS
            self.look()
        scene = list(self.engine.stack), self.engine.next_cue
        if scene != self.said:
            self.said = scene
            self.log('scenes', stack=scene[0])
            self.say('\n'.join([f'{self.where()}{" + ".join(self.engine.stack)}',
                                *(f'  {s}' for s in describe.route_sentences(self.engine))]))

    def look(self):
        """Keep small screens and lights up to date, sending only what changes."""
        for tell, wanted in ((self.host.strip, describe.strips(self.engine)),
                             (self.host.light, describe.lights(self.engine))):
            for address, what in wanted.items():
                if address[0] in self.engine.ready and self.shown.get(address, 0) != what:
                    self.shown[address] = what
                    tell(*address, what)

    def capture(self, targets):
        for device in dict.fromkeys(t[0] for t in targets):
            self.host.capture(device, tuple(p for d, p in targets if d == device))

    def where(self) -> str:
        if not self.timeline:
            return ''
        return f'Bar {max(self.start_bar, int(self.timeline.bar(time.perf_counter())))}: '

    def send(self, address, value):
        device, port_id = address
        self.host.set(device, port_id, value,
                      latest_only=self.patch.port(address).kind is Kind.CONTROL)

    def panic(self):
        self.log('panic')
        self.host.panic()

    def transport(self, verb):
        now = time.perf_counter()
        if verb == 'play' and not self.timeline:
            # A moment's notice, so that every device can start together
            self.timeline = Timeline(self.patch.bpm, now + 0.1, (self.start_bar - 1) * 4)
            self.engine.jump(self.start_bar)
        elif verb == 'stop':
            self.timeline = None
        else:
            return
        self.log(verb)
        self.say('Playing' if self.timeline else 'Stopped')
        self.host.set_timeline(self.timeline)

    def event(self, device, kind, port_id, value):
        address = device, port_id
        if kind == 'control':
            self.engine.control(address, value)
        elif kind == 'button':
            self.engine.button(address, value)
        elif kind == 'touch':
            self.engine.touch(address, value)
        elif kind == 'wheel':
            self.engine.wheel(address, value)
        elif kind == 'value':
            self.log('value', target='.'.join(address), value=value)
            self.engine.learned(address, value)

    def state(self, device, state, why):
        self.log('device', device=device, state=state, why=why)
        self.say(f'{self.where()}{device} is {state}' + (f': {why}' if why else ''))
        if state == 'ready' and device not in self.engine.ready:
            self.shown = {a: w for a, w in self.shown.items() if a[0] != device}
            self.engine.connected(device)
        elif state in ('absent', 'failed', 'crashed') and device in self.engine.ready:
            self.engine.disconnected(device)

    def log(self, event, **details):
        if self.logfile:
            entry = {'t': round(time.perf_counter() - self.began, 3), 'event': event}
            self.logfile.write(json.dumps(entry | details) + '\n')
            self.logfile.flush()
