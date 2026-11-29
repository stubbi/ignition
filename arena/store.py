"""SQLite persistence for the desk: leases, notes, submissions, S3 front points."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

# Each thread has its own connection. In WAL mode a read never waits for a writer; a write waits for the one
# writer at a time, in polls of POLL_S, at most BUSY_S, before the desk answers 503. BUSY_S stays well above
# WRITE_MAX_S, the longest a write transaction may hold the database: requests and index swaps are built to stay
# under it, the tests measure it, and a slower one is logged.
BUSY_S = 10.0
POLL_S = 0.2
WRITE_MAX_S = 1.0
OPEN_WAIT_S = 60.0  # how long opening the store waits for another writer before it gives up with a clear error
KEEP_S = 30 * 86400  # how long a count without a window (notes per lease) is kept


class Busy(Exception):
    """Another writer held the database longer than the busy timeout: try again shortly."""


class InUse(Exception):
    """Another desk process holds this database file."""


_CLAIMS: dict[str, int] = {}


def claim(path: str | Path) -> None:
    """Holds the database file for this process: one desk process per file. The kernel keeps the lock (flock on
    <file>.lock) and drops it when the process ends, however it ends. Raises InUse naming the other process."""
    import fcntl

    key = str(Path(path).resolve())
    if key in _CLAIMS:
        return
    fd = os.open(key + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        other = os.pread(fd, 32, 0).decode(errors="replace").strip() or "unknown"
        os.close(fd)
        raise InUse(f"another desk process (pid {other}) uses {path}. One desk runs per database file: stop that "
                    "process first, or set ARENA_DB to another file.") from None
    os.ftruncate(fd, 0)
    os.pwrite(fd, str(os.getpid()).encode(), 0)
    _CLAIMS[key] = fd


def _is_busy(e: BaseException) -> bool:
    return isinstance(e, sqlite3.OperationalError) and ("locked" in str(e) or "busy" in str(e))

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
CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY, secret_sha TEXT, lease TEXT, board TEXT, region TEXT, handle TEXT, verified INTEGER DEFAULT 0,
  created REAL, text TEXT, evidence TEXT
);
CREATE TABLE IF NOT EXISTS limit_hits (key TEXT, t REAL, expires REAL);
CREATE INDEX IF NOT EXISTS limit_hits_key ON limit_hits(key, t);
CREATE INDEX IF NOT EXISTS limit_hits_expires ON limit_hits(expires);
"""

# EXPLOIT reports live apart from the notes, with ids of their own, so the notes' public ids show no gap where a
# report was posted. Code from before kept them among the notes, and still does if a desk is rolled back to it:
# every start moves them here. A moved report has no token of its own; the token of the lease it was posted
# under proves it.
REPORTS = """
DROP TRIGGER IF EXISTS notes_never_reports;
BEGIN;
INSERT INTO reports (id, lease, board, region, handle, verified, created, text, evidence)
  SELECT 'R-' || lower(hex(randomblob(6))), lease, board, region, handle, verified, created, text, evidence
  FROM notes WHERE kind = 'EXPLOIT';
DELETE FROM notes WHERE kind = 'EXPLOIT';
COMMIT;
"""

# A counter that every write to the results or the front points moves, whichever code makes the write (the index,
# the engine, a test): caches built from the results key on it. Row `public` = 1 counts only the rows a desk shows,
# so a desk's private verdicts never invalidate what is built from the public records. The triggers only UPDATE:
# SQLite gives a trigger's INSERT the conflict policy of the statement that fired it (the index's INSERT OR REPLACE).
CHANGES = """
CREATE TABLE IF NOT EXISTS changes (public INTEGER PRIMARY KEY, n INTEGER NOT NULL DEFAULT 0);
INSERT OR IGNORE INTO changes VALUES (0, 0), (1, 0);
CREATE TRIGGER IF NOT EXISTS changes_sub_insert AFTER INSERT ON submissions BEGIN
  UPDATE changes SET n = n + 1 WHERE public = 0 OR NEW.source != 'arena' OR NEW.visibility = 'public';
END;
CREATE TRIGGER IF NOT EXISTS changes_sub_update AFTER UPDATE ON submissions BEGIN
  UPDATE changes SET n = n + 1 WHERE public = 0 OR NEW.source != 'arena' OR NEW.visibility = 'public'
    OR OLD.source != 'arena' OR OLD.visibility = 'public';
END;
CREATE TRIGGER IF NOT EXISTS changes_sub_delete AFTER DELETE ON submissions BEGIN
  UPDATE changes SET n = n + 1 WHERE public = 0 OR OLD.source != 'arena' OR OLD.visibility = 'public';
END;
CREATE TRIGGER IF NOT EXISTS changes_front_insert AFTER INSERT ON front_points BEGIN
  UPDATE changes SET n = n + 1;
END;
CREATE TRIGGER IF NOT EXISTS changes_front_delete AFTER DELETE ON front_points BEGIN
  UPDATE changes SET n = n + 1;
END;
"""


class Store:
    # In desk mode the public numbers (best, top, accepted, the S3 front) leave out private desk verdicts.
    public_only = False
    PUBLIC = " AND (source != 'arena' OR visibility = 'public')"

    def _pub(self) -> str:
        return self.PUBLIC if self.public_only else ""

    def __init__(self, path: str | Path, open_wait_s: float = OPEN_WAIT_S):
        self.path = str(path)
        self.instance = uuid.uuid4().hex  # with changes(), a cache key no other database or store shares
        self.busy_s = BUSY_S
        self.stopping = False  # set on shutdown: a write that waits gives up at its next poll
        self.tx_count = 0  # write transactions so far, the longest hold and the most rows: what tests and logs check
        self.tx_longest_s = 0.0
        self.tx_most_rows = 0
        self._local = threading.local()
        self._conns: list[sqlite3.Connection] = []
        self._conns_lock = threading.Lock()
        deadline, said = time.monotonic() + open_wait_s, False
        while True:
            try:
                self._setup()
                return
            except sqlite3.OperationalError as e:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                if not _is_busy(e):
                    raise
                if time.monotonic() > deadline:
                    raise Busy(f"{self.path} stayed locked by another writer for {open_wait_s:g} s: stop that writer "
                               "(another desk, a sqlite3 shell, an import), then start again") from e
                if not said:
                    print(f"{self.path} is locked by another writer; waiting up to {open_wait_s:g} s", file=sys.stderr)
                    said = True

    @property
    def _db(self) -> sqlite3.Connection:
        """This thread's connection."""
        c = getattr(self._local, "db", None)
        if c is None:
            c = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=POLL_S)
            c.row_factory = sqlite3.Row
            self._local.db = c
            with self._conns_lock:
                self._conns.append(c)
        return c

    def close(self) -> None:
        with self._conns_lock:
            for c in self._conns:
                c.close()
            self._conns.clear()
        self._local = threading.local()

    def stop_waiting(self) -> None:
        """On shutdown: every write that waits for the database gives up at its next poll."""
        self.stopping = True

    def _setup(self) -> None:
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(submissions)")}
        for col in ("parent", "receipt", "method", "commit_sha", "rerun"):  # migrate older databases
            if col not in cols:
                self._db.execute(f"ALTER TABLE submissions ADD COLUMN {col} TEXT")
        for table, col in (("leases", "region"), ("leases", "role"), ("leases", "secret_sha"), ("leases", "verified"),
                           ("leases", "ip"), ("notes", "region"), ("notes", "evidence"), ("notes", "verified"),
                           ("submissions", "secret_sha"), ("submissions", "verified"), ("submissions", "ip")):
            if col not in {r[1] for r in self._db.execute(f"PRAGMA table_info({table})")}:
                kind = "INTEGER DEFAULT 0" if col == "verified" else "TEXT"
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
        if "reports_shown" not in {r[1] for r in self._db.execute("PRAGMA table_info(leases)")}:
            self._db.execute("ALTER TABLE leases ADD COLUMN reports_shown REAL")
        self._db.executescript(CHANGES)
        self._db.executescript(REPORTS)
        self._db.execute("CREATE INDEX IF NOT EXISTS sub_queue ON submissions(status, handle COLLATE NOCASE, verified)")
        self._db.execute("UPDATE limit_hits SET expires = t + ? WHERE expires IS NULL", (KEEP_S,))
        self._db.execute("CREATE TABLE IF NOT EXISTS desk_tokens (token_sha256 TEXT PRIMARY KEY, login TEXT, created REAL)")
        self._db.execute("CREATE TABLE IF NOT EXISTS device_logins (device_code TEXT PRIMARY KEY, created REAL)")
        self._db.execute("CREATE TABLE IF NOT EXISTS desk_meta (key TEXT PRIMARY KEY, value TEXT)")

    def changes(self) -> int:
        """Moves on every change to the results or the front points (on a desk, to the public ones)."""
        return self.q("SELECT n FROM changes WHERE public=?", (int(self.public_only),))[0]["n"]

    def meta(self, key: str) -> str | None:
        r = self.q("SELECT value FROM desk_meta WHERE key=?", (key,))
        return r[0]["value"] if r else None

    def set_meta(self, key: str, value: str) -> None:
        self.x("INSERT OR REPLACE INTO desk_meta VALUES (?,?)", (key, value))

    # ------------------------------------------------------------------ helpers
    def set_busy_timeout(self, seconds: float) -> None:
        self.busy_s = seconds

    def _write(self, fn):
        """Runs a write, polling while another connection holds the database, until busy_s or shutdown."""
        deadline = time.monotonic() + self.busy_s
        while True:
            try:
                return fn()
            except sqlite3.OperationalError as e:
                if not _is_busy(e):
                    raise
                if self.stopping or time.monotonic() >= deadline:
                    raise Busy(f"the database stayed busy for {self.busy_s:g} s") from e

    @contextmanager
    def _held(self):
        try:
            yield
        except sqlite3.OperationalError as e:
            if _is_busy(e):
                raise Busy(str(e)) from e
            raise

    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._held():
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def x(self, sql: str, args: tuple = ()) -> None:
        self._write(lambda: self._db.execute(sql, args))

    def tx(self):
        """One write transaction (BEGIN IMMEDIATE) on this thread's connection: it takes the database's write lock
        first, so no other writer can write between a check and the insert it allows."""
        return _Tx(self)

    # ------------------------------------------------------------------ rate limits
    def hits(self, key: str) -> list[float]:
        """When the calls counted under key happened, oldest first, among those still inside their window. A
        read only: a refusal that checks it writes nothing."""
        return [r["t"] for r in self.q("SELECT t FROM limit_hits WHERE key=? AND expires>=? ORDER BY t",
                                       (key, time.time()))]

    def hit(self, key: str, window_s: float | None) -> None:
        now = time.time()
        self.x("DELETE FROM limit_hits WHERE expires < ?", (now,))
        self.x("INSERT INTO limit_hits VALUES (?,?,?)", (key, now, now + (window_s or KEEP_S)))

    # ------------------------------------------------------------------ leases
    def new_lease(self, board: str, handle: str, agent: str, model: str, region: str | None = None,
                  role: str | None = None, secret_sha: str | None = None, verified: bool = False,
                  ip: str | None = None) -> str:
        lid = "L-" + uuid.uuid4().hex[:12]
        now = time.time()
        self.x("INSERT INTO leases (id, board, handle, agent, model, created, last_beat, region, role, secret_sha, "
               "verified, ip) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               (lid, board, handle, agent, model, now, now, region, role, secret_sha, int(verified), ip))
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
    def add_note(self, lid: str, board: str, handle: str, kind: str, text: str, region: str | None = None,
                 evidence: list | None = None, verified: bool = False) -> int:
        if kind == "EXPLOIT":
            raise ValueError("an EXPLOIT report goes to add_report, never among the notes")
        cur = self._write(lambda: self._db.execute(
            "INSERT INTO notes (lease, board, handle, created, kind, text, region, evidence, verified) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (lid, board, handle, time.time(), kind, text, region, json.dumps(evidence) if evidence else None,
             int(verified))))
        return int(cur.lastrowid)

    def notes(self, board: str, since: int = 0, limit: int = 50) -> list[dict]:
        return self.q("SELECT * FROM notes WHERE board=? AND id>? ORDER BY id DESC LIMIT ?", (board, since, limit))

    def add_report(self, lid: str, board: str, handle: str, text: str, region: str | None, evidence: list,
                   verified: bool, secret_sha: str) -> str:
        """An EXPLOIT report: read only by its author and the editors, like a private vulnerability report."""
        rid = "R-" + uuid.uuid4().hex[:12]
        self.x("INSERT INTO reports (id, secret_sha, lease, board, region, handle, verified, created, text, evidence) "
               "VALUES (?,?,?,?,?,?,?,?,?,?)", (rid, secret_sha, lid, board, region, handle, int(verified), time.time(),
                                                text, json.dumps(evidence) if evidence else None))
        return rid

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
        """Who holds a payload on a track: enough to name it or keep it private, without the payload."""
        r = self.q("SELECT id, status, handle, lease, source, visibility FROM submissions WHERE board=? AND "
                   "payload_hash=?", (board, h))
        return r[0] if r else None

    QUEUE_COLS = "id, board, handle, lease, created, n_boundaries, verified, status, ip"

    def queued(self) -> list[dict]:
        """The queue in order of arrival, without payloads (an S3 set is hundreds of kilobytes)."""
        return self.q(f"SELECT {self.QUEUE_COLS} FROM submissions WHERE status='queued' ORDER BY created")

    def waiting_from(self, ip: str) -> int:
        """Boundaries waiting from unverified use at one address."""
        return self.q("SELECT COALESCE(SUM(n_boundaries), 0) n FROM submissions WHERE status='queued' AND ip=? AND "
                      "COALESCE(verified, 0)=0", (ip,))[0]["n"]

    def queued_in_lane(self, handle: str, verified: bool) -> int:
        return self.q("SELECT COUNT(*) n FROM submissions WHERE status='queued' AND handle=? COLLATE NOCASE AND "
                      "COALESCE(verified, 0)=?", (handle, int(verified)))[0]["n"]

    def accepted(self, board: str) -> list[dict]:
        return [_decode(r) for r in self.q(
            "SELECT * FROM submissions WHERE board=? AND status='accepted'" + self._pub() + " ORDER BY created",
            (board,))]

    def recent(self, board: str, limit: int = 50, public: bool = False) -> list[dict]:
        return [_decode(r) for r in self.q(
            "SELECT * FROM submissions WHERE board=?" + (self.PUBLIC if public else "") +
            " ORDER BY created DESC LIMIT ?", (board, limit))]

    def best(self, board: str) -> dict | None:
        r = self.q("SELECT * FROM submissions WHERE board=? AND status='accepted' AND score IS NOT NULL" + self._pub() +
                   " ORDER BY score DESC, created ASC LIMIT 1", (board,))
        return _decode(r[0]) if r else None

    def standing(self, board: str) -> dict | None:
        """The submission that holds the record, as the replay of the records decides it (on a desk, the public
        record: a private verdict is never compared with another one)."""
        r = self.q("SELECT * FROM submissions WHERE board=? AND status='accepted' AND record=1 AND score IS NOT NULL"
                   + self._pub() + " ORDER BY score DESC, created ASC LIMIT 1", (board,))
        return _decode(r[0]) if r else None

    def top(self, board: str, k: int) -> list[dict]:
        return [_decode(r) for r in self.q(
            "SELECT * FROM submissions WHERE board=? AND status='accepted' AND score>0" + self._pub() +
            " ORDER BY score DESC, created ASC LIMIT ?", (board, k))]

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
        rows = [(board, sid, i, x, y, json.dumps(b)) for i, x, y, b in pts]
        self._write(lambda: self._db.executemany("INSERT OR IGNORE INTO front_points VALUES (?,?,?,?,?,?)", rows))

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
        s = self.s
        s._write(lambda: s._db.execute("BEGIN IMMEDIATE"))
        self.t0, self.rows0 = time.monotonic(), s._db.total_changes
        return s

    def __exit__(self, et, ev, tb):
        s = self.s
        try:
            try:
                s._db.execute("ROLLBACK" if et else "COMMIT")
            except sqlite3.OperationalError as e:
                if s._db.in_transaction:
                    s._db.execute("ROLLBACK")
                if _is_busy(e):
                    raise Busy(str(e)) from e
                raise
        finally:
            held = time.monotonic() - self.t0
            s.tx_count += 1
            s.tx_longest_s = max(s.tx_longest_s, held)
            s.tx_most_rows = max(s.tx_most_rows, s._db.total_changes - self.rows0)
            if held > WRITE_MAX_S:
                print(f"slow write: a transaction held the database {held:.2f} s (bound {WRITE_MAX_S} s)",
                      file=sys.stderr)


def _decode(r: dict) -> dict:
    r.pop("secret_sha", None)  # proves ownership of a private verdict; never leaves the server
    for k in ("payload", "compute", "results", "versions", "receipt", "rerun"):
        if r.get(k):
            try:
                r[k] = json.loads(r[k])
            except (TypeError, json.JSONDecodeError):
                pass
    return r
