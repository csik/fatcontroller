"""Devices that go wrong on request. Each is 'plugged in' while a file exists,
and writes down what reaches it."""
import json
import os
import time
from pathlib import Path

from fatcontroller.device import Device, DeviceInfo, Port
from fatcontroller.hardware import Hardware


class Awkward(Device):
    info = DeviceInfo('Awkward', 'For tests.', (Port('x', 'X', target=True),
                                                Port('y', 'Y', target=True)))
    follows_clock = True

    def note(self, *what):
        with open(self.settings['diary'], 'a') as f:
            f.write(json.dumps([time.perf_counter(), *what]) + '\n')

    def find(self, hardware):
        try:
            return os.stat(self.settings['cable']).st_ino  # A new file is a new device
        except FileNotFoundError:
            return None

    def still_there(self):
        return not self.settings.get('notices') or os.path.exists(self.settings['cable'])

    def open(self, connection):
        self.note('open')
        if Path(self.settings['cable']).read_text() == 'broken':
            raise OSError('it is broken')
        self.emit('control', 'x', .25)

    def close(self):
        self.note('close')

    def panic(self):
        self.note('panic')

    def stopped(self):
        self.note('stopped')

    def tick(self, n):
        self.note('tick', n)

    def send(self, port_id, value):
        self.note('send', port_id, value)
        if port_id == 'y':
            if value == .1:
                time.sleep(2)            # As macOS does
            elif value == .2:
                os._exit(1)
            elif value == .3:
                raise ValueError('bad value')


def watch(conn):
    """Stands in for the real watcher. A file named 'asleep' means just that."""
    asleep = False
    folder = Path(os.environ['FC_TEST'])
    try:
        while True:
            if (folder / 'asleep').exists() != asleep:
                asleep = not asleep
                conn.send(('power', 'sleeping' if asleep else 'awake'))
            conn.send(('hardware', Hardware(time.perf_counter())))
            time.sleep(.05)
    except OSError:
        pass
