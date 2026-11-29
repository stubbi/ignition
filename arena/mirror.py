"""Desk mode: keep a read-only copy of the records repository up to date.

In desk mode (ARENA_MODE=desk) the server never commits. The GitHub workflows are the only writer of the records
repository; the desk fetches it every ARENA_MIRROR_S seconds (30 by default) and indexes what changed.

The working tree and the index always describe the same commit: a new commit is indexed first (new submission
directories one by one, anything else by a full rebuild from a separate checkout) and the working tree moves to it
only when that worked. A failed sync leaves both at the last good commit, is retried with backoff, and shows in
/api/ready as degraded.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
from pathlib import Path

INDEXED = "mirror_indexed_commit"  # desk_meta key: the commit the index describes
MAX_BACKOFF_S = 15 * 60


def desk_mode() -> bool:
    return os.environ.get("ARENA_MODE", "").lower() == "desk"


class Mirror:
    def __init__(self, repo, store, interval_s: float | None = None, after_sync=None):
        self.repo, self.store = repo, store
        self.interval = interval_s or float(os.environ.get("ARENA_MIRROR_S", "30"))
        self.after_sync = after_sync  # called after the index changed, e.g. to warm caches
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.failures = 0
        self.last_error: str | None = None
        self.last_ok: float | None = None
        self.last: dict = {}
        self.origin: str | None = None

    def _git(self, *args: str) -> str:
        p = subprocess.run(["git", "-C", str(self.repo.path), *args], capture_output=True, text=True,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if p.returncode:
            raise RuntimeError(f"git {' '.join(args)}: {p.stderr.strip()}")
        return p.stdout.strip()

    def indexed(self) -> str:
        """The commit the index describes. A database from before this was recorded describes HEAD."""
        return self.store.meta(INDEXED) or self._git("rev-parse", "HEAD")

    def mark_indexed(self, commit: str | None = None) -> None:
        self.store.set_meta(INDEXED, commit or self._git("rev-parse", "HEAD"))

    def status(self) -> dict:
        behind = bool(self.origin) and self.origin != self.store.meta(INDEXED)
        return {"indexed": self.store.meta(INDEXED), "origin": self.origin, "behind": behind,
                "last_sync": self.last_ok, "failures": self.failures, "last_error": self.last_error,
                "last": self.last, "degraded": self.failures > 0}

    # ------------------------------------------------------------------ one sync
    def sync(self) -> bool:
        """Fetch main and index it. Returns True when the index changed. Raises when indexing failed; the index
        and the working tree then stay at the last good commit."""
        with self._lock:
            try:
                changed = self._sync()
            except Exception as e:
                self.failures += 1
                self.last_error = f"{type(e).__name__}: {str(e)[:500]}"
                raise
            self.failures, self.last_error, self.last_ok = 0, None, time.time()
        if changed and self.after_sync:
            self.after_sync()
        return changed

    def _sync(self) -> bool:
        if not self._git("remote").strip():
            return False
        self._git("fetch", "--quiet", "origin", "main")
        target = self.origin = self._git("rev-parse", "FETCH_HEAD")
        base = self.indexed()
        if target == base:
            if self._git("rev-parse", "HEAD") != target:  # an earlier sync indexed it but did not move the tree
                self._git("reset", "--quiet", "--hard", target)
            return False
        t0 = time.time()
        added, other = self._changes(base, target)
        if added is None:
            mode = "full"
            self._full(target)
        else:
            from .repo import NeedsFullIndex, index_added

            mode = "incremental"
            try:
                if added:
                    index_added(self.repo, self.store, target, added)
            except NeedsFullIndex:
                mode = "full"
                self._full(target)
        self._git("reset", "--quiet", "--hard", target)
        self.mark_indexed(target)
        if any(p.startswith(("library/", "reports/")) for p in other) and (self.repo.path / "library").exists():
            from . import content

            content.startup(self.store, self.repo)
        self.last = {"mode": mode, "commit": target, "entries": len(added or []), "seconds": round(time.time() - t0, 3)}
        return True

    def _changes(self, base: str, target: str) -> tuple[list[str] | None, list[str]]:
        """New submission directories between two commits, and the other paths that changed. None for the
        directories when the change needs a full rebuild: history rewritten, or an entry edited or removed."""
        try:
            self._git("merge-base", "--is-ancestor", base, target)
        except RuntimeError:
            return None, []
        added: dict[str, None] = {}
        other = []
        for line in self._git("diff", "--name-status", "--no-renames", base, target).splitlines():
            status, _, path = line.partition("\t")
            if not path.startswith("submissions/"):
                other.append(path)
                continue
            parts = path.split("/")
            if status != "A" or len(parts) < 6:
                return None, other
            added["/".join(parts[:5])] = None
        for rel in added:
            if subprocess.run(["git", "-C", str(self.repo.path), "cat-file", "-e", f"{base}:{rel}"],
                              capture_output=True).returncode == 0:
                return None, other  # a file added to an existing entry changes that entry
        return list(added), other

    def _full(self, target: str) -> None:
        """Rebuild the whole index from a separate checkout of `target`; the served tree stays where it is."""
        from .repo import RecordsRepo, reindex

        tmp = tempfile.mkdtemp(prefix="ignition-mirror-")
        tree = Path(tmp) / "tree"
        try:
            self._git("worktree", "add", "--quiet", "--detach", str(tree), target)
            reindex(RecordsRepo(tree, web_url=self.repo.web_url), self.store)
        finally:
            subprocess.run(["git", "-C", str(self.repo.path), "worktree", "remove", "--force", str(tree)],
                           capture_output=True)
            shutil.rmtree(tmp, ignore_errors=True)
            subprocess.run(["git", "-C", str(self.repo.path), "worktree", "prune"], capture_output=True)

    # ------------------------------------------------------------------ the loop
    def delay(self) -> float:
        """Seconds until the next sync: the interval, doubled after each failure in a row, at most 15 minutes."""
        if not self.failures:
            return self.interval
        return min(max(MAX_BACKOFF_S, self.interval), self.interval * 2 ** min(self.failures, 10))

    def start(self) -> None:
        def loop() -> None:
            wait = self.delay()
            while not self._stop.wait(wait):
                try:
                    self.sync()
                except Exception:
                    traceback.print_exc()
                wait = self.delay()

        self._thread = threading.Thread(target=loop, daemon=True, name="records-mirror")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
