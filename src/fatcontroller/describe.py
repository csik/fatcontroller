"""Say what is connected, in plain sentences.

Screens, scribble strips and cue sheets should all get their words from here, so
that they can't disagree with each other or with the patch.
"""
from .device import Strip
from .engine import Engine
from .patch import Action, Cue, Patch

WHITE = (127, 127, 127)
RED = (127, 0, 0)  # Only for controls that can't do anything
COLORS = ((0, 127, 40), (127, 40, 0), (0, 50, 127), (127, 0, 90), (100, 90, 0))
LIST_LENGTH = 7  # Lines on a small screen


def route_sentences(engine: Engine) -> list[str]:
    """One sentence for each control that does something now."""
    lines = []
    for source in engine.sources():
        routes = engine.routes(source)
        if not routes:
            continue
        label = engine.patch.port(source).label
        targets = []
        for r in routes:
            how = f' ({", ".join(t.text for t in r.transforms)})' if r.transforms else ''
            targets.append(f'{r.target_name}{how}')
        until = _until(engine, source)
        lines.append(f'{label}: {" + ".join(targets)}{until}')
        for r in engine.all_routes(source):
            if r.held and r not in routes:
                button = engine.patch.port(r.held).label
                lines.append(f'{label} while {button} is down: {r.target_name}')
    return lines


def strips(engine: Engine) -> dict:
    """What every small screen should show now, by source."""
    patch, chooser, result = engine.patch, engine.patch.chooser, {}
    devices = [d for d, info in patch.devices.items() if any(p.target for p in info.ports)]
    for name, info in patch.devices.items():
        for port in info.ports:
            if not port.strip:
                continue
            source = name, port.id
            lead = engine.lead(source)
            if engine.choosing is not None and source == chooser.strip:
                scenes = list(patch.scenes)
                first = max(0, min(engine.choosing - LIST_LENGTH // 2,
                                   len(scenes) - LIST_LENGTH))
                result[source] = Strip(color=WHITE, chosen=engine.choosing - first,
                                       menu=tuple(scenes[first:first + LIST_LENGTH]))
            elif not lead:
                result[source] = Strip()
            else:
                target = patch.port(lead.target)
                words = lead.label or target.short or target.label[:7]
                if lead.target in engine.off and lead.target not in engine.pending:
                    result[source] = Strip(lead.target[0], words, engine.off[lead.target],
                                           color=RED, unusable=True)
                    continue
                value = engine.values.get(lead.target)
                if lead.target in engine.pending:
                    value = None  # What we have may be out of date
                result[source] = Strip(
                    lead.target[0], words,
                    '...' if lead.target in engine.pending else
                    '--' if value is None else target.text(value), value,
                    COLORS[devices.index(lead.target[0]) % len(COLORS)])
    return result


def lights(engine: Engine) -> dict:
    """Which of the buttons we use should be lit, by source."""
    chooser = engine.patch.chooser
    lit = WHITE if engine.choosing is not None else None
    return {chooser.open: lit, chooser.load: lit} if chooser else {}


def _until(engine: Engine, source) -> str:
    """When the next change to this control is due."""
    now, stack = engine.routes(source), engine.stack
    try:
        for cue in engine.patch.cues[engine.next_cue:]:
            for action in cue.actions:
                engine.stack = engine.after(engine.stack, action)
            if engine.routes(source) != now:
                return ', until ' + (f'bar {cue.bar}' if cue.bar else 'you press go')
    finally:
        engine.stack = stack
    return ''


def cue_words(cue: Cue) -> str:
    when = f'Bar {cue.bar}' if cue.bar else 'On go'
    return f'{when}: {", ".join(map(str, cue.actions))}'


def cue_sheet(patch: Patch) -> str:
    """The whole patch on a page."""
    engine = Engine(patch, lambda address, value: None)
    lines = [patch.title or 'Untitled', f'{patch.bpm:g} bpm', '']
    for name, info in patch.devices.items():
        lines.append(f'{name}: {info.name}'
                     + (' (optional)' if name in patch.optional else ''))
    previous = []
    for cue in (None, *patch.cues):
        if cue:
            engine.go()
        sentences = route_sentences(engine)
        lines += ['', cue_words(cue) if cue else f'Start: {patch.start}']
        lines += [f'  {s}' for s in sentences if s not in previous] or ['  (no change)']
        previous = sentences
    return '\n'.join(lines)


def devices_as_data(plugins) -> list[dict]:
    """Everything an LLM needs to write a patch."""
    return [{
        'plugin': name, 'name': info.name, 'description': info.description,
        'quirks': list(info.quirks),
        'ports': [{
            'id': p.id, 'label': p.label, 'kind': p.kind.value,
            'use_as': [w for w, yes in (('source', p.source), ('target', p.target)) if yes],
            'range': [p.low, p.high], 'unit': p.unit.strip(), 'motorized': p.motorized,
            'strip': p.strip, 'readable': p.readable,
        } for p in info.ports],
        'settings': {k: {'description': o.description, 'example': o.example}
                     for k, o in info.options.items()}} for name, info in sorted(plugins.items())]
