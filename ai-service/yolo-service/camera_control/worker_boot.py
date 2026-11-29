"""Linux child lifetime guard; no capture or model imports."""

import ctypes
import os
import signal


def guard_parent(parent_pid):
    # Parent death is abnormal: kill rather than leave unattended capture.
    # Normal STOP uses SIGTERM and the worker's finalization path.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:  # PR_SET_PDEATHSIG
        raise RuntimeError("Worker lifetime guard unavailable")
    if os.getppid() != parent_pid:
        raise RuntimeError("Camera owner exited")
