"""Scratch folders for index builds and checkouts. Each is named by the process that made it, so a desk that was
killed in the middle of a reindex leaves nothing behind for long: the next start removes the folders of processes
that are gone, and a desk removes its own when it stops."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from pathlib import Path

_OWNED = re.compile(r"ignition-(\d+)-[a-z]+-")
_UNOWNED = re.compile(r"ignition-(index|mirror|mirror-entries)-")  # named before folders carried their process
IDLE_S = 3600


def make(kind: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=f"ignition-{os.getpid()}-{kind}-"))


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _idle(d: Path, seconds: float) -> bool:
    newest = max((f.stat().st_mtime for f in d.rglob("*") if f.is_file()), default=d.stat().st_mtime)
    return time.time() - newest > seconds


def sweep() -> list[str]:
    """Removes this process's folders and those of processes that are gone; call it at start and at exit only.
    A folder without a process in its name goes once nothing in it changed for an hour."""
    gone = []
    for d in Path(tempfile.gettempdir()).glob("ignition-*"):
        m = _OWNED.match(d.name)
        if m and (int(m[1]) == os.getpid() or not _alive(int(m[1]))) or \
                not m and _UNOWNED.match(d.name) and _idle(d, IDLE_S):
            shutil.rmtree(d, ignore_errors=True)
            gone.append(str(d))
    return gone
