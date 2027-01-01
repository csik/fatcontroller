"""Starts a process for each device, and keeps an eye on them.

Nothing here waits for a device. A state is one of:

- absent: not connected
- ready: in use
- failed: the plugin raised an error. It will be tried again
- stuck: it isn't answering. It gets the latest values if it recovers
- crashed: its process died. It will be started again
"""
import multiprocessing as mp
import time

from . import hardware, worker
from .mailbox import Mailbox

STUCK = 1       # Seconds of silence. macOS can hold a device up for 2 to 4
HOPELESS = 15   # Then start its process again
RESTART = (0.5, 2, 5)


class _Child:
    def __init__(self, context, target, *args):
        self.conn, theirs = context.Pipe()
        self.process = context.Process(target=target, args=(*args, theirs), daemon=True)
        self.process.start()
        theirs.close()
        self.mail = Mailbox(self.conn)
        self.heard = self.started = time.perf_counter()

    def messages(self):
        """Everything it has said. Raises EOFError if it has died."""
        while self.conn.poll():
            try:
                yield self.conn.recv()
            except OSError:
                raise EOFError from None
            self.heard = time.perf_counter()

    def kill(self):
        self.process.kill()
        self.process.join(1)
        self.conn.close()


class Host:
    """`on_event(device, kind, port_id, value)` and `on_state(device, state, why)`
    are called from `poll`."""

    def __init__(self, plugins: dict[str, str], on_event, on_state,
                 settings: dict[str, dict] = {}, watch=hardware.watch):
        self.plugins, self.settings, self.watch = plugins, settings, watch
        self.on_event, self.on_state = on_event, on_state
        self.context = mp.get_context('spawn')
        self.states = {name: 'absent' for name in plugins}
        self.late = {name: 0.0 for name in plugins}  # Worst clock lateness, seconds
        self.crashes = {name: 0 for name in plugins}
        self.restart_at = {name: 0.0 for name in plugins}
        self.children: dict[str, _Child] = {}
        self.before_stuck = {}
        self.timeline = None
        self.watcher = None

    def __enter__(self):
        self.poll()
        return self

    def __exit__(self, *_):
        for child in self.children.values():
            child.mail.put(('quit',))
        deadline = time.perf_counter() + 3
        for child in self.children.values():
            child.process.join(max(0, deadline - time.perf_counter()))
            child.kill()
        if self.watcher:
            self.watcher.kill()

    def set(self, device: str, port_id: str, value: float, latest_only: bool):
        """Ignored unless the device is in use, as it gets everything on arrival."""
        if device in self.children and self.in_use(device):
            self.children[device].mail.put(('set', port_id, value),
                                           key=port_id if latest_only else None)

    def capture(self, device: str, port_ids: tuple[str, ...]):
        if device in self.children and self.in_use(device):
            self.children[device].mail.put(('capture', port_ids))

    def strip(self, device: str, port_id: str, strip):
        if device in self.children and self.in_use(device):
            self.children[device].mail.put(('strip', port_id, strip), key=('strip', port_id))

    def light(self, device: str, port_id: str, color):
        if device in self.children and self.in_use(device):
            self.children[device].mail.put(('light', port_id, color), key=('light', port_id))

    def panic(self):
        for child in self.children.values():
            child.mail.put(('panic',))

    def set_timeline(self, timeline):
        """None means stopped."""
        self.timeline = timeline
        for child in self.children.values():
            child.mail.put(('timeline', timeline))

    def in_use(self, device) -> bool:
        return 'ready' in (self.states[device], self.before_stuck.get(device))

    def poll(self):
        """Deal with any news. Call this often."""
        now = time.perf_counter()
        self._poll_watcher()
        for name in self.plugins:
            child = self.children.get(name)
            if not child:
                if now >= self.restart_at[name]:
                    self._start(name)
                continue
            try:
                for what, *details in child.messages():
                    self._hear(name, what, details)
            except EOFError:
                self._crashed(name, 'its process stopped')
                continue
            silence = time.perf_counter() - child.heard
            # A new process says nothing until it has loaded
            if silence > HOPELESS:
                self._crashed(name, f'it did not answer for {HOPELESS} seconds')
            elif silence > STUCK and name not in self.before_stuck \
                    and child.heard > child.started:
                self.before_stuck[name] = self.states[name]
                self._change(name, 'stuck', 'it is not answering')

    def _poll_watcher(self):
        if not self.watcher:
            self.watcher = _Child(self.context, self.watch)
        try:
            for kind, news in self.watcher.messages():
                for child in self.children.values():
                    child.mail.put((kind, news), key='hardware' if kind == 'hardware' else None)
                    if kind == 'power':
                        child.heard = time.perf_counter()
        except EOFError:
            self.watcher.kill()
            self.watcher = None

    def _start(self, name):
        child = _Child(self.context, worker.run, self.plugins[name],
                       self.settings.get(name, {}))
        child.mail.put(('timeline', self.timeline))
        self.children[name] = child

    def _hear(self, name, what, details):
        if name in self.before_stuck:
            self._change(name, self.before_stuck.pop(name), 'it is answering again')
        if what == 'event' and self.states[name] == 'ready':
            self.on_event(name, *details)
        elif what == 'state':
            self._change(name, *details)
        elif what == 'alive':
            self.late[name] = max(self.late[name], *details)

    def _crashed(self, name, why):
        child = self.children.pop(name)
        if time.perf_counter() - child.started > 60:
            self.crashes[name] = 0
        wait = RESTART[min(self.crashes[name], len(RESTART) - 1)]
        self.crashes[name] += 1
        self.restart_at[name] = time.perf_counter() + wait
        self.before_stuck.pop(name, None)
        child.kill()
        self._change(name, 'crashed', why)

    def _change(self, name, state, why=''):
        if state != self.states[name]:
            self.states[name] = state
            self.on_state(name, state, why)
