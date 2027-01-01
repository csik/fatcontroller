"""Runs one device, in a process of its own."""
import importlib
import math
import signal
import threading
import time
import traceback

from .mailbox import Mailbox
from .realtime import SPIN, go_realtime, wait_until

STEADY = 0.5     # A device has to stay this long before we use it
IDLE = 0.1       # How often to do housekeeping
TICKS = 24       # Per beat
RETRY = (1, 2, 5)  # Seconds to wait after each failure in a row


def run(path: str, settings: dict, conn):
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # The host tells us when to stop
    module, _, name = path.partition(':')
    Worker(getattr(importlib.import_module(module), name), settings, conn).run()


class Worker:
    def __init__(self, plugin, settings, conn):
        self.conn, self.out = conn, Mailbox(conn)
        self.early, self.early_lock = [], threading.Lock()
        self.device = plugin(self.emit, settings)
        self.connection = None     # What `find` last returned
        self.since = math.inf      # When we first saw it there
        self.ready = self.opening = self.asleep = False
        self.failures, self.retry_at = 0, 0
        self.timeline, self.next_tick = None, 0
        self.worst_late = 0

    def emit(self, kind, port_id, value):
        with self.early_lock:
            if not self.ready:
                self.early.append((kind, port_id, value))  # Until we say it is ready
                return
        self.deliver(kind, port_id, value)

    def deliver(self, kind, port_id, value):
        self.out.put(('event', kind, port_id, value),
                     key=(kind, port_id) if kind in ('control', 'value') else None)

    def state(self, state, why=''):
        self.out.put(('state', state, why))

    def run(self):
        go_realtime(0.005)
        self.state('absent')
        next_idle = 0
        try:
            while True:
                now = time.perf_counter()
                if now >= next_idle:
                    next_idle = now + IDLE
                    self.out.put(('alive', self.worst_late), key='alive')
                    self.worst_late = 0
                    if self.ready:
                        self.attempt(self.device.idle, now)
                if self.ready and not self.attempt(self.device.still_there):
                    self.lose('it stopped responding')
                due = self.tick_due(now)
                left = min(due - SPIN, next_idle) - now
                # Sleeping for half of what is left keeps us from waking late
                if self.conn.poll(max(0, left / 2 if due < math.inf else left)):
                    if not self.handle(*self.conn.recv()):
                        break
                elif due - time.perf_counter() <= SPIN:
                    self.worst_late = max(self.worst_late, wait_until(due) - due)
                    self.attempt(self.device.tick, self.next_tick)
                    self.next_tick += 1
        except (EOFError, OSError):
            pass  # The host has gone
        finally:
            self.attempt(self.device.close)
            self.out.close()
            self.out.thread.join(1)

    def tick_due(self, now) -> float:
        if not (self.timeline and self.ready and self.device.follows_clock):
            return math.inf
        return self.timeline.at_time + \
            (self.next_tick / TICKS - self.timeline.at_beat) * 60 / self.timeline.bpm

    def catch_up(self):
        """The next tick that is not in the past."""
        if self.timeline:
            beat = self.timeline.beat(time.perf_counter())
            self.next_tick = max(0, math.ceil(max(beat, self.timeline.at_beat) * TICKS))

    def handle(self, what, *details) -> bool:
        if what == 'quit':
            return False
        if what == 'hardware':
            self.look(*details)
        elif what == 'power':
            self.asleep = details[0] == 'sleeping'
            # Devices can forget everything while suspended, without ever seeming
            # to leave. So start again with all of them.
            self.lose('the computer is asleep' if self.asleep else 'the computer slept')
        elif what == 'timeline':
            was_playing, self.timeline = self.timeline, details[0]
            self.catch_up()
            if was_playing and not self.timeline and self.ready:
                self.attempt(self.device.stopped)
        elif self.ready and what == 'set':
            self.attempt(self.device.send, *details)
        elif self.ready and what in ('panic', 'capture', 'strip', 'light'):
            self.attempt(getattr(self.device, what), *details)
        return True

    def look(self, hardware):
        if self.asleep:
            return
        found = self.attempt(self.device.find, hardware)
        if found != self.connection:
            self.lose('it was unplugged')
            self.connection, self.since = found, hardware.looked
        # Judge by when we looked, so old news can't make a lost device look ready
        if (found is not None and not self.ready
                and hardware.looked - self.since >= STEADY
                and time.perf_counter() >= self.retry_at):
            self.early.clear()
            self.opening = True
            self.attempt(self.device.open, found)
            if self.opening:
                self.opening = False
                self.catch_up()
                self.state('ready')
                with self.early_lock:
                    for event in self.early:
                        self.deliver(*event)
                    self.early.clear()
                    self.ready = True

    def lose(self, why):
        self.since = time.perf_counter()
        if self.ready:
            self.ready = False
            self.state('absent', why)
            self.attempt(self.device.close)

    def attempt(self, method, *args):
        """Call into the plugin. If it fails, close the device and try later."""
        began = time.perf_counter()
        try:
            result = method(*args)
            if method == self.device.open:
                self.opened = began
            return result
        except Exception as error:
            if self.ready and began - getattr(self, 'opened', began) > 30:
                self.failures = 0  # It had been working for a while
            wait = RETRY[min(self.failures, len(RETRY) - 1)]
            self.failures += 1
            self.retry_at = time.perf_counter() + wait
            was_ready = self.ready or self.opening
            self.ready = self.opening = False
            place = traceback.extract_tb(error.__traceback__)[-1]
            self.state('failed', f'{type(error).__name__}: {error} '
                                 f'({place.filename.rsplit("/", 1)[-1]}:{place.lineno})')
            if was_ready and method != self.device.close:
                self.attempt(self.device.close)
            return None
