"""Desk mode: keep a read-only copy of the records repository up to date.

In desk mode (ARENA_MODE=desk) the server never commits. The GitHub workflows are the only writer of the records
repository; the desk fetches it every ARENA_MIRROR_S seconds and re-indexes when main moved.
"""

from __future__ import annotations

import os
import subprocess
import threading
import traceback


def desk_mode() -> bool:
    return os.environ.get("ARENA_MODE", "").lower() == "desk"


class Mirror:
    def __init__(self, repo, store, interval_s: float | None = None):
        self.repo, self.store = repo, store
        self.interval = interval_s or float(os.environ.get("ARENA_MIRROR_S", "60"))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _git(self, *args: str) -> str:
        p = subprocess.run(["git", "-C", str(self.repo.path), *args], capture_output=True, text=True,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if p.returncode:
            raise RuntimeError(f"git {' '.join(args)}: {p.stderr.strip()}")
        return p.stdout.strip()

    def sync(self) -> bool:
        """Fetch main and move to it. Returns True when the records changed."""
        from .repo import reindex

        if not self._git("remote").strip():
            return False
        before = self._git("rev-parse", "HEAD")
        self._git("fetch", "--quiet", "origin", "main")
        after = self._git("rev-parse", "FETCH_HEAD")
        if after == before:
            return False
        self._git("reset", "--quiet", "--hard", after)
        reindex(self.repo, self.store)
        return True

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.wait(self.interval):
                try:
                    self.sync()
                except Exception:
                    traceback.print_exc()

        self._thread = threading.Thread(target=loop, daemon=True, name="records-mirror")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
