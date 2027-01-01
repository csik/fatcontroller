"""What a device plugin declares about itself.

A plugin is a subclass of `Device`, listed as an entry point in the
`fatcontroller.devices` group. Checking patches, describing routes and telling an
LLM what is possible all work from its `info`, without running it.
"""
from dataclasses import dataclass, field
from enum import Enum
from importlib.metadata import entry_points


class Kind(Enum):
    CONTROL = 'control'  # A continuous value
    BUTTON = 'button'    # Pressed or not
    WHEEL = 'wheel'      # Turns without end, in steps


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
    strip: bool = False      # A source with a small screen of its own
    readable: bool = False   # A target that can tell us its value. See `capture`
    short: str = ''          # Up to 7 letters, for small screens
    hexadecimal: bool = False

    def text(self, value: float) -> str:
        """A value as the device itself would show it."""
        native = round(self.native(value))
        return f'{native:02X}' if self.hexadecimal else f'{native}{self.unit}'

    def native(self, value: float) -> float:
        return self.low + value * (self.high - self.low)

    def normal(self, native: float) -> float:
        return (native - self.low) / (self.high - self.low)


@dataclass(frozen=True)
class Strip:
    """What the small screen by a control should show."""
    top: str = ''
    big: str = ''
    bottom: str = ''
    bar: float | None = None
    color: tuple[int, int, int] | None = None  # Red, green, blue, 0 to 127
    menu: tuple[str, ...] = ()                 # Shown instead of the words above
    chosen: int = 0
    unusable: bool = False  # The big words name something with no effect now


@dataclass(frozen=True)
class Option:
    """A setting a patch can give a device."""
    description: str
    pattern: str  # A regular expression it has to match
    example: str


@dataclass(frozen=True)
class DeviceInfo:
    name: str
    description: str
    ports: tuple[Port, ...]
    quirks: tuple[str, ...] = ()  # Things a person or LLM should know
    options: dict[str, Option] = field(default_factory=dict)

    def port(self, port_id: str) -> Port | None:
        return next((p for p in self.ports if p.id == port_id), None)


class Device:
    """The running half of a plugin. Each one has a process to itself (see
    worker.py), so it may block or crash without affecting other devices.

    Everything except `emit` is called from that process's main thread. If any
    method raises, the device is closed and opened again a little later.
    """
    info: DeviceInfo
    follows_clock = False  # Whether `tick` should be called

    def __init__(self, emit, settings: dict):
        """Call `emit(kind, port_id, value)` when the hardware does something.
        The kinds are 'control' (0 to 1), 'button' and 'touch' (True or False),
        'wheel' (steps, negative if anticlockwise) and 'value' (see `capture`).
        It can be called from any thread, and never blocks."""
        self.emit, self.settings = emit, settings

    def find(self, hardware):
        """Returns what `open` needs if the device is connected, or None. If the
        answer changes, the device has been replugged, so include unique IDs."""
        raise NotImplementedError

    def open(self, connection):
        """Connect and set up. Current values follow through `send`."""

    def close(self):
        """Let go. The hardware may already be gone, or never have opened."""

    def still_there(self) -> bool:
        """A very quick check, made often, for devices that can tell early."""
        return True

    def send(self, port_id: str, value: float):
        """Set a target, or move a motorized source. Values are 0 to 1."""

    def capture(self, port_ids: tuple[str, ...]):
        """Find out the values of some readable targets, and emit a 'value' for
        every one, or None if it can't be read. If a target has no effect just now,
        emit up to 7 letters saying why instead, such as 'NO FILT': its control then
        does nothing, and shows that. Their controls do nothing until you answer. Also emit one whenever a value is changed on the device itself.
        If it takes more than a moment, use a thread."""

    def strip(self, port_id: str, strip: Strip):
        """Show something on the small screen by a control."""

    def light(self, port_id: str, color: tuple[int, int, int] | None):
        """Light a button, or turn it off. Without a choice of color, just light it."""

    def panic(self):
        """Silence anything stuck."""

    def idle(self, now: float):
        """Called a few times a second, for keepalives and the like."""

    def tick(self, n: int):
        """Called 24 times a beat while playing. Tick 0 is the start of bar 1."""

    def stopped(self):
        """The transport has stopped."""


def find_plugins() -> tuple[dict[str, DeviceInfo], dict[str, str]]:
    """Returns the plugins that loaded, and the reasons others didn't.
    A broken plugin must not stop the rest."""
    found, broken = {}, {}
    for entry in entry_points(group='fatcontroller.devices'):
        try:
            plugin = entry.load()
            info = plugin.info
            if not isinstance(info, DeviceInfo):
                raise TypeError('its `info` is not a DeviceInfo')
            if not issubclass(plugin, Device):
                raise TypeError('it is not a subclass of Device')
            found[entry.name] = info
        except Exception as error:
            broken[entry.name] = f'{type(error).__name__}: {error}'
    return found, broken


def plugin_path(name: str) -> str:
    """Where a plugin's class is, as `module:Class`."""
    return next(iter(entry_points(group='fatcontroller.devices', name=name))).value
