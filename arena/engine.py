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
import json
import os
import random
import socket
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from . import pareto, similarity, verifier
from .boards import BOARDS, Board
from .store import Store

EPS = 1e-12  # a score within this of the standing record ties it, and a tie stays with the earlier entry
GAIN_EPS = 1e-9  # hypervolume an S3 set must add to the community front to count


def single_record(score: float, standing: float, feasible: bool = True, near_copy: bool = False) -> tuple[bool, float]:
    """The record rule for one boundary, used by land, the replay of the records and the re-run: any official score
    above the standing record, by a design that is not a near-copy of one already in the records (similarity.NEAR).
    Returns whether it is a record and the credit it earns."""
    record = bool(feasible) and not near_copy and score > standing + EPS
    return record, (score - standing) if record else 0.0


def multi_record(gain: float) -> tuple[bool, float]:
    """The record rule for a set: any hypervolume it adds to the community front."""
    record = gain > GAIN_EPS
    return record, gain if record else 0.0


def near_copy_single(b: dict, accepted: list[dict]) -> tuple[str, float] | None:
    """(id, distance) of an accepted design that b is a near-copy of, if any. accepted: store rows or dicts with
    "id" and "payload" (a list holding one boundary)."""
    idx = similarity.Index()
    for x in accepted:
        pl = x.get("payload")
        if isinstance(pl, list) and pl:
            idx.add(x["id"], pl[0])
    return idx.nearest(b)


RESCORE_RECORDS = os.environ.get("ARENA_RESCORE_RECORDS", "1") == "1"
AUDIT_RATE = float(os.environ.get("ARENA_AUDIT_RATE", "0.1"))  # share of non-record verdicts re-run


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
        self._finalize_lock = threading.Lock()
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
        with self._finalize_lock:
            standing = self.store.standing(board.id)
            prev = standing["score"] if standing else 0.0
            near = None
            if r["feasible"] and score > prev + EPS:
                others = [x for x in self.store.accepted(board.id) if x["id"] != sub["id"]]
                near = near_copy_single(sub["payload"][0], others)
                if near:
                    reason = (f"verified; the same design as {near[0]} (the surfaces are at most {near[1]:.1e} minor "
                              f"radii apart, below {similarity.NEAR:g}), so it cannot set a record")
            is_record, credit = single_record(score, prev, r["feasible"], near_copy=near is not None)
            again, why = self._second_run(sub, board, is_record)
            rc = receipt(sub, res, again, why)
            if near:
                rc["near_copy_of"] = {"id": near[0], "distance": near[1]}
            if again is not None and not rc["second_run"]["match"]:
                self.store.update_submission(
                    sub["id"], status="fault", attempts=attempts, finished=time.time(),
                    receipt=json.dumps(rc), results=json.dumps(res.results),
                    reason=f"{why}: the second run did not reproduce the first bit for bit")
                return
            self.store.update_submission(
                sub["id"], status="accepted", receipt=json.dumps(rc), reason=("NEW RECORD - " if is_record else "") + reason,
                attempts=attempts, score=score, objective=r["objective"], feasibility=r["feasibility"],
                credit=credit, record=int(is_record), robust=int(robust),
                prev_record=prev, results=json.dumps(res.results), verify_s=res.elapsed_s,
                versions=json.dumps(res.versions), finished=time.time())

    def _finalize_multi(self, sub: dict, board: Board, res: verifier.RunResult, attempts: int) -> None:
        feas = [(i, r) for i, r in enumerate(res.results) if r["feasible"]]
        new_pts = [(float(r["point"][0]), float(r["point"][1])) for _, r in feas]
        own_hv = pareto.hypervolume(new_pts)
        robust = bool(feas) and all(max(r["violations"]) <= board.robust_margin for _, r in feas)
        with self._finalize_lock:
            base = [(p["x"], p["y"]) for p in self.store.front_points(board.id)]
            base_hv = pareto.hypervolume(base)
            gain = pareto.marginal_hypervolume(base, new_pts)
            is_record, credit = multi_record(gain)
            again, why = self._second_run(sub, board, is_record)
            rc = receipt(sub, res, again, why)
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
            self.store.update_submission(
                sub["id"], status="accepted", receipt=json.dumps(rc), reason=reason, attempts=attempts,
                score=own_hv,
                objective=None, feasibility=max([r["feasibility"] for r in res.results] or [0.0]),
                credit=credit, record=int(is_record), robust=int(robust), prev_record=base_hv,
                results=json.dumps(res.results), verify_s=res.elapsed_s,
                versions=json.dumps(res.versions), finished=time.time())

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
            "description, visibility FROM submissions WHERE board=? AND record=1 ORDER BY created",
            (board.id,))
        out = []
        for r in rows:
            if view == "public" and r["source"] == "arena" and r["visibility"] != "public":
                continue
            value = (r["prev_record"] or 0.0) + (r["credit"] or 0.0) if board.multi else r["score"]
            out.append({**r, "value": value})
        return out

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
