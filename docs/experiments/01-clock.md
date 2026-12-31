# 1. Can Python send a steady MIDI clock?

**Yes, with real-time thread priority on macOS.** The M8 follows tempo, start,
stop and song position. A 10 minute run by ear is still to do.

2026-12-31, Intel MacBook Pro (i9-9880H), macOS 26.7, Python 3.11, mido 1.3.3,
python-rtmidi 1.5.8, 120 bpm. "Late" is how long after its due time a tick was
handed to the MIDI library. It does not include USB or the receiving device.

| Run | Scheduling | Ticks | p99 late | Max late | Over 1 ms |
| --- | --- | --- | --- | --- | --- |
| No MIDI, one long sleep per tick | normal | 1440 | 2.634 ms | 2.746 ms | 973 |
| No MIDI, repeated short sleeps | normal | 2880 | 0.010 ms | 0.029 ms | 0 |
| No MIDI, all cores busy | normal | 1920 | 0.739 ms | 2.492 ms | 13 |
| No MIDI, all cores busy | real-time | 1920 | 0.000 ms | 0.000 ms | 0 |
| M8 | normal | 960 | 3.632 ms | 7.987 ms | 16 |
| M8, FP8 faders moving | normal | 1440 | 0.040 ms | 10.382 ms | 12 |
| M8, FP8 faders moving, all cores busy | real-time | 2880 | 0.001 ms | 0.019 ms | 0 |

All runs except the first use repeated short sleeps.

## What the M8 does with it

Measured from the M8's 24 channel USB audio, with real-time priority and the
faders still. Hits that repeat were lined up by cross-correlation, after
removing the constant difference between the Mac's and the M8's clocks (about
0.002%).

| Tempo sent | Tempo played | Spread of hits (SD), by track | Furthest hit |
| --- | --- | --- | --- |
| 97 bpm, 60 s | 97.002 bpm | 0.3 to 0.8 ms | 2.6 ms |
| 120 bpm, 24 s | 120.00 bpm | 0.4 to 0.7 ms | 1.6 ms |

This includes any variation in the M8's own sequencer and sounds. It has not
been compared with the M8 running on its internal clock.

- **Start and stop:** silent until start. After stop, only a fading tail.
- **Song position:** started at bar 6, it played bar 6 and not bar 1. Started at
  bar 33, it played material matching bar 33, but the test song repeats about
  every 4 bars, so this doesn't prove long jumps. That needs a song with
  distinct sections.
- **Audio channels:** 1-2 look like the mix, 3-18 the eight tracks in stereo and
  19-24 the effects. This is inferred from levels, not documented.

## What this means for the design

- The clock belongs in its own process, with real-time priority. No compiled
  helper is needed on this Mac.
- Linux and the Raspberry Pi need their own version of this. Untested.
- Opening the M8's audio input hung the calling process until macOS microphone
  permission was granted. Audio must never be opened by the clock process
  or anything it waits for.

## Still to do

- Listen to the M8 following the clock for 10 minutes.
- Jump far into a song that has distinct sections.
- Compare with the M8 on its internal clock.

## Repeat it

```sh
.venv/bin/python experiments/clock_test.py --port M8 --faders "PORT NAME" --seconds 60
```
