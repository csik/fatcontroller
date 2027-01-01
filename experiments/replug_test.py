"""What happens when devices are unplugged while the clock runs?

Press Play on the FaderPort 8 to start the clock and Stop to finish. Pressing
Play again restarts the M8 at the current bar. In between, unplug and reconnect things. The scribble strips show what the program
thinks is going on. Fader 8 moves by itself, to keep the port busy. The other
faders should return to where you left them when the FaderPort is reconnected.
"""
import argparse
import collections
import glob
import json
import math
import multiprocessing as mp
import os
import time
from pathlib import Path

import mido
import rtmidi

from clock_test import TICKS_PER_BEAT
from fatcontroller.macos import coremidi
from fatcontroller.macos import power as macpower
from fatcontroller.realtime import go_realtime, wait_until

TICKS_PER_BAR = TICKS_PER_BEAT * 4
POLL = 0.25    # Seconds between checks for devices
STEADY = 0.5   # A device has to stay this long before we use it
PLAY, STOP = 0x5E, 0x5D


def clock(bpm, rejoin, conn):
    """Clock one device, following a timeline shared by all of them.

    Opening and closing ports can block for 2 seconds while macOS deals with an
    unplugged device. So each device needs its own process, which only has to
    know when the timeline started.

    A device that comes back can rejoin in two ways, both in time with the bar:
    'restart' sends it to the current song position, which on the M8 also
    restarts tracks that were stopped in live mode. 'resume' only gives it the
    clock again, so it carries on from where it stalled.
    """
    interval = 60 / bpm / TICKS_PER_BEAT
    go_realtime(interval)
    port, join, playing, n, late = None, None, False, 0, 0
    serial = lost_at = None
    tick = mido.Message('clock')
    try:
        while True:
            while conn.poll(None if not playing else 0):
                command, *details = conn.recv()
                began = time.perf_counter()
                if command == 'quit':
                    return
                if command == 'play':
                    playing, n, origin = True, 0, details[0]
                    join = 'start'
                elif command == 'attach':
                    # The device can vanish while we open it. Keep time regardless.
                    name, serial = details
                    try:
                        port = mido.open_output(name)
                        if playing and rejoin == 'resume' and lost_at is not None:
                            join = 'resume'
                        else:
                            port.send(mido.Message('stop'))
                            join = 'wait' if playing else None
                    except Exception as error:
                        port = None
                        conn.send(('failed', f'{type(error).__name__}: {error}'))
                        continue
                elif command == 'detach' and port:
                    port.close()
                    port = None
                    if lost_at is None:
                        lost_at = n
                elif command == 'restart' and port:
                    port.send(mido.Message('stop'))
                    join = 'wait'
                conn.send((command, (time.perf_counter() - began) * 1000))
            behind = int((time.perf_counter() - origin) / interval)
            if not port and behind > n:
                n = behind  # We were held up, but nobody missed these ticks
            due = origin + n * interval
            late = max(late, wait_until(due) - due)
            # Sending to a missing device gives no error, but its serial port goes
            # at once. Noticing here tells us which tick it stalled on.
            if port and serial and lost_at is None and not os.path.exists(serial):
                lost_at = n
                conn.send(('stalled', n))
            if port and join == 'resume' and (n - lost_at) % TICKS_PER_BAR == 0:
                conn.send(('resumed', (n - lost_at) // TICKS_PER_BAR))
                join = lost_at = None
            if port and join != 'resume' and (lost_at is None or join):
                if join == 'start' and n == 0:
                    port.send(mido.Message('start'))
                    join = None
                elif join == 'wait' and (n + 6) % TICKS_PER_BAR == 0:
                    port.send(mido.Message('songpos', pos=(n + 6) // 6))
                    join = 'ready'
                elif join == 'ready' and n % TICKS_PER_BAR == 0:
                    port.send(mido.Message('continue'))
                    join = lost_at = None
                    conn.send(('joined', n // TICKS_PER_BAR + 1))
                port.send(tick)
            if n % TICKS_PER_BEAT == 0:
                conn.send(('late', late * 1000))
                late = 0
            n += 1
    except (EOFError, BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        if port:
            port.send(mido.Message('stop'))


def watch(serial, conn):
    """Report what is connected. macOS can take 2 seconds to answer just after a
    device is unplugged, so nothing else should have to wait for this."""
    try:
        while True:
            began = time.monotonic()
            # Making a client gets us an up to date list. Don't ask mido or
            # rtmidi for names: they fail if a port vanishes meanwhile.
            rtmidi.MidiIn().delete()
            ports = coremidi.inputs(), coremidi.outputs()
            conn.send((began, time.monotonic() - began, *ports, sorted(glob.glob(serial))))
            time.sleep(POLL)
    except (BrokenPipeError, KeyboardInterrupt):
        pass


def power(conn):
    try:
        macpower.listen(conn.send)
    except (BrokenPipeError, KeyboardInterrupt):
        pass


class Watched:
    """A device is absent, steadying or ready. Losing either direction counts,
    and so does being swapped for another device with the same name."""

    def __init__(self, name, port_name):
        self.name, self.port_name = name, port_name
        self.ports, self.since, self.ready = None, None, False

    def check(self, inputs, outputs, now, complete=True):
        """Returns 'found' or 'lost' when that changes. `now` is when we began to
        look, so that old news can't make a lost device look ready."""
        found = [next((p for p in ports if p.name == self.port_name), None)
                 for ports in (inputs, outputs)]
        if None in found:
            found = None
        if found != self.ports:
            self.ports, self.since = found, now
            if self.ready:
                self.ready = False
                return 'lost'
        if found and complete and not self.ready and now - self.since >= STEADY:
            self.ready = True
            return 'found'


class FP8:
    """Just enough of a FaderPort 8 to show status and remember its faders."""

    def __init__(self):
        self.input = self.output = None
        self.faders = [-8192] * 8
        self.received = collections.deque()
        self.text = {}

    def open(self, input_name, output_name):
        self.output = mido.open_output(output_name)
        self.input = mido.open_input(input_name, callback=self.received.append)
        for strip in range(8):
            self.sysex(0x13, strip, 0x10)
        for (strip, line), text in self.text.items():
            self.send_text(strip, line, text)
        for ch, pitch in enumerate(self.faders):
            self.output.send(mido.Message('pitchwheel', channel=ch, pitch=pitch))

    def close(self):
        for port in (self.input, self.output):
            if port:
                port.close()
        self.input = self.output = None

    def sysex(self, *data):
        if self.output:
            self.output.send(mido.Message('sysex', data=(0, 1, 6, 2, *data)))

    def send_text(self, strip, line, text):
        self.sysex(0x12, strip, line, 0, *text.encode('ascii', 'replace'))

    def show(self, strip, line, text):
        if self.text.get((strip, line)) != text:
            self.text[strip, line] = text
            self.send_text(strip, line, text)


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--fp8', default='PreSonus FP8')
    p.add_argument('--m8', default='M8')
    p.add_argument('--serial', default='/dev/cu.usbmodem*', help="the M8's serial port")
    p.add_argument('--rejoin', choices=('restart', 'resume'), default='resume',
                   help='how the M8 comes back. Play always restarts it.')
    p.add_argument('--bpm', type=float, default=120)
    p.add_argument('--minutes', type=float, default=30, help='give up after this long')
    p.add_argument('--no-realtime', action='store_true',
                   help='use normal scheduling for the FP8, for comparison')
    p.add_argument('--log', type=Path,
                   default=Path(time.strftime('recordings/replug-%m%d-%H%M%S.jsonl')))
    a = p.parse_args()

    a.log.parent.mkdir(parents=True, exist_ok=True)
    logfile = a.log.open('w')
    began = time.monotonic()

    def log(event, **details):
        entry = {'t': round(time.monotonic() - began, 2), 'event': event, **details}
        logfile.write(json.dumps(entry) + '\n')
        logfile.flush()
        print(entry, flush=True)

    def timed(event, action, **details):
        start = time.perf_counter()
        try:
            action()
        except Exception as error:
            details['error'] = f'{type(error).__name__}: {error}'
        log(event, ms=round((time.perf_counter() - start) * 1000, 1), **details)
        return 'error' not in details

    ctx = mp.get_context('spawn')
    conn, child = ctx.Pipe()
    timekeeper = ctx.Process(target=clock, args=(a.bpm, a.rejoin, child))
    timekeeper.start()
    child.close()
    news, reporter = ctx.Pipe(duplex=False)
    watcher = ctx.Process(target=watch, args=(a.serial, reporter), daemon=True)
    watcher.start()
    reporter.close()
    power_news, reporter = ctx.Pipe(duplex=False)
    sleeper = ctx.Process(target=power, args=(reporter,), daemon=True)
    sleeper.start()
    reporter.close()

    fp8 = FP8()
    devices = [Watched('FP8', a.fp8), Watched('M8', a.m8)]
    seen, playing, worst, next_alive, has_serial = None, False, 0, 0, False
    if not a.no_realtime:
        go_realtime(0.02)
    last_loop, worst_gap = time.monotonic(), 0
    slept, asleep = time.time() - time.monotonic(), False

    def lose(device, noticed_by):
        """Let go of a device that may look connected but isn't to be trusted."""
        device.since = time.monotonic()
        if not device.ready:
            return
        device.ready = False
        log('lost', device=device.name, noticed_by=noticed_by)
        if device.name == 'FP8':
            timed('FP8 closed', fp8.close)
        else:
            conn.send(('detach',))
            fp8.show(1, 1, 'LOST')

    for strip, title in enumerate(('FP8', 'M8', 'Clock', 'Bar')):
        fp8.show(strip, 0, title)
    fp8.show(1, 1, 'LOST')
    fp8.show(2, 1, 'Press')
    fp8.show(2, 2, 'Play')
    try:
        while time.monotonic() - began < a.minutes * 60:
            now = time.monotonic()
            offset = time.time() - now
            if offset - slept > 1:
                log('computer slept', seconds=round(offset - slept, 1))
            slept = offset

            # Everything else here stands in for the rest of the band.
            gap = (now - last_loop) * 1000
            if playing:
                worst_gap = max(worst_gap, gap)
            if gap > 60:
                log('FP8 loop held up', ms=round(gap))
            last_loop = now

            while power_news.poll():
                state = power_news.recv()
                log(f'power: {state}')
                if state == 'sleeping':
                    asleep = True
                    for device in devices:
                        lose(device, 'sleep')
                elif state == 'awake':
                    # Devices can forget everything while suspended, without ever
                    # seeming to leave. So set them all up again.
                    asleep = False
                    for device in devices:
                        lose(device, 'wake')

            while news.poll():
                looked, took, inputs, outputs, serial = news.recv()
                current = (inputs, outputs, serial)
                if current != seen:
                    log('ports', inputs=[(p.display, p.uid, p.ref) for p in inputs],
                        outputs=[(p.display, p.uid, p.ref) for p in outputs],
                        serial=serial, poll_ms=round(took * 1000, 1))
                    seen = current
                has_serial = has_serial or bool(serial)
                for device in devices:
                    complete = not asleep and (device.name != 'M8' or bool(serial)
                                                or not has_serial)
                    change = device.check(inputs, outputs, looked, complete)
                    if change:
                        log(change, device=device.name)
                    if device.name == 'FP8' and change == 'found':
                        fp8.show(0, 1, 'ready')
                        if not timed('FP8 set up', lambda: fp8.open(
                                *(p.display for p in device.ports))):
                            fp8.close()
                            device.ready, device.since = False, now  # Try again
                    elif device.name == 'FP8' and change == 'lost':
                        timed('FP8 closed', fp8.close)
                    elif device.name == 'M8' and change:
                        conn.send(('attach', device.ports[1].display, (current[2] or [None])[0])
                                  if change == 'found' else ('detach',))
                        fp8.show(1, 1, 'ready' if change == 'found' else 'LOST')

            if playing:
                fp8.show(3, 2, str(max(0, int((time.perf_counter() - origin) * a.bpm / 240)) + 1))
            if fp8.output:
                if now >= next_alive:
                    next_alive = now + 1
                    fp8.output.send(mido.Message('polytouch', note=0, value=0))
                if playing:
                    pitch = int(6000 * math.sin(now * math.pi / 2))
                    fp8.output.send(mido.Message('pitchwheel', channel=7, pitch=pitch))

            while fp8.received:
                msg = fp8.received.popleft()
                if msg.type == 'pitchwheel' and msg.channel < 7:
                    fp8.faders[msg.channel] = msg.pitch
                elif msg.type == 'note_on' and msg.velocity and msg.note == PLAY:
                    log('restart pressed' if playing else 'play')
                    if playing:
                        conn.send(('restart',))
                    else:
                        origin = time.perf_counter() + 0.1
                        conn.send(('play', origin))
                    playing = True
                elif msg.type == 'note_on' and msg.velocity and msg.note == STOP:
                    log('stop pressed')
                    return

            while conn.poll():
                what, value = conn.recv()
                if what == 'late':
                    late, worst = value, max(worst, value)
                    if late > 1:
                        log('M8 clock late', ms=round(late, 2))
                    fp8.show(2, 1, 'late' if late > 1 else 'ok')
                    fp8.show(2, 2, f'{worst:.0f}ms' if worst < 100 else f'{worst / 1000:.1f}s')
                elif what == 'failed':
                    log('clock could not open the M8', error=value)
                    devices[1].ready, devices[1].since = False, time.monotonic()
                elif what == 'joined':
                    log('M8 joined', bar=value)
                elif what == 'stalled':
                    log('M8 stalled', tick=value)
                    # A quick replug can be over before the port list is checked,
                    # with the same IDs as before. So always reconnect.
                    lose(devices[1], 'serial')
                elif what == 'resumed':
                    log('M8 resumed', bars_missed=value)
                else:
                    log(f'clock {what}', ms=round(value, 1))
            if not timekeeper.is_alive():
                log('clock died')
                return
            if not watcher.is_alive():
                log('watcher died')
                return
            time.sleep(0.02)
        log('time is up')
    except (KeyboardInterrupt, EOFError):
        log('interrupted')
    finally:
        log('summary', worst_m8_clock_late_ms=round(worst, 2),
            worst_fp8_loop_ms=round(worst_gap, 1),
            faders=fp8.faders[:7])
        try:
            conn.send(('quit',))
        except OSError:
            pass
        timekeeper.join(3)
        watcher.terminate()
        sleeper.terminate()
        fp8.show(2, 1, 'done')
        fp8.close()


if __name__ == '__main__':
    main()
