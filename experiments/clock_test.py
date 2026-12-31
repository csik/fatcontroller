"""How steady is a MIDI clock sent from Python?

The clock runs in its own process. This process can add load by moving
FaderPort 8 faders, and can record the device being clocked.

    clock_test.py                        measure on the computer, sending nothing
    clock_test.py --port M8              start and clock the M8
    clock_test.py --list                 list the MIDI ports
"""
import argparse
import ctypes
import gc
import json
import math
import multiprocessing as mp
import statistics
import sys
import time
from pathlib import Path

import mido

TICKS_PER_BEAT = 24
SPIN = 0.001  # Wait out the last 1 ms in a loop.


def wait_until(due):
    """macOS wakes sleepers late, by more the longer they sleep. So sleep for
    half of what is left, repeatedly, then spin."""
    while (left := due - time.perf_counter()) > SPIN:
        time.sleep(left / 2)
    while (now := time.perf_counter()) < due:
        pass
    return now


def go_realtime(interval):
    """Ask macOS to schedule this thread as it does audio threads. Each period
    we need up to 2 ms of CPU, finished within 3 ms of waking."""
    if sys.platform != 'darwin':
        return False

    class Timebase(ctypes.Structure):
        _fields_ = [('numer', ctypes.c_uint32), ('denom', ctypes.c_uint32)]

    class Policy(ctypes.Structure):
        _fields_ = [('period', ctypes.c_uint32), ('computation', ctypes.c_uint32),
                    ('constraint', ctypes.c_uint32), ('preemptible', ctypes.c_uint32)]

    lib = ctypes.CDLL(None)
    base = Timebase()
    lib.mach_timebase_info(ctypes.byref(base))
    ticks = lambda s: int(s * 1e9 * base.denom / base.numer)
    lib.pthread_self.restype = ctypes.c_void_p
    lib.pthread_mach_thread_np.argtypes = [ctypes.c_void_p]
    lib.pthread_mach_thread_np.restype = ctypes.c_uint32
    lib.thread_policy_set.argtypes = [ctypes.c_uint32, ctypes.c_int,
                                      ctypes.POINTER(Policy), ctypes.c_uint32]
    thread = lib.pthread_mach_thread_np(lib.pthread_self())
    policy = Policy(ticks(interval), ticks(.002), ticks(.003), 1)
    THREAD_TIME_CONSTRAINT_POLICY = 2
    return lib.thread_policy_set(thread, THREAD_TIME_CONSTRAINT_POLICY,
                                 ctypes.byref(policy), 4) == 0


def clock(port_name, bpm, seconds, start_bar, realtime, ready, stop, results):
    """Send a clock, scheduled from the start time so errors can't add up."""
    port = mido.open_output(port_name) if port_name else None
    send = port.send if port else lambda msg: None
    interval = 60 / bpm / TICKS_PER_BEAT
    tick = mido.Message('clock')
    late, sending = [], []
    gc.disable()
    is_realtime = realtime and go_realtime(interval)
    try:
        if start_bar > 1:
            send(mido.Message('songpos', pos=(start_bar - 1) * 16))
            time.sleep(0.05)
        begin = mido.Message('start' if start_bar == 1 else 'continue')
        ready.wait()
        origin = time.perf_counter() + 0.1
        for n in range(int(seconds / interval)):
            due = origin + n * interval
            now = wait_until(due)
            if n == 0:
                send(begin)
            send(tick)
            late.append(now - due)
            sending.append(time.perf_counter() - now)
            if stop.is_set():
                break
    except KeyboardInterrupt:
        pass
    finally:
        if port:
            port.send(mido.Message('stop'))
            port.close()
        results.put((late, sending, is_realtime))


def summary(values):
    ms = sorted(v * 1000 for v in values)
    at = lambda q: round(ms[min(len(ms) - 1, int(q * len(ms)))], 3)
    return {'median': at(.5), 'p99': at(.99), 'p99.9': at(.999), 'max': round(ms[-1], 3)}


def move_faders(port, t):
    for ch in range(8):
        pitch = int(6000 * math.sin(2 * math.pi * (t / 4 + ch / 8)))
        port.send(mido.Message('pitchwheel', channel=ch, pitch=pitch))


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--list', action='store_true')
    p.add_argument('--port', help='MIDI output to clock')
    p.add_argument('--faders', help='FaderPort 8 MIDI output to keep busy (moves the faders!)')
    p.add_argument('--bpm', type=float, default=120)
    p.add_argument('--seconds', type=float, default=30)
    p.add_argument('--start-bar', type=int, default=1)
    p.add_argument('--no-realtime', action='store_true',
                   help='use normal scheduling, for comparison')
    p.add_argument('--record', metavar='DEVICE', help='audio input to record, e.g. M8')
    p.add_argument('--out', type=Path, help='folder for the recording and results')
    a = p.parse_args()
    if a.list:
        print('outputs:', mido.get_output_names())
        return
    if a.record and not a.out:
        p.error('--record needs --out')

    ctx = mp.get_context('spawn')
    ready, stop, results = ctx.Event(), ctx.Event(), ctx.Queue()
    proc = ctx.Process(target=clock, args=(a.port, a.bpm, a.seconds, a.start_bar,
                                           not a.no_realtime, ready, stop, results))
    faders = mido.open_output(a.faders) if a.faders else None
    stream, blocks, overflows = None, [], []
    if a.record:
        import sounddevice as sd
        info = sd.query_devices(a.record, 'input')

        def callback(data, frames, when, status):
            blocks.append(data.copy())
            if status:
                overflows.append(str(status))

        stream = sd.InputStream(device=a.record, channels=info['max_input_channels'],
                                samplerate=info['default_samplerate'], callback=callback)
        stream.start()
    proc.start()
    time.sleep(1)
    ready.set()
    t0 = time.monotonic()
    data = None
    try:
        while data is None:
            if faders:
                move_faders(faders, time.monotonic() - t0)
            try:
                data = results.get(timeout=0.02)
            except mp.queues.Empty:
                if not proc.is_alive():
                    raise SystemExit('The clock process died')
    except KeyboardInterrupt:
        stop.set()
        data = results.get(timeout=5)
    finally:
        stop.set()
        proc.join(5)
        if faders:
            for ch in range(8):
                faders.send(mido.Message('pitchwheel', channel=ch, pitch=-8192))
            faders.close()
        if stream:
            time.sleep(2)  # Long enough to hear whether it stopped
            stream.stop()
            stream.close()

    late, sending, is_realtime = data
    worst = sorted(range(len(late)), key=lambda i: -late[i])[:5]
    interval = 60 / a.bpm / TICKS_PER_BEAT
    report = {'bpm': a.bpm, 'ticks': len(late), 'port': a.port, 'faders': bool(faders),
              'realtime': is_realtime,
              'late_ms': summary(late), 'send_ms': summary(sending),
              'late_over_1ms': sum(v > .001 for v in late),
              'jitter_sd_ms': round(statistics.pstdev(late) * 1000, 4),
              'worst': [f'{late[i] * 1000:.2f} ms late at {i * interval:.2f} s'
                        for i in worst]}
    if stream:
        report |= {'samplerate': stream.samplerate, 'audio_problems': len(overflows)}
    print(json.dumps(report, indent=2))
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / 'report.json').write_text(json.dumps(report, indent=2))
        if blocks:
            import numpy as np
            np.save(a.out / 'audio.npy', np.concatenate(blocks))


if __name__ == '__main__':
    main()
