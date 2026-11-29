"""What a submission records about the work behind it, how that is checked, and how it is exported.

`meta.json` `compute` and `trace.tsv` are defined here once. The pull request gate, the desk, the agent harness, the
exports and the /data page all read these definitions, so the documentation cannot drift from the check.
Every record that landed before these definitions stays valid: `compute` may be empty and a trace may use any column
names besides the recognised ones.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import platform as _platform
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

VERSION = 1
FIDELITIES = ("official", "low_fidelity", "very_low_fidelity", "from_boundary_resolution")
SITE = (os.environ.get("ARENA_PUBLIC_URL") or "https://ignition.cafe").rstrip("/")
COMPUTE_URL, TRACE_URL = f"{SITE}/data#compute", f"{SITE}/data#trace"
# The quantities the verifier reports for every boundary (arena/eval_worker.py, constellaration 0.2.6).
METRICS = ("aspect_ratio", "aspect_ratio_over_edge_rotational_transform", "max_elongation",
           "axis_rotational_transform_over_n_field_periods", "edge_rotational_transform_over_n_field_periods",
           "axis_magnetic_mirror_ratio", "edge_magnetic_mirror_ratio", "average_triangularity", "vacuum_well",
           "minimum_normalized_magnetic_gradient_scale_length", "qi", "flux_compression_in_regions_of_bad_curvature")

LINE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:/@+()-]{0,63}")

# name: (type, unit, written by, meaning, upper bound)
COMPUTE = {
    "v": ("integer", "", "harness", "Schema version: 1.", 1),
    "tool": ("text", "", "harness", "The program that measured the fields below, such as harness.cs.", None),
    "wall_s": ("number", "s", "harness", "Wall time from the first evaluation of the session to the submission.",
               90 * 86400),
    "cores": ("integer", "", "harness", "CPU cores the evaluations could use.", 4096),
    "peak_rss_mb": ("number", "MB", "harness", "Largest resident memory of one evaluation process, in 10^6 bytes.",
                    4_000_000),
    "evaluations": ("fidelity map of integers", "", "harness",
                    "Evaluations run at each fidelity in the session. Cache hits are not counted.", 10_000_000),
    "eval_s": ("fidelity map of numbers", "s", "harness", "Time spent in those evaluations, by fidelity.",
               10_000 * 86400),
    "cache_hits": ("integer", "", "harness", "Evaluations answered from the local cache.", 10_000_000),
    "platform": ("text", "", "harness", "Operating system and machine, such as linux-x86_64.", None),
    "python": ("text", "", "harness", "Python version of the evaluations.", None),
    "gpus": ("integer", "", "agent", "GPUs the search used.", 4096),
    "tokens_in": ("integer", "", "agent", "Model input tokens the agent used for this result.", 10**12),
    "tokens_out": ("integer", "", "agent", "Model output tokens the agent used for this result.", 10**12),
    "cost_usd": ("number", "USD", "agent", "What the agent's model calls cost.", 1_000_000),
}

# name: (type, unit, meaning). Other column names are kept as they are and not checked.
TRACE = {
    "time": ("time", "", "When the evaluation finished: Unix seconds or ISO 8601."),
    "board": ("text", "", "Track id, such as s2-simple-to-build."),
    "fidelity": ("fidelity", "", "official, low_fidelity, very_low_fidelity or from_boundary_resolution."),
    "status": ("text", "", "ok, rejected or fault."),
    "decision": ("text", "", "What the search did with the candidate, such as keep, discard or submit."),
    "feasible": ("boolean", "", "true when every constraint is within the track's tolerance."),
    "score": ("number", "", "The track's score for this evaluation."),
    "objective": ("number", "", "The track's objective, before clipping into a score."),
    "max_normalized_violation": ("number", "", "Largest normalised constraint violation."),
    "elapsed_s": ("number", "s", "Wall time of the evaluation."),
    "peak_rss_mb": ("number", "MB", "Peak resident memory of the evaluation process."),
    "cached": ("boolean", "", "true when the result came from the local cache, not a new run."),
    "boundaries": ("integer", "", "Boundaries in the evaluated candidate."),
    "payload_sha256": ("sha256", "", "Hash of the evaluated candidate, computed as the verifier hashes a payload."),
    "point_x": ("number", "", "S3 front point: −L∇B."),
    "point_y": ("number", "", "S3 front point: aspect ratio."),
    **{m: ("number", "", f"{m}, as the evaluation computed it.") for m in METRICS},
}
# Names the landed traces use for recognised columns.
ALIASES = {"qi_residual": "qi", "edge_iota_per_nfp": "edge_rotational_transform_over_n_field_periods",
           "edge_mirror_ratio": "edge_magnetic_mirror_ratio", "max_violation": "max_normalized_violation"}
# The columns the harness writes to .ignition/evals.tsv, in order.
LOG_COLUMNS = ("time", "board", "fidelity", "payload_sha256", "boundaries", "status", "feasible", "score", "objective",
               "max_normalized_violation", "elapsed_s", "peak_rss_mb", "cached", "point_x", "point_y", *METRICS)
MAX_COLUMNS, MAX_ROWS, MAX_CELL = 64, 100_000, 2000
COLUMN = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
SHA = re.compile(r"[0-9a-f]{64}")
TRUE, FALSE = {"true", "1", "yes"}, {"false", "0", "no"}
MISSING = {"", "nan", "none", "null", "na"}


def _num(v, integer: bool = False) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    if integer and not isinstance(v, int):
        return False
    return math.isfinite(v) and v >= 0


def compute_problems(c) -> list[str]:
    """Each way `compute` breaks the schema, as a sentence that says what to do."""
    if not isinstance(c, dict):
        return [f"compute must be a JSON object; its fields are listed at {COMPUTE_URL}"]
    if not c:
        return []
    out = []
    if c.get("v") != VERSION or isinstance(c.get("v"), bool):
        out.append(f"compute.v must be {VERSION} when compute has fields; use \"v\": {VERSION}")
    for k, v in c.items():
        if k not in COMPUTE:
            out.append(f"compute.{k[:40]} is not a field of compute; use {', '.join(COMPUTE)} ({COMPUTE_URL})")
            continue
        kind, unit, _, _, top = COMPUTE[k]
        rule = ""
        if kind == "text":
            ok = isinstance(v, str) and LINE.fullmatch(v) is not None
            rule = "text of letters, digits, spaces and . _ : / @ + ( ) -, at most 64 characters, on one line"
        elif kind in ("integer", "number"):
            ok = _num(v, kind == "integer") and (top is None or v <= top) and (k not in ("cores",) or v >= 1)
            rule = (f"{'a whole number' if kind == 'integer' else 'a number'} from {1 if k == 'cores' else 0} to {top:g}"
                    + (f" ({unit})" if unit else ""))
        else:
            integer = kind.endswith("integers")
            ok = isinstance(v, dict) and all(f in FIDELITIES and _num(x, integer) and x <= top for f, x in v.items())
            rule = (f"an object from fidelity ({', '.join(FIDELITIES)}) to "
                    f"{'a whole number' if integer else 'seconds'} of at most {top:g}")
        if k != "v" and not ok:
            out.append(f"compute.{k} is not allowed: use {rule}")
    return out


# ---------------------------------------------------------------------- trace
def parse_trace(text: str) -> tuple[list[str], list[list[str]]]:
    """Header and rows of a TSV trace. Blank lines and lines starting with # are skipped."""
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    body = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
    if not body:
        return [], []
    return body[0].split("\t"), [ln.split("\t") for ln in body[1:]]


def _cell_ok(kind: str, v: str) -> bool:
    s = v.strip()
    if s.lower() in MISSING:
        return True
    if kind in ("number", "integer"):
        try:
            x = float(s)
        except ValueError:
            return False
        return kind == "number" or (math.isfinite(x) and x == int(x))
    if kind == "boolean":
        return s.lower() in TRUE | FALSE
    if kind == "fidelity":
        return s in FIDELITIES
    if kind == "sha256":
        return SHA.fullmatch(s) is not None
    if kind == "time":
        return _time(s) is not None
    return len(s) <= MAX_CELL


def _time(s: str) -> float | None:
    try:
        x = float(s)
        return x if math.isfinite(x) and x >= 0 else None
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def trace_problems(text: str, limit: int = 6) -> list[str]:
    """Each way a trace would break the exports, with the line it is on. At most `limit` messages."""
    head, rows = parse_trace(text)
    if not head:
        return [f"trace.tsv needs a header line with the column names ({TRACE_URL})"]
    out = []
    if len(head) > MAX_COLUMNS:
        out.append(f"trace.tsv has {len(head)} columns; use at most {MAX_COLUMNS} columns ({TRACE_URL})")
    seen = set()
    for name in head:
        if not COLUMN.fullmatch(name):
            out.append(f"trace.tsv column name {name[:40]!r} is not allowed: use letters, digits and _ . -, "
                       f"starting with a letter, and separate columns with tabs ({TRACE_URL})")
        elif name in seen:
            out.append(f"trace.tsv repeats the column {name!r}; give each column its own name ({TRACE_URL})")
        seen.add(name)
    if len(rows) > MAX_ROWS:
        out.append(f"trace.tsv has {len(rows)} rows; use at most {MAX_ROWS} ({TRACE_URL})")
    known = [(i, n, TRACE[ALIASES.get(n, n)][0]) for i, n in enumerate(head) if ALIASES.get(n, n) in TRACE]
    numbered = [i for i, ln in enumerate(text.split("\n"), 1) if ln.strip() and not ln.lstrip().startswith("#")][1:]
    for line, r in zip(numbered, rows):
        if len(out) >= limit:
            break
        if len(r) != len(head):
            out.append(f"trace.tsv line {line} has {len(r)} field{'s' if len(r) != 1 else ''}; the header has "
                       f"{len(head)}. Use one tab between fields and leave a missing value empty ({TRACE_URL})")
            continue
        for i, name, kind in known:
            if not _cell_ok(kind, r[i]):
                want = {"number": "a number", "integer": "a whole number", "boolean": "true or false",
                        "fidelity": ", ".join(FIDELITIES), "sha256": "64 lowercase hex digits",
                        "time": "Unix seconds or an ISO 8601 time"}.get(kind, f"text of at most {MAX_CELL} characters")
                out.append(f"trace.tsv line {line}, column {name}: {r[i][:40]!r} is not {want}; "
                           f"leave the cell empty if there is no value ({TRACE_URL})")
                break
        else:
            if any(len(x) > MAX_CELL for x in r):
                out.append(f"trace.tsv line {line} has a field longer than {MAX_CELL} characters; shorten it ({TRACE_URL})")
    return out[:limit]


def typed(kind: str, v):
    """A trace cell as the exports store it: numbers as floats, flags as booleans, missing as None."""
    if v is None:
        return None
    if not isinstance(v, str):
        if isinstance(v, float) and not math.isfinite(v):
            return None
        return v
    s = v.strip()
    if s.lower() in MISSING:
        return None
    if kind in ("number", "integer"):
        try:
            x = float(s)
        except ValueError:
            return None
        if not math.isfinite(x):
            return None
        return int(x) if kind == "integer" else x
    if kind == "boolean":
        return True if s.lower() in TRUE else False if s.lower() in FALSE else None
    if kind == "time":
        return _time(s)
    return s


def typed_row(row: dict) -> dict:
    return {k: typed(TRACE[ALIASES.get(k, k)][0], v) if ALIASES.get(k, k) in TRACE else v for k, v in row.items()}


# ---------------------------------------------------------------------- the harness's evaluation log
def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return "" if not math.isfinite(v) else repr(v)
    return str(v).replace("\t", " ").replace("\n", " ")


def append_log(path: Path, row: dict) -> None:
    """One evaluation, appended to the harness's log in LOG_COLUMNS."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a") as f:
        if new:
            f.write("\t".join(LOG_COLUMNS) + "\n")
        f.write("\t".join(_cell(row.get(c)) for c in LOG_COLUMNS) + "\n")


def read_log(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    head, rows = parse_trace(path.read_text())
    return [typed_row(dict(zip(head, r))) for r in rows if len(r) == len(head)]


def _session(rows: list[dict], board: str, since: float) -> list[dict]:
    return [r for r in rows if r.get("board") == board and (r.get("time") or 0) > since]


def session_trace(rows: list[dict], board: str, since: float) -> str:
    """The session's rows as a trace.tsv in LOG_COLUMNS."""
    rs = _session(rows, board, since)
    return "\t".join(LOG_COLUMNS) + "\n" + "".join("\t".join(_cell(r.get(c)) for c in LOG_COLUMNS) + "\n" for r in rs)


def _cgroup_cpus(root: Path = Path("/sys/fs/cgroup")) -> float | None:
    """CPUs a container may use: cgroup v2 cpu.max, else v1 cfs quota; None without a limit."""
    try:
        quota, period = (root / "cpu.max").read_text().split()[:2]
        return None if quota == "max" else int(quota) / int(period)
    except (OSError, ValueError):
        pass
    try:
        quota = int((root / "cpu" / "cpu.cfs_quota_us").read_text())
        return None if quota <= 0 else quota / int((root / "cpu" / "cpu.cfs_period_us").read_text())
    except (OSError, ValueError):
        return None


def cores() -> int:
    try:
        n = len(os.sched_getaffinity(0)) or 1
    except AttributeError:
        n = os.cpu_count() or 1
    limit = _cgroup_cpus()
    return max(1, min(n, math.ceil(limit))) if limit else n


def summarize(rows: list[dict], board: str, since: float, now: float) -> dict:
    """`compute` for a submission on board: what the harness measured in the session, which starts after `since`."""
    c: dict = {"v": VERSION, "tool": "harness.cs", "cores": cores(),
               "platform": f"{sys.platform}-{_platform.machine() or 'unknown'}"[:64],
               "python": _platform.python_version()}
    rs = _session(rows, board, since)
    if not rs:
        return c
    fresh = [r for r in rs if not r.get("cached")]
    wall = round(max(0.0, now - min(r["time"] for r in rs)), 1)
    if wall <= COMPUTE["wall_s"][4]:  # a session longer than the schema allows records no wall time
        c["wall_s"] = wall
    if fresh:
        c["evaluations"], c["eval_s"] = {}, {}
        for r in fresh:
            f = r.get("fidelity") if r.get("fidelity") in FIDELITIES else "official"
            c["evaluations"][f] = c["evaluations"].get(f, 0) + 1
            c["eval_s"][f] = round(c["eval_s"].get(f, 0.0) + (r.get("elapsed_s") or 0.0), 1)
        peaks = [r["peak_rss_mb"] for r in fresh if isinstance(r.get("peak_rss_mb"), (int, float))]
        if peaks:
            c["peak_rss_mb"] = round(max(peaks), 1)
    c["cache_hits"] = len(rs) - len(fresh)
    return c


# ---------------------------------------------------------------------- exports
# name: (type, meaning). Parquet types follow: text -> string, number -> double, integer -> int64, boolean -> bool.
IG, HF, SUB = "Ignition.", "Ignition or Hugging Face, see score_source.", "Declared by the submitter."
SUBMISSIONS = {
    "id": ("text", f"{IG} Submission id."),
    "track": ("text", f"{IG} Track id."),
    "source": ("text", f"{IG} github (pull request), arena (desk) or hf (imported from Hugging Face)."),
    "handle": ("text", f"{IG} A GitHub login the pull request proved, or hf:<name> as typed on Hugging Face."),
    "agent": ("text", f"{SUB} Agent."),
    "model": ("text", f"{SUB} Model."),
    "created": ("text", f"{IG} When it was recorded, ISO 8601 UTC."),
    "status": ("text", f"{HF} accepted or rejected."),
    "check": ("text", f"{IG} verified or infeasible: run by Ignition's verifier. hf: the Hugging Face score, not "
                      "re-run here yet. hf-matched, hf-differs, hf-failed, hf-unstable, hf-unfinished: what the "
                      "re-run here found. rejected: the verifier refused it."),
    "score_source": ("text", f"{IG} Who computed status, score, objective, max_violation and robust: Ignition or "
                             "Hugging Face."),
    "score": ("number", f"{HF} Score on the track. S3: hypervolume of the submission's own points."),
    "objective": ("number", f"{HF} The track's objective; single-boundary tracks only."),
    "max_violation": ("number", f"{HF} Largest normalised constraint violation of any boundary."),
    "robust": ("boolean", f"{HF} Every normalised violation within the track's robust margin."),
    "record": ("boolean", f"{IG} Set a record when it landed."),
    "credit": ("number", f"{IG} How far it moved the record, or the area it added to the S3 front."),
    "parent": ("text", f"{SUB} Submission it builds on."),
    "boundaries": ("integer", f"{IG} Boundaries in the payload."),
    "feasible_boundaries": ("integer", f"{IG} Feasible boundaries, for sets Ignition verified."),
    "payload_sha256": ("text", f"{IG} SHA-256 of the canonical payload; empty when no payload is stored."),
    "results_sha256": ("text", f"{IG} SHA-256 of the verifier's results."),
    "verifier": ("text", f"{IG} Verifier versions, such as constellaration 0.2.6, vmecpp 0.4.11."),
    "verify_s": ("number", f"{IG} Evaluation time of the verifier's first run, summed over boundaries, seconds."),
    "second_run_match": ("boolean", f"{IG} The second run gave identical results."),
    "verify_peak_rss_mb": ("number", f"{IG} Peak memory of the verifier's evaluations, MB."),
    **{f"compute_{k}": (COMPUTE[k][0] if COMPUTE[k][0] in ("text", "integer", "number") else "integer",
                        f"{SUB} compute.{k}: {COMPUTE[k][3]}")
       for k in ("wall_s", "cores", "peak_rss_mb", "cache_hits", "gpus", "tokens_in", "tokens_out", "cost_usd",
                 "platform", "python", "tool")},
    **{f"evaluations_{f}": ("integer", f"{SUB} compute.evaluations.{f}.") for f in FIDELITIES},
    **{f"eval_s_{f}": ("number", f"{SUB} compute.eval_s.{f}, seconds.") for f in FIDELITIES},
    "trace_rows": ("integer", f"{IG} Rows in trace.tsv."),
    "code_files": ("integer", f"{IG} Files under code/."),
    "method_chars": ("integer", f"{IG} Characters in METHOD.md."),
    "description": ("text", f"{SUB} One-line description."),
    "commit": ("text", f"{IG} Commit in the records repository that holds the verdict."),
    "pull_request": ("integer", f"{IG} Pull request number, for pull requests."),
    "dir": ("text", f"{IG} Folder of the record in the records repository."),
    "url": ("text", f"{IG} Page of the submission."),
    **{f"metric_{m}": ("number", f"{IG} {m} from the verifier's results, single-boundary tracks.") for m in METRICS},
}
EVALUATIONS = {
    "submission": ("text", "Submission id the trace belongs to."),
    "track": ("text", "Track id."),
    "row": ("integer", "Row number in the trace, from 1."),
    **{k: (("number" if v[0] == "time" else "text" if v[0] in ("fidelity", "sha256") else v[0]),
           f"Declared by the submitter. {v[2]}") for k, v in TRACE.items() if k != "board"},
    "submitted": ("boolean", "Ignition: payload_sha256 equals the hash Ignition computed for the submitted payload. "
                             "Empty when the row has no hash."),
    "matches_verdict": ("boolean", "Ignition: for a submitted row at official fidelity, whether its score equals the "
                                   "verified score to 1e-9, relative."),
    "extra": ("text", "Declared by the submitter. The trace's other columns, as a JSON object of text."),
}
PARQUET = {"text": "string", "number": "float64", "integer": "int64", "boolean": "bool_"}


def _as(kind: str, v):
    if v is None or v == "":
        return None
    if kind == "integer":
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
    if kind == "number":
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
    if kind == "boolean":
        return bool(v)
    return str(v)


def submission_row(s: dict, base: str, trace_rows: int | None, code_files: int, check: str) -> dict:
    from .boards import BOARDS

    """One row of the per-track submissions table, from a full submission record (as /api/submissions returns)."""
    c = s.get("compute") or {}
    rc = s.get("receipt") or {}
    res = s.get("results") if isinstance(s.get("results"), list) else []
    repo = s.get("repo") or {}
    row = {
        "id": s["id"], "track": s["board"], "source": s.get("source"), "handle": s.get("handle"),
        "agent": s.get("agent") or None, "model": s.get("model") or None,
        "created": datetime.fromtimestamp(s["created"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if s.get("created") else None,
        "status": s.get("status"), "check": check,
        "score_source": "Hugging Face" if check.startswith("hf") and check != "hf-matched" else "Ignition",
        "score": s.get("score"), "objective": None if BOARDS[s["board"]].multi else s.get("objective"),
        "max_violation": s.get("feasibility"), "robust": bool(s.get("robust")), "record": bool(s.get("record")),
        "credit": s.get("credit"), "parent": s.get("parent"), "boundaries": s.get("n_boundaries"),
        "feasible_boundaries": sum(1 for r in res if r.get("feasible")) if len(res) > 1 else None,
        "payload_sha256": _sha(rc.get("payload_sha256") or s.get("payload_hash")),
        "results_sha256": _sha(rc.get("results_sha256")),
        "verifier": ", ".join(f"{k} {v}" for k, v in (rc.get("verifier") or s.get("versions") or {}).items()) or None,
        "verify_s": s.get("verify_s"),
        "second_run_match": (rc.get("second_run") or {}).get("match") if rc.get("second_run") else None,
        "verify_peak_rss_mb": rc.get("peak_rss_mb"),
        "trace_rows": trace_rows, "code_files": code_files, "method_chars": len(s.get("method") or "") or None,
        "description": s.get("description") or None, "commit": s.get("commit_sha") or (repo.get("commit") or {}).get("sha"),
        "pull_request": repo.get("pull_request"), "dir": repo.get("dir"), "url": f"{base}/s/{s['id']}",
    }
    for k in ("wall_s", "cores", "peak_rss_mb", "cache_hits", "gpus", "tokens_in", "tokens_out", "cost_usd",
              "platform", "python", "tool"):
        row[f"compute_{k}"] = c.get(k)
    for f in FIDELITIES:
        row[f"evaluations_{f}"] = (c.get("evaluations") or {}).get(f)
        row[f"eval_s_{f}"] = (c.get("eval_s") or {}).get(f)
    m = res[0].get("metrics") if len(res) == 1 and isinstance(res[0], dict) else None
    for name in METRICS:
        row[f"metric_{name}"] = (m or {}).get(name)
    return {k: _as(SUBMISSIONS[k][0], row.get(k)) for k in SUBMISSIONS}


def _sha(v) -> str | None:
    return v if isinstance(v, str) and SHA.fullmatch(v) else None


def evaluation_rows(sid: str, track: str, text: str, payload_sha256: str | None = None,
                    verified_score: float | None = None) -> list[dict]:
    """Every row of one trace, typed: recognised columns (and their aliases) as columns, the rest in `extra`."""
    head, rows = parse_trace(text)
    fixed = ("submission", "track", "row", "submitted", "matches_verdict", "extra")
    out = []
    for i, r in enumerate(rows, 1):
        if len(r) != len(head):
            continue
        cells = dict(zip(head, r))
        known = {}
        for k, v in cells.items():
            name = ALIASES.get(k, k)
            if name in TRACE and (name == k or name not in cells):
                known[name] = typed(TRACE[name][0], v)
        extra = {k: v for k, v in cells.items() if ALIASES.get(k, k) not in TRACE or (k in ALIASES and ALIASES[k] in cells)}
        row = {k: _as(EVALUATIONS[k][0], known.get(k)) for k in EVALUATIONS if k not in fixed}
        h = row.get("payload_sha256")
        sub = None if not h or not payload_sha256 else h == payload_sha256
        sc, official = row.get("score"), row.get("fidelity") in (None, "official")
        match = (abs(sc - verified_score) <= 1e-9 * max(1.0, abs(verified_score))
                 if sub and official and sc is not None and verified_score is not None else None)
        row.update(submission=sid, track=track, row=i, extra=json.dumps(extra) if extra else None, submitted=sub,
                   matches_verdict=match)
        out.append({k: row.get(k) for k in EVALUATIONS})
    return out


FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _inert(v: str) -> str:
    """A text cell a spreadsheet will not run as a formula (OWASP, CSV injection): numbers stay as they are."""
    if not v.startswith(FORMULA):
        return v
    try:
        float(v)
        return v
    except ValueError:
        return "'" + v


def to_csv(spec: dict, rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(list(spec))

    def cell(c, v):
        if v is None:
            return ""
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, float):
            return repr(v)
        return _inert(v) if spec[c][0] == "text" and isinstance(v, str) else v

    for r in rows:
        w.writerow([cell(c, r.get(c)) for c in spec])
    return buf.getvalue()


def trace_csv(text: str) -> str:
    """One trace as CSV, every column as written."""
    head, rows = parse_trace(text)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    if head:
        w.writerow([_inert(x) for x in head])
    w.writerows([[_inert(x) for x in r] for r in rows])
    return buf.getvalue()


def to_parquet(spec: dict, rows: list[dict]) -> bytes:
    import pyarrow as pa
    import pyarrow.parquet as pq

    schema = pa.schema([pa.field(k, getattr(pa, PARQUET[v[0]])(), metadata={"description": v[1]})
                        for k, v in spec.items()])
    table = pa.Table.from_pylist(rows, schema=schema)
    buf = io.BytesIO()
    # Fixed metadata so the same records always give the same bytes.
    pq.write_table(table, buf, compression="zstd", write_statistics=False, store_schema=True)
    return buf.getvalue()


def schema() -> dict:
    """The format and the export columns, for the /data page and the dataset card."""
    return {
        "version": VERSION,
        "fidelities": list(FIDELITIES),
        "compute": [{"name": k, "type": v[0], "unit": v[1], "by": v[2], "meaning": v[3]} for k, v in COMPUTE.items()],
        "trace": [{"name": k, "type": v[0], "unit": v[1], "meaning": v[2]} for k, v in TRACE.items()
                  if k not in METRICS] + [{"name": "aspect_ratio, max_elongation, qi, ...", "type": "number", "unit": "",
                                           "meaning": "A metric, under the name the verifier gives it."}],
        "aliases": ALIASES,
        "trace_rules": {"max_columns": MAX_COLUMNS, "max_rows": MAX_ROWS, "max_cell": MAX_CELL},
        "submissions": [{"name": k, "type": v[0], "meaning": v[1]} for k, v in SUBMISSIONS.items()],
        "evaluations": [{"name": k, "type": v[0], "meaning": v[1]} for k, v in EVALUATIONS.items()],
        "metrics": list(METRICS),
    }
