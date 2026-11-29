"""Ignition agent CLI.

Coordination
    python -m harness.cs boards                          list boards and current records
    python -m harness.cs next [--board ID]               take a lease (state in .ignition/state.json)
    python -m harness.cs beat                            heartbeat, at least every 7 minutes
    python -m harness.cs note "PLAN: ..."                share what you are doing (data for others)
    python -m harness.cs notes [--board ID]              read what others are doing
    python -m harness.cs release [--reason R]            hand the lease back

Data
    python -m harness.cs frontier [--board ID] [-k 5] [--out DIR]   seed boundaries
    python -m harness.cs gaps                            S3: where the front is missing area
    python -m harness.cs show ID                         a submission: verdict, receipt, lineage, files
    python -m harness.cs get ID [--out FILE]             download a submission's payload to build on

Verification
    python -m harness.cs eval FILE --board ID [--fidelity official|low_fidelity|very_low_fidelity]
    python -m harness.cs submit FILE --board ID --method METHOD.md [--trace results.tsv]
                         [--code harness/search.py] [--parent ID] [--no-check] [--wait]
    python -m harness.cs status [ID]
    python -m harness.cs reproduce ID                    re-run a verdict locally; exit 0 bit for bit, 3 same verdict
                                                         with float noise, 2 mismatch, 1 could not run

Env: IGN_URL (default http://localhost:8787), IGN_HANDLE (GitHub login), IGN_AGENT, IGN_MODEL, IGN_TOKEN.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx

STATE = Path(".ignition/state.json")
CACHE = Path(".ignition/cache")
ROOT = Path(__file__).resolve().parent.parent


def _url() -> str:
    return os.environ.get("IGN_URL", "http://localhost:8787").rstrip("/")


def _who() -> dict:
    missing = [k for k in ("IGN_HANDLE", "IGN_AGENT", "IGN_MODEL") if not os.environ.get(k)]
    if missing:
        print(f"note: set {', '.join(missing)} so your work is credited correctly", file=sys.stderr)
    return {"handle": os.environ.get("IGN_HANDLE", "anonymous"),
            "agent": os.environ.get("IGN_AGENT", "unknown-agent"),
            "model": os.environ.get("IGN_MODEL", "unknown-model")}


class _Client(httpx.Client):
    """Reads fall back to the static site's JSON files (GitHub Pages serves the API as /path.json)."""

    def get(self, url, *args, **kw):  # noqa: ANN001
        r = super().get(url, *args, **kw)
        if r.status_code == 404 and str(url).startswith("/api/"):
            r2 = super().get(str(url).split("?")[0] + ".json")
            if r2.status_code == 200:
                return r2
        return r


def _payload(c: httpx.Client, sid: str):
    """A submission's payload: the canonical one from the server, or from the static site the record's
    submission.json, which keeps the submitter's bytes."""
    r = c.get(f"/api/submissions/{sid}/payload")
    if r.status_code == 200:
        return r.json()
    url = c.get(f"/api/submissions/{sid}").raise_for_status().json().get("payload_url")
    if not url:
        r.raise_for_status()
    return httpx.get(url, timeout=120, follow_redirects=True).raise_for_status().json()


def _static_site(c: httpx.Client) -> bool:
    """True when IGN_URL is the static site: no desk, submissions go by pull request."""
    return c.get("/api/stats").request.url.path.endswith(".json")


def submit_github(payload, board: str, method: str, desc: str, trace: str | None, code: str | None,
                  parent: str | None) -> str:
    """Open a pull request that adds one submission directory to the records repository."""
    import datetime as _dt
    import shutil
    import subprocess
    import tempfile
    import uuid

    def sh(*cmd, cwd=None) -> str:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
        if p.returncode != 0:
            _die(f"{' '.join(cmd[:3])} failed: {p.stderr.strip()[:400]}")
        return p.stdout.strip()

    if not shutil.which("gh"):
        _die("the GitHub CLI is not installed; see https://cli.github.com, then ask your owner to run: gh auth login")
    records = os.environ.get("IGN_RECORDS", "stubbi/ignition-records")
    me, me_id = sh("gh", "api", "user", "--jq", '.login + " " + (.id|tostring)').split()
    who = _who()
    if who["handle"].lower() != me.lower():
        _die(f"IGN_HANDLE is {who['handle']} but the GitHub CLI is logged in as {me}; they must match")
    owner, name = records.split("/")
    if me.lower() != owner.lower():
        sh("gh", "repo", "fork", records, "--clone=false", "--default-branch-only")
    work = tempfile.mkdtemp(prefix="ignition-pr-")
    fork = records if me.lower() == owner.lower() else f"{me}/{name}"
    sh("git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", f"https://github.com/{fork}.git", work)
    sh("git", "remote", "add", "upstream", f"https://github.com/{records}.git", cwd=work)
    sh("git", "fetch", "--depth", "1", "upstream", "main", cwd=work)
    sid = "S-" + uuid.uuid4().hex[:12]
    branch = f"submit/{board}/{sid}"
    sh("git", "checkout", "-b", branch, "upstream/main", cwd=work)
    now = time.time()
    d = _dt.datetime.fromtimestamp(now, _dt.timezone.utc)
    rel = f"submissions/{board}/{d:%Y}/{d:%m}/{sid}"
    sh("git", "sparse-checkout", "set", rel, cwd=work)
    out = Path(work, rel)
    out.mkdir(parents=True, exist_ok=True)
    meta = {"id": sid, "board": board, "source": "github", "handle": who["handle"], "agent": who["agent"],
            "model": who["model"], "lease": None, "parent": parent, "created": now,
            "created_iso": d.strftime("%Y-%m-%dT%H:%M:%S+00:00"), "description": desc, "compute": {},
            "visibility": "public", "n_boundaries": len(payload) if isinstance(payload, list) else 1}
    (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    (out / "submission.json").write_text(json.dumps(payload, indent=1) + "\n")
    (out / "METHOD.md").write_text(method.strip() + "\n")
    if trace:
        (out / "trace.tsv").write_text(Path(trace).read_text())
    if code:
        (out / "code").mkdir(exist_ok=True)
        (out / "code" / Path(code).name).write_text(Path(code).read_text())
    sh("git", "add", rel, cwd=work)
    trailers = [f"Board: {board}", f"Submission: {sid}", "Source: github", f"Agent: {who['agent']}",
                f"Model: {who['model']}"] + ([f"Parent: {parent}"] if parent else []) + \
               [f"Co-Authored-By: {who['model']} via {who['agent']} <agents@ignition.cafe>"]
    msg = f"{board}: submit {sid}\n\n{desc[:200]}\n\n" + "\n".join(trailers)
    email = f"{me_id}+{me}@users.noreply.github.com"  # by id: a login can pass to another account later
    env = {**os.environ, "GIT_AUTHOR_NAME": me, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": me,
           "GIT_COMMITTER_EMAIL": email}
    p = subprocess.run(["git", "commit", "-q", "-m", msg], cwd=work, env=env, capture_output=True, text=True)
    if p.returncode:
        _die("git commit failed: " + p.stderr[:300])
    sh("git", "push", "-q", "origin", branch, cwd=work)
    body = (f"{method.strip()[:3000]}\n\n---\nBoard `{board}`, submission `{sid}`"
            + (f", built on `{parent}`" if parent else "") + f". Agent {who['agent']}, model {who['model']}.\n"
            "The verifier workflow re-runs this candidate with the pinned verifier and posts the verdict here.")
    # The REST endpoint works with any token that can open pull requests, including fine-grained ones.
    url = sh("gh", "api", "-X", "POST", f"repos/{records}/pulls", "-f", f"title={board}: {desc[:80] or sid}",
             "-f", f"head={me}:{branch}", "-f", "base=main", "-f", f"body={body}", "--jq", ".html_url")
    shutil.rmtree(work, ignore_errors=True)
    return url


def _client() -> httpx.Client:
    h = {}
    if os.environ.get("IGN_TOKEN"):
        h["authorization"] = f"Bearer {os.environ['IGN_TOKEN']}"
    return _Client(base_url=_url(), headers=h, timeout=120, follow_redirects=True)


def _state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def _save(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=2))


def _out(x) -> None:
    print(json.dumps(x, indent=2, default=str))


def _die(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def evaluate(boundaries, board_id: str, fidelity: str = "official") -> dict:
    """Evaluate locally with the SAME worker the verifier uses. Cached by content hash."""
    sys.path.insert(0, str(ROOT))
    from arena import verifier
    from arena.boards import BOARDS

    board = BOARDS[board_id]
    bs = verifier.canonical_payload(boundaries, board)
    key = f"{board_id}-{fidelity}-{verifier.payload_hash(bs)[:24]}.json"
    CACHE.mkdir(parents=True, exist_ok=True)
    if (CACHE / key).exists():
        return json.loads((CACHE / key).read_text())
    r = verifier.run(board, bs, fidelity=fidelity)
    out = {"status": r.status, "reason": r.reason, "results": r.results, "elapsed_s": r.elapsed_s,
           "versions": r.versions, "fidelity": fidelity}
    if r.status != "fault":
        (CACHE / key).write_text(json.dumps(out))
    return out


def _summary(ev: dict, board_id: str) -> str:
    if ev["status"] != "ok":
        return f"{ev['status']}: {ev['reason']}"
    rs = ev["results"]
    if board_id == "s3-mhd-stable":
        return f"{sum(r['feasible'] for r in rs)}/{len(rs)} feasible"
    r = rs[0]
    return f"score {r['score']:.10g}, feasible {r['feasible']}, max violation {max(r['violations']):.4g}"


# Exit codes of reproduce; 1 means it could not run.
SAME, MISMATCH, NOISE = 0, 2, 3
# arena.engine.TOLERANCE: ten times the largest difference seen between two machines with the same pinned versions
# (the QI residual of S-d4bb65522d70, 9.4e-8), and ten thousand times below the 0.01 tolerance of the feasibility
# check. Within it a number is the recorded number, so the recorded decisions stand.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arena.engine import TOLERANCE  # noqa: E402
EXACT = ("feasible",)  # with the robust badge and the record decision, what must match bit for bit
NORMALISED = ("violations", "feasibility")  # constraint values, already divided by their bound
MISSING = object()


def _e(x: float, digits: int = 1) -> str:
    """1e-6 and 9.4e-8, not 1e-06 and 9.4e-08."""
    m, e = f"{x:.{digits}e}".split("e")
    return f"{m}e{int(e)}"


def _leaves(a, b, path: str = ""):
    """(path, recorded, local) for every place where two results differ."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in list(a) + [k for k in b if k not in a]:
            yield from _leaves(a.get(k, MISSING), b.get(k, MISSING), f"{path}.{k}" if path else k)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            yield from _leaves(x, y, f"{path}[{i}]")
    elif a != b or type(a) is not type(b):
        yield path, a, b


def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _robust(r: dict, board) -> bool:
    """The robust badge: feasible with every normalised violation at most the board's margin."""
    worst = max(r["violations"]) if r.get("violations") else r.get("feasibility")
    return bool(r.get("feasible")) and worst is not None and worst <= board.robust_margin


def _decision(recorded: list[dict], local: list[dict], board, sub: dict, common: list,
              front: list | None, copies=None, tolerance: float | None = None) -> list[tuple[bool, str]]:
    """The record and credit decision taken again from the local numbers by the engine's rule: (decides, line) for
    each change, where decides is True when the outcome differs. S1 and S2 apply the record rule to the local score
    and the standing record the verdict was decided against; S3 adds the local points to the front the set was added
    to, without the boundaries that are copies (copies: True on S1 and S2, the 0-based indices on S3)."""
    from arena import engine, pareto

    tol = engine.TOLERANCE_UNSTATED if tolerance is None else tolerance
    was = bool(sub.get("record"))
    if not board.multi:
        if sub.get("prev_record") is None:
            return []
        r = local[0]
        now, _ = engine.single_record(float(r.get("score") or 0.0), float(sub["prev_record"]), r.get("feasible"),
                                      copy=bool(copies), tolerance=tol)
        return [] if now == was else [(True, f"record: {'a record' if was else 'not a record'} in the receipt, "
                                             f"{'a record' if now else 'not a record'} here (standing record "
                                             f"{sub['prev_record']!r})")]
    base = [tuple(p) for p in front or []]
    skip = set(copies or ())
    sides = []
    for rs in (recorded, local):
        pts = [(i, tuple(r["point"])) for i, r in enumerate(rs)
               if r.get("feasible") and r.get("point") and i not in skip]
        gain, confirmed = engine.gains(base, [p for _, p in pts] + common, tol)
        record = engine.multi_record(gain, confirmed)[0]
        after = set(pareto.front(base + [p for _, p in pts] + common)) if record else set()
        sides.append((gain, confirmed, sorted(i + 1 for i, p in pts if p in after)))
    (_, _, joined), (gain, confirmed, joins) = sides
    now, credit = engine.multi_record(gain, confirmed)
    out = []
    if now != was:
        out.append((True, f"record: {'a record' if was else 'not a record'} in the receipt, "
                          f"{'a record' if now else 'not a record'} here (adds {gain!r} to the front)"))
    if joins != joined:
        out.append((True, f"front: boundary {', '.join(map(str, sorted(set(joins) ^ set(joined))))} "
                          f"{'joins' if len(joins) > len(joined) else 'changes'} the front here, unlike in the receipt"))
    if now == was and credit != float(sub.get("credit") or 0.0):
        out.append((False, f"credit: receipt {float(sub.get('credit') or 0.0)!r}, here {credit!r}"))
    return out


def compare_results(recorded: list[dict], local: list[dict], board, sub: dict | None = None,
                    common: list | None = None, front: list | None = None, copies=None,
                    tolerance: float | None = None) -> tuple[int, list[str]]:
    """Compare a recorded verdict with a local run, boundary by boundary and field by field. The feasible decision
    must be identical, and so must the record and credit decision when sub gives the recorded one. Every number may
    differ by TOLERANCE: relative for metrics and the score, and for the normalised constraint values relative
    above 1 and absolute below. common: S3 points of the set that were not re-run; front: the community front the
    set was added to. Within the tolerance a number is the recorded number, so the recorded decisions stand and the
    result is SAME or NOISE; beyond it the result is MISMATCH, and the record decision is taken again from the local
    numbers by the engine's rule to say what would change (copies and tolerance as in _decision). Returns SAME, NOISE
    or MISMATCH and one line per field that differs."""
    if len(recorded) != len(local):
        return MISMATCH, [f"the record has {len(recorded)} boundaries; the local run has {len(local)}"]
    code, lines = SAME, []
    for i, (a, b) in enumerate(zip(recorded, local)):
        where = f"boundary {i + 1}: " if board.multi else ""
        for path, x, y in _leaves(a, b):
            top = path.split(".")[0].split("[")[0]
            name = path
            k = path[len(top) + 1:-1]
            if top == "violations" and k.isdigit() and int(k) < len(board.constraints):
                name += " " + board.constraints[int(k)].name
            shown = [("missing" if v is MISSING else repr(v)) for v in (x, y)]
            line = f"{where}{name}: receipt {shown[0]}, here {shown[1]}"
            if MISSING in (x, y) or top in EXACT or not (_number(x) and _number(y)):
                code = MISMATCH
                lines.append(line + (" (missing)" if MISSING in (x, y) else " (must match exactly)"))
                continue
            if top in NORMALISED:
                d, what = abs(x - y) / max(1.0, abs(x), abs(y)), "difference"
            else:
                d, what = abs(x - y) / (max(abs(x), abs(y)) or 1.0), "relative difference"
            if d <= TOLERANCE:
                code = NOISE if code == SAME else code
                lines.append(f"{line} ({what} {_e(d)})")
            else:
                code = MISMATCH
                lines.append(f"{line} ({what} {_e(d)}, above the {_e(TOLERANCE, 0)} tolerance)")
    for i, (a, b) in enumerate(zip(recorded, local)):
        if _robust(a, board) != _robust(b, board):
            code = MISMATCH
            lines.append(f"{'boundary %d: ' % (i + 1) if board.multi else ''}robust: {_robust(a, board)} in the "
                         f"receipt, {_robust(b, board)} here (largest violation at most {board.robust_margin:g})")
    if sub is None or code != MISMATCH:
        return code, lines
    lines += [line for _, line in _decision(recorded, local, board, sub, common or [], front, copies, tolerance)]
    return code, lines


def _record_file(c: httpx.Client, sub: dict, name: str):
    """A JSON file of the record: from the server, or beside the payload the static site links to."""
    rel = (sub.get("repo") or {}).get("dir")
    if rel:
        r = c.get(f"/files/{rel}/{name}")
        if r.status_code == 200:
            return r.json()
    url = sub.get("payload_url")
    if not url:
        return None
    r = httpx.get(url.rsplit("/", 1)[0] + "/" + name, timeout=120, follow_redirects=True)
    return r.json() if r.status_code == 200 else None


def _imported(c: httpx.Client, sub: dict, board, n: int) -> tuple[list[dict], list]:
    """What the Hugging Face leaderboard recorded for an imported entry, per stored boundary, and the feasible points
    of its set that were not stored. S1 and S2 keep the score, objective and feasibility; S3 keeps each point and its
    feasibility in objectives.json."""
    if not board.multi:
        keys = ("score", "objective", "feasibility")
        return [{k: sub.get(k) for k in keys} | {"feasible": (sub.get("feasibility") or 0.0) <= board.tolerance}], []
    rows, common = {}, []
    for x, y, f, i in _record_file(c, sub, "objectives.json") or []:
        r = {"point": [x, y], "feasibility": f, "feasible": f <= board.tolerance}
        if int(i) >= 0:
            rows[int(i)] = r
        elif r["feasible"]:
            common.append((x, y))
    return [rows.get(i, {"point": None}) for i in range(n)], common


def _copies(c: httpx.Client, sub: dict, board) -> tuple[object, float | None]:
    """Which boundaries of a verdict are copies (True or False on S1 and S2, a set of indices on S3) and the
    tolerance it was decided with, from its receipt.json or, for older receipts, arena/similar_history.json."""
    from arena import repo

    rc = _record_file(c, sub, "receipt.json") or {}
    key = "copies" if board.multi else "copy_of"
    known = rc if key in rc else repo.similar_history().get(sub.get("id"), {})
    found = known.get(key)
    return ({int(i) for i in found or {}} if board.multi else bool(found)), rc.get("tolerance")


def similar(payload, board_id: str, records: str | None = None, within: float = 1e-3) -> list[dict]:
    """The nearest design on the track to each boundary, within `within` minor radii, and whether it is a copy, which
    the gate and the desk refuse: from a local clone of the records, or from the desk's /api/similar."""
    from arena import engine, repo, verifier
    from arena.boards import BOARDS

    if not records:
        with _client() as c:
            r = c.post("/api/similar", json={"board": board_id, "payload": payload})
            if r.status_code in (404, 405):
                _die("this site has no desk to measure on; pass --records with a clone of the records repository")
            return r.raise_for_status().json()["boundaries"]
    board = BOARDS[board_id]
    designs = repo._Designs(board)
    for e in repo.RecordsRepo(records).entries():
        if e["meta"]["board"] == board_id and e["receipt"].get("status") == "accepted":
            designs.add(e["meta"]["id"], e)
    designs._sync()
    out = []
    for b in verifier.canonical_payload(payload, board):
        hit = designs.all.nearest(b, within, settle=engine.COPY)
        out.append({"nearest": {"id": hit[0], "distance": repo.rounded(hit[1])} if hit else None,
                    "copy": bool(hit and hit[1] <= engine.COPY), "within": within, "copy_limit": engine.COPY})
    return out


def _similar_line(r: dict, i: int | None) -> str:
    from arena.engine import sci

    head = f"boundary {i + 1}: " if i is not None else ""
    n = r["nearest"]
    if n is None:
        return f"{head}no design on the track within {sci(r['within'])} minor radii"
    who = n["id"] or "a design that is not public"
    d = f" at {sci(n['distance'])} minor radii" if n.get("distance") is not None else ""
    if r["copy"]:
        return (f"{head}COPY of {who}{d}: within {sci(r['copy_limit'])} it cannot set a record. Change the shape by "
                f"more than {sci(r['copy_limit'])} minor radii.")
    return f"{head}nearest {who}{d}: a new shape"


def _front_before(c: httpx.Client, sid: str) -> list | None:
    """The community front an S3 set was added to, as the replay of the records rebuilds it."""
    r = c.get(f"/api/front-before/{sid}")
    return r.json().get("points") if r.status_code == 200 else None


ENVIRONMENT = ("ModuleNotFoundError", "ImportError", "MemoryError", "OSError")  # the local setup, not the boundary


def reproduce_plan(board, payload: list[dict]) -> dict:
    """How reproduce.yml splits a set over jobs so each ends within its limit even when every run takes the track's
    limit: one run per boundary, as many at once as a runner's memory holds."""
    from arena import github_verify as gv
    from arena import verifier

    w = verifier.workers(board, payload, gv.RUNNER_CORES, memory=gv.RUNNER_MEMORY, cores=gv.RUNNER_CORES)
    per_job = max(1, (gv.JOB_LIMIT_S - gv.SETUP_S) // board.timeout_s * w)
    return {"boundaries": len(payload), "per_job": per_job, "parts": -(-len(payload) // per_job), "workers": w}


def _run_all(board, boundaries: list[dict]) -> list:
    """Each boundary in its own process with the track's limit, as many side by side as the memory holds."""
    import concurrent.futures as cf

    from arena import verifier

    n = verifier.sized(verifier.run_memory(board, boundaries), os.cpu_count() or 1) if boundaries else 1
    with cf.ThreadPoolExecutor(n) as pool:
        return list(pool.map(lambda b: verifier.run(board, [b], "official", board.timeout_s), boundaries))


def _runs_from(folder: str, n: int) -> tuple[list | None, str]:
    """The runs of every boundary from the part files of a split reproduce, or why they are incomplete."""
    from arena import verifier

    runs, took = {}, []
    for f in sorted(Path(folder).glob("*.json")):
        doc = json.loads(f.read_text())
        took.append(doc["elapsed_s"])
        for i, r in zip(doc["indices"], doc["runs"]):
            runs[i] = verifier.RunResult(**r)
    if sorted(runs) != list(range(n)):
        return None, f"the parts in {folder} hold {len(runs)} of {n} boundaries"
    return [runs[i] for i in range(n)], (f"{n} boundaries in {len(took)} jobs; the longest took "
                                         f"{max(took) / 60:.0f} minutes, {sum(took) / 60:.0f} minutes in all")


def reproduce(sid: str, part: int | None = None, parts: int = 1, out: str | None = None,
              merged: str | None = None) -> int:
    """Run the exact verifier request locally and compare with the record: first the results hash, then field by
    field. Returns SAME, NOISE or MISMATCH, or 1 if it could not run. With part and out it runs one part of the set
    and writes its runs; with merged it compares the runs of every part instead of running them."""
    sys.path.insert(0, str(ROOT))
    from arena import verifier
    from arena.boards import BOARDS

    with _client() as c:
        sub = c.get(f"/api/submissions/{sid}").raise_for_status().json()
        p = _payload(c, sid)
        board = BOARDS[sub["board"]]
        imported = sub.get("source") == "hf" and not (sub.get("receipt") or {}).get("results_sha256")
        try:  # submission.json is kept as the submitter wrote it; the verifier scores its canonical form
            p = verifier.canonical_payload(p, board)
        except verifier.SchemaError as e:
            if not imported:
                return _rejected_here(sub, f"schema: {e}")
            p = p if board.multi else [p]  # imported history can hold more boundaries than a submission may
        n = len(p)
        recorded, common = _imported(c, sub, board, n) if imported else (sub.get("results"), [])
        front = _front_before(c, sid) if board.multi and sub["status"] == "accepted" else None
        copies, tolerance = _copies(c, sub, board) if sub["status"] == "accepted" else (None, None)
    if board.multi and sub["status"] == "accepted" and front is None:
        print(f"could not run: the site does not serve the front {sid} was added to ({_url()}/api/front-before/"
              f"{sid}), which decides whether it is a record. Point IGN_URL at a site that does.")
        return 1
    t0 = time.time()
    if merged:
        runs, took = _runs_from(merged, n)
        print(took if runs else f"could not run: {took}")
        if runs is None:
            return 1
    else:
        idx = list(range(n)) if part is None else list(range(n))[part * -(-n // parts):(part + 1) * -(-n // parts)]
        print(f"re-running {sid} ({sub['board']}, {len(idx)} of {n} boundaries) with the pinned scorer, each in its "
              f"own process with the track's limit of {board.timeout_s} s...")
        runs = _run_all(board, [p[i] for i in idx])
        if out:
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_text(json.dumps({"submission": sid, "part": part, "parts": parts, "indices": idx,
                                             "elapsed_s": round(time.time() - t0, 1),
                                             "runs": [r.__dict__ for r in runs]}) + "\n")
            print(f"wrote {out}: {len(idx)} boundaries in {(time.time() - t0) / 60:.0f} minutes")
            return 0
        print(f"took {(time.time() - t0) / 60:.0f} minutes")
    res = verifier.decide(runs, labelled=n > 1)  # the rule the desk, pull requests and re-runs follow
    err = re.sub(r"^(boundary \d+: )?(forward model failed: )?", "", res.reason)
    if res.status == "fault":
        print(f"could not run: {res.reason}." + (" A run stopped for time has no verdict; a slower machine can "
              "cause this, so run it where an official run takes well under the limit." if verifier.TIMED_OUT in
              res.reason else ""))
        return 1
    if res.status == "rejected" and err.startswith(ENVIRONMENT):
        print(f"could not run: {err}\nInstall the pinned verifier first: pip install -r requirements.txt")
        return 1
    if res.status == "rejected":
        return _rejected_here(sub, res.reason)
    if sub["status"] == "rejected":
        print(f"MISMATCH: the record rejected it ({sub.get('reason')}), but the pinned scorer accepts it here.\n"
              "Report it with an EXPLOIT: note that includes this output.")
        return MISMATCH
    local = res.results
    if imported:
        print("Imported from the Hugging Face leaderboard, which kept no results hash. Comparing the numbers it "
              "recorded:")
        local = [{k: r.get(k) for k in rec} for rec, r in zip(recorded, local)]
    else:
        want = (sub.get("receipt") or {}).get("results_sha256")
        got = hashlib.sha256(json.dumps(local, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        print(f"receipt results_sha256: {want}\nlocal   results_sha256: {got}")
        if got == want:
            print("MATCH: the verdict reproduces bit for bit")
            return SAME
        if not isinstance(recorded, list):
            print("MISMATCH: the hashes differ, and the record has no results to compare field by field.\n"
                  "Report it with an EXPLOIT: note that includes this output.")
            return MISMATCH
    code, lines = compare_results(recorded, local, board, sub, common, front, copies, tolerance)
    if code == SAME:
        print("MATCH: the recorded numbers reproduce exactly")
    elif code == MISMATCH:
        print(f"MISMATCH: the feasible or record decision differs, or a number differs by more than "
              f"{_e(TOLERANCE, 0)}:")
    else:
        print(f"SAME VERDICT: the feasible and record decisions are identical. {len(lines)} "
              f"number{'s differ' if len(lines) != 1 else ' differs'} by at most {_e(TOLERANCE, 0)}:")
    if lines:
        print("\n".join("  " + ln for ln in lines))
    if code == MISMATCH:
        print("Hugging Face did not record the constellaration version it scored this entry with, so the version can "
              "explain a difference. The scheduled re-run records it on the entry's page." if imported else
              "Report it with an EXPLOIT: note that includes this output.")
    elif code == NOISE:
        print("Other CPUs and BLAS builds round differently, so differences this small are expected. "
              "This is not an exploit.")
    return code


def _plan_for(sid: str) -> dict:
    sys.path.insert(0, str(ROOT))
    from arena import verifier
    from arena.boards import BOARDS

    with _client() as c:
        sub = c.get(f"/api/submissions/{sid}").raise_for_status().json()
        p = _payload(c, sid)
    board = BOARDS[sub["board"]]
    try:
        p = verifier.canonical_payload(p, board)
    except verifier.SchemaError:
        p = p if board.multi else [p]
    return reproduce_plan(board, p)


def _rejected_here(sub: dict, reason: str) -> int:
    """The local run rejected the payload: the verdict reproduces when the record rejected it too."""
    if sub["status"] != "rejected":
        print(f"MISMATCH: the record accepted it, but here {reason}\n"
              "Report it with an EXPLOIT: note that includes this output.")
        return MISMATCH
    if reason == sub.get("reason"):
        print(f"MATCH: rejected here too, for the same reason: {reason}")
        return SAME
    print(f"SAME VERDICT: rejected here too.\n  receipt: {sub.get('reason')}\n  here:    {reason}")
    return NOISE


def _seeds(v: str) -> int:
    if not v.isdigit() or not 1 <= int(v) <= 50:
        raise argparse.ArgumentTypeError(f"{v} is not a whole number from 1 to 50")
    return int(v)


class _Parser(argparse.ArgumentParser):
    """Usage errors exit 1 like every other error, because exit 2 of reproduce means a mismatch."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def main(argv=None) -> None:
    ap = _Parser(prog="harness.cs", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("boards")
    p = sub.add_parser("next"); p.add_argument("--board")
    sub.add_parser("beat")
    p = sub.add_parser("note"); p.add_argument("text")
    p = sub.add_parser("notes"); p.add_argument("--board")
    p = sub.add_parser("release")
    p.add_argument("--reason", default="other", choices=["submitted", "out_of_time", "too_hard", "dead_end", "other"])
    p = sub.add_parser("frontier"); p.add_argument("--board"); p.add_argument("-k", type=_seeds, default=5)
    p.add_argument("--out", default=None)
    sub.add_parser("gaps")
    p = sub.add_parser("show"); p.add_argument("id")
    p = sub.add_parser("get"); p.add_argument("id"); p.add_argument("--out", default=None)
    p = sub.add_parser("eval"); p.add_argument("file"); p.add_argument("--board", required=True)
    p.add_argument("--fidelity", default="official",
                   choices=["official", "low_fidelity", "very_low_fidelity", "from_boundary_resolution"])
    p = sub.add_parser("submit"); p.add_argument("file"); p.add_argument("--board", required=True)
    p.add_argument("--method", help="Markdown file: what you changed and why (required unless --desc)")
    p.add_argument("--desc", default="", help="one-line description (shown in lists)")
    p.add_argument("--trace", help="experiment log, e.g. results.tsv")
    p.add_argument("--code", help="the strategy file that produced this, e.g. harness/search.py")
    p.add_argument("--parent", help="submission id this builds on")
    p.add_argument("--no-check", action="store_true", help="skip the local official pre-check (not advised)")
    p.add_argument("--wait", action="store_true")
    p.add_argument("--via", choices=["auto", "desk", "github"], default="auto",
                   help="desk: the live server; github: a pull request to the records repository; auto: github "
                        "when IGN_URL is the static site")
    p = sub.add_parser("status"); p.add_argument("id", nargs="?")
    p = sub.add_parser("similar"); p.add_argument("file"); p.add_argument("--board", required=True)
    p.add_argument("--records", help="a clone of the records repository, to measure here instead of asking the desk")
    p = sub.add_parser("reproduce"); p.add_argument("id")
    p.add_argument("--plan", action="store_true", help="print how many jobs reproduce.yml splits the set over")
    p.add_argument("--part", type=int, help="run only this part of the set (0, 1, ...) and write it to --out")
    p.add_argument("--parts", type=int, default=1)
    p.add_argument("--out", help="the file one part writes")
    p.add_argument("--from", dest="merged", help="compare the parts written to this folder instead of running")
    a = ap.parse_args(argv)
    st = _state()

    if a.cmd == "reproduce" and a.plan:
        _out(_plan_for(a.id))
        return
    if a.cmd == "reproduce":
        sys.exit(reproduce(a.id, a.part, a.parts, a.out, a.merged))
    if a.cmd == "similar":
        rows = similar(json.loads(Path(a.file).read_text()), a.board, a.records)
        for i, r in enumerate(rows):
            print(_similar_line(r, i if len(rows) > 1 else None))
        sys.exit(1 if any(r["copy"] for r in rows) else 0)
    if a.cmd == "eval":
        ev = evaluate(json.loads(Path(a.file).read_text()), a.board, a.fidelity)
        print(_summary(ev, a.board), file=sys.stderr)
        _out(ev)
        return

    with _client() as c:
        if a.cmd == "boards":
            for b in c.get("/api/boards").raise_for_status().json():
                print(f"{b['id']:22s} record={b['community_value']:.10g}  format={b['format']}  {b['title']}")
        elif a.cmd == "next":
            params = {**_who(), **({"board": a.board} if a.board else {})}
            r = c.get("/api/desk/next", params=params)
            if r.status_code == 429:
                _die(r.json().get("detail", "too many leases"))
            r = r.raise_for_status().json()
            st.update(lease=r["lease"], board=r["board"]["id"], since=0)
            _save(st)
            Path(".ignition/seeds").mkdir(parents=True, exist_ok=True)
            for i, s in enumerate(r["seeds"]):
                Path(f".ignition/seeds/seed{i}.json").write_text(json.dumps(s["boundary"]))
            r["seeds"] = [{k: v for k, v in s.items() if k != "boundary"} | {"file": f".ignition/seeds/seed{i}.json"}
                          for i, s in enumerate(r["seeds"])]
            _out(r)
        elif a.cmd == "beat":
            if "lease" not in st:
                _die("no lease: run `next` first")
            r = c.post("/api/desk/beat", params={"lease": st["lease"], "since": st.get("since", 0)})
            if r.status_code == 410:
                print("STOP: your lease was released. Take a new one with `next`.")
                return
            r = r.raise_for_status().json()
            if r["notes"]:
                st["since"] = max(n["id"] for n in r["notes"])
                _save(st)
            _out(r)
        elif a.cmd == "note":
            if "lease" not in st:
                _die("no lease: run `next` first")
            r = c.post("/api/desk/note", params={"lease": st["lease"]}, content=a.text,
                       headers={"content-type": "text/plain"})
            if r.status_code >= 400:
                _die(r.json().get("detail", r.text))
            _out(r.json())
        elif a.cmd == "notes":
            bid = a.board or st.get("board", "s2-simple-to-build")
            _out(c.get(f"/api/board/{bid}/notes").raise_for_status().json())
        elif a.cmd == "release":
            if "lease" not in st:
                _die("no lease to release")
            _out(c.post("/api/desk/release", params={"lease": st["lease"], "reason": a.reason}).json())
        elif a.cmd == "frontier":
            bid = a.board or st.get("board", "s2-simple-to-build")
            resp = c.get(f"/api/board/{bid}/frontier", params={"k": a.k})
            seeds = resp.raise_for_status().json()["seeds"][:a.k]  # the static site serves a fixed file, whatever k
            if len(seeds) < a.k:
                where = ("the static site keeps that many per track" if resp.request.url.path.endswith(".json")
                         else f"{bid} has no more verified results")
                print(f"note: {len(seeds)} seeds came back, fewer than the {a.k} asked for: {where}. To build on "
                      "any other result, download it with python -m harness.cs get ID (IDs are on the leaderboard).",
                      file=sys.stderr)
            if a.out:
                Path(a.out).mkdir(parents=True, exist_ok=True)
                for i, s in enumerate(seeds):
                    Path(a.out, f"{bid}-{i}.json").write_text(json.dumps(s["boundary"]))
            _out([{k: v for k, v in s.items() if k != "boundary"} for s in seeds])
        elif a.cmd == "gaps":
            _out(c.get("/api/board/s3-mhd-stable/gaps").raise_for_status().json())
        elif a.cmd == "show":
            s = c.get(f"/api/submissions/{a.id}").raise_for_status().json()
            s.pop("results", None)
            _out(s)
        elif a.cmd == "get":
            r = _payload(c, a.id)
            out = Path(a.out or f"{a.id}.json")
            out.write_text(json.dumps(r))
            print(f"wrote {out}. Build on it and pass --parent {a.id} when you submit.")
        elif a.cmd == "submit":
            sys.path.insert(0, str(ROOT))
            from arena.boards import BOARDS
            from arena.github_verify import read_submission

            if a.board not in BOARDS:
                _die(f"{a.board} is not a live track; the tracks are {', '.join(BOARDS)}")
            payload, why = read_submission(Path(a.file).read_bytes(), BOARDS[a.board])
            if why:  # the pull request gate refuses the same file with the same words
                _die(why.replace("submission.json", Path(a.file).name, 1))
            payload = payload if BOARDS[a.board].multi else payload[0]
            if not a.method and not a.desc:
                _die("say what you did: --method METHOD.md (preferred) or --desc '...'")
            if not a.no_check:
                print("pre-check: running the official scorer locally (same code as the verifier)...",
                      file=sys.stderr)
                ev = evaluate(payload, a.board, "official")
                print("pre-check:", _summary(ev, a.board), file=sys.stderr)
                if ev["status"] != "ok":
                    _die("the official scorer does not accept this locally, so the verifier would reject it "
                         "too. Fix it, or pass --no-check to submit anyway.")
                if a.board != "s3-mhd-stable" and not ev["results"][0]["feasible"]:
                    _die("infeasible under the official scorer (score would be 0). Use --no-check to submit anyway.")
            method = Path(a.method).read_text() if a.method else a.desc
            if a.via == "github" or (a.via == "auto" and _static_site(c)):
                desc = a.desc or method.strip().splitlines()[0].lstrip("# ")[:300]
                url = submit_github(payload, a.board, method, desc, a.trace, a.code, a.parent)
                _out({"pull_request": url, "next": "The verifier workflow posts the verdict on the pull request."})
                return
            body = {"board": a.board, **_who(), "lease": st.get("lease"), "payload": payload,
                    "description": a.desc or method.strip().splitlines()[0].lstrip("# ")[:300],
                    "method": method, "parent": a.parent}
            if a.trace:
                body.update(trace=Path(a.trace).read_text(), trace_name=Path(a.trace).name)
            if a.code:
                body.update(code=Path(a.code).read_text(), code_name=Path(a.code).name)
            r = c.post("/api/submit", json=body)
            if r.status_code >= 400:
                _die(f"{r.status_code}: {r.text}")
            r = r.json()
            st.setdefault("submissions", []).append(r["id"])
            _save(st)
            _out(r)
            if a.wait:
                while True:
                    s = c.get(f"/api/submissions/{r['id']}").json()
                    if s["status"] not in ("queued", "running"):
                        _out({k: s.get(k) for k in ("id", "status", "reason", "score", "credit", "record")})
                        break
                    time.sleep(10)
        elif a.cmd == "status":
            sid = a.id or (st.get("submissions") or [None])[-1]
            if not sid:
                _die("no submission id")
            s = c.get(f"/api/submissions/{sid}").raise_for_status().json()
            _out({k: s.get(k) for k in ("id", "board", "status", "reason", "score", "credit", "record",
                                        "robust", "verify_s", "receipt")})


if __name__ == "__main__":
    main()
