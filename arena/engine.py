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

from . import aliases, pareto, verifier
from .boards import BOARDS, Board
from .store import Store

EPS = 1e-12  # a score within this of the standing record ties it, and a tie stays with the earlier entry
GAIN_EPS = 1e-9  # hypervolume an S3 set must add to the community front to count
_PRIVATE = ("This desk verdict is private and earns nothing. To {gain} and earn credit, submit it by pull request: "
            "python -m harness.cs submit FILE --board {board} --method METHOD.md")
_PRIVATE_NO_GAIN = ("This desk verdict is private and earns nothing. A pull request with it would earn nothing "
                    "either: only {what} earns credit.")


def single_record(score: float, standing: float, feasible: bool = True) -> tuple[bool, float]:
    """The record rule for one boundary, used by land, the replay of the records and the re-run: any official score
    above the standing record. Returns whether it is a record and the credit it earns."""
    record = bool(feasible) and score > standing + EPS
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
    summary = r.get("rerun")
    if isinstance(summary, str):
        summary = json.loads(summary) if summary else None
    if not rv and isinstance(summary, dict):
        from .verdicts import summary_status

        rv = {"status": summary_status(summary), "done": summary.get("done"), "total": summary.get("total"),
              "delta": summary.get("max_diff")}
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
                from .regions import fair_order

                running = self.store.q("SELECT id, handle, n_boundaries, verified, ip FROM submissions "
                                       "WHERE status='running'")
                for sub in fair_order(self.store.queued(), running):
                    if len(self._inflight) >= self.workers:
                        break
                    if sub["id"] in self._inflight:
                        continue
                    self._inflight.add(sub["id"])
                    self.store.update_submission(sub["id"], status="running")
                    self._pool.submit(self._process_safe, self.store.submission(sub["id"]))
            except Exception:
                traceback.print_exc()
            self._stop.wait(0.5)

    def drain(self, timeout: float = 600) -> None:
        """Block until the queue is empty (tests, CLI imports)."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            # Queue first: the loop adds a submission to _inflight before it leaves 'queued', and removes it only
            # after its verdict, so in this order no submission falls between the two checks.
            if not self.store.queued() and not self._inflight:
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

    def _private(self, sub: dict) -> bool:
        """A desk's private pre-verification: measured against the public record, never a record itself."""
        return self.store.public_only and sub.get("source", "arena") == "arena" and sub.get("visibility") != "public"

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
            beats, credit = single_record(score, prev, r["feasible"])
            is_record = beats and not self._private(sub)
            if self._private(sub):
                credit = 0.0
                reason = (f"{reason}: {score:.10g} would {'' if beats else 'not '}beat the public record "
                          f"{prev:.10g}" + (f" by {score - prev:.3g}" if beats else "") + ". "
                          + (_PRIVATE.format(board=board.id, gain="set the record") if beats else
                             _PRIVATE_NO_GAIN.format(what="a feasible score above the public record")))
            again, why = self._second_run(sub, board, beats)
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
                credit=credit, record=int(is_record), robust=int(robust),
                prev_record=prev, results=json.dumps(res.results), verify_s=res.elapsed_s,
                versions=json.dumps(res.versions), finished=time.time())

    def _finalize_multi(self, sub: dict, board: Board, res: verifier.RunResult, attempts: int) -> None:
        feas = [(i, r) for i, r in enumerate(res.results) if r["feasible"]]
        new_pts = [(float(r["point"][0]), float(r["point"][1])) for _, r in feas]
        own_hv = pareto.hypervolume(new_pts)
        robust = bool(feas) and all(max(r["violations"]) <= board.robust_margin for _, r in feas)
        private = self._private(sub)
        with self._finalize_lock:
            base = [(p["x"], p["y"]) for p in self.store.front_points(board.id)]  # a desk keeps public points only
            base_hv = pareto.hypervolume(base)
            gain = pareto.marginal_hypervolume(base, new_pts)
            adds, credit = multi_record(gain)
            is_record = adds and not private
            if private:
                credit = 0.0
            again, why = self._second_run(sub, board, adds)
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
            if not private:  # a desk's private verdict never moves the public front
                self.store.add_front_points(board.id, sub["id"], keep)
            if private:
                reason = (f"verified: {len(feas)}/{len(res.results)} feasible; "
                          + (f"would add {gain:.4f} hypervolume to the public front ({len(keep)} new front points). "
                             if adds else "would add no area to the public front. ")
                          + (_PRIVATE.format(board=board.id, gain="add them to the front") if adds else
                             _PRIVATE_NO_GAIN.format(what="area added to the public front")))
            else:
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
            f"description, visibility, receipt IS NOT NULL AS receipt, rerun{self._reverify_col()} FROM submissions "
            "WHERE board=? AND record=1 ORDER BY created", (board.id,))
        out = []
        for r in rows:
            if view == "public" and r["source"] == "arena" and r["visibility"] != "public":
                continue
            value = (r["prev_record"] or 0.0) + (r["credit"] or 0.0) if board.multi else r["score"]
            check, rv = _check(r)
            r.pop("reverify", None)
            r.pop("rerun", None)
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
        rows = self.store.q("SELECT id, handle, source, created, score, visibility, receipt IS NOT NULL AS receipt, rerun"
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
            return [{"submission": p["submission"], "index": p["idx"], "L_gradB": -p["x"], "aspect_ratio": p["y"],
                     "boundary": p["boundary"]} for p in on[::step][:k]]
        return [{"submission": s["id"], "handle": s["handle"], "score": s["score"],
                 "boundary": s["payload"][0]} for s in self.store.top(board.id, k)]

    def gaps(self, board: Board, top: int = 10) -> list[dict]:
        base = [(p["x"], p["y"]) for p in self.store.front_points(board.id)]
        out = []
        for lo, hi, L, area in pareto.gaps(base, top=top):
            out.append({"aspect_ratio_range": [lo, hi], "L_gradB_needed": L, "max_area": area})
        return out
