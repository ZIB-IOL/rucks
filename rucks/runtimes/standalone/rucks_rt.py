"""rucks runtime — work counter for Python.

When RUCKS_LIB is set (or a librucks_rt shared library is found), counters
are shared with C/C++ code in the same process via the pointer API.
Otherwise, falls back to pure-Python counters (standalone mode).
"""
import ctypes
import os
import sys

# ── try to load the C runtime for cross-language counting ────────────
_lib = None
_loop_ptr = None
_func_ptr = None

def _try_load_lib():
    global _lib, _loop_ptr, _func_ptr
    # Check RUCKS_LIB env var, then common names
    candidates = []
    env = os.environ.get('RUCKS_LIB')
    if env:
        candidates.append(env)
    for name in ('librucks_rt.dylib', 'librucks_rt.so', 'rucks_rt.dll'):
        candidates.append(name)
        candidates.append(os.path.join('.', name))
    for path in candidates:
        try:
            lib = ctypes.CDLL(path)
            lib.rucks_loop_counter_ptr.restype = ctypes.POINTER(ctypes.c_ulonglong)
            lib.rucks_func_counter_ptr.restype = ctypes.POINTER(ctypes.c_ulonglong)
            _lib = lib
            _loop_ptr = lib.rucks_loop_counter_ptr()
            _func_ptr = lib.rucks_func_counter_ptr()
            return
        except OSError:
            continue

_try_load_lib()

# ── fallback: pure-Python counters ───────────────────────────────────
_loop_count = 0
_func_count = 0


def loop_inc():
    if _loop_ptr is not None:
        _loop_ptr[0] += 1
        return _loop_ptr[0]
    global _loop_count
    _loop_count += 1
    return _loop_count


def func_inc():
    if _func_ptr is not None:
        _func_ptr[0] += 1
        return _func_ptr[0]
    global _func_count
    _func_count += 1
    return _func_count


def loop_count():
    if _lib is not None:
        return _lib.rucks_loop_count()
    return _loop_count


def func_count():
    if _lib is not None:
        return _lib.rucks_func_count()
    return _func_count


def total_count():
    return loop_count() + func_count()


def reset():
    global _loop_count, _func_count
    if _lib is not None:
        _lib.rucks_reset()
    else:
        _loop_count = 0
        _func_count = 0


def report():
    if _lib is not None:
        _lib.rucks_report()
    else:
        print(f"RUCKS_LOOPS={_loop_count}", file=sys.stderr)
        print(f"RUCKS_FUNCS={_func_count}", file=sys.stderr)
        print(f"RUCKS_TOTAL={_loop_count + _func_count}", file=sys.stderr)
