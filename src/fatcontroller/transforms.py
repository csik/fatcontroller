"""Ways to change a value between a source and a target.

Each has `forward`, and `backward` to find where a fader should sit to show a
value. They are written in patches as a name and arguments: `scale 20..90`.
"""
from dataclasses import dataclass

from .device import Port


def clamp(x: float) -> float:
    return min(1.0, max(0.0, x))


@dataclass(frozen=True)
class Invert:
    text: str

    def forward(self, x):
        return 1 - x

    backward = forward


@dataclass(frozen=True)
class Scale:
    text: str
    low: float
    high: float

    def forward(self, x):
        return self.low + x * (self.high - self.low)

    def backward(self, y):
        return clamp((y - self.low) / (self.high - self.low))


@dataclass(frozen=True)
class Curve:
    text: str
    power: float

    def forward(self, x):
        return x ** self.power

    def backward(self, y):
        return y ** (1 / self.power)


@dataclass(frozen=True)
class Steps:
    text: str
    count: int

    def forward(self, x):
        return round(x * (self.count - 1)) / (self.count - 1)

    def backward(self, y):
        return y


HELP = {
    'invert': 'invert: turn the control upside down',
    'scale': 'scale 20..90: use part of the range, in the target\'s own units. '
             'scale 20%..90% is a share of its range',
    'curve': 'curve 2: more detail at the bottom. Below 1 gives more at the top',
    'steps': 'steps 4: jump between this many evenly spaced values',
}


def parse(text: str, target: Port):
    """Raises ValueError with a message for the person who wrote the patch."""
    name, _, argument = text.strip().partition(' ')
    argument = argument.strip()
    try:
        if name == 'invert' and not argument:
            return Invert(text)
        if name == 'scale':
            low, high = (_amount(a, target) for a in argument.split('..'))
            if low == high or not (0 <= low <= 1 and 0 <= high <= 1):
                raise ValueError
            return Scale(text, low, high)
        if name == 'curve' and 0.1 <= float(argument) <= 10:
            return Curve(text, float(argument))
        if name == 'steps' and int(argument) >= 2:
            return Steps(text, int(argument))
    except ValueError:
        pass
    if name in HELP:
        raise ValueError(f'"{text}" does not work for {target.label} '
                         f'({target.low:g} to {target.high:g}{target.unit}). '
                         f'Use {HELP[name]}')
    raise ValueError(f'there is no "{name}". Use one of: {", ".join(HELP)}')


def _amount(text: str, target: Port) -> float:
    text = text.strip()
    if text.endswith('%'):
        return float(text[:-1]) / 100
    return target.normal(float(text))
