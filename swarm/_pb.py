"""pybullet, imported once without its "pybullet build time" line (printed by its C code)."""
import os
import sys


def _c_flush():
    try:
        import ctypes
        ctypes.CDLL(None).fflush(None)
    except Exception:                                    # noqa: BLE001 (Windows: nothing to do)
        pass


def _load():
    try:
        sys.stdout.flush()
        sys.stderr.flush()
        saved = [os.dup(1), os.dup(2)]
    except (OSError, ValueError, AttributeError):        # no real stdout/stderr (some notebooks)
        import pybullet
        return pybullet
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.dup2(null, 2)
    try:
        import pybullet
        _c_flush()                                       # buffered C output goes to /dev/null too
    finally:
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        for fd in saved + [null]:
            os.close(fd)
    return pybullet


p = _load()
