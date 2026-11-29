"""Shared legacy/managed capture-capacity guard; no I/O or framework imports."""

import threading


# Both legacy CameraManager.start and managed start/test serialize on this lock
# so their cross-checks and reservations cannot interleave.
lock = threading.Lock()


class CameraCapacityConflict(RuntimeError):
    """Raised when legacy and managed capture would overlap.

    Messages are fixed constants; HTTP callers map this to a sanitized 409.
    """
