"""LOCK: one Live sweep at a time, so the UI button and the repeat loop never run together.
The lock file (data/live/sweep.lock) holds the owner's pid and start time."""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

STALE_AFTER_S = 30 * 60


class SweepBusy(RuntimeError):
    """Another sweep holds the lock."""


def _owner_gone(pid) -> bool:
    try:
        os.kill(int(pid), 0)          # signal 0 only asks whether the process exists
    except ProcessLookupError:
        return True
    except (OSError, TypeError, ValueError):
        return False                  # cannot tell: assume it is still running
    return False


def is_stale(path: Path, now: float | None = None) -> bool:
    """Older than 30 minutes, or left behind by a process that no longer exists."""
    try:
        info = json.loads(path.read_text())
        started, pid = float(info["ts"]), info["pid"]
    except (OSError, ValueError, KeyError, TypeError):
        try:                          # half-written or damaged: judge by the file's age
            return (now or time.time()) - path.stat().st_mtime > STALE_AFTER_S
        except OSError:
            return True
    return (now or time.time()) - started > STALE_AFTER_S or _owner_gone(pid)


def _create(path: Path) -> bool:
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as f:
        json.dump({"pid": os.getpid(), "ts": time.time()}, f)
    return True


@contextmanager
def held(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not _create(path):
        if not is_stale(path):
            raise SweepBusy("another sweep is already running")
        path.unlink(missing_ok=True)
        if not _create(path):
            raise SweepBusy("another sweep is already running")
    try:
        yield
    finally:
        path.unlink(missing_ok=True)
