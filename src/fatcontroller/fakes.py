"""Pretend devices, for trying patches and for tests."""
from .device import Device, DeviceInfo, Kind, Port


class _Fake(Device):
    def find(self, hardware):
        return 'always here'


class FakeController(_Fake):
    info = DeviceInfo(
        name='Fake controller',
        description='Eight motorized faders and eight buttons.',
        ports=tuple(Port(f'fader.{i}', f'Fader {i}', source=True, motorized=True)
                    for i in range(1, 9))
        + tuple(Port(f'button.{i}', f'Button {i}', Kind.BUTTON, source=True)
                for i in range(1, 9)))


class FakeKnobs(_Fake):
    info = DeviceInfo(
        name='Fake knobs',
        description='Four knobs without motors.',
        ports=tuple(Port(f'knob.{i}', f'Knob {i}', source=True) for i in range(1, 5)),
        quirks=('Knobs must be turned to the current value before they take over.',))


class FakeSynth(_Fake):
    info = DeviceInfo(
        name='Fake synth',
        description='Volume, cutoff and resonance.',
        ports=(Port('volume', 'Volume', target=True),
               Port('cutoff', 'Cutoff', target=True),
               Port('resonance', 'Resonance', target=True),
               Port('detune', 'Detune', target=True, low=-50, high=50, unit=' cents')))
