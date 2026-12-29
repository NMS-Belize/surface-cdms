"""Reload the idle development wizard without spawning a second listener."""
import os
from pathlib import Path
import sys
import threading
import time

from . import runtime


def snapshot():
    # Watch installer Python only. Templates and static files reload per request.
    files = {}
    for path in runtime.PACKAGE.rglob("*.py"):
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        files[path] = (stat.st_mtime_ns, stat.st_size)
    return files


def watch():
    original = snapshot()
    while runtime.authorized():
        time.sleep(1)
        if snapshot() == original:
            continue
        try:
            with runtime.installation_lock():
                if not runtime.authorized():
                    return
                runtime.log("Reloading idle development wizard")
                # Preserve PID, session marker and original credential deadline.
                # The socket and lock are close-on-exec. No supervisor survives stop.
                os.execv(sys.executable, [sys.executable, *sys.argv])
        except BlockingIOError:
            continue


def start():
    threading.Thread(target=watch, name="wizard-source-watch", daemon=True).start()
