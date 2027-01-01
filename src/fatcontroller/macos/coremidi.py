"""List macOS MIDI ports with the details mido leaves out."""
import ctypes
from ctypes import byref, c_char_p, c_int32, c_long, c_uint32, c_void_p
from typing import NamedTuple

_cf = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
_midi = ctypes.CDLL('/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI')
_cf.CFStringGetCString.argtypes = [c_void_p, c_char_p, c_long, c_uint32]
_cf.CFRelease.argtypes = [c_void_p]
_midi.MIDIObjectGetStringProperty.argtypes = [c_uint32, c_void_p, c_void_p]
_midi.MIDIObjectGetIntegerProperty.argtypes = [c_uint32, c_void_p, c_void_p]
for _f in ('MIDIGetSource', 'MIDIGetDestination'):
    getattr(_midi, _f).argtypes = [c_long]
    getattr(_midi, _f).restype = c_uint32
for _f in ('MIDIGetNumberOfSources', 'MIDIGetNumberOfDestinations'):
    getattr(_midi, _f).restype = c_long
_UTF8 = 0x08000100


class Port(NamedTuple):
    name: str       # What the device calls itself
    display: str    # What mido calls it, which the user can change
    uid: int
    ref: int        # CoreMIDI's handle for this connection


def _text(ref, prop):
    value = c_void_p()
    if _midi.MIDIObjectGetStringProperty(ref, c_void_p.in_dll(_midi, prop), byref(value)):
        return None
    buffer = ctypes.create_string_buffer(512)
    ok = _cf.CFStringGetCString(value, buffer, len(buffer), _UTF8)
    _cf.CFRelease(value)
    return buffer.value.decode() if ok else None


def _ports(count, get):
    ports = []
    for i in range(count()):
        ref, uid = get(i), c_int32()
        if ref and not _midi.MIDIObjectGetIntegerProperty(
                ref, c_void_p.in_dll(_midi, 'kMIDIPropertyUniqueID'), byref(uid)):
            ports.append(Port(_text(ref, 'kMIDIPropertyName'),
                              _text(ref, 'kMIDIPropertyDisplayName'), uid.value, ref))
    return ports


def inputs():
    return _ports(_midi.MIDIGetNumberOfSources, _midi.MIDIGetSource)


def outputs():
    return _ports(_midi.MIDIGetNumberOfDestinations, _midi.MIDIGetDestination)


if __name__ == '__main__':
    print('inputs ', *inputs(), sep='\n  ')
    print('outputs', *outputs(), sep='\n  ')
