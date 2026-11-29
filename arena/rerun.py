"""Re-run the imported Hugging Face history with the pinned verifier.

    python -m arena.rerun plan   --repo records --out plan.json [--shards 40 --budget 300]
    python -m arena.rerun run    --repo records --plan plan.json --shard 3 --out out/ [--workers 4]
    python -m arena.rerun land   --repo records --in out/
    python -m arena.rerun status --repo records
    python -m arena.rerun plan --audit ... ; land --audit-ref REF ... ; audit-report --repo records --dir audits/REF

The plan is computed from what the records repository already holds, so a run that stops halfway loses nothing
and the next run continues where it stopped. A shard writes one file per (submission, slice) with exactly the
boundaries it finished; land copies those files byte for byte into submissions/.../rerun/, which is what the build
provenance attestation signs. Timeouts and crashes are not outcomes: they stay pending and are tried again; after
three, the boundary is shown as not finished, never as failing.

The audit re-runs every record and every boundary on today's S3 front with a new verifier, whoever submitted
it, and fails if any number the boards use would change.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import time
from pathlib import Path

from . import verifier
from .boards import BOARDS

KIND = "ignition-rerun/1"
SLICE = 50  # boundaries per output file
MAX_FAULTS = 3
TOLERANCE = 1e-6  # harness.cs reproduce's: within it, with the same decisions, a re-run gives the same verdict
COMPLETED = ("match", "differs")  # the only outcomes whose numbers replace the imported ones
AUDIT_TOL = 1e-9  # a new verifier fails the audit if a number the boards use moves beyond nine significant digits


def _payload(e: dict) -> list[dict]:
    b = BOARDS[e["meta"]["board"]]
    if e["payload"] is None:
        return []
    return e["payload"] if b.multi else [e["payload"]]


def _results_hash(result: dict) -> str:
    return hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def load(d: Path) -> dict:
    """Every re-run result for one submission directory: {index: entry}, the newest file winning, plus faults."""
    done: dict[int, dict] = {}
    faults: dict[int, int] = {}
    files = []
    for f in sorted((d / "rerun").glob("*.json")) if (d / "rerun").exists() else []:
        try:
            doc = json.loads(f.read_text())
        except json.JSONDecodeError:
            continue
        if doc.get("kind") != KIND:
            continue
        files.append((doc.get("finished") or 0, f.name, doc))
    for _, name, doc in sorted(files):
        for r in doc.get("results", []):
            done[int(r["index"])] = {**r, "file": name, "verifier": doc.get("verifier", {})}
        for x in doc.get("faults", []):
            faults[int(x["index"])] = faults.get(int(x["index"]), 0) + 1
    for i, n in faults.items():
        if i not in done and n >= MAX_FAULTS:
            done[i] = {"index": i, "status": "fault", "reason": f"the verifier timed out or crashed {n} times",
                       "result": None, "file": None, "verifier": {}}
    return done


def _reference(e: dict, i: int) -> tuple[float, ...] | None:
    """What Hugging Face reported for stored boundary i: (objective, feasibility, score) or (x, y, feasibility)."""
    b = BOARDS[e["meta"]["board"]]
    if not b.multi:
        rc = e["receipt"]
        if rc.get("objective") is None:
            return None
        return float(rc["objective"]), float(rc.get("feasibility") or 0.0), float(rc.get("score") or 0.0)
    for x, y, f, k in e.get("objectives") or []:
        if int(k) == i:
            return float(x), float(y), float(f)
    return None


def _ours(board_id: str, result: dict) -> tuple[float, ...]:
    if BOARDS[board_id].multi:
        return float(result["point"][0]), float(result["point"][1]), float(result["feasibility"])
    return float(result["objective"]), float(result["feasibility"]), float(result["score"])


def classify(e: dict, i: int, r: dict) -> dict:
    """match, differs (with the largest difference), fails, unstable or fault, for one re-run boundary."""
    if r["status"] == "fault":
        return {"outcome": "unfinished", "reason": r["reason"]}
    if r["status"] != "ok":
        return {"outcome": "fails", "reason": r.get("reason") or "the forward model failed"}
    if r.get("second") and not r["second"].get("match"):
        return {"outcome": "unstable", "reason": "our two runs of this boundary disagree"}
    ref = _reference(e, i)
    board = BOARDS[e["meta"]["board"]]
    ours = _ours(board.id, r["result"])
    if ref is None:
        return {"outcome": "match", "reason": "no reference value was published", "diff": None}
    diff = max(abs(a - b) for a, b in zip(ours, ref))
    feas = 2 if board.multi else 1  # the feasibility, a normalised value: compared relative above 1, absolute below
    close = all(abs(a - b) / (max(1.0, abs(a), abs(b)) if k == feas else (max(abs(a), abs(b)) or 1.0)) <= TOLERANCE
                for k, (a, b) in enumerate(zip(ours, ref)))
    decisions = [(f[feas] <= board.tolerance, f[feas] <= board.robust_margin) for f in (ours, ref)]
    return {"outcome": "match" if close and decisions[0] == decisions[1] else "differs", "diff": diff,
            "exact": diff == 0.0, "ours": list(ours), "reference": list(ref)}


def summary(e: dict, done: dict | None = None) -> dict | None:
    """Progress and outcomes for one imported entry, as the site shows them."""
    if e["meta"].get("source") != "hf":
        return None
    done = load(e["dir"]) if done is None else done
    n = len(_payload(e))
    out = {"total": n, "done": 0, "match": 0, "exact": 0, "differs": 0, "fails": 0, "unstable": 0, "unfinished": 0,
           "replaced": 0, "not_rerun": n, "max_diff": 0.0, "files": sorted({r["file"] for r in done.values() if r.get("file")}),
           "verifier": next((r["verifier"] for r in done.values() if r.get("verifier")), {}), "issues": []}
    for i in range(n):
        if i not in done:
            continue
        c = classify(e, i, done[i])
        out["done"] += 1
        out[c["outcome"]] += 1
        out["exact"] += bool(c.get("exact"))
        ours = c["outcome"] in COMPLETED
        out["replaced"] += ours
        out["not_rerun"] -= ours
        if c.get("diff") is not None:
            out["max_diff"] = max(out["max_diff"], c["diff"])
        if c["outcome"] != "match" and len(out["issues"]) < 50:
            out["issues"].append({"index": i, **c, "numbers": "ours" if ours else "imported"})
    out["state"] = ("none" if n == 0 else "pending" if out["done"] == 0 else "partial" if out["done"] < n
                    else "match" if out["match"] == n else "issues")
    return out


def record_changed(s: dict) -> None:
    """The replay found that this entry's record or credit decision is not the same with Ignition's numbers as with
    Hugging Face's: one of its boundaries differs, however small the change. An entry already counted as differing
    keeps its counts."""
    if s["differs"] or not s["match"]:
        return
    s["match"] -= 1
    s["differs"] += 1
    s["issues"].insert(0, {"index": None, "outcome": "differs", "numbers": "ours",
                           "reason": "with Ignition's numbers the record decision is not Hugging Face's"})
    if s["done"] == s["total"]:
        s["state"] = "issues"


def overrides(e: dict, done: dict) -> dict[int, tuple[float, ...]]:
    """Our numbers, for the replay, for each boundary whose re-run completed: (point or objective, feasibility,
    score, feasible). A re-run that faulted, was unstable or failed in the forward model is not a completed result:
    that boundary keeps the imported numbers, so a re-run never removes or lowers a record it did not complete."""
    b = BOARDS[e["meta"]["board"]]
    return {i: _ours(b.id, r["result"]) + (bool(r["result"]["feasible"]),)
            for i, r in done.items() if classify(e, i, r)["outcome"] in COMPLETED}



PROVENANCE = "ignition-provenance/1"


def write_provenance(folder: Path, names: list[str], name: str = "provenance.json") -> Path:
    """Where the signed files in folder came from: the workflow run, the attestation and each file's sha256."""
    doc = {"kind": PROVENANCE, "run_url": os.environ.get("IGN_RUN_URL") or None,
           "attestation_url": os.environ.get("IGN_ATTESTATION") or None,
           "files": {n: hashlib.sha256((folder / n).read_bytes()).hexdigest() for n in sorted(names)}}
    f = folder / name
    f.write_text(json.dumps(doc, indent=1) + "\n")
    return f


def read_provenance(folder: Path) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.json")) if folder.exists() else []:
        try:
            doc = verifier.strict_json(f.read_text())
        except ValueError:
            continue
        if isinstance(doc, dict) and doc.get("kind") == PROVENANCE:
            out.append(doc)
    return out


def reverify_field(summary_doc: dict | None, rel: str, web: str | None, prov: list[dict]) -> dict | None:
    """The re-run outcome as one field on a submission: status, progress, largest difference, signed files."""
    if not summary_doc:
        return None
    st = summary_doc["state"]
    if st == "issues":
        st = ("differs" if summary_doc["differs"] else "failed" if summary_doc["fails"] else
              "unstable" if summary_doc["unstable"] else "unfinished")
    elif st == "match":
        st = "matched"
    files = [f"{rel}/rerun/{f}" for f in summary_doc.get("files", [])]
    return {"status": st, "done": summary_doc["done"], "total": summary_doc["total"],
            "replaced": summary_doc["replaced"], "matched": summary_doc["match"], "exact": summary_doc["exact"], "delta": summary_doc["max_diff"],
            "receipt": files, "receipt_urls": [f"{web}/blob/main/{x}" for x in files] if web else [],
            "runs": sorted({x["run_url"] for x in prov if x.get("run_url")}),
            "attestations": sorted({x["attestation_url"] for x in prov if x.get("attestation_url")})}

# ---------------------------------------------------------------------- plan
def plan(repo_path: str, shards: int = 40, budget: int = 300, audit: bool = False) -> dict:
    from .repo import RecordsRepo, replay

    repo = RecordsRepo(repo_path)
    entries = repo.entries()
    replay(entries)
    from . import pareto

    # Today's community front: the stored boundaries whose points are on it decide the S3 record and credit.
    cand: dict[str, list] = {}
    for e in entries:
        for i, p in (e.get("derived") or {}).get("front_idx", []):
            cand.setdefault(e["meta"]["board"], []).append((tuple(p), e["meta"]["id"], i))
    front = set()
    for pts in cand.values():
        on = set(pareto.front([p for p, _, _ in pts]))
        front |= {(sid, i) for p, sid, i in pts if p in on}
    units = []
    if audit:  # every record and every boundary on today's S3 front, whoever submitted it, twice
        for e in entries:
            b, der = BOARDS[e["meta"]["board"]], e.get("derived") or {}
            if e["receipt"].get("status") != "accepted" or not _payload(e):
                continue
            idx = [i for i in range(len(_payload(e))) if (e["meta"]["id"], i) in front] if b.multi else \
                ([0] if der.get("record") else [])
            for k in range(0, len(idx), SLICE):
                units.append((0, e["meta"]["created"], {"id": e["meta"]["id"], "dir": e["rel"], "board": b.id,
                                                        "indices": idx[k:k + SLICE], "twice": True}))
    for e in entries:
        if audit or e["meta"].get("source") != "hf":
            continue
        b = BOARDS[e["meta"]["board"]]
        done = load(e["dir"])
        pending = [i for i in range(len(_payload(e))) if i not in done]
        if not pending:
            continue
        rel = e["rel"]
        if not b.multi:
            rank = 0 if (e.get("derived") or {}).get("record") else 1
            units.append((rank, e["meta"]["created"], {"id": e["meta"]["id"], "dir": rel, "board": b.id,
                                                       "indices": pending, "twice": True}))
            continue
        hot = [i for i in pending if (e["meta"]["id"], i) in front]
        cold = [i for i in pending if (e["meta"]["id"], i) not in front]
        for rank, idx, twice in ((2, hot, True), (3, cold, False)):
            for k in range(0, len(idx), SLICE):
                units.append((rank, e["meta"]["created"], {"id": e["meta"]["id"], "dir": rel, "board": b.id,
                                                           "indices": idx[k:k + SLICE], "twice": twice}))
    units.sort(key=lambda u: (u[0], u[1], u[2]["id"], u[2]["indices"][0]))
    out: list[list[dict]] = []
    cost = 0
    for _, _, u in units:
        c = len(u["indices"]) * (2 if u["twice"] else 1)
        if not out or cost + c > budget:
            if len(out) == shards:
                break
            out.append([])
            cost = 0
        out[-1].append(u)
        cost += c
    remaining = sum(len(u["indices"]) for _, _, u in units)
    planned = sum(len(u["indices"]) for s in out for u in s)
    return {"commit": repo.git("rev-parse", "HEAD").strip(), "shards": out, "planned": planned,
            "remaining": remaining, "created": time.time()}


# ---------------------------------------------------------------------- run
def _verifier_info() -> dict:
    ref = os.environ.get("IGN_VERIFIER_REF")
    return {"code": os.environ.get("IGN_VERIFIER_CODE", "https://github.com/stubbi/ignition"), "ref": ref}


def _one(board_id: str, b: dict, twice: bool, deadline: float = float("inf")) -> dict:
    """One boundary with the track's own time limit, as the desk and pull requests run it, and again in a fresh
    process when twice. It starts only if all its runs can take that whole limit before the deadline."""
    board = BOARDS[board_id]
    if time.time() + (2 if twice else 1) * board.timeout_s > deadline:
        return {"status": "skipped"}
    first = verifier.run(board, [b], timeout_s=board.timeout_s)
    rec = {"status": first.status, "reason": first.reason, "elapsed_s": first.elapsed_s,
           "versions": first.versions, "result": first.results[0] if first.status == "ok" else None}
    if first.status == "ok":
        rec["results_sha256"] = _results_hash(rec["result"])
        if twice:
            second = verifier.run(board, [b], timeout_s=board.timeout_s)
            h2 = _results_hash(second.results[0]) if second.status == "ok" else None
            rec["second"] = {"status": second.status, "results_sha256": h2, "match": h2 == rec["results_sha256"]}
    return rec


def run(repo_path: str, plan_doc: dict, shard: int, out: str, workers: int = 4, budget_s: float = 5 * 3600) -> dict:
    """Run one shard; write one file per unit with what finished before the time budget ran out."""
    repo = Path(repo_path)
    Path(out).mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    tag = os.environ.get("GITHUB_RUN_ID") or str(int(t0))
    runner = {"os": os.environ.get("RUNNER_OS"), "image": os.environ.get("ImageOS"),
              "run_id": os.environ.get("GITHUB_RUN_ID"), "workflow_ref": os.environ.get("GITHUB_WORKFLOW_REF")}
    stats = {"done": 0, "faults": 0, "skipped": 0}
    units = plan_doc["shards"][shard]
    payloads = {}
    for u in units:
        payload = json.loads((repo / u["dir"] / "submission.json").read_text())
        payloads[u["dir"]] = payload if BOARDS[u["board"]].multi else [payload]
    per_run = max((verifier.run_memory(BOARDS[u["board"]], [payloads[u["dir"]][i] for i in u["indices"]
                                                            if i < len(payloads[u["dir"]])]) for u in units), default=1)
    workers = verifier.sized(per_run, workers)
    deadline = t0 + budget_s
    with cf.ThreadPoolExecutor(workers) as pool:
        for n, u in enumerate(units):
            payload = payloads[u["dir"]]
            started = time.time()
            futs = {pool.submit(_one, u["board"], payload[i], u["twice"], deadline): i for i in u["indices"]}
            results, faults, versions = [], [], {}
            for f in cf.as_completed(futs):
                i = futs[f]
                rec = f.result()
                if rec["status"] == "skipped":
                    stats["skipped"] += 1
                    continue
                if rec["status"] == "fault":
                    faults.append({"index": i, "reason": rec["reason"]})
                    stats["faults"] += 1
                    continue
                versions = rec.pop("versions") or versions
                results.append({"index": i, "boundary_sha256": verifier.boundary_hash(payload[i]), **rec})
                stats["done"] += 1
            if not results and not faults:
                continue
            results.sort(key=lambda r: r["index"])
            doc = {"kind": KIND, "submission": u["id"], "board": u["board"], "dir": u["dir"],
                   "plan_commit": plan_doc["commit"], "verifier": {**_verifier_info(), "versions": versions},
                   "runner": runner, "started": started, "finished": time.time(),
                   "results": results, "faults": sorted(faults, key=lambda x: x["index"])}
            name = f"{tag}-{shard:03d}-{n:03d}.json"
            Path(out, name).write_text(json.dumps(doc, separators=(",", ":"), default=str) + "\n")
    return stats


# ---------------------------------------------------------------------- land
def land(repo_path: str, inbox: str, audit_ref: str | None = None) -> dict:
    """Copy each output file into its submission's rerun/ folder byte for byte and commit once. The only writer."""
    from .repo import BOT_EMAIL, BOT_NAME, RecordsRepo

    repo = RecordsRepo(repo_path)
    touched, counts, refused = [], {"files": 0, "boundaries": 0}, []
    for f in sorted(Path(inbox).rglob("*.json")):
        raw = f.read_bytes()
        try:
            doc = json.loads(raw)
        except json.JSONDecodeError:
            refused.append(f"{f.name}: not JSON")
            continue
        if doc.get("kind") != KIND:
            continue
        d = repo.path / doc["dir"]
        meta = d / "meta.json"
        if not meta.exists() or json.loads(meta.read_text())["id"] != doc["submission"]:
            refused.append(f"{f.name}: no submission {doc.get('submission')} at {doc.get('dir')}")
            continue
        payload = json.loads((d / "submission.json").read_text())
        payload = payload if BOARDS[doc["board"]].multi else [payload]
        stale = [r["index"] for r in doc["results"]
                 if r["index"] >= len(payload) or verifier.boundary_hash(payload[r["index"]]) != r["boundary_sha256"]]
        if stale:
            refused.append(f"{f.name}: boundaries {stale[:5]} no longer match the stored payload")
            continue
        dest = (repo.path / "audits" / audit_ref[:12] / f.name) if audit_ref else d / "rerun" / f.name
        if dest.exists() and dest.read_bytes() == raw:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
        touched.append(str(dest.relative_to(repo.path)))
        counts["files"] += 1
        counts["boundaries"] += len(doc["results"])
    by_dir: dict[Path, list[str]] = {}
    for t in touched:
        f = repo.path / t
        by_dir.setdefault(f.parent, []).append(f.name)
    tag = os.environ.get("GITHUB_RUN_ID") or str(int(time.time()))
    for folder, names in by_dir.items():
        touched.append(str(write_provenance(folder, names, f"provenance-{tag}.json").relative_to(repo.path)))
    if touched:
        repo.git("add", "--", *touched)
        env = {"GIT_AUTHOR_NAME": BOT_NAME, "GIT_AUTHOR_EMAIL": BOT_EMAIL,
               "GIT_COMMITTER_NAME": BOT_NAME, "GIT_COMMITTER_EMAIL": BOT_EMAIL}
        run_url = os.environ.get("IGN_RUN_URL", "")
        head = ((f"audit: {counts['boundaries']} record boundaries with verifier {audit_ref[:12]}\n\n"
                 "Every record and S3 front point, re-run after verifier.lock.json changed.\n\n") if audit_ref else
                (f"rerun: {counts['boundaries']} boundaries in {counts['files']} files\n\n"
                 "Imported Hugging Face entries, re-run with the pinned verifier.\n\n"))
        msg = (head + (f"Run: {run_url}\n" if run_url else "")
               + (f"Attestation: {os.environ['IGN_ATTESTATION']}\n" if os.environ.get("IGN_ATTESTATION") else ""))
        repo.git("commit", "-q", "-m", msg.strip(), env=env)
    return {**counts, "refused": refused}


def _current(e: dict, i: int) -> tuple[float, ...] | None:
    """The numbers the boards use today for boundary i: our re-run, else the import, else the receipt."""
    ov = e.get("rerun_overrides") or {}
    if i in ov:
        return ov[i][:3]
    if e["meta"].get("source") == "hf":
        return _reference(e, i)
    res = (e["receipt"].get("results") or [])
    return _ours(e["meta"]["board"], res[i]) if i < len(res) else None


def audit_report(repo_path: str, folder: str) -> dict:
    """Compare an audit's results with the numbers the boards use. Any difference fails the audit."""
    from .repo import RecordsRepo

    repo = RecordsRepo(repo_path)
    by_dir = {e["rel"]: e for e in repo.entries()}
    out = {"checked": 0, "match": 0, "differs": [], "unstable": [], "fails": []}
    for f in sorted(Path(folder).glob("*.json")):
        doc = json.loads(f.read_text())
        e = by_dir.get(doc.get("dir"))
        if e is None:
            continue
        for r in doc["results"]:
            i = r["index"]
            out["checked"] += 1
            where = {"id": e["meta"]["id"], "board": e["meta"]["board"], "index": i}
            if r["status"] != "ok":
                out["fails"].append({**where, "reason": r.get("reason")})
            elif r.get("second") and not r["second"].get("match"):
                out["unstable"].append(where)
            else:
                cur, new = _current(e, i), _ours(e["meta"]["board"], r["result"])
                diff = None if cur is None else max(abs(a - b) for a, b in zip(new, cur))
                if diff is not None and diff <= AUDIT_TOL * max(1.0, *(abs(x) for x in cur)):
                    out["match"] += 1
                else:
                    out["differs"].append({**where, "now": cur, "new": list(new), "diff": diff})
    out["ok"] = not (out["differs"] or out["unstable"] or out["fails"])
    return out


def status(repo_path: str) -> dict:
    from .repo import RecordsRepo

    repo = RecordsRepo(repo_path)
    boards: dict[str, dict] = {}
    for e in repo.entries():
        s = summary(e)
        if s is None:
            continue
        t = boards.setdefault(e["meta"]["board"], {"entries": 0, "entries_done": 0, "boundaries": 0, "done": 0,
                                                    "match": 0, "exact": 0, "differs": 0, "fails": 0,
                                                    "unstable": 0, "unfinished": 0})
        if not s["total"]:
            continue
        t["entries"] += 1
        t["entries_done"] += s["done"] == s["total"]
        t["boundaries"] += s["total"]
        for k in ("done", "match", "exact", "differs", "fails", "unstable", "unfinished"):
            t[k] += s.get(k, 0)
    return boards


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.rerun")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("--repo", required=True); p.add_argument("--out", required=True)
    p.add_argument("--shards", type=int, default=40); p.add_argument("--budget", type=int, default=300)
    p.add_argument("--audit", action="store_true")
    p = sub.add_parser("run"); p.add_argument("--repo", required=True); p.add_argument("--plan", required=True)
    p.add_argument("--shard", type=int, required=True); p.add_argument("--out", required=True)
    p.add_argument("--workers", type=int, default=4); p.add_argument("--budget-s", type=float, default=5 * 3600)
    p = sub.add_parser("land"); p.add_argument("--repo", required=True); p.add_argument("--in", dest="inbox", required=True)
    p.add_argument("--audit-ref")
    p = sub.add_parser("audit-report"); p.add_argument("--repo", required=True); p.add_argument("--dir", required=True)
    p = sub.add_parser("status"); p.add_argument("--repo", required=True)
    a = ap.parse_args()
    if a.cmd == "plan":
        doc = plan(a.repo, a.shards, a.budget, a.audit)
        Path(a.out).write_text(json.dumps(doc))
        print(json.dumps({"shards": len(doc["shards"]), "planned": doc["planned"], "remaining": doc["remaining"]}))
    elif a.cmd == "run":
        print(json.dumps(run(a.repo, json.loads(Path(a.plan).read_text()), a.shard, a.out, a.workers, a.budget_s)))
    elif a.cmd == "land":
        print(json.dumps(land(a.repo, a.inbox, a.audit_ref)))
    elif a.cmd == "audit-report":
        rep = audit_report(a.repo, a.dir)
        print(json.dumps(rep, indent=1))
        if not rep["ok"]:
            raise SystemExit("the new verifier changes numbers the boards use; see the report above")
    else:
        print(json.dumps(status(a.repo), indent=1))


if __name__ == "__main__":
    main()
