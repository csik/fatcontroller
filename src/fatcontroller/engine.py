"""Works out what should happen when something moves, or a scene changes.

It knows nothing about hardware or time: it is told what happened, and calls
`send(address, value)`, `panic()` and `transport('play' or 'stop')`. That makes every rule here testable.

- Values belong to targets. When a fader gets a new job, it moves to show its
  new target's value. With several targets, it shows the first.
- A control without a motor can't be moved. It does nothing until it reaches the
  target's value, so the sound never jumps.
- Nor can a motorized one while it is held. But that always responds: it changes
  the value from where it was, scaled so that both ends can still be reached. Its
  motor puts it in the right place when it is let go.
- If a target's value isn't known yet, the control takes over at once.
- Some targets can tell us their value. When a control is given one, we ask, and
  the control does nothing until the answer comes.
"""
from .patch import Action, Address, Patch, Route

CLOSE = 0.02  # Near enough for a control to pick up a value
CAUGHT = 0.05  # Further than this from where we sent it, a fader was caught on its way


class Engine:
    def __init__(self, patch: Patch, send, panic=lambda: None, transport=lambda verb: None,
                 capture=lambda targets: None):
        self.patch, self.send = patch, send
        self.send_panic, self.transport = panic, transport
        self.ask = capture
        self.down: set[Address] = set()      # Buttons
        self.pending: set[Address] = set()   # Targets we have asked about
        self.off: dict[Address, str] = {}    # Targets with no effect now, and why
        self.unsent = set(patch.values)      # Starting values nobody has had yet
        self.choosing: int | None = None     # Which scene, while the list is open
        self.stack = [patch.start]
        self.values: dict[Address, float] = dict(patch.values)
        self.position: dict[Address, float] = {}
        self.touched: set[Address] = set()
        self.grabbed: set[Address] = set()  # Touched, but not moved yet
        self.waiting: dict[Address, float] = {}  # Where each must reach to take over
        self.next_cue = 0
        self.frozen = False
        self.ready: set[str] = set()

    # What is connected to what

    def routes(self, source: Address) -> tuple[Route, ...]:
        """What a source does now. Routes for a button that is down replace the
        usual ones."""
        every = self.all_routes(source)
        return tuple(r for r in every if r.held in self.down) \
            or tuple(r for r in every if not r.held)

    def all_routes(self, source: Address) -> tuple[Route, ...]:
        """The topmost scene that uses a source decides everything it does."""
        for scene in reversed(self.stack):
            routes = tuple(r for r in self.patch.scenes[scene] if r.source == source)
            if routes:
                return routes
        return ()

    def sources(self) -> list[Address]:
        return list(dict.fromkeys(r.source for routes in self.patch.scenes.values()
                                  for r in routes))

    # Things the performer does

    def control(self, source: Address, x: float):
        before = self.position.get(source)
        self.position[source] = x
        if self.choosing is not None and source == self.patch.chooser.strip:
            return
        routes = [r for r in self.routes(source) if not isinstance(r.target, Action)]
        if any(r.target in self.pending for r in routes):
            return
        if source in self.grabbed:
            self.grabbed.discard(source)
            if before is not None and abs(x - before) > CAUGHT:
                self.waiting.setdefault(source, before)
                before = x
        goal = self.waiting.get(source)
        if goal is not None and self.patch.port(source).motorized:
            hand, x = x, self.nudge(goal, before, x)
            if abs(hand - x) < 0.005:
                del self.waiting[source]
            else:
                self.waiting[source] = x
        elif goal is not None:
            passed = before is not None and min(before, x) <= goal <= max(before, x)
            if not passed and abs(x - goal) > CLOSE:
                return
            del self.waiting[source]
        for route in routes:
            if route.target not in self.off:
                self.assign(route.target, route.forward(x), by=source)

    @staticmethod
    def nudge(value: float, before: float | None, x: float) -> float:
        """Move a value the way a control went, as far in proportion to the room left."""
        if before is None or x == before:
            return value
        if x > before:
            return value + (1 - value) * (x - before) / (1 - before)
        return value * x / before

    def button(self, source: Address, pressed: bool):
        self.hold(source, pressed)
        chooser = self.patch.chooser
        if chooser and source == chooser.open:
            if pressed:
                self.choose() if self.choosing is None else self.stop_choosing()
            return
        if chooser and source == chooser.load and self.choosing is not None:
            if pressed:
                self.load(list(self.patch.scenes)[self.choosing])
            return
        for route in self.routes(source):
            if not isinstance(route.target, Action):
                self.assign(route.target, route.forward(float(pressed)), by=source)
            elif pressed:
                self.act(route.target)

    def hold(self, button: Address, pressed: bool):
        """Some controls do something else while a button is down."""
        affected = [s for s in self.sources()
                    if any(r.held == button for r in self.all_routes(s))]
        (self.down.add if pressed else self.down.discard)(button)
        for source in affected:
            self.waiting.pop(source, None)
            self.show(source)

    # Choosing a scene from a list

    def choose(self):
        self.choosing = list(self.patch.scenes).index(self.stack[-1])

    def wheel(self, source: Address, steps: int):
        if self.choosing is not None and source == self.patch.chooser.turn:
            self.choosing = max(0, min(len(self.patch.scenes) - 1, self.choosing + steps))

    def stop_choosing(self):
        self.choosing = None
        self.show(self.patch.chooser.strip)  # It may have been moved meanwhile

    def load(self, scene: str):
        """Switch to a scene, and find out all its values even if we're in it."""
        self.choosing = None
        self.change([Action('switch to', scene)], capture=False)
        self.capture(self.sources())
        self.show(self.patch.chooser.strip)

    def touch(self, source: Address, touching: bool):
        if touching:
            self.touched.add(source)
            if self.patch.port(source).motorized:
                self.grabbed.add(source)
        else:
            self.touched.discard(source)
            self.grabbed.discard(source)
            if source in self.waiting:
                self.show(source)

    def assign(self, target: Address, value: float, by: Address | None = None):
        """Change a target, and keep any other control that shows it in step."""
        self.values[target] = value
        self.unsent.discard(target)
        self.send(target, value)
        for source in self.sources():
            lead = self.lead(source)
            if source != by and lead and lead.target == target:
                self.show(source)

    # Scenes and cues

    def act(self, action: Action):
        if action.verb == 'next cue':
            self.go()
        elif action.verb == 'freeze':
            self.frozen = not self.frozen
        elif action.verb == 'panic':
            self.send_panic()
        elif action.verb in ('play', 'stop'):
            self.transport(action.verb)
        else:
            self.change([action])

    def change(self, actions, capture=True):
        """Change scenes. Only controls whose job changes are affected."""
        before = {s: self.all_routes(s) for s in self.sources()}
        for action in actions:
            self.stack = self.after(self.stack, action)
        changed = [s for s, routes in before.items() if self.all_routes(s) != routes]
        if capture:
            self.capture(changed)
        for source in changed:
            self.waiting.pop(source, None)
            self.show(source)

    def after(self, stack: list[str], action: Action) -> list[str]:
        verb, scene = action.verb, action.scene
        if verb == 'toggle':
            verb = 'pop' if scene in stack[1:] else 'push'
        if verb == 'switch to':
            return [scene]
        if scene == stack[0]:
            return stack  # The bottom scene stays where it is
        rest = [s for s in stack if s != scene]
        return rest + [scene] if verb == 'push' else rest

    def at_bar(self, bar: float):
        """Call as time passes. Cues happen in order, so one waiting for `go`
        holds back those after it."""
        while not self.frozen and self.next_cue < len(self.patch.cues):
            cue = self.patch.cues[self.next_cue]
            if cue.bar is None or cue.bar > bar:
                return
            self.go()

    def go(self):
        """Do the next cue now, whatever it is waiting for."""
        if self.next_cue < len(self.patch.cues):
            self.next_cue += 1
            self.change(self.patch.cues[self.next_cue - 1].actions)

    def jump(self, bar: float):
        """Go to another part of the song, with the scenes it should have there.
        Cues waiting for `go` count as done if a later cue has passed."""
        passed = [i for i, c in enumerate(self.patch.cues)
                  if c.bar is not None and c.bar <= bar]
        self.next_cue = passed[-1] + 1 if passed else 0
        actions = [a for c in self.patch.cues[:self.next_cue] for a in c.actions]
        self.change([Action('switch to', self.patch.start), *actions])

    # Keeping devices up to date

    def capture(self, sources):
        """Ask for the current values of what some controls are connected to, or
        would be with a button down, so that those are ready at once."""
        wanted = list(dict.fromkeys(
            r.target for s in sources for r in self.all_routes(s)
            if not isinstance(r.target, Action) and r.target[0] in self.ready
            and self.patch.port(r.target).readable))
        self.pending.update(wanted)
        if wanted:
            self.ask(wanted)

    def learned(self, target: Address, value: float | str | None):
        """A device has told us a value, because we asked or because it changed.
        Text is the reason a target has no effect at the moment."""
        asked = target in self.pending
        self.pending.discard(target)
        self.off.pop(target, None)
        if isinstance(value, str):
            self.off[target] = value
            return
        if value is not None:
            self.values[target] = value
        for source in self.sources():
            lead = self.lead(source)
            # Don't take hold of a control someone is using, unless it's waiting
            if lead and lead.target == target and (asked or source not in self.touched):
                self.show(source)

    def lead(self, source: Address) -> Route | None:
        """The route whose value a control shows."""
        return next((r for r in self.routes(source)
                     if not isinstance(r.target, Action)), None)

    def show(self, source: Address):
        """Move a control to its target's value, or have it wait to be moved."""
        lead = self.lead(source)
        value = self.values.get(lead.target) if lead else None
        if value is None or lead.target in self.pending or lead.target in self.off \
                or self.choosing is not None and source == self.patch.chooser.strip:
            return
        x = lead.backward(value)
        if self.patch.port(source).motorized and source not in self.touched:
            self.waiting.pop(source, None)
            self.position[source] = x
            self.send(source, x)
        elif abs(self.position.get(source, -1) - x) > CLOSE:
            self.waiting[source] = x

    def connected(self, device: str):
        """Bring a device that has just arrived up to date."""
        self.ready.add(device)
        for target, value in self.values.items():
            # If it can tell us its values, it knows better than we do
            if target[0] == device and (target in self.unsent
                                        or not self.patch.port(target).readable):
                self.unsent.discard(target)
                self.send(target, value)
        self.capture([s for s in self.sources()
                      if any(r.target[0] == device for r in self.all_routes(s)
                             if not isinstance(r.target, Action))])
        for source in self.sources():
            if source[0] == device:
                self.show(source)

    def disconnected(self, device: str):
        self.ready.discard(device)
        self.pending = {t for t in self.pending if t[0] != device}
        self.down = {b for b in self.down if b[0] != device}
        for source in [s for s in self.touched if s[0] == device]:
            self.touched.discard(source)
        for source in [s for s in self.position if s[0] == device]:
            del self.position[source]  # It could be anywhere when it returns

    def missing(self) -> set[str]:
        return set(self.patch.devices) - self.patch.optional - self.ready
