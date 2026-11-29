"""Desk mode: keep a read-only copy of the records repository up to date.

In desk mode (ARENA_MODE=desk) the server never commits. The GitHub workflows are the only writer of the records
repository; the desk fetches it every ARENA_MIRROR_S seconds (30 by default) and indexes what changed.

The working tree and the index always describe the same commit: a new commit is indexed first and the working tree
moves to it only when that worked. Changed submission directories are indexed from git, each track replayed from
its earliest change (so out-of-order landings and re-runs stay incremental); a full rebuild from a separate checkout
runs only when history was rewritten or too much would be replayed. A failed sync leaves both at the last good
commit and is retried with backoff. Records that cannot be read are left out and listed, as the site build does.
While any of this means answers may miss the newest records, stale() says why; the server puts it in a header and
in the answers agents act on.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
from pathlib import Path

INDEXED = "mirror_indexed_commit"  # desk_meta key: the commit the index describes
SKIPPED = "mirror_skipped"  # desk_meta key: records the index left out, with the reason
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
        self.fetch_error: str | None = None
        self.fetch_detail: str | None = None  # git's own words, for the operator
        self.last_ok: float | None = None
        self.last: dict = {}
        self.origin: str | None = None
        self.busy: dict | None = None  # the sync running now: {"mode", "since", "commit"}

    def _git(self, *args: str) -> str:
        p = subprocess.run(["git", "-C", str(self.repo.path), *args], capture_output=True, text=True,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if p.returncode:
            raise RuntimeError(f"git {' '.join(args)}: {p.stderr.strip()}")
        return p.stdout.strip()

    def indexed(self) -> str:
        """The commit the index describes. A database from before this was recorded describes HEAD."""
        return self.store.meta(INDEXED) or self._git("rev-parse", "HEAD")

    def mark_indexed(self, commit: str | None = None, skipped: list | None = None) -> None:
        self.store.set_meta(INDEXED, commit or self._git("rev-parse", "HEAD"))
        if skipped is not None:
            self.store.set_meta(SKIPPED, json.dumps(skipped[:50]))

    def skipped(self) -> list[dict]:
        try:
            return json.loads(self.store.meta(SKIPPED) or "[]")
        except ValueError:
            return []

    def stale(self) -> str | None:
        """Why answers may not show the newest records, in one sentence, or None when they do."""
        at = self.store.meta(INDEXED)
        short = at[:10] if at else "an older commit"
        if self.busy and self.busy["mode"] == "full":
            return (f"the desk is re-indexing the records (for {time.time() - self.busy['since']:.0f} s); answers "
                    f"come from commit {short} until it is done")
        if self.fetch_error:
            return f"the desk cannot fetch the records from origin ({self.fetch_error}); answers come from commit {short}"
        if self.failures:
            return f"the last sync of the records failed ({self.last_error}); answers come from commit {short}"
        n = len(self.skipped())
        if n:
            return f"{n} record{'s' if n > 1 else ''} in the repository could not be read and are left out"
        return None

    def status(self) -> dict:
        indexed = self.store.meta(INDEXED)
        return {"indexed": indexed, "origin": self.origin,
                "behind": None if self.fetch_error or not self.origin else self.origin != indexed,
                "syncing": self.busy, "last_sync": self.last_ok, "failures": self.failures,
                "last_error": self.last_error, "fetch_error": self.fetch_error, "fetch_detail": self.fetch_detail,
                "skipped": self.skipped(),
                "last": self.last, "stale": self.stale(), "degraded": self.stale() is not None and not (
                    self.busy and self.busy["mode"] == "full" and not self.failures)}

    # ------------------------------------------------------------------ one sync
    def sync(self) -> bool:
        """Fetch main and index it. Returns True when the index changed. Raises when indexing failed; the index
        and the working tree then stay at the last good commit. Records that cannot be read are left out and
        listed, as the site build does."""
        with self._lock:
            try:
                changed = self._sync()
            except Exception as e:
                self.failures += 1
                self.last_error = f"{type(e).__name__}: {str(e)[:500]}"
                raise
            finally:
                self.busy = None
            self.failures, self.last_error, self.last_ok = 0, None, time.time()
        if changed and self.after_sync:
            self.after_sync()
        return changed

    def _sync(self) -> bool:
        if not self._git("remote").strip():
            return False
        try:
            self._git("fetch", "--quiet", "origin", "main")
        except RuntimeError as e:
            self.fetch_error = "git fetch failed: check the origin address and the network"
            self.fetch_detail = str(e)[:600]
            raise
        self.fetch_error = self.fetch_detail = None
        target = self.origin = self._git("rev-parse", "FETCH_HEAD")
        base = self.indexed()
        if target == base:
            if self._git("rev-parse", "HEAD") != target:  # an earlier sync indexed it but did not move the tree
                self._git("reset", "--quiet", "--hard", target)
            return False
        t0 = time.time()
        changed, other = self._changes(base, target)
        from .repo import NeedsFullIndex, index_changed

        counts: dict = {}
        mode = "incremental"
        try:
            if changed is None:
                raise NeedsFullIndex("history was rewritten")
            self.busy = {"mode": mode, "since": t0, "commit": target}
            if changed:
                counts = index_changed(self.repo, self.store, target, changed)
        except NeedsFullIndex:
            mode = "full"
            self.busy = {"mode": mode, "since": t0, "commit": target}
            counts = self._full(target)
        self._git("reset", "--quiet", "--hard", target)
        skipped = counts.get("skipped", []) if mode == "full" else self._merge_skipped(changed or [], counts)
        self.mark_indexed(target, skipped)
        if any(p.startswith(("library/", "reports/")) for p in other) and (self.repo.path / "library").exists():
            from . import content

            content.startup(self.store, self.repo)
        self.last = {"mode": mode, "commit": target, "entries": len(changed or []),
                     "replayed": counts.get("replayed", 0), "seconds": round(time.time() - t0, 3)}
        return True

    def _merge_skipped(self, changed: list[str], counts: dict) -> list[dict]:
        """The unreadable records after an incremental sync: the earlier ones not touched now, plus the new ones."""
        keep = [x for x in self.skipped() if x["dir"] not in changed]
        return keep + [x for x in counts.get("skipped", []) if x not in keep]

    def _changes(self, base: str, target: str) -> tuple[list[str] | None, list[str]]:
        """Submission directories added, changed or removed between two commits, and the other paths that changed.
        None for the directories when history was rewritten, which needs a full rebuild."""
        try:
            self._git("merge-base", "--is-ancestor", base, target)
        except RuntimeError:
            return None, []
        dirs: dict[str, None] = {}
        other = []
        for line in self._git("diff", "--name-status", "--no-renames", base, target).splitlines():
            _, _, path = line.partition("\t")
            parts = path.split("/")
            if path.startswith("submissions/") and len(parts) >= 6:
                dirs["/".join(parts[:5])] = None
            else:
                other.append(path)
        return list(dirs), other

    def _full(self, target: str) -> dict:
        """Rebuild the whole index from a separate checkout of `target`; the served tree stays where it is."""
        from .repo import RecordsRepo, reindex

        tmp = tempfile.mkdtemp(prefix="ignition-mirror-")
        tree = Path(tmp) / "tree"
        try:
            self._git("worktree", "add", "--quiet", "--detach", str(tree), target)
            counts = reindex(RecordsRepo(tree, web_url=self.repo.web_url), self.store)
        finally:
            subprocess.run(["git", "-C", str(self.repo.path), "worktree", "remove", "--force", str(tree)],
                           capture_output=True)
            shutil.rmtree(tmp, ignore_errors=True)
            subprocess.run(["git", "-C", str(self.repo.path), "worktree", "prune"], capture_output=True)
        for x in counts.get("skipped", []):  # paths inside the temporary checkout name the record, not the folder
            x["dir"] = x["dir"].split("/tree/", 1)[-1]
        return counts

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
