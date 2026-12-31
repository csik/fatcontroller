# 1. Can Python send a steady MIDI clock?

**On the sending side, yes, with real-time thread priority on macOS.** Whether
the M8 follows it without audible wobble has not been confirmed yet.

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

## What this means for the design

- The clock belongs in its own process, with real-time priority. No compiled
  helper is needed on this Mac.
- Linux and the Raspberry Pi need their own version of this. Untested.
- Opening the M8's audio input hung the calling process, probably waiting for
  macOS microphone permission. Audio must never be opened by the clock process
  or anything it waits for.

## Still to do

- Listen to the M8 following the clock for 10 minutes.
- Start from a later bar with song position.

## Repeat it

```sh
.venv/bin/python experiments/clock_test.py --port M8 --faders "PORT NAME" --seconds 60
```
