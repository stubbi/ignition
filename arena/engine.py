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

from . import pareto, verifier
from .boards import BOARDS, Board
from .store import Store

EPS = 1e-12


def _thin_front(front: list[tuple[float, float]], step: float = 0.2) -> list[list[float]]:
    """A front for drawing: [aspect ratio, L_gradB] pairs, at most one per `step` of aspect ratio. The exact
    hypervolume comes from the record series; at chart scale the thinned staircase looks the same."""
    best: dict[int, tuple[float, float]] = {}
    for x, a in front:
        k = int(a / step)
        if k not in best or -x > best[k][1]:
            best[k] = (a, -x)
    return [[round(a, 4), round(lg, 4)] for a, lg in sorted(best.values())]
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
            best = self.store.best(board.id)
            prev = best["score"] if best else 0.0
            is_record = r["feasible"] and score > prev + EPS
            again, why = self._second_run(sub, board, is_record)
            rc = receipt(sub, res, again, why)
            if again is not None and not rc["second_run"]["match"]:
                self.store.update_submission(
                    sub["id"], status="fault", attempts=attempts, finished=time.time(),
                    receipt=json.dumps(rc), results=json.dumps(res.results),
                    reason=f"{why}: the second run did not reproduce the first bit for bit")
                return
            self.store.update_submission(
                sub["id"], status="accepted", receipt=json.dumps(rc), reason=("NEW RECORD - " if is_record else "") + reason,
                attempts=attempts, score=score, objective=r["objective"], feasibility=r["feasibility"],
                credit=(score - prev) if is_record else 0.0, record=int(is_record), robust=int(robust),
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
            is_record = gain > 1e-9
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
                credit=gain, record=int(is_record), robust=int(robust), prev_record=base_hv,
                results=json.dumps(res.results), verify_s=res.elapsed_s,
                versions=json.dumps(res.versions), finished=time.time())

    def commit(self, sid: str) -> None:
        """Write a finished verdict to the records repo (accepted and rejected alike)."""
        if self.repo is None:
            return
        s = self.store.submission(sid)
        if not s or s["status"] not in ("accepted", "rejected"):
            return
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
        sha = self.repo.write_submission(s, board, atts, front=front, frontier=frontier)
        self.store.update_submission(sid, commit_sha=sha)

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

    def progress(self, board: Board, view: str = "all") -> dict:
        """The record as a step series, every verified result, and who moved the record since the first one.
        Steps are the submissions the engine flagged as records, with the credit it gave them."""

        def shown(r: dict) -> bool:
            return not (view == "public" and r["source"] == "arena" and r["visibility"] != "public")

        steps = [{"id": r["id"], "t": r["created"], "v": r["value"], "handle": r["handle"], "source": r["source"],
                  "gain": 0.0 if k == 0 else (r["credit"] or 0.0)} for k, r in enumerate(self.records(board, view))]
        gains: dict[str, dict] = {}
        for st in steps[1:]:
            g = gains.setdefault(st["handle"], {"handle": st["handle"], "source": st["source"], "gain": 0.0, "records": 0})
            g["gain"] += st["gain"]
            g["records"] += 1
        rows = self.store.q("SELECT id, handle, source, created, score, visibility FROM submissions "
                            "WHERE board=? AND status='accepted' AND score IS NOT NULL ORDER BY created", (board.id,))
        return {"board": board.id, "multi": board.multi, "records": steps,
                "points": [{"id": r["id"], "t": r["created"], "v": r["score"], "handle": r["handle"]}
                           for r in rows if shown(r)],
                "contributors": sorted(gains.values(), key=lambda g: -g["gain"])}

    def front_history(self, board: Board, view: str = "all") -> dict:
        """The community front right after each record-setting submission, thinned for drawing."""
        fp = [r for r in self.store.q("SELECT f.x, f.y, s.created, s.source, s.visibility FROM front_points f "
                                      "JOIN submissions s ON s.id = f.submission WHERE f.board=? "
                                      "ORDER BY s.created", (board.id,))
              if not (view == "public" and r["source"] == "arena" and r["visibility"] != "public")]
        return {"board": board.id, "reference_point": list(pareto.REFERENCE_POINT), "axes": ["aspect_ratio", "L_gradB"],
                "thinning": 0.2,
                "fronts": [{"t": r["created"], "submission": r["id"], "handle": r["handle"], "hypervolume": r["value"],
                            "points": _thin_front(pareto.front([(q["x"], q["y"]) for q in fp if q["created"] <= r["created"]]))}
                           for r in self.records(board, view)]}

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
