# Design

This is the agreed starting point. Experiments may change it.

## Concepts

- **Device**: a plugin that declares its ports, value ranges, units, quirks and
  how to recognize its hardware.
- **Signal**: typed as control, note, clock, trigger, text or audio.
- **Route**: source -> transforms -> one or more targets.
- **Scene**: a named layer of routes. Removing it restores what was underneath.
- **Cue**: when scenes change: by bar, by button or by hand.

The idea, in short. [Writing patches](patches.md) has the real format:

```yaml
scenes:
  base:
    - fp8.fader.1 -> m8.track1.volume
  squeeze:
    - fp8.fader.1 -> [m8.bass.cutoff, m8.lead.cutoff | invert]
cues:
  - at: bar 33
    push: squeeze
  - at: bar 49
    pop: squeeze
```

Values belong to the target, not the controller. When a scene ends, a motorized
fader moves back to its target's last value. Controllers without motors have to
pick the value up first.

Every route can be described as a plain sentence. Scribble strips, screens and
cue sheets all use it, so they can't disagree.

## Decisions

- **fatcontroller leads the tempo.** There is one shared timeline, and each device
  has its own process that follows it. Opening, closing or listing ports can
  block for 2 seconds when a device is unplugged, so one device's trouble must
  never hold up another, and the watcher needs its own process too.
- **Anything a performer touches should get real-time priority**, not only the
  clock. This is a precaution: see experiment 2.
- **Devices rejoin according to their mode.** An M8 in live mode resumes from
  where it stalled, keeping the performer's choice of tracks. In song playback it
  jumps to the current position. If the mode is unknown, it resumes.
- **Audio is a control source at first.** Performance sound does not pass
  through fatcontroller.
- **Patches are text files**, checked before loading. Custom transforms are
  Python.
- **Plugins are found with Python entry points.** A plugin error disables that
  device, not the show.
- **One MCP server** describes the whole system, generated from plugin metadata.
  No LLM is needed during a performance.
- **ROS 2 runs in a separate process.** The robot has its own limits and stop.
- **Personal sets, songs and samples** are kept outside this repo.

## Presence and failure

A shared watcher tracks hardware. Devices are matched by model and unique ID
before display name, which users can change. A device may have several parts
(the M8 is MIDI, serial and audio) that come and go separately. Each device is
*absent*, *starting*, *ready*, *degraded* or *lost*.

1. Fail quietly: hold values by default, with no sudden jumps.
2. Rejoin the present: a returning device gets the current state, not a replay.
3. The performer always wins: panic, freeze and next cue are always available.
4. Check everything before the show with one command.
5. Devices can be required or optional, and can have substitutes.
6. Keep a log that can be replayed as a test.

Every plugin must pass the same tests against a fake device that can unplug,
stall, flicker and send garbage.
