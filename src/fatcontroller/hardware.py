"""Watches what is connected. Runs in its own process, because macOS can take
seconds to answer just after something is unplugged."""
import glob
import signal
import sys
import threading
import time
from dataclasses import dataclass

POLL = 0.25


@dataclass(frozen=True)
class Hardware:
    """What was connected when we began to look."""
    looked: float
    inputs: tuple = ()   # MIDI ports with name, display, uid and ref
    outputs: tuple = ()
    serial: tuple[str, ...] = ()


def watch(conn):
    """Sends ('hardware', Hardware) all the time, and ('power', 'sleeping') or
    ('power', 'awake')."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    lock = threading.Lock()

    def tell(kind, news):
        with lock:
            conn.send((kind, news))

    look = _nothing
    if sys.platform == 'darwin':
        from .macos import power
        threading.Thread(target=power.listen, args=(lambda s: tell('power', s),),
                         daemon=True).start()
        look = _look_macos
    try:
        while True:
            tell('hardware', look(time.perf_counter()))
            time.sleep(POLL)
    except (BrokenPipeError, OSError):
        pass


def _nothing(now):
    return Hardware(now)  # Linux is still to be written


def _look_macos(now):
    import rtmidi

    from .macos import coremidi

    # Making a client gets us an up to date list. Don't ask rtmidi for names: it
    # fails if a port vanishes meanwhile.
    rtmidi.MidiIn().delete()
    return Hardware(now, tuple(coremidi.inputs()), tuple(coremidi.outputs()),
                    tuple(sorted(glob.glob('/dev/cu.usbmodem*'))))
