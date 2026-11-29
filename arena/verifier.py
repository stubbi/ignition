"""Deterministic gate: schema check -> canonical hash -> sandboxed scoring.

Server side. The physics runs in a separate process (ideally a pinned container,
see Dockerfile.verifier) so a crash, a hang or a hostile payload cannot take the
desk down. Fail closed: anything unexpected is REJECTED or FAULT, never a pass.

Configure the command that runs arena/eval_worker.py with ARENA_VERIFIER_CMD, e.g.
    ARENA_VERIFIER_CMD="docker run --rm -i --network none --cpus 1 fusion-arena-verifier"
Default: the current interpreter, `python -m arena.eval_worker`.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .boards import Board

ROOT = Path(__file__).resolve().parent.parent
ALLOWED_KEYS = {"r_cos", "z_sin", "r_sin", "z_cos", "n_field_periods", "is_stellarator_symmetric",
                "n_periodicity"}


class SchemaError(ValueError):
    pass


def _as_obj(b) -> dict:
    if isinstance(b, str):
        try:
            b = json.loads(b)
        except json.JSONDecodeError as e:
            raise SchemaError(f"boundary is not valid JSON: {e}") from e
    if not isinstance(b, dict):
        raise SchemaError("boundary must be a JSON object")
    return b


def _matrix(name: str, a, max_mode: int) -> list[list[float]]:
    if not isinstance(a, list) or not a or not all(isinstance(r, list) for r in a):
        raise SchemaError(f"{name} must be a non-empty 2-D array")
    ncol = len(a[0])
    if any(len(r) != ncol for r in a):
        raise SchemaError(f"{name} rows have unequal length")
    if ncol % 2 != 1:
        raise SchemaError(f"{name} must have 2*n_max+1 columns")
    if len(a) - 1 > max_mode or (ncol - 1) // 2 > max_mode:
        raise SchemaError(f"{name} exceeds mode cap {max_mode}")
    out = []
    for r in a:
        row = []
        for x in r:
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
                raise SchemaError(f"{name} has a non-finite or non-numeric entry")
            row.append(float(x))
        out.append(row)
    return out


def canonical_boundary(b, board: Board) -> dict:
    """Validate and canonicalize one SurfaceRZFourier-like object."""
    b = _as_obj(b)
    extra = set(b) - ALLOWED_KEYS
    if extra:
        raise SchemaError(f"unexpected keys: {sorted(extra)}")
    for k in ("r_cos", "z_sin", "n_field_periods"):
        if k not in b:
            raise SchemaError(f"missing key {k}")
    nfp = b["n_field_periods"]
    if not isinstance(nfp, int) or isinstance(nfp, bool) or not 1 <= nfp <= 10:
        raise SchemaError("n_field_periods must be an int in [1, 10]")
    rc = _matrix("r_cos", b["r_cos"], board.max_mode)
    zs = _matrix("z_sin", b["z_sin"], board.max_mode)
    if len(rc) != len(zs) or len(rc[0]) != len(zs[0]):
        raise SchemaError("r_cos and z_sin shapes differ")
    sym = b.get("is_stellarator_symmetric", True)
    if sym is not True or b.get("r_sin") is not None or b.get("z_cos") is not None:
        raise SchemaError("only stellarator-symmetric boundaries are accepted (as on HF)")
    out = {"r_cos": rc, "z_sin": zs, "n_field_periods": nfp, "is_stellarator_symmetric": True}
    if "n_periodicity" in b:
        out["n_periodicity"] = b["n_periodicity"]
    return out


def canonical_payload(payload, board: Board) -> list[dict]:
    if board.multi:
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, list) or not payload:
            raise SchemaError("this board takes a non-empty JSON array of boundaries")
        if len(payload) > board.max_boundaries:
            raise SchemaError(f"at most {board.max_boundaries} boundaries per submission "
                              "(submit only NEW front points)")
        return [canonical_boundary(b, board) for b in payload]
    if isinstance(payload, list):
        if len(payload) != 1:
            raise SchemaError("this board takes exactly one boundary")
        payload = payload[0]
    return [canonical_boundary(payload, board)]


def boundary_hash(b: dict) -> str:
    return hashlib.sha256(json.dumps(b, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def payload_hash(bs: list[dict]) -> str:
    return hashlib.sha256("|".join(sorted(boundary_hash(b) for b in bs)).encode()).hexdigest()


@dataclass
class RunResult:
    status: str  # "ok" | "rejected" | "fault"
    reason: str
    results: list[dict]
    elapsed_s: float
    versions: dict


def _cmd() -> list[str]:
    c = os.environ.get("ARENA_VERIFIER_CMD")
    if c:
        return shlex.split(c)
    return [sys.executable, "-m", "arena.eval_worker"]


def run(board: Board, boundaries: list[dict], fidelity: str = "official",
        timeout_s: int | None = None) -> RunResult:
    req = json.dumps({"board": board.id, "boundaries": boundaries, "fidelity": fidelity})
    timeout = timeout_s or board.timeout_s * max(1, len(boundaries))
    try:
        p = subprocess.run(_cmd(), input=req, capture_output=True, text=True, timeout=timeout,
                           cwd=str(ROOT), env={**os.environ, "PYTHONUNBUFFERED": "1"})
    except subprocess.TimeoutExpired:
        return RunResult("fault", f"timeout after {timeout}s", [], float(timeout), {})
    lines = [ln for ln in p.stdout.strip().splitlines() if ln.startswith("{")]
    if not lines:
        if p.returncode in (-9, 137):
            return RunResult("fault", "worker killed by the OS (exit -9), most likely out of memory; "
                             "high-mode boundaries at low/very-low fidelity can exceed 6 GB", [], 0.0, {})
        tail = (p.stderr or "")[-600:]
        return RunResult("fault", f"worker produced no result (exit {p.returncode}): {tail}", [], 0.0, {})
    resp = json.loads(lines[-1])
    if not resp.get("ok"):
        return RunResult("rejected", f"forward model failed: {resp.get('error')}", [],
                         resp.get("elapsed_s", 0.0), resp.get("versions", {}))
    return RunResult("ok", "", resp["results"], resp.get("elapsed_s", 0.0), resp.get("versions", {}))


def run_each(board: Board, boundaries: list[dict], fidelity: str = "official") -> RunResult:
    """Every boundary in its own process with the board's time limit, so the limit P1 states holds for each boundary
    of a set. As for a pull request, a boundary that fails rejects the set; otherwise a boundary stopped at its limit
    leaves the set without a verdict."""
    runs: list[RunResult] = []
    stopped = None
    where = (lambda i: f"boundary {i + 1}: ") if len(boundaries) > 1 else (lambda i: "")
    for i, b in enumerate(boundaries):
        r = run(board, [b], fidelity, timeout_s=board.timeout_s)
        runs.append(r)
        elapsed = round(sum(x.elapsed_s for x in runs), 3)
        if r.status == "rejected":
            return RunResult("rejected", where(i) + r.reason, [], elapsed, r.versions)
        if r.status != "ok" and stopped is None:
            stopped = RunResult(r.status, where(i) + r.reason, [], 0.0, r.versions)
    elapsed = round(sum(r.elapsed_s for r in runs), 3)
    if stopped is not None:
        return RunResult(stopped.status, stopped.reason, [], elapsed, stopped.versions)
    return RunResult("ok", "", [r.results[0] for r in runs], elapsed, next((r.versions for r in runs if r.versions), {}))
