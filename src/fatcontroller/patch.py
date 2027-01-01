"""Read and check patch files.

Checking finds every problem it can, each with its line number, so a patch can
be put right before the show. The format is described in docs/patches.md.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import transforms
from .device import DeviceInfo, Kind, Port

Address = tuple[str, str]  # Device name in the patch, port ID


@dataclass(frozen=True)
class Action:
    """A target inside fatcontroller, rather than on a device."""
    verb: str
    scene: str | None = None

    def __str__(self):
        return f'{self.verb} {self.scene}' if self.scene else self.verb


@dataclass(frozen=True)
class Route:
    source: Address
    target: Address | Action
    target_name: str
    transforms: tuple = ()
    label: str = ''  # For small screens
    held: Address | None = None  # A button that has to be down

    def forward(self, x):
        for t in self.transforms:
            x = transforms.clamp(t.forward(x))
        return x

    def backward(self, y):
        for t in reversed(self.transforms):
            y = transforms.clamp(t.backward(y))
        return y


@dataclass(frozen=True)
class Cue:
    bar: int | None  # None waits for the performer
    actions: tuple[Action, ...]


@dataclass(frozen=True)
class Chooser:
    """Picks a scene from a list, using a button, a wheel and a small screen."""
    open: Address
    turn: Address
    load: Address
    strip: Address


@dataclass
class Patch:
    title: str = ''
    bpm: float = 120
    devices: dict[str, DeviceInfo] = field(default_factory=dict)
    plugins: dict[str, str] = field(default_factory=dict)
    optional: set[str] = field(default_factory=set)
    names: dict[str, Address] = field(default_factory=dict)
    values: dict[Address, float] = field(default_factory=dict)
    scenes: dict[str, tuple[Route, ...]] = field(default_factory=dict)
    start: str = ''
    cues: tuple[Cue, ...] = ()
    settings: dict[str, dict[str, str]] = field(default_factory=dict)
    chooser: Chooser | None = None

    def port(self, address: Address) -> Port:
        return self.devices[address[0]].port(address[1])


class PatchError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__('\n'.join(problems))
        self.problems = problems


class _Text(str):
    """A string that knows its line."""
    line = 0


class _Loader(yaml.SafeLoader):
    pass


def _text(loader, node):
    text = _Text(node.value)
    text.line = node.start_mark.line + 1
    return text


def _mapping(loader, node):
    result = {}
    for key_node, value_node in node.value:
        # Keys are always text, so a scene can be called "1" or "on".
        key = _text(loader, key_node)
        if key in result:
            raise PatchError([f'line {key.line}: "{key}" is here twice'])
        result[key] = loader.construct_object(value_node, deep=True)
    return result


# Every value is read as text too, which keeps its line number.
for _tag in ('str', 'int', 'float', 'bool', 'null', 'timestamp'):
    _Loader.add_constructor(f'tag:yaml.org,2002:{_tag}', _text)
_Loader.add_constructor('tag:yaml.org,2002:map', _mapping)

_SECTIONS = ('title', 'bpm', 'devices', 'names', 'values', 'scenes', 'start', 'chooser',
             'cues')
_SCENE_VERBS = ('push', 'pop', 'toggle', 'switch to')
_PLAIN_VERBS = ('play', 'stop', 'next cue', 'freeze', 'panic')


def load(path: str | Path, plugins: dict[str, DeviceInfo]) -> Patch:
    return parse(Path(path).read_text(), plugins)


def parse(text: str, plugins: dict[str, DeviceInfo]) -> Patch:
    try:
        data = yaml.load(text, _Loader)
    except yaml.YAMLError as error:
        mark = getattr(error, 'problem_mark', None)
        where = f'line {mark.line + 1}: ' if mark else ''
        raise PatchError([f'{where}this is not valid YAML: '
                          f'{getattr(error, "problem", error)}']) from None
    if not isinstance(data, dict):
        raise PatchError(['the patch is empty, or is not a list of sections'])
    return _Checker(data, plugins).patch()


class _Checker:
    def __init__(self, data, plugins):
        self.data, self.plugins = data, plugins
        self.result = Patch()
        self.problems = []

    def problem(self, where, message):
        line = getattr(where, 'line', 0)
        self.problems.append(f'line {line}: {message}' if line else message)

    def section(self, name, kind):
        value = self.data.get(name)
        if value is None or value == '':
            return kind()
        if not isinstance(value, kind):
            key = next(k for k in self.data if k == name)
            self.problem(key, f'"{name}" should be a '
                              f'{"list" if kind is list else "set of names and values"}')
            return kind()
        return value

    def patch(self) -> Patch:
        p = self.result
        for key in self.data:
            if key not in _SECTIONS:
                self.problem(key, f'there is no "{key}" section. '
                                  f'Use: {", ".join(_SECTIONS)}')
        p.title = str(self.data.get('title') or '')
        self.read_bpm()
        self.read_devices()
        self.read_names()
        self.read_values()
        self.read_scenes()
        self.read_chooser()
        self.read_cues()
        if self.problems:
            raise PatchError(self.problems)
        return p

    def read_bpm(self):
        text = self.data.get('bpm')
        if text is None:
            return
        try:
            bpm = float(text)
            if not 20 <= bpm <= 400:
                raise ValueError
            self.result.bpm = bpm
        except (ValueError, TypeError):
            self.problem(text, f'bpm should be a number from 20 to 400, not "{text}"')

    def read_devices(self):
        for name, value in self.section('devices', dict).items():
            options = value if isinstance(value, dict) else {'plugin': value}
            plugin = options.get('plugin')
            known = self.plugins[plugin].options if plugin in self.plugins else {}
            for key, setting in options.items():
                if key in ('plugin', 'optional') or plugin not in self.plugins:
                    continue
                if key not in known:
                    self.problem(key, f'{plugin} does not have a "{key}" setting')
                elif not isinstance(setting, str) \
                        or not re.fullmatch(known[key].pattern, setting):
                    self.problem(key, f'{key} should be {known[key].description}, '
                                      f'such as "{known[key].example}"')
                else:
                    self.result.settings.setdefault(str(name), {})[str(key)] = str(setting)
            if '.' in name or not isinstance(plugin, str):
                self.problem(name, f'"{name}" should look like "{name.replace(".", "")}: '
                                   'plugin-name", without dots in the name')
            elif plugin not in self.plugins:
                self.problem(plugin, f'there is no "{plugin}" plugin. '
                                     f'Installed: {", ".join(sorted(self.plugins))}')
            else:
                self.result.devices[str(name)] = self.plugins[plugin]
                self.result.plugins[str(name)] = str(plugin)
                optional = options.get('optional', 'no')
                if optional not in ('yes', 'no', 'true', 'false'):
                    self.problem(optional, 'optional should be yes or no')
                elif optional in ('yes', 'true'):
                    self.result.optional.add(str(name))

    def read_names(self):
        for name, value in self.section('names', dict).items():
            if re.search(r'[][|,.]|->| as ', name) or self.action(name):
                self.problem(name, f'"{name}" cannot be used as a name. Names cannot '
                                   'contain . , | [ ] -> or " as ", or start with an action')
            elif address := self.address(value, value):
                self.result.names[str(name)] = address

    def read_values(self):
        for name, value in self.section('values', dict).items():
            address = self.address(name, name)
            if not address:
                continue
            port = self.result.port(address)
            if not port.target:
                self.problem(name, f'{name} cannot be set')
                continue
            try:
                amount = transforms._amount(value, port)
                if not 0 <= amount <= 1:
                    raise ValueError
                self.result.values[address] = amount
            except (ValueError, TypeError, AttributeError):
                self.problem(value, f'{name} goes from {port.low:g} to {port.high:g}'
                                    f'{port.unit}, or 0% to 100%, so it cannot be "{value}"')

    def read_scenes(self):
        scenes = self.section('scenes', dict)
        if not scenes:
            self.problem(None, 'a patch needs at least one scene')
            return
        self.scene_names = set(map(str, scenes))
        for name, lines in scenes.items():
            routes, taken = [], {}
            if lines == '':
                lines = []
            if not isinstance(lines, list):
                self.problem(name, f'scene "{name}" should be a list of routes')
                continue
            for line in (one for many in lines for one in self.expand(many)):
                for route in self.routes(line):
                    if not isinstance(route.target, Action):
                        # Two controls can share a target, but one can't set it twice
                        pair = route.source, route.target
                        if pair in taken:
                            self.problem(line, f'this control already sets '
                                               f'{route.target_name}, on line {taken[pair]}')
                        taken[pair] = line.line
                    routes.append(route)
            self.result.scenes[str(name)] = tuple(routes)
        start = self.data.get('start') or next(iter(scenes))
        if start not in self.scene_names:
            self.problem(start, f'there is no scene called "{start}"')
        self.result.start = str(start)

    def expand(self, line):
        """`a.1..8 -> b.1..8` is short for eight routes."""
        pattern = r'(?<=\.)(\d+)\.\.(\d+)(?=\s*(?:->|[],|]|$|\s(?:as|while)\s))'
        ranges = [range(int(a), int(b) + 1) for a, b in re.findall(pattern, line)] \
            if isinstance(line, str) else []
        if not ranges:
            return [line]
        if len({len(r) for r in ranges}) > 1 or not ranges[0]:
            self.problem(line, 'the ranges in a route should count up, and be the same length')
            return []
        lines = []
        for i in range(len(ranges[0])):
            numbers = iter(ranges)
            text = _Text(re.sub(pattern, lambda _: str(next(numbers)[i]), line))
            text.line = line.line
            lines.append(text)
        return lines

    def routes(self, line):
        if not isinstance(line, str) or line.count('->') != 1:
            self.problem(line, f'a route looks like "source -> target", not "{line}"')
            return
        left, right = (side.strip() for side in line.split('->'))
        left, _, button = (part.strip() for part in left.partition(' while '))
        source = self.address(left, line)
        held = self.address(button, line) if button else None
        if held and self.result.port(held).kind is not Kind.BUTTON:
            self.problem(line, f'"while" needs a button, and {button} is not one')
        if source and not self.result.port(source).source:
            self.problem(line, f'{left} only receives, so it cannot be a source')
            source = None
        if right.startswith('[') and right.endswith(']'):
            targets = right[1:-1].split(',')
        else:
            targets = [right]
        for text in targets:
            text, _, label = (part.strip() for part in text.partition(' as '))
            if len(label) > 7:
                self.problem(line, f'"{label}" is too long for a small screen. '
                                   'Labels have up to 7 letters')
            name, *steps = (part.strip() for part in text.split('|'))
            if action := self.action(name, line):
                if steps:
                    self.problem(line, f'"{name}" cannot be transformed')
                elif source and self.result.port(source).kind is not Kind.BUTTON:
                    self.problem(line, f'"{name}" needs a button, and {left} is not one')
                elif source:
                    yield Route(source, action, name, held=held)
                continue
            target = self.address(name, line)
            if not target:
                continue
            port = self.result.port(target)
            if source and self.result.port(source).kind is Kind.WHEEL:
                self.problem(line, f'{left} is a wheel. For now, those only work in "chooser"')
                continue
            if not port.target:
                self.problem(line, f'{name} only sends, so it cannot be a target')
                continue
            if source and port.kind is Kind.BUTTON \
                    and self.result.port(source).kind is not Kind.BUTTON:
                self.problem(line, f'{name} needs a button, and {left} is not one')
                continue
            try:
                chain = tuple(transforms.parse(s, port) for s in steps)
            except ValueError as error:
                self.problem(line, str(error))
                continue
            if source:
                yield Route(source, target, name, chain, label, held)

    def action(self, text, where=None) -> Action | None:
        if text in _PLAIN_VERBS:
            return Action(text)
        for verb in _SCENE_VERBS:
            if text.startswith(verb + ' '):
                scene = text[len(verb):].strip()
                if where is not None and scene not in self.scene_names:
                    self.problem(where, f'there is no scene called "{scene}"')
                return Action(verb, scene)
        return None

    def address(self, text, where) -> Address | None:
        if not isinstance(text, str) or not text:
            self.problem(where, 'something is missing here')
            return None
        if text in self.result.names:
            return self.result.names[text]
        device, _, port = text.partition('.')
        if not port:
            self.problem(where, f'"{text}" is not in "names", and is not a '
                                'device and port such as "synth.volume"')
        elif device not in self.result.devices:
            if device not in self.section('devices', dict):  # Else already reported
                self.problem(where, f'there is no device called "{device}". '
                                    f'This patch has: {", ".join(self.result.devices)}')
        elif not self.result.devices[device].port(port):
            ports = ', '.join(p.id for p in self.result.devices[device].ports[:12])
            self.problem(where, f'{device} has no "{port}". It has: {ports}'
                         + (', ...' if len(self.result.devices[device].ports) > 12 else ''))
        else:
            return device, str(port)
        return None

    def read_chooser(self):
        section, parts = self.section('chooser', dict), {}
        if not section:
            return
        needs = {'open': Kind.BUTTON, 'turn': Kind.WHEEL, 'load': Kind.BUTTON, 'strip': None}
        for key in section:
            if key not in needs:
                self.problem(key, f'chooser does not have "{key}". Use: {", ".join(needs)}')
        for key, kind in needs.items():
            if key not in section:
                self.problem(next(iter(section)), f'chooser needs "{key}"')
            elif address := self.address(section[key], section[key] or key):
                port = self.result.port(address)
                if not (port.source and port.kind is kind if kind else port.strip):
                    self.problem(section[key], f'chooser "{key}" needs a '
                                 f'{kind.value if kind else "control with a small screen"}, '
                                 f'and {section[key]} is not one')
                else:
                    parts[key] = address
        if len(parts) == len(needs):
            self.result.chooser = Chooser(**parts)

    def read_cues(self):
        cues, last = [], 0
        if not hasattr(self, 'scene_names'):
            return
        for item in self.section('cues', list):
            if not isinstance(item, dict) or 'at' not in item:
                self.problem(item, 'a cue needs "at: bar 33" or "at: go"')
                continue
            at = item['at']
            match = re.fullmatch(r'bar (\d+)', at) if isinstance(at, str) else None
            if not match and at != 'go':
                self.problem(at, f'a cue happens at "bar 33" or at "go", not "{at}"')
                continue
            bar = int(match[1]) if match else None
            if bar is not None:
                if bar < 1:
                    self.problem(at, 'bars start from 1')
                if bar < last:
                    self.problem(at, f'bar {bar} comes after bar {last}. '
                                     'Cues should be in order')
                last = max(last, bar)
            actions = []
            for key, scene in item.items():
                if key == 'at':
                    continue
                if key not in _SCENE_VERBS:
                    self.problem(key, f'a cue cannot "{key}". '
                                      f'Use: {", ".join(_SCENE_VERBS)}')
                elif action := self.action(f'{key} {scene}', scene):
                    actions.append(action)
            if not actions:
                self.problem(at, 'this cue does nothing')
            cues.append(Cue(bar, tuple(actions)))
        self.result.cues = tuple(cues)
