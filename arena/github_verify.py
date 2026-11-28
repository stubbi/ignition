"""Verification of pull requests to the records repository, run by GitHub Actions.

    gate  --repo R --base SHA --head SHA --author LOGIN   which new submissions a PR adds; refuses anything else
    run   --dir D --board B --out receipt.json            the pinned verifier, twice, in fresh processes
    land  --repo R --pr N --head SHA --receipts DIR       merge the exact PR head, credit it, commit the verdict

The three run in different jobs. `gate` and `run` read the pull request as data and never execute anything from
it. `land` runs in the trusted job: it uses the same engine as the server, so credit, records, receipts and
commit messages are identical whichever way a submission arrives.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .boards import BOARDS

SID = re.compile(r"^S-[0-9a-f]{12}$")
LIMITS = {"submission.json": 8_000_000, "meta.json": 20_000, "METHOD.md": 64_000, "trace.tsv": 2_000_000}
CODE_LIMIT = 256_000


def _git(repo: str, *args: str) -> str:
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def gate(repo: str, base: str, head: str, author: str) -> dict:
    """Every changed path must be a new file inside one new submissions/<board>/<yyyy>/<mm>/<id>/ directory
    (or a new library entry); the meta must name the pull request's author."""
    out = _git(repo, "diff", "--name-status", "--no-renames", f"{base}...{head}")
    dirs: dict[str, dict] = {}
    library, errors = [], []
    for line in out.splitlines():
        status, path = line.split("\t", 1)
        if status != "A":
            errors.append(f"{path}: a submission may only add files ({status})")
            continue
        parts = path.split("/")
        if parts[0] == "library" and len(parts) == 3 and parts[2].endswith(".json"):
            library.append(path)
            continue
        if parts[0] != "submissions" or len(parts) < 6:
            errors.append(f"{path}: outside submissions/<board>/<yyyy>/<mm>/<id>/")
            continue
        board, yyyy, mm, sid, name = parts[1], parts[2], parts[3], parts[4], "/".join(parts[5:])
        if board not in BOARDS or not SID.match(sid) or not re.match(r"^\d{4}$", yyyy) or not re.match(r"^\d{2}$", mm):
            errors.append(f"{path}: unknown board or malformed directory")
            continue
        size = int(_git(repo, "cat-file", "-s", f"{head}:{path}"))
        if name in LIMITS:
            if size > LIMITS[name]:
                errors.append(f"{path}: {size} bytes, limit {LIMITS[name]}")
        elif name.startswith("code/") and name.count("/") == 1:
            if size > CODE_LIMIT:
                errors.append(f"{path}: {size} bytes, limit {CODE_LIMIT}")
        else:
            errors.append(f"{path}: not an allowed file name")
            continue
        dirs.setdefault("/".join(parts[:5]), {"dir": "/".join(parts[:5]), "board": board, "id": sid})
    for d in dirs.values():
        if _git(repo, "ls-tree", base, d["dir"]).strip():
            errors.append(f"{d['dir']}: already exists")
        try:
            meta = json.loads(_git(repo, "show", f"{head}:{d['dir']}/meta.json"))
            json.loads(_git(repo, "show", f"{head}:{d['dir']}/submission.json"))
        except (SystemExit, json.JSONDecodeError) as e:
            errors.append(f"{d['dir']}: meta.json and submission.json must exist and be JSON ({e})")
            continue
        if meta.get("id") != d["id"] or meta.get("board") != d["board"]:
            errors.append(f"{d['dir']}: meta.json id and board must match the directory")
        if str(meta.get("handle", "")).lower() != author.lower():
            errors.append(f"{d['dir']}: meta.json handle is {meta.get('handle')!r} but the pull request is by {author}")
    if len(dirs) > 4:
        errors.append(f"{len(dirs)} submissions in one pull request; at most 4")
    return {"ok": not errors, "errors": errors, "submissions": list(dirs.values()), "library": library}


def run_dir(d: str, board_id: str, out: str) -> dict:
    """The pinned verifier on one submission directory, twice; the second run in a fresh process."""
    from . import verifier
    from .engine import _results_hash

    board = BOARDS[board_id]
    try:
        payload = verifier.canonical_payload(json.loads(Path(d, "submission.json").read_text()), board)
    except (verifier.SchemaError, json.JSONDecodeError, FileNotFoundError) as e:
        rc = {"status": "rejected", "reason": f"schema: {e}", "results": [], "elapsed_s": 0.0, "versions": {},
              "second": None, "payload_sha256": None}
    else:
        first = verifier.run(board, payload)
        second = verifier.run(board, payload) if first.status != "fault" else None
        h = lambda r: _results_hash(r.results) if r and r.results else None  # noqa: E731
        rc = {"status": first.status, "reason": first.reason, "results": first.results,
              "elapsed_s": first.elapsed_s, "versions": first.versions, "payload_sha256": verifier.payload_hash(payload),
              "results_sha256": h(first),
              "second": None if second is None else {"status": second.status, "results": second.results,
                                                       "elapsed_s": second.elapsed_s, "results_sha256": h(second),
                                                       "match": h(first) == h(second)},
              "runner": {"os": os.environ.get("RUNNER_OS"), "image": os.environ.get("ImageOS"),
                         "run_id": os.environ.get("GITHUB_RUN_ID"), "workflow_ref": os.environ.get("GITHUB_WORKFLOW_REF")}}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(rc, indent=1, default=str) + "\n")
    return rc


def land(repo_path: str, pr: int, head: str, receipts: str) -> list[dict]:
    """Merge the PR head into main, then let the engine finalize and commit each verdict."""
    os.environ["ARENA_AUDIT_RATE"] = "1"  # every verdict carries its second run
    from . import engine as engine_mod
    from . import verifier
    from .repo import BOT_EMAIL, BOT_NAME, RecordsRepo, reindex
    from .store import Store

    bad = []
    for f in sorted(Path(receipts).rglob("receipt.json")):
        rc = json.loads(f.read_text())
        if rc["status"] == "fault" or (rc.get("second") and not rc["second"].get("match")):
            bad.append(f"{f.parent.name}: {rc['status']}, second run match {rc.get('second', {}) and rc['second'].get('match')}")
    if bad:
        raise SystemExit("not landing: the verifier faulted or did not reproduce itself; re-run the workflow. "
                         + "; ".join(bad))
    repo = RecordsRepo(repo_path)
    env = {"GIT_COMMITTER_NAME": BOT_NAME, "GIT_COMMITTER_EMAIL": BOT_EMAIL,
           "GIT_AUTHOR_NAME": BOT_NAME, "GIT_AUTHOR_EMAIL": BOT_EMAIL}
    store = Store(Path(tempfile.mkdtemp()) / "index.db")
    reindex(repo, store)  # main as it stands, so credit is against the current front
    repo.git("merge", "--no-ff", "--no-edit", "-m", f"Merge pull request #{pr}", head, env=env)
    eng = engine_mod.Engine(store, workers=0, repo=repo)
    out = []
    for f in sorted(Path(receipts).rglob("receipt.json")):
        info = json.loads((f.parent / "submission.ref.json").read_text())
        d = Path(repo_path) / info["dir"]
        meta = json.loads((d / "meta.json").read_text())
        rc = json.loads(f.read_text())
        board = BOARDS[meta["board"]]
        raw = json.loads((d / "submission.json").read_text())
        try:
            payload = verifier.canonical_payload(raw, board)
        except verifier.SchemaError:
            payload = None
        sub = {"id": meta["id"], "board": board.id, "handle": meta["handle"], "agent": meta.get("agent"),
               "model": meta.get("model"), "lease": None, "source": "github", "created": meta["created"],
               "status": "queued", "payload": json.dumps(payload) if payload else None,
               "payload_hash": rc.get("payload_sha256") or ("pr:" + meta["id"]),
               "n_boundaries": len(payload or []), "description": meta.get("description", ""),
               "compute": json.dumps(meta.get("compute") or {}), "visibility": "public", "parent": meta.get("parent"),
               "method": (d / "METHOD.md").read_text() if (d / "METHOD.md").exists() else ""}
        store.insert_submission(**sub)
        for name in ("trace.tsv",):
            if (d / name).exists():
                store.add_attachment(meta["id"], "trace", name, (d / name).read_text())
        if (d / "code").exists():
            for cf in sorted((d / "code").iterdir()):
                store.add_attachment(meta["id"], "code", cf.name, cf.read_text())
                break
        runs = [verifier.RunResult(rc["status"], rc.get("reason") or "", rc.get("results") or [], rc.get("elapsed_s") or 0.0,
                                   rc.get("versions") or {})]
        if rc.get("second"):
            s2 = rc["second"]
            runs.append(verifier.RunResult(s2["status"], "", s2.get("results") or [], s2.get("elapsed_s") or 0.0,
                                           rc.get("versions") or {}))
        calls = iter(runs + runs[-1:] * 3)
        verifier_run = verifier.run
        verifier.run = lambda *a, **k: next(calls)  # the receipts are the verifier's output from the scoring job
        try:
            stored = store.submission(meta["id"])
            if rc["status"] == "rejected" or payload is None:
                store.update_submission(meta["id"], status="rejected", reason=rc.get("reason") or "schema",
                                        finished=time.time(), versions=json.dumps(rc.get("versions") or {}))
            else:
                eng.process(stored)
            eng.commit(meta["id"])
        finally:
            verifier.run = verifier_run
        s = store.submission(meta["id"])
        out.append({k: s.get(k) for k in ("id", "board", "status", "reason", "score", "credit", "record", "commit_sha")})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.github_verify")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gate"); g.add_argument("--repo", default="."); g.add_argument("--base", required=True)
    g.add_argument("--head", required=True); g.add_argument("--author", required=True)
    r = sub.add_parser("run"); r.add_argument("--dir", required=True); r.add_argument("--board", required=True)
    r.add_argument("--out", required=True)
    la = sub.add_parser("land"); la.add_argument("--repo", default="."); la.add_argument("--pr", type=int, required=True)
    la.add_argument("--head", required=True); la.add_argument("--receipts", required=True)
    a = ap.parse_args()
    if a.cmd == "gate":
        res = gate(a.repo, a.base, a.head, a.author)
        print(json.dumps(res))
        sys.exit(0 if res["ok"] else 1)
    elif a.cmd == "run":
        rc = run_dir(a.dir, a.board, a.out)
        print(json.dumps({k: rc.get(k) for k in ("status", "reason", "results_sha256")}))
    else:
        print(json.dumps(land(a.repo, a.pr, a.head, a.receipts)))


if __name__ == "__main__":
    main()
