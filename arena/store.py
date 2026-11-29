"""SQLite persistence for the desk: leases, notes, submissions, S3 front points."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS leases (
  id TEXT PRIMARY KEY, board TEXT, handle TEXT, agent TEXT, model TEXT,
  created REAL, last_beat REAL, released REAL, reason TEXT
);
CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, lease TEXT, board TEXT, handle TEXT,
  created REAL, kind TEXT, text TEXT
);
CREATE TABLE IF NOT EXISTS submissions (
  id TEXT PRIMARY KEY, board TEXT, handle TEXT, agent TEXT, model TEXT, lease TEXT,
  source TEXT DEFAULT 'arena', created REAL, finished REAL,
  status TEXT, reason TEXT, payload TEXT, payload_hash TEXT, n_boundaries INTEGER,
  description TEXT, compute TEXT,
  score REAL, objective REAL, feasibility REAL, credit REAL, record INTEGER DEFAULT 0,
  robust INTEGER DEFAULT 0, prev_record REAL, results TEXT, verify_s REAL, versions TEXT,
  attempts INTEGER DEFAULT 0, visibility TEXT DEFAULT 'private', parent TEXT
);
CREATE INDEX IF NOT EXISTS sub_board ON submissions(board, status);
CREATE UNIQUE INDEX IF NOT EXISTS sub_hash ON submissions(board, payload_hash);
CREATE TABLE IF NOT EXISTS attachments (
  submission TEXT, kind TEXT, name TEXT, content TEXT, sha256 TEXT, bytes INTEGER,
  PRIMARY KEY (submission, kind)
);
CREATE TABLE IF NOT EXISTS front_points (
  board TEXT, submission TEXT, idx INTEGER, x REAL, y REAL, boundary TEXT,
  PRIMARY KEY (board, submission, idx)
);
CREATE TABLE IF NOT EXISTS front_before (
  submission TEXT PRIMARY KEY, board TEXT, points TEXT
);
"""


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(submissions)")}
        for col in ("parent", "receipt", "method", "commit_sha", "rerun", "shape_hash"):  # migrate older databases
            if col not in cols:
                self._db.execute(f"ALTER TABLE submissions ADD COLUMN {col} TEXT")
        self._db.execute("CREATE INDEX IF NOT EXISTS sub_shape ON submissions(board, shape_hash)")

    # ------------------------------------------------------------------ helpers
    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def x(self, sql: str, args: tuple = ()) -> None:
        with self._lock:
            self._db.execute(sql, args)

    def tx(self):
        return _Tx(self)

    # ------------------------------------------------------------------ leases
    def new_lease(self, board: str, handle: str, agent: str, model: str) -> str:
        lid = "L-" + uuid.uuid4().hex[:12]
        now = time.time()
        self.x("INSERT INTO leases VALUES (?,?,?,?,?,?,?,NULL,NULL)",
               (lid, board, handle, agent, model, now, now))
        return lid

    def lease(self, lid: str) -> dict | None:
        r = self.q("SELECT * FROM leases WHERE id=?", (lid,))
        return r[0] if r else None

    def active_leases(self, handle: str, stale_s: float) -> list[dict]:
        return self.q("SELECT * FROM leases WHERE handle=? AND released IS NULL AND last_beat>?",
                      (handle, time.time() - stale_s))

    def beat(self, lid: str) -> None:
        self.x("UPDATE leases SET last_beat=? WHERE id=?", (time.time(), lid))

    def release(self, lid: str, reason: str) -> None:
        self.x("UPDATE leases SET released=?, reason=? WHERE id=?", (time.time(), reason, lid))

    # ------------------------------------------------------------------ notes
    def add_note(self, lid: str, board: str, handle: str, kind: str, text: str) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO notes (lease, board, handle, created, kind, text) VALUES (?,?,?,?,?,?)",
                (lid, board, handle, time.time(), kind, text))
            return int(cur.lastrowid)

    def notes(self, board: str, since: int = 0, limit: int = 50) -> list[dict]:
        return self.q("SELECT * FROM notes WHERE board=? AND id>? ORDER BY id DESC LIMIT ?",
                      (board, since, limit))

    # ------------------------------------------------------------------ submissions
    def insert_submission(self, **kw) -> None:
        cols = ",".join(kw)
        self.x(f"INSERT INTO submissions ({cols}) VALUES ({','.join('?' * len(kw))})",
               tuple(kw.values()))

    def update_submission(self, sid: str, **kw) -> None:
        sets = ",".join(f"{k}=?" for k in kw)
        self.x(f"UPDATE submissions SET {sets} WHERE id=?", (*kw.values(), sid))

    def submission(self, sid: str) -> dict | None:
        r = self.q("SELECT * FROM submissions WHERE id=?", (sid,))
        return _decode(r[0]) if r else None

    def by_hash(self, board: str, h: str) -> dict | None:
        r = self.q("SELECT * FROM submissions WHERE board=? AND payload_hash=?", (board, h))
        return _decode(r[0]) if r else None

    def by_shape(self, board: str, h: str) -> dict | None:
        """The submission with this verifier.shape_hash: the copy check of the desk and the pull request gate."""
        r = self.q("SELECT * FROM submissions WHERE board=? AND shape_hash=? ORDER BY created LIMIT 1", (board, h))
        return _decode(r[0]) if r else None

    def queued(self) -> list[dict]:
        return [_decode(r) for r in self.q(
            "SELECT * FROM submissions WHERE status IN ('queued') ORDER BY created")]

    def accepted(self, board: str) -> list[dict]:
        return [_decode(r) for r in self.q(
            "SELECT * FROM submissions WHERE board=? AND status='accepted' ORDER BY created", (board,))]

    def recent(self, board: str, limit: int = 50) -> list[dict]:
        return [_decode(r) for r in self.q(
            "SELECT * FROM submissions WHERE board=? ORDER BY created DESC LIMIT ?", (board, limit))]

    def best(self, board: str) -> dict | None:
        r = self.q("SELECT * FROM submissions WHERE board=? AND status='accepted' AND score IS NOT NULL "
                   "ORDER BY score DESC, created ASC LIMIT 1", (board,))
        return _decode(r[0]) if r else None

    def standing(self, board: str) -> dict | None:
        """The submission that holds the record, as the replay of the records decides it."""
        r = self.q("SELECT * FROM submissions WHERE board=? AND status='accepted' AND record=1 AND score IS NOT NULL "
                   "ORDER BY score DESC, created ASC LIMIT 1", (board,))
        return _decode(r[0]) if r else None

    def top(self, board: str, k: int) -> list[dict]:
        return [_decode(r) for r in self.q(
            "SELECT * FROM submissions WHERE board=? AND status='accepted' AND score>0 "
            "ORDER BY score DESC, created ASC LIMIT ?", (board, k))]

    # ------------------------------------------------------------------ attachments
    def add_attachment(self, sid: str, kind: str, name: str, content: str) -> None:
        import hashlib

        h = hashlib.sha256(content.encode()).hexdigest()
        self.x("INSERT OR REPLACE INTO attachments VALUES (?,?,?,?,?,?)",
               (sid, kind, name, content, h, len(content.encode())))

    def attachments(self, sid: str, with_content: bool = True) -> list[dict]:
        cols = "kind, name, sha256, bytes" + (", content" if with_content else "")
        return self.q(f"SELECT {cols} FROM attachments WHERE submission=? ORDER BY kind", (sid,))

    # ------------------------------------------------------------------ S3 front
    def add_front_points(self, board: str, sid: str, pts: list[tuple[int, float, float, dict]]) -> None:
        with self._lock:
            self._db.executemany(
                "INSERT OR IGNORE INTO front_points VALUES (?,?,?,?,?,?)",
                [(board, sid, i, x, y, json.dumps(b)) for i, x, y, b in pts])

    def set_front_before(self, board: str, sid: str, points) -> None:
        """The community front an S3 set was decided against, kept so anyone can check the decision."""
        self.x("INSERT OR REPLACE INTO front_before VALUES (?,?,?)",
               (sid, board, json.dumps([[float(x), float(y)] for x, y in points])))

    def front_before(self, sid: str) -> list | None:
        r = self.q("SELECT points FROM front_before WHERE submission=?", (sid,))
        return json.loads(r[0]["points"]) if r else None

    def front_points(self, board: str, with_boundary: bool = False) -> list[dict]:
        cols = "submission, idx, x, y" + (", boundary" if with_boundary else "")
        rows = self.q(f"SELECT {cols} FROM front_points WHERE board=?", (board,))
        if with_boundary:
            for r in rows:
                r["boundary"] = json.loads(r["boundary"])
        return rows


class _Tx:
    def __init__(self, s: Store):
        self.s = s

    def __enter__(self):
        self.s._lock.acquire()
        self.s._db.execute("BEGIN IMMEDIATE")
        return self.s

    def __exit__(self, et, ev, tb):
        try:
            self.s._db.execute("ROLLBACK" if et else "COMMIT")
        finally:
            self.s._lock.release()


def _decode(r: dict) -> dict:
    for k in ("payload", "compute", "results", "versions", "receipt", "rerun"):
        if r.get(k):
            try:
                r[k] = json.loads(r[k])
            except (TypeError, json.JSONDecodeError):
                pass
    return r
