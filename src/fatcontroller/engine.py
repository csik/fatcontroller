"""Works out what should happen when something moves, or a scene changes.

It knows nothing about hardware or time: it is told what happened, and calls
`send(address, value)`, `panic()` and `transport('play' or 'stop')`. That makes every rule here testable.

- Values belong to targets. When a fader gets a new job, it moves to show its
  new target's value. With several targets, it shows the first.
- A control without a motor, or one being touched, can't be moved. It does
  nothing until it reaches the target's value, so the sound never jumps.
- If a target's value isn't known yet, the control takes over at once.
"""
from .patch import Action, Address, Patch, Route

CLOSE = 0.02  # Near enough for a control to pick up a value


class Engine:
    def __init__(self, patch: Patch, send, panic=lambda: None, transport=lambda verb: None):
        self.patch, self.send = patch, send
        self.send_panic, self.transport = panic, transport
        self.stack = [patch.start]
        self.values: dict[Address, float] = dict(patch.values)
        self.position: dict[Address, float] = {}
        self.touched: set[Address] = set()
        self.waiting: dict[Address, float] = {}  # Where each must reach to take over
        self.next_cue = 0
        self.frozen = False
        self.ready: set[str] = set()

    # What is connected to what

    def routes(self, source: Address) -> tuple[Route, ...]:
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
        routes = [r for r in self.routes(source) if not isinstance(r.target, Action)]
        goal = self.waiting.get(source)
        if goal is not None:
            passed = before is not None and min(before, x) <= goal <= max(before, x)
            if not passed and abs(x - goal) > CLOSE:
                return
            del self.waiting[source]
        for route in routes:
            self.assign(route.target, route.forward(x), by=source)

    def button(self, source: Address, pressed: bool):
        for route in self.routes(source):
            if not isinstance(route.target, Action):
                self.assign(route.target, route.forward(float(pressed)), by=source)
            elif pressed:
                self.act(route.target)

    def touch(self, source: Address, touching: bool):
        if touching:
            self.touched.add(source)
        else:
            self.touched.discard(source)
            if source in self.waiting:
                self.show(source)

    def assign(self, target: Address, value: float, by: Address | None = None):
        """Change a target, and keep any other control that shows it in step."""
        self.values[target] = value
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

    def change(self, actions):
        """Change scenes. Only controls whose job changes are affected."""
        before = {s: self.routes(s) for s in self.sources()}
        for action in actions:
            self.stack = self.after(self.stack, action)
        for source, routes in before.items():
            if self.routes(source) != routes:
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

    def lead(self, source: Address) -> Route | None:
        """The route whose value a control shows."""
        return next((r for r in self.routes(source)
                     if not isinstance(r.target, Action)), None)

    def show(self, source: Address):
        """Move a control to its target's value, or have it wait to be moved."""
        lead = self.lead(source)
        value = self.values.get(lead.target) if lead else None
        if value is None:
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
            if target[0] == device:
                self.send(target, value)
        for source in self.sources():
            if source[0] == device:
                self.show(source)

    def disconnected(self, device: str):
        self.ready.discard(device)
        for source in [s for s in self.touched if s[0] == device]:
            self.touched.discard(source)
        for source in [s for s in self.position if s[0] == device]:
            del self.position[source]  # It could be anywhere when it returns

    def missing(self) -> set[str]:
        return set(self.patch.devices) - self.patch.optional - self.ready
