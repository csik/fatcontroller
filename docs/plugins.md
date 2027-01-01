# Writing a device plugin

A plugin is a subclass of `Device` in
[device.py](../src/fatcontroller/device.py), which documents every method.
[fakes.py](../src/fatcontroller/fakes.py) has the smallest ones, and
[misbehaving.py](../tests/misbehaving.py) uses every method.

1. Describe it in `info`: its ports, their ranges in the device's own units, and
   any quirks. This is all that patches, cue sheets and LLMs see.
2. `find` it in the `Hardware` it is given. Match on the name the device gives
   itself or its USB serial number, not the display name, which users can change.
   Return something that changes if it is replugged.
3. `open` and set it up from nothing. It may have forgotten everything.
4. `send` values to it, and `emit` what it does.
5. List it as an entry point in the `fatcontroller.devices` group.

## What you can rely on

Each device has its own process, so a plugin may block, crash or raise an error
without disturbing the others. You don't need to catch errors or reconnect:

| If | Then |
| --- | --- |
| it is unplugged, or the computer sleeps | `close`, then `open` once it has been back for half a second |
| a method raises | `close`, then `open` after 1, 2, then 5 seconds |
| it blocks | the others carry on. It gets the latest values when it returns |
| its process dies, or is silent for 15 seconds | a new process is started |

After `open`, the current value of every target arrives through `send`. If
`follows_clock` is set, `tick` is called 24 times a beat with real-time priority.
A device that connects late starts at the current tick, and misses the earlier
ones.

Sending to a device that has gone gives no error on macOS. If there is a quick way
to tell, such as a serial port vanishing, check it in `still_there`.

## Not done yet

- Linux: nothing watches the hardware there, so only fake devices work.
- If the main program dies, its devices stop too. The design calls for the clock
  to carry on.
- Plugins have no settings that can be given in a patch.

## Screens, lights and readable settings

- Give a source `strip=True` if it has a small screen, and show what `strip` gets.
- Give a target `readable=True` if you can find out its value, and write `capture`.
  Always answer for every port, with None if it can't be read.
- List settings a patch can give you in `info.options`.

[faderport8.py](../src/fatcontroller/plugins/faderport8.py) and
[m8.py](../src/fatcontroller/plugins/m8.py) are complete examples.
