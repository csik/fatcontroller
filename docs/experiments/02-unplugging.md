# 2. What happens when devices are unplugged?

**Single unplugs of the FP8 and M8 recover without a restart, including quick
M8 ones, and no longer affect other devices.** Losing everything at once and
computer sleep are still to be tested.

2026-12-31, the same Mac as [experiment 1](01-clock.md), FaderPort 8 and M8 over
USB, with `experiments/replug_test.py`. The performer pulled the cables and
judged the sound. Times are from the log.

| Test | Result |
| --- | --- |
| FP8 unplugged while playing | Music continues. Ready 0.5 s after it reappears |
| Fader moved while unplugged | Returns to its earlier position on reconnection |
| M8 unplugged | Long samples ring out, then silence. Nothing sticks |
| M8 rejoins with stop, position, continue | In time, but restarts tracks stopped in live mode |
| M8 rejoins with clock only, at the same point in the bar | In time, keeping the live mode tracks |
| M8 cable pulled and pushed straight back | Recovers, after the fixes below |
| M8 unplugged, effect on the FP8 | None, after the fixes below |
| FP8 cable pulled and pushed straight back | Recovers, but it was never gone for less than about 4 s |

## Failures we found, and what they mean

1. **Sending to an unplugged device gives no error.** Something has to watch for
   it.
2. **Listing ports can crash** if one vanishes meanwhile (`InvalidPortError` from
   rtmidi, through mido). Opening one looks ports up the same way. The watcher
   uses CoreMIDI directly, and opening is allowed to fail.
3. **A quick replug can be invisible.** The M8 came back with the same name, IDs
   and handles before the port list could be read. Its serial port gave it away.
4. **macOS can block for 2 to 3 seconds** when the M8 is unplugged, both for
   listing ports and for closing one. At first this froze the FP8, and once the
   clock itself. Now the watcher and each device have their own process, and
   follow one shared timeline.
5. **The M8's serial port vanishes about 2 s before its MIDI ports.** That tells
   us which tick it stalled on, which is what lets it resume in time.

## A long run

The M8's clock ran for 42 minutes, from 19:01 to 19:42, with no tick over 1 ms late, other
than while the M8 was unplugged. From 19:30 the ordinary loop that drives the
FP8 was held up 75 times by more than 60 ms, and once by 287 ms.

The cause is not known. The Mac was busy at the time (15 minute load average 9),
but running twice as many busy processes as there are cores did not reproduce it:
over about 25 s of play, the worst gap was 25 ms with normal priority and 38 ms with
real-time priority. Other candidates are macOS slowing down background programs,
or the low battery (12% shortly afterwards). The FP8 loop now uses real-time
priority as a precaution, which has not been shown to help.

## Still to do

- Unplug everything at once, and reconnect in another order and to other ports.
- Sleep and wake the computer.
- A very quick FP8 replug. It has no serial port to give it away.
- Read the M8's mode from its screen, to choose how it rejoins.
