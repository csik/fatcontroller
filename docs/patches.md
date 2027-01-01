# Writing patches

A patch is a text file that says what controls what, and when that changes.
[squeeze.yaml](../examples/squeeze.yaml) is a complete one.

```sh
fatcontroller devices          # what can be used. Add --json for every port
fatcontroller check FILE       # find every problem, with line numbers
fatcontroller show FILE        # print it as a cue sheet
```

**LLMs:** run `fatcontroller devices --json` first and use only the port IDs it
lists. Run `check` after every change, and show the performer the output of
`show`, not the YAML.

## Sections

| Section | What it holds |
| --- | --- |
| `title`, `bpm` | Optional. The tempo is 120 if not given |
| `devices` | Your name for each device, and its plugin. `optional: yes` if the show can go on without it |
| `names` | Your words for ports, such as `bass cutoff: m8.cutoff` |
| `values` | Where targets start, such as `volume: 80%` |
| `scenes` | Named lists of routes |
| `start` | The bottom scene. The first one if not given |
| `chooser` | Optional. Picks a scene from a list on a small screen |
| `cues` | When scenes change, in order |

## Routes

```yaml
- desk.fader.1 -> volume
- desk.fader.1 -> [bass cutoff, lead resonance | invert, reface cutoff | scale 20..90]
- desk.button.1 -> toggle squeeze
```

`desk.fader.1..8 -> m8.volume.1..8` is short for eight routes. End a target with
`as VOL` to choose what a small screen calls it, in up to 7 letters.

`desk.fader.1 while desk.select.1 -> m8.resonance.1` applies only while that button
is down, in place of whatever else the fader does.

A source is a device and port. A target is a port, a name, or an action. Each
target can have transforms after `|`, done from left to right:

- `invert`
- `scale 20..90` uses the target's own units; `scale 20%..90%` is a share of its
  range
- `curve 2` gives more detail at the bottom, and `curve 0.5` at the top
- `steps 4` jumps between evenly spaced values

Buttons can also do actions: `push`, `pop`, `toggle` or `switch to` a scene,
`play`, `stop`, `next cue`, `freeze` (stop automatic cues) and `panic`.

## Scenes

Scenes stack. The topmost one that mentions a control decides everything that
control does; controls it doesn't mention carry on as before. Popping a scene
gives its controls their old jobs back. The bottom scene can't be popped.

Some devices can tell us their settings (`readable` in `devices --json`). Those are
looked up whenever a scene starts using them, and the controls wait until then.

Changing scenes never changes the sound. A motorized fader moves to show its new
target's value, or its first target's if it has several. The others follow when
it is next moved, which can be a jump. A control without a motor does nothing until it
reaches that value. A motorized one that is being held changes the value from
where it was, and moves to the right place when let go.

## Chooser

```yaml
chooser:
  open: desk.track       # Opens the list, and closes it again
  turn: desk.wheel       # Moves through it
  load: desk.read        # Switches to the chosen scene
  strip: desk.fader.8    # Whose small screen shows it. That fader rests meanwhile
```

## Cues

```yaml
- at: bar 33
  push: squeeze
- at: go
  pop: squeeze
```

Cues happen in order. `at: go` waits for the `next cue` action, and holds back
the cues after it. `next cue` also does a bar cue early.
