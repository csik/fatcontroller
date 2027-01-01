"""What a device plugin declares about itself.

A plugin is a class with an `info` attribute, listed as an entry point in the
`fatcontroller.devices` group. Everything else (checking patches, describing
routes, telling an LLM what is possible) works from `info`.
"""
from dataclasses import dataclass
from enum import Enum
from importlib.metadata import entry_points


class Kind(Enum):
    CONTROL = 'control'  # A continuous value
    BUTTON = 'button'    # Pressed or not


@dataclass(frozen=True)
class Port:
    """One thing a device can send (a source) or receive (a target).

    Inside fatcontroller every value runs from 0 to 1. `low` and `high` are what
    the device calls the ends of that range.
    """
    id: str
    label: str
    kind: Kind = Kind.CONTROL
    source: bool = False
    target: bool = False
    low: float = 0
    high: float = 127
    unit: str = ''
    motorized: bool = False  # A source we can move to show a value

    def native(self, value: float) -> float:
        return self.low + value * (self.high - self.low)

    def normal(self, native: float) -> float:
        return (native - self.low) / (self.high - self.low)


@dataclass(frozen=True)
class DeviceInfo:
    name: str
    description: str
    ports: tuple[Port, ...]
    quirks: tuple[str, ...] = ()  # Things a person or LLM should know

    def port(self, port_id: str) -> Port | None:
        return next((p for p in self.ports if p.id == port_id), None)


def find_plugins() -> tuple[dict[str, DeviceInfo], dict[str, str]]:
    """Returns the plugins that loaded, and the reasons others didn't.
    A broken plugin must not stop the rest."""
    found, broken = {}, {}
    for entry in entry_points(group='fatcontroller.devices'):
        try:
            info = entry.load().info
            if not isinstance(info, DeviceInfo):
                raise TypeError('its `info` is not a DeviceInfo')
            found[entry.name] = info
        except Exception as error:
            broken[entry.name] = f'{type(error).__name__}: {error}'
    return found, broken
