# 2. What happens when devices are unplugged?

**Everything recovered without a restart, once the problems below were fixed,**
and one device's trouble no longer affects the others.

2026-12-31 and 2027-01-01, the same Mac as [experiment 1](01-clock.md), FaderPort 8 and M8 over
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
| FP8 cable pulled and pushed straight back | Recovers. It was gone for about 0.5 s and 1.5 s |
| Both unplugged, FP8 reconnected first | Both recover. The timeline carries on with nothing connected |
| Mac woken 1 s after being put to sleep | Both recover. The M8 resumes about 5 s later |
| Lid closed, with 58 s of full sleep | Both recover |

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

6. **Sleep can silence devices without them seeming to leave.** When the Mac was
   woken soon after being put to sleep, both devices stopped and the FP8 lost its
   text, but no port disappeared and the clock never paused. The program now
   listens for macOS's sleep and wake messages and sets everything up again.
7. **Don't guess that the computer is awake.** A fallback timer reconnected the
   devices 13 s before the lid was opened. It has been removed. Wake messages
   arrived every time.

One fault is unexplained: once, on the first start after the Mac had slept, the
FP8's buttons worked but fader 8 did not move until the FP8 was replugged. It did
not happen again.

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

- Reconnect to different USB ports, and through a hub.
- Watch for the one-way FP8 connection described above.
- Read the M8's mode from its screen, to choose how it rejoins.
- Stop the computer going to sleep by itself during a show.
