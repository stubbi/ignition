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


class JSONProblem(ValueError):
    """What is wrong with a JSON file, as the end of a sentence that starts with the file's name."""


def _pairs(kv: list) -> dict:
    out = {}
    for k, v in kv:
        if k in out:
            raise JSONProblem(f"has the key {json.dumps(k)} twice in one object. Keep one of them.")
        out[k] = v
    return out


def _float(text: str) -> float:
    x = float(text)
    if not math.isfinite(x):
        raise JSONProblem(f"holds {text}, more than a 64-bit float can hold (about 1.8e308). Write a smaller number.")
    return x


def _int(text: str) -> int:
    digits = len(text.lstrip("-"))
    if digits > 308:  # beyond a float, and int() itself refuses more than 4300 digits
        raise JSONProblem(f"holds a whole number of {digits} digits, more than a 64-bit float can hold. "
                          "Write a smaller number.")
    return int(text)


def _constant(text: str):
    raise JSONProblem(f"holds {text}, which JSON does not allow. Write a finite number.")


def strict_json(text: str):
    """JSON as the records keep it: finite numbers only (no NaN, Infinity or overflow), and no key twice in one
    object, where parsers disagree on which value wins. Raises ValueError."""
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_float=_float, parse_int=_int,
                          parse_constant=_constant)
    except RecursionError:
        raise JSONProblem("nests brackets too deeply to read. A boundary needs 3 levels, a set of them 4.") from None


def read_json(data: bytes | str, name: str):
    """strict_json for a file, with a plain message that names the file and says how to fix it."""
    if isinstance(data, bytes):
        if data.startswith(b"\xef\xbb\xbf"):
            raise ValueError(f"{name} starts with a byte order mark (BOM). Save it as UTF-8 without one.")
        try:
            data = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(f"{name} is not UTF-8 text. Save it as UTF-8.") from None
    try:
        return strict_json(data)
    except JSONProblem as e:
        raise ValueError(f"{name} {e}") from None
    except json.JSONDecodeError as e:
        raise ValueError(f"{name} is not valid JSON: line {e.lineno}, column {e.colno}: {e.msg[:1].lower()}"
                         f"{e.msg[1:]}. python -m json.tool {name} shows where.") from None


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
            try:
                x = float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None
            except OverflowError:
                x = None
            if x is None or not math.isfinite(x):
                raise SchemaError(f"{name} has a non-finite or non-numeric entry")
            row.append(x)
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
        # Imported entries carry it as 1 or null; constellaration 0.2.6 ignores it.
        n = b["n_periodicity"]
        if n is not None and (not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 10):
            raise SchemaError("n_periodicity must be a whole number from 1 to 10, or null; the verifier ignores it, "
                              "so you can leave it out")
        out["n_periodicity"] = n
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


SHAPE = ("r_cos", "z_sin", "n_field_periods")  # all of a canonical boundary that sets the surface


def shape_hash(bs: list[dict]) -> str:
    """The payload hash over what sets each surface: equal for two payloads that differ only in fields the verifier
    ignores, such as n_periodicity."""
    return payload_hash([{k: b[k] for k in SHAPE} for b in bs])


GB = 1 << 30
RUN_PEAK = 5 * GB  # one official run on the 15 x 29 S2 record shape peaks near 4.8 GB in its QI step (2026-11-29)
RUN_PEAK_SHAPE = 15 * 29


def run_memory(boundaries: list[dict]) -> int:
    """Bytes one official run of the largest of these boundaries may take: RUN_PEAK up to the record shape it was
    measured on, and in proportion to the Fourier coefficients above it, where nothing was measured. S1 skips the
    QI step; its peak was not measured, so it gets the same budget."""
    n = max((len(b["r_cos"]) * len(b["r_cos"][0]) for b in boundaries), default=RUN_PEAK_SHAPE)
    return int(RUN_PEAK * max(1.0, n / RUN_PEAK_SHAPE))


def free_memory() -> int:
    """MemAvailable from /proc/meminfo, or the physical memory where there is none."""
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


def workers(boundaries: list[dict], requested: int, memory: int | None = None, cores: int | None = None) -> int:
    """How many official runs of these boundaries to start at once: no more than requested and the cores, and as
    many as fit in the free memory, but at least one."""
    memory = free_memory() if memory is None else memory
    cores = cores or os.cpu_count() or 1
    return max(1, min(requested, cores, memory // run_memory(boundaries)))


def sized(boundaries: list[dict], requested: int) -> int:
    """workers() on this machine, said on stderr so a job's log shows why it ran fewer than requested."""
    n = workers(boundaries, requested)
    print(f"{n} worker{'s' if n != 1 else ''}: {free_memory() / GB:.1f} GB free, {run_memory(boundaries) / GB:.1f} GB "
          "per run", file=sys.stderr)
    return n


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
            return RunResult("fault", "worker killed by the OS (exit -9), most likely out of memory: an official "
                             "S2 run on a 15 x 29 mode boundary peaks near 4.8 GB, low fidelity higher; run fewer "
                             "workers at once, about 5 GB each", [], 0.0, {})
        tail = (p.stderr or "")[-600:]
        return RunResult("fault", f"worker produced no result (exit {p.returncode}): {tail}", [], 0.0, {})
    resp = json.loads(lines[-1])
    if not resp.get("ok"):
        return RunResult("rejected", f"forward model failed: {resp.get('error')}", [],
                         resp.get("elapsed_s", 0.0), resp.get("versions", {}))
    return RunResult("ok", "", resp["results"], resp.get("elapsed_s", 0.0), resp.get("versions", {}))


def run_each(board: Board, boundaries: list[dict], fidelity: str = "official") -> RunResult:
    """Every boundary in its own process with the board's time limit, as pull requests are verified, so the limit
    that P1 states holds for each boundary of a set. The first boundary that is not ok decides for the set."""
    runs: list[RunResult] = []
    for i, b in enumerate(boundaries):
        r = run(board, [b], fidelity, timeout_s=board.timeout_s)
        runs.append(r)
        if r.status != "ok":
            where = f"boundary {i + 1}: " if len(boundaries) > 1 else ""
            return RunResult(r.status, where + r.reason, [], round(sum(x.elapsed_s for x in runs), 3), r.versions)
    return RunResult("ok", "", [r.results[0] for r in runs], round(sum(r.elapsed_s for r in runs), 3),
                     next((r.versions for r in runs if r.versions), {}))
