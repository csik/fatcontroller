"""Doing things on time. See docs/experiments/01-clock.md."""
import ctypes
import sys
import time

SPIN = 0.001  # Wait out the last 1 ms in a loop.


def wait_until(due):
    """macOS wakes sleepers late, by more the longer they sleep. So sleep for
    half of what is left, repeatedly, then spin."""
    while (left := due - time.perf_counter()) > SPIN:
        time.sleep(left / 2)
    while (now := time.perf_counter()) < due:
        pass
    return now


def go_realtime(interval):
    """Ask macOS to schedule this thread as it does audio threads. Each period
    we need up to 2 ms of CPU, finished within 3 ms of waking."""
    if sys.platform != 'darwin':
        return False

    class Timebase(ctypes.Structure):
        _fields_ = [('numer', ctypes.c_uint32), ('denom', ctypes.c_uint32)]

    class Policy(ctypes.Structure):
        _fields_ = [('period', ctypes.c_uint32), ('computation', ctypes.c_uint32),
                    ('constraint', ctypes.c_uint32), ('preemptible', ctypes.c_uint32)]

    lib = ctypes.CDLL(None)
    base = Timebase()
    lib.mach_timebase_info(ctypes.byref(base))
    ticks = lambda s: int(s * 1e9 * base.denom / base.numer)
    lib.pthread_self.restype = ctypes.c_void_p
    lib.pthread_mach_thread_np.argtypes = [ctypes.c_void_p]
    lib.pthread_mach_thread_np.restype = ctypes.c_uint32
    lib.thread_policy_set.argtypes = [ctypes.c_uint32, ctypes.c_int,
                                      ctypes.POINTER(Policy), ctypes.c_uint32]
    thread = lib.pthread_mach_thread_np(lib.pthread_self())
    policy = Policy(ticks(interval), ticks(.002), ticks(.003), 1)
    THREAD_TIME_CONSTRAINT_POLICY = 2
    return lib.thread_policy_set(thread, THREAD_TIME_CONSTRAINT_POLICY,
                                 ctypes.byref(policy), 4) == 0
