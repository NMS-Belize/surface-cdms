"""Shared local lock inherited by the worker across exec on Ubuntu."""
import fcntl
from pathlib import Path
from contextlib import contextmanager


@contextmanager
def installation_lock():
    directory = Path.home() / ".surface-cdms"
    directory.mkdir(mode=0o700, exist_ok=True)
    with (directory / "installation.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield lock.fileno()
        # Closing the last descriptor releases the lock, including on crashes.
