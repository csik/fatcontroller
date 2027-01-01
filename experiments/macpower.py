"""Hear when macOS is about to sleep, and when it is awake again."""
import ctypes
import time
from ctypes import byref, c_long, c_uint32, c_void_p

_CAN_SLEEP, _WILL_SLEEP = 0xE0000270, 0xE0000280
_WILL_NOT_SLEEP, _HAS_POWERED_ON = 0xE0000290, 0xE0000300


def listen(tell):
    """Call tell('sleeping') and tell('awake') as they happen. Never returns."""
    cf = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    iokit = ctypes.CDLL('/System/Library/Frameworks/IOKit.framework/IOKit')
    callback_type = ctypes.CFUNCTYPE(None, c_void_p, c_uint32, c_uint32, c_void_p)
    iokit.IORegisterForSystemPower.argtypes = [c_void_p, c_void_p, callback_type, c_void_p]
    iokit.IORegisterForSystemPower.restype = c_uint32
    iokit.IOAllowPowerChange.argtypes = [c_uint32, c_long]
    iokit.IONotificationPortGetRunLoopSource.argtypes = [c_void_p]
    iokit.IONotificationPortGetRunLoopSource.restype = c_void_p
    cf.CFRunLoopGetCurrent.restype = c_void_p
    cf.CFRunLoopAddSource.argtypes = [c_void_p] * 3

    @callback_type
    def callback(_, service, message, argument):
        if message == _WILL_SLEEP:
            tell('sleeping')
            time.sleep(0.3)  # Time to let go of the devices
        elif message in (_WILL_NOT_SLEEP, _HAS_POWERED_ON):
            tell('awake')
        if message in (_CAN_SLEEP, _WILL_SLEEP):
            iokit.IOAllowPowerChange(root, argument or 0)

    port, notifier = c_void_p(), c_uint32()
    root = iokit.IORegisterForSystemPower(None, byref(port), callback, byref(notifier))
    if not root:
        raise OSError('Could not register for sleep notifications')
    cf.CFRunLoopAddSource(cf.CFRunLoopGetCurrent(),
                          iokit.IONotificationPortGetRunLoopSource(port),
                          c_void_p.in_dll(cf, 'kCFRunLoopDefaultMode'))
    tell('listening')
    cf.CFRunLoopRun()
