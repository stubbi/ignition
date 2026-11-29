"""Verification queue, credit and frontier logic (the Yukon 'deterministic gate').

Flow for one submission:
    queued -> running -> verifier.run(official) -> accepted | rejected | fault
    accepted & beats the frontier -> fresh-process rescore (determinism) -> record

Credit
    S1/S2: score - previous record (only records earn credit).
    S3:    marginal hypervolume added to the community front (HF public points
           included), so re-submitting known points earns nothing.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import os
import random
import socket
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from . import aliases, pareto, similarity, verifier
from .boards import BOARDS, Board
from .store import Store

EPS = 1e-12  # a score within this of the standing record ties it, and a tie stays with the earlier entry
GAIN_EPS = 1e-9  # hypervolume an S3 set must add to the community front to count


# A result near an earlier design on the same track. Distances are arena.similarity.distance, in mean minor radii;
# the history they were chosen from is analysis/out/near_copies.json (tests/test_near_copies.py keeps the margins).
COPY = 1e-6  # at or within this, the same design: no record, and on S3 the point does not count
NEAR = 1e-2  # S1, S2: within this of a design with a score, the gain over it must be in proportion to the distance
GAIN_PER_DISTANCE = (1e-3, 10.0)  # the least and the most score per minor radius moved


def near(similar: dict | None, score: float) -> str | None:
    """Why a result cannot take a record because of an earlier design it is near, or None.
    similar: {"nearest": {"id", "distance"}, "scored": {"id", "distance", "score"}} (either may be None), the nearest
    earlier design and the nearest one with a score, each within NEAR. Returns "copy" (within COPY), "small" (a gain
    below what moving that far gives) or "large" (a gain no shape change of that size gives, as when added modes
    change the verifier's resolution)."""
    similar = similar or {}
    first = similar.get("nearest")
    if first and first["distance"] <= COPY:
        return "copy"
    scored = similar.get("scored")
    if scored and scored["distance"] <= NEAR:
        low, high = GAIN_PER_DISTANCE
        gain = score - scored["score"]
        if gain < low * scored["distance"]:
            return "small"
        if gain > high * scored["distance"]:
            return "large"
    return None


def copy_message(name: str | None, where: str = "") -> str:
    """What the gate and the desk say when they refuse a copy. A design that is not public is not named.
    where: where the parent is named, such as " in meta.json"."""
    if name is None:
        return ("This boundary is the same surface as a design already submitted. A copy cannot set a record, "
                "however its coefficients are written. Submit a design of your own.")
    return (f"This boundary is the same surface as {name}, which is already in the records. A copy cannot set a "
            f"record, however its coefficients are written. Submit a design of your own; if it builds on {name}, "
            f"name {name} as parent{where}.")


def near_reason(why: str, similar: dict, public=lambda sid: True) -> str:
    """The verdict's reason when near() rules a record out. A design that is not public is not named."""
    first, scored = similar.get("nearest") or {}, similar.get("scored") or {}
    x = scored if why != "copy" else first
    name = x["id"] if x.get("id") and public(x["id"]) else "an earlier design"
    if why == "copy":
        return (f"verified; the same surface as {name}, which is already in the records (the two are "
                f"{x['distance']:.1e} minor radii apart), so it cannot set a record")
    low, high = GAIN_PER_DISTANCE
    return (f"verified; {x['distance']:.1e} minor radii from {name}, which scored {x['score']:.7f}. Within {NEAR:g} "
            f"of an earlier design a record must gain between {low:g} and {high:g} per minor radius moved, so it "
            f"cannot set a record" + ("" if why == "small" else
                                      ". A larger gain comes from the verifier's resolution, which follows the "
                                      "highest mode submitted, not from the shape"))


def single_record(score: float, standing: float, feasible: bool = True, similar: dict | None = None
                  ) -> tuple[bool, float]:
    """The record rule for one boundary, used by land, the replay of the records and the re-run: any official score
    above the standing record, unless an earlier design it is near rules it out (see near). Returns whether it is a
    record and the credit it earns."""
    record = bool(feasible) and score > standing + EPS and near(similar, score) is None
    return record, (score - standing) if record else 0.0


def multi_record(gain: float) -> tuple[bool, float]:
    """The record rule for a set: any hypervolume it adds to the community front."""
    record = gain > GAIN_EPS
    return record, gain if record else 0.0


def _draw_front(front: list[tuple[float, float]], keep: int = 100) -> list[list[float]]:
    """A front for drawing: at most `keep` [aspect ratio, L_gradB] pairs, sorted by aspect ratio. Points are dropped
    smallest share of the area first, so the drawn staircase loses as little hypervolume as it can."""
    p = sorted((y, -x) for x, y in front)
    n = len(p)
    if n <= keep:
        return [[round(a, 4), round(lg, 4)] for a, lg in p]
    prev, nxt, alive = list(range(-1, n - 1)), list(range(1, n + 1)), [True] * n

    def own(i: int) -> float:
        a_next = p[nxt[i]][0] if nxt[i] < n else pareto.REFERENCE_POINT[1]
        l_prev = p[prev[i]][1] if prev[i] >= 0 else -pareto.REFERENCE_POINT[0]
        return (a_next - p[i][0]) * (p[i][1] - l_prev)

    heap = [(own(i), i) for i in range(n)]
    heapq.heapify(heap)
    left = n
    while left > keep:
        v, i = heapq.heappop(heap)
        if not alive[i] or abs(v - own(i)) > 1e-12:
            continue
        alive[i], left = False, left - 1
        a, b = prev[i], nxt[i]
        if a >= 0:
            nxt[a] = b
        if b < n:
            prev[b] = a
        for k in (a, b):
            if 0 <= k < n and alive[k]:
                heapq.heappush(heap, (own(k), k))
    return [[round(p[i][0], 4), round(p[i][1], 4)] for i in range(n) if alive[i]]


class Designs:
    """The designs a new result on one track is compared with, kept in memory and brought up to date from the store:
    on S1 and S2 every accepted design, on S3 every point that has been on the community front."""

    def __init__(self, store: Store, board: Board):
        self.store, self.board = store, board
        self.lock = threading.RLock()
        self._reset()

    def _reset(self) -> None:
        self.all, self.scored = similarity.Index(), similarity.Index()
        self.scores: dict[str, float] = {}
        self._keys: set = set()

    def sync(self) -> None:
        with self.lock:
            if self.board.multi:
                rows = self.store.q("SELECT f.submission, f.idx FROM front_points f JOIN submissions s "
                                    "ON s.id = f.submission WHERE f.board=? ORDER BY s.created, f.idx", (self.board.id,))
                keys = [(r["submission"], r["idx"]) for r in rows]
            else:
                rows = self.store.q("SELECT id FROM submissions WHERE board=? AND status='accepted' "
                                    "ORDER BY created, id", (self.board.id,))
                keys = [r["id"] for r in rows]
            if not self._keys <= set(keys):
                self._reset()
            new = [k for k in keys if k not in self._keys]
            if not new:
                return
            if self.board.multi:
                by_sub: dict[str, set] = {}
                for sid, i in new:
                    by_sub.setdefault(sid, set()).add(i)
                got = {}
                for sid, idx in by_sub.items():
                    for r in self.store.q("SELECT idx, boundary FROM front_points WHERE board=? AND submission=?",
                                          (self.board.id, sid)):
                        if r["idx"] in idx:
                            got[(sid, r["idx"])] = json.loads(r["boundary"])
                self.all.add_many([(f"{k[0]}#{k[1]}", got[k]) for k in new])
                self._keys.update(new)
            else:
                for sid in new:
                    row = self.store.submission(sid)
                    self.add(sid, (row.get("payload") or [None])[0], row.get("score"))

    def add(self, key, b, score: float | None = None) -> None:
        with self.lock:
            if key in self._keys:
                return
            if b is None:
                self._keys.add(key)
                return
            if self.board.multi:
                self.all.add_many([(f"{key[0]}#{key[1]}", b)])
                self._keys.add(key)
                return
            shape = self.all.add(key, b)
            if shape is not None and score and score > 0:
                self.scored.add(key, shape)
                self.scores[key] = float(score)
            self._keys.add(key)

    def similar(self, b) -> dict:
        """The nearest earlier design and the nearest one with a score, each within NEAR (for near())."""
        with self.lock:
            self.sync()
            out: dict = {"nearest": None, "scored": None}
            hit = self.all.nearest(b, NEAR, settle=COPY)
            if hit:
                out["nearest"] = {"id": hit[0], "distance": hit[1]}
                hit = self.scored.nearest(b, NEAR, settle=COPY)
                if hit:
                    out["scored"] = {"id": hit[0], "distance": hit[1], "score": self.scores[hit[0]]}
            return out

    def copy_of(self, b) -> tuple[str, float] | None:
        """(key, distance) of a design that b is the same surface as (within COPY), or None."""
        with self.lock:
            self.sync()
            return self.all.nearest(b, COPY, settle=COPY)

    def copies(self, payload: list[dict], indices: list[int]) -> dict[int, dict]:
        """S3: which of the given boundaries are within COPY of a point that has been on the front."""
        with self.lock:
            self.sync()
            out = {}
            for i in indices:
                hit = self.all.nearest(payload[i], COPY, settle=COPY)
                if hit:
                    out[i] = {"of": hit[0], "distance": hit[1]}
            return out


RESCORE_RECORDS = os.environ.get("ARENA_RESCORE_RECORDS", "1") == "1"
AUDIT_RATE = float(os.environ.get("ARENA_AUDIT_RATE", "0.1"))  # share of non-record verdicts re-run


# The statuses a re-run of an imported result can report (see the verification workstream's `reverify` field).
RERUN_STATUSES = ("pending", "partial", "matched", "differs", "failed", "unstable", "unfinished", "none")


def _check(r: dict) -> tuple[str, dict | None]:
    """Whether a result was run here: 'here' (verified on submission), the status of a re-run of an imported
    result (one of RERUN_STATUSES), or 'pending'. An unknown status counts as 'pending', never as checked."""
    rv = r.get("reverify")
    if isinstance(rv, str):
        rv = json.loads(rv) if rv else None
    if rv and rv.get("status"):
        return (rv["status"] if rv["status"] in RERUN_STATUSES else "pending"), rv
    if r.get("source") != "hf" and r.get("receipt"):
        return "here", None
    return "pending", None


def _results_hash(results: list[dict]) -> str:
    return hashlib.sha256(json.dumps(results, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def receipt(sub: dict, res, rescore=None, why: str = "") -> dict:
    """A verification receipt: everything needed to check the verdict independently."""
    r = {
        "payload_sha256": sub["payload_hash"],
        "results_sha256": _results_hash(res.results),
        "verifier": res.versions,
        "fidelity": "official",
        "elapsed_s": res.elapsed_s,
        "host": socket.gethostname(),
        "verified_at": time.time(),
        "second_run": None,
    }
    if rescore is not None:
        r["second_run"] = {
            "why": why, "status": rescore.status,
            "results_sha256": _results_hash(rescore.results) if rescore.results else None,
            "match": bool(rescore.results) and _results_hash(rescore.results) == r["results_sha256"],
            "elapsed_s": rescore.elapsed_s, "host": socket.gethostname()}
    return r
MAX_ATTEMPTS = 2


class Engine:
    def __init__(self, store: Store, workers: int | None = None, repo=None):
        self.store = store
        self.repo = repo  # RecordsRepo: every verdict becomes a commit (git is the source of truth)
        self.workers = workers or int(os.environ.get("ARENA_WORKERS", os.cpu_count() or 1))
        self._pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="verify")
        self._stop = threading.Event()
        # one lock per track: a verdict reads and moves only its own track's record or front
        self._locks = {b: threading.Lock() for b in BOARDS}
        self._designs = {b: Designs(store, board) for b, board in BOARDS.items()}
        self._inflight: set[str] = set()
        self._loop: threading.Thread | None = None

    # ------------------------------------------------------------------ queue loop
    def start(self) -> None:
        # anything left 'running' by a crash goes back to the queue
        self.store.x("UPDATE submissions SET status='queued' WHERE status='running'")
        self._loop = threading.Thread(target=self._run, daemon=True, name="arena-queue")
        self._loop.start()

    def stop(self) -> None:
        self._stop.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                for sub in self.store.queued():
                    if len(self._inflight) >= self.workers:
                        break
                    if sub["id"] in self._inflight:
                        continue
                    self._inflight.add(sub["id"])
                    self.store.update_submission(sub["id"], status="running")
                    self._pool.submit(self._process_safe, sub)
            except Exception:
                traceback.print_exc()
            self._stop.wait(0.5)

    def drain(self, timeout: float = 600) -> None:
        """Block until the queue is empty (tests, CLI imports)."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            if not self._inflight and not self.store.queued():
                return
            time.sleep(0.2)
        raise TimeoutError("queue did not drain")

    # ------------------------------------------------------------------ processing
    def _process_safe(self, sub: dict) -> None:
        try:
            self.process(sub)
            self.commit(sub["id"])
        except Exception as e:
            traceback.print_exc()
            self.store.update_submission(sub["id"], status="fault", reason=f"engine error: {e}",
                                         finished=time.time())
        finally:
            self._inflight.discard(sub["id"])

    def process(self, sub: dict) -> None:
        board = BOARDS[sub["board"]]
        boundaries = sub["payload"]
        res = verifier.run(board, boundaries)
        attempts = (sub.get("attempts") or 0) + 1
        if res.status == "fault":
            status = "queued" if attempts < MAX_ATTEMPTS else "fault"
            self.store.update_submission(sub["id"], status=status, reason=res.reason, attempts=attempts,
                                         finished=time.time())
            return
        if res.status == "rejected":
            self.store.update_submission(sub["id"], status="rejected", reason=res.reason,
                                         receipt=json.dumps(receipt(sub, res)),
                                         attempts=attempts, verify_s=res.elapsed_s,
                                         versions=json.dumps(res.versions), finished=time.time())
            return
        if board.multi:
            self._finalize_multi(sub, board, res, attempts)
        else:
            self._finalize_single(sub, board, res, attempts)

    def copy_of(self, board_id: str, b) -> tuple[str | None, float] | None:
        """The design b copies on a one-boundary track, named only if it is public; None if b is no copy."""
        hit = self._designs[board_id].copy_of(b)
        return (hit[0] if self._public(hit[0]) else None, hit[1]) if hit else None

    def _shown(self, similar: dict) -> dict:
        """similar as a receipt keeps it: the ids of designs that are not public are left out."""
        out = {}
        for k, v in similar.items():
            if k == "copies":
                v = {i: {**c, "of": c["of"] if self._public(c["of"]) else None} for i, c in v.items()}
            elif isinstance(v, dict) and v.get("id") and not self._public(v["id"]):
                v = {**v, "id": None}
            out[k] = v
        return out

    def _public(self, sid: str) -> bool:
        row = self.store.submission(sid.split("#")[0]) or {}
        return row.get("source") != "arena" or row.get("visibility") == "public"

    def _second_run(self, sub: dict, board: Board, is_record: bool):
        """Records are always re-run in a fresh process; other verdicts are audited at random."""
        if is_record and RESCORE_RECORDS:
            return verifier.run(board, sub["payload"]), "record re-score"
        if random.random() < AUDIT_RATE:
            return verifier.run(board, sub["payload"]), "random audit"
        return None, ""

    def _finalize_single(self, sub: dict, board: Board, res: verifier.RunResult, attempts: int) -> None:
        r = res.results[0]
        score = float(r["score"] or 0.0)
        viol = r["violations"]
        robust = r["feasible"] and max(viol) <= board.robust_margin
        reason = "verified"
        if not r["feasible"]:
            worst = max(range(len(viol)), key=lambda i: viol[i])
            reason = (f"infeasible: '{board.constraints[worst].name}' normalized violation "
                      f"{viol[worst]:.4g} > tolerance {board.tolerance}")
        self._designs[board.id].sync()  # the slow first build happens outside the track's lock
        with self._locks[board.id]:
            standing = self.store.standing(board.id)
            prev = standing["score"] if standing else 0.0
            try:
                shape = similarity.Shape(sub["payload"][0])
            except (ValueError, KeyError, TypeError):
                shape = None
            similar = self._designs[board.id].similar(shape) if r["feasible"] and shape else None
            why = near(similar, score) if score > prev + EPS else None
            if why:
                reason = near_reason(why, similar, self._public)
            is_record, credit = single_record(score, prev, r["feasible"], similar)
            again, why_again = self._second_run(sub, board, is_record)
            rc = receipt(sub, res, again, why_again)
            if similar is not None:
                rc["similar"] = self._shown(similar)
            if again is not None and not rc["second_run"]["match"]:
                self.store.update_submission(
                    sub["id"], status="fault", attempts=attempts, finished=time.time(),
                    receipt=json.dumps(rc), results=json.dumps(res.results),
                    reason=f"{why_again}: the second run did not reproduce the first bit for bit")
                return
            self.store.update_submission(
                sub["id"], status="accepted", receipt=json.dumps(rc), reason=("NEW RECORD - " if is_record else "") + reason,
                attempts=attempts, score=score, objective=r["objective"], feasibility=r["feasibility"],
                credit=credit, record=int(is_record), robust=int(robust),
                prev_record=prev, results=json.dumps(res.results), verify_s=res.elapsed_s,
                versions=json.dumps(res.versions), finished=time.time())
            self._designs[board.id].add(sub["id"], shape or sub["payload"][0], score)

    def _finalize_multi(self, sub: dict, board: Board, res: verifier.RunResult, attempts: int) -> None:
        feas = [(i, r) for i, r in enumerate(res.results) if r["feasible"]]
        new_pts = [(float(r["point"][0]), float(r["point"][1])) for _, r in feas]
        own_hv = pareto.hypervolume(new_pts)
        robust = bool(feas) and all(max(r["violations"]) <= board.robust_margin for _, r in feas)
        self._designs[board.id].sync()
        with self._locks[board.id]:
            base = [(p["x"], p["y"]) for p in self.store.front_points(board.id)]
            base_hv = pareto.hypervolume(base)
            # only a point that could join the front can copy one, and only those are compared
            open_ = [i for (i, _), o in zip(feas, pareto.open_to(base, new_pts)) if o]
            copies = self._designs[board.id].copies(sub["payload"], open_) if open_ else {}
            if copies:
                feas = [(i, r) for i, r in feas if i not in copies]
                new_pts = [(float(r["point"][0]), float(r["point"][1])) for _, r in feas]
            gain = pareto.marginal_hypervolume(base, new_pts)
            is_record, credit = multi_record(gain)
            again, why = self._second_run(sub, board, is_record)
            rc = receipt(sub, res, again, why)
            rc["similar"] = self._shown({"copies": {str(i): c for i, c in sorted(copies.items())},
                                         "compared": len(open_)})
            if again is not None and not rc["second_run"]["match"]:
                self.store.update_submission(
                    sub["id"], status="fault", attempts=attempts, finished=time.time(),
                    receipt=json.dumps(rc), results=json.dumps(res.results),
                    reason=f"{why}: the second run did not reproduce the first bit for bit")
                return
            front_after = set(pareto.front(base + new_pts))
            keep = [(i, x, y, sub["payload"][i]) for (i, r), (x, y) in zip(feas, new_pts)
                    if (x, y) in front_after]
            self.store.add_front_points(board.id, sub["id"], keep)
            reason = (f"NEW RECORD - added {gain:.4f} hypervolume ({len(keep)} new front points)"
                      if is_record else
                      f"verified: {len(feas)}/{len(res.results)} feasible, no area added to the front")
            if copies:
                reason += f"; {len(copies)} {'boundary is a copy' if len(copies) == 1 else 'boundaries are copies'} " \
                          "of points already on the front and count for nothing"
            self.store.update_submission(
                sub["id"], status="accepted", receipt=json.dumps(rc), reason=reason, attempts=attempts,
                score=own_hv,
                objective=None, feasibility=max([r["feasibility"] for r in res.results] or [0.0]),
                credit=credit, record=int(is_record), robust=int(robust), prev_record=base_hv,
                results=json.dumps(res.results), verify_s=res.elapsed_s,
                versions=json.dumps(res.versions), finished=time.time())
            for i, _, _, b in keep:
                self._designs[board.id].add((sub["id"], i), b)

    def commit(self, sid: str, trailers: list[str] | None = None) -> None:
        """Write a finished verdict to the records repo (accepted and rejected alike)."""
        v = self._verdict(sid)
        if v is not None:
            sha = self.repo.write_submission(*v, trailers=trailers)
            self.store.update_submission(sid, commit_sha=sha)

    def stage(self, sid: str, trailers: list[str] | None = None) -> str | None:
        """Write and stage a finished verdict without committing it; returns its commit message."""
        v = self._verdict(sid)
        return None if v is None else self.repo.stage_submission(*v, trailers=trailers)

    def _verdict(self, sid: str):
        if self.repo is None:
            return None
        s = self.store.submission(sid)
        if not s or s["status"] not in ("accepted", "rejected"):
            return None
        board = BOARDS[s["board"]]
        atts = self.store.attachments(sid)
        front, frontier = None, None
        if board.multi:
            front = [[p["x"], p["y"]] for p in self.store.front_points(board.id)]
            front = [list(p) for p in pareto.front([tuple(p) for p in front])]
            if s.get("record"):
                frontier = {"board": board.id, "hypervolume": pareto.hypervolume([tuple(p) for p in front]),
                            "points": front, "updated_by": sid}
        elif s.get("record"):
            frontier = {"board": board.id, "record": s["score"], "submission": sid, "handle": s["handle"],
                        "boundary": s["payload"][0] if s.get("payload") else None}
        return s, board, atts, front, None, frontier

    # ------------------------------------------------------------------ views
    def community_value(self, board: Board) -> float:
        if board.multi:
            return pareto.hypervolume([(p["x"], p["y"]) for p in self.store.front_points(board.id)])
        b = self.store.best(board.id)
        return b["score"] if b else 0.0

    def records(self, board: Board, view: str = "all") -> list[dict]:
        rows = self.store.q(
            "SELECT id, handle, model, agent, source, created, score, credit, prev_record, robust, "
            f"description, visibility, receipt IS NOT NULL AS receipt{self._reverify_col()} FROM submissions "
            "WHERE board=? AND record=1 ORDER BY created", (board.id,))
        out = []
        for r in rows:
            if view == "public" and r["source"] == "arena" and r["visibility"] != "public":
                continue
            value = (r["prev_record"] or 0.0) + (r["credit"] or 0.0) if board.multi else r["score"]
            check, rv = _check(r)
            r.pop("reverify", None)
            out.append({**r, "value": value, "check": check, "reverify": rv})
        return out

    def _reverify_col(self) -> str:
        """Re-runs of imported results are stored in a 'reverify' column once that work lands."""
        if not hasattr(self, "_has_reverify"):
            self._has_reverify = any(c["name"] == "reverify" for c in self.store.q("PRAGMA table_info(submissions)"))
        return ", reverify" if self._has_reverify else ""

    def progress(self, board: Board, view: str = "all") -> dict:
        """The record as a step series, every accepted result, and who moved the record since the first one.
        Steps are the submissions the engine flagged as records, with the credit it gave them. Contributors
        are grouped by the reviewed alias list (aliases.json)."""

        def shown(r: dict) -> bool:
            return not (view == "public" and r["source"] == "arena" and r["visibility"] != "public")

        steps = [{"id": r["id"], "t": r["created"], "v": r["value"], "handle": r["handle"], "source": r["source"],
                  "gain": 0.0 if k == 0 else (r["credit"] or 0.0), "check": r["check"], "reverify": r["reverify"]}
                 for k, r in enumerate(self.records(board, view))]
        gains: dict[str, dict] = {}
        for st in steps[1:]:
            k = aliases.key(st["handle"])
            g = gains.setdefault(k, {"solver": k, "label": aliases.label(st["handle"]), "source": st["source"],
                                     "handles": [], "group_size": len((aliases.group(k) or {}).get("handles", [k])),
                                     "gain": 0.0, "records": 0})
            g["gain"] += st["gain"]
            g["records"] += 1
            if st["handle"] not in g["handles"]:
                g["handles"].append(st["handle"])
        rows = self.store.q("SELECT id, handle, source, created, score, visibility, receipt IS NOT NULL AS receipt"
                            f"{self._reverify_col()} FROM submissions WHERE board=? AND status='accepted' "
                            "AND score IS NOT NULL ORDER BY created", (board.id,))
        points = []
        for r in rows:
            if shown(r):
                check, _ = _check(r)
                points.append({"id": r["id"], "t": r["created"], "v": r["score"], "handle": r["handle"],
                               "source": r["source"], "check": check})
        return {"board": board.id, "multi": board.multi, "records": steps, "points": points,
                "solvers": len({aliases.key(s["handle"]) for s in steps[1:]}),
                "contributors": sorted(gains.values(), key=lambda g: -g["gain"])}

    def front_history(self, board: Board, view: str = "all") -> dict:
        """The community front right after each record-setting submission, thinned for drawing."""
        fp = [r for r in self.store.q("SELECT f.x, f.y, s.created, s.source, s.visibility FROM front_points f "
                                      "JOIN submissions s ON s.id = f.submission WHERE f.board=? "
                                      "ORDER BY s.created", (board.id,))
              if not (view == "public" and r["source"] == "arena" and r["visibility"] != "public")]
        return {"board": board.id, "reference_point": list(pareto.REFERENCE_POINT), "axes": ["aspect_ratio", "L_gradB"],
                "fronts": self._fronts(board, view, fp)}

    def _fronts(self, board: Board, view: str, fp: list[dict]) -> list[dict]:
        """One front per record, and a last one for 'now' when results after the last record raised it."""
        records = self.records(board, view)
        out = [self._front_at(fp, r) for r in records]
        now = pareto.hypervolume(pareto.front([(q["x"], q["y"]) for q in fp]))
        if out and now > out[-1]["hypervolume"] + 1e-9:
            raised = [r for r in self.store.q(
                "SELECT id, handle, source, created, visibility FROM submissions WHERE board=? AND status='accepted' "
                "AND credit > 0 AND created > ? ORDER BY created DESC", (board.id, records[-1]["created"]))
                if not (view == "public" and r["source"] == "arena" and r["visibility"] != "public")]
            if raised:
                out.append({**self._front_at(fp, {**raised[0], "value": now}), "record": False})
        return out

    @staticmethod
    def _front_at(fp: list[dict], r: dict) -> dict:
        front = pareto.front([(q["x"], q["y"]) for q in fp if q["created"] <= r["created"]])
        return {"t": r["created"], "submission": r["id"], "handle": r["handle"], "hypervolume": r["value"],
                "size": len(front), "points": _draw_front(front)}

    def solvers(self, board: Board, view: str = "all") -> list[dict]:
        rows = self.store.q(
            "SELECT handle, model, agent, source, score, credit, record, created, visibility, prev_record "
            "FROM submissions WHERE board=? AND status='accepted'", (board.id,))
        agg: dict[str, dict] = {}
        for r in rows:
            if view == "public" and r["source"] == "arena" and r["visibility"] != "public":
                continue
            a = agg.setdefault(r["handle"], {"handle": r["handle"], "source": r["source"], "best": None,
                                              "model": r["model"], "agent": r["agent"], "credit": 0.0,
                                              "records": 0, "submissions": 0, "last": 0.0,
                                              "baseline": False})
            a["submissions"] += 1
            if r["source"] == "arena":
                a["source"] = "arena"  # any desk entry, whose name nobody checked, means no photo for the row
            if r["record"] and not r["prev_record"]:
                a["baseline"] = True  # the first record on a board is the baseline, not progress
            else:
                a["credit"] += r["credit"] or 0.0
            a["records"] += r["record"] or 0
            a["last"] = max(a["last"], r["created"])
            if r["score"] is not None and (a["best"] is None or r["score"] > a["best"]):
                a["best"], a["model"], a["agent"] = r["score"], r["model"], r["agent"]
        key = (lambda a: -a["credit"]) if board.multi else (lambda a: -(a["best"] or 0.0))
        return sorted(agg.values(), key=key)

    def seeds(self, board: Board, k: int = 5) -> list[dict]:
        if board.multi:
            pts = self.store.front_points(board.id, with_boundary=True)
            f = set(pareto.front([(p["x"], p["y"]) for p in pts]))
            on = [p for p in pts if (p["x"], p["y"]) in f]
            on.sort(key=lambda p: p["y"])
            step = max(1, len(on) // k)
            return [{"submission": p["submission"], "L_gradB": -p["x"], "aspect_ratio": p["y"],
                     "boundary": p["boundary"]} for p in on[::step][:k]]
        return [{"submission": s["id"], "handle": s["handle"], "score": s["score"],
                 "boundary": s["payload"][0]} for s in self.store.top(board.id, k)]

    def gaps(self, board: Board, top: int = 10) -> list[dict]:
        base = [(p["x"], p["y"]) for p in self.store.front_points(board.id)]
        out = []
        for lo, hi, L, area in pareto.gaps(base, top=top):
            out.append({"aspect_ratio_range": [lo, hi], "L_gradB_needed": L, "max_area": area})
        return out
