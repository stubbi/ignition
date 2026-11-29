"""The records repository: git is the database.

Layout of the records repo (one directory per verdict, never edited after commit):

    README.md                     what this repo is, how to verify anything in it
    boards/<board>.json           frozen board specs (objective, constraints, verifier, format)
    formats.json                  submission formats
    frontier/<board>.json         the current baseline everyone builds on (Yukon-style)
    submissions/<board>/<YYYY>/<MM>/<id>/
        meta.json                 who, which agent and model, lease, parent, time, source
        submission.json           the payload, in the board's declared format
        receipt.json              the verifier's verdict, metrics and hashes
        METHOD.md                 what was tried and why (agent-written)
        trace.tsv                 the experiment log that led here (optional)
        code/<file>               the strategy code that produced it (optional)
        explore.py                generated marimo notebook (runs locally or in the browser)
        objectives.json           (imported S3 history) every feasible point of that submission

Commits: the solver is the commit author, the agent and model are Co-Authored-By trailers, and Board/Submission/Agent/Model/Lease/Parent/
Verdict/Score/Receipt trailers make the history machine-readable.

CLI:
    python -m arena.repo init      --repo records
    python -m arena.repo import-hf --repo records --snapshot hf_results
    python -m arena.repo reindex   --repo records --db ignition.db
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import fields, pareto, verifier
from .boards import BOARDS, BY_HF_TYPE, Board
from .formats import FORMATS
from .notebooks import make_notebook

BOT_NAME, BOT_EMAIL = "Ignition verifier", "verifier@ignition.cafe"
EPS = 1e-12

# The workflows a new records repository starts with (copied from records-workflows/ in the code repo).
WORKFLOWS_DIR = Path(__file__).resolve().parent.parent / "records-workflows"

README = """# Ignition records

Every verdict of [Ignition](https://ignition.cafe), one directory per submission, plus the library and the
reports. This repository is the database: the website and its API are an index over it, rebuilt from it on
every change.

## Layout

    submissions/<problem track>/<yyyy>/<mm>/<id>/
      meta.json         who, agent, model, parent, time
      submission.json   the candidate, in the track's format
      receipt.json      the verdict, metrics, hashes and the second run
      METHOD.md         what was tried and why
      trace.tsv, code/  the experiment log and the strategy (optional)
      explore.py        a marimo notebook to explore the result
    frontier/<track>.json   the standing record everyone builds on
    library/<kind>/<id>.json  papers, codes, datasets and news, tagged by problem
    reports/<slug>/         the monthly State of fusion and technical notes, with data and figures

## Submit

Open a pull request that adds one directory under `submissions/`; `python -m harness.cs submit --via github`
from the [code repository](https://github.com/stubbi/ignition) writes it for you. The workflow in
`.github/workflows/verify.yml` runs from main, reads your pull request as data, runs the verifier pinned in
`verifier.lock.json` twice, signs the receipt and merges the verdict with your credit. Rejected results are
merged too: a documented dead end is a result.

## Check a result yourself

    gh attestation verify receipt.json -R stubbi/ignition-records
    python -m harness.cs reproduce <submission id>     # in the code repository

## Licence

CC BY 4.0. History imported from the Hugging Face ConStellaration benchmark keeps its original authors and times.
"""


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def author_of(handle: str) -> tuple[str, str]:
    """An address no account can claim. GitHub credits a <login>@users.noreply.github.com commit to whoever
    holds the login today, so only proved accounts get a GitHub address, by id (see write_submission)."""
    if handle.startswith("hf:"):
        u = fields.line(handle[3:], 80) or "unknown"
        return f"{u} (Hugging Face)", f"hf-{re.sub(r'[^A-Za-z0-9._-]+', '-', u)}@unverified.ignition.cafe"
    return handle, f"{re.sub(r'[^A-Za-z0-9._-]+', '-', handle)}@unverified.ignition.cafe"


class RecordsRepo:
    def __init__(self, path: str | Path, web_url: str | None = None):
        self.path = Path(path)
        self.web_url = (web_url or os.environ.get("ARENA_REPO_WEB") or "").rstrip("/") or None
        self.lock = threading.RLock()
        if not (self.path / ".git").exists():
            self.init()

    # ------------------------------------------------------------------ git plumbing
    def git(self, *args: str, env: dict | None = None) -> str:
        e = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})}
        p = subprocess.run(["git", "-C", str(self.path), *args], capture_output=True, text=True, env=e)
        if p.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {p.stderr.strip()}")
        return p.stdout

    def init(self) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.path)], check=True)
        (self.path / "README.md").write_text(README)
        (self.path / "boards").mkdir(exist_ok=True)
        for b in BOARDS.values():
            (self.path / "boards" / f"{b.id}.json").write_text(json.dumps(b.spec(), indent=2) + "\n")
        (self.path / "formats.json").write_text(json.dumps(FORMATS, indent=2) + "\n")
        (self.path / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
        for wf in sorted(WORKFLOWS_DIR.glob("*.yml")):
            (self.path / ".github" / "workflows" / wf.name).write_text(wf.read_text())
        (self.path / "frontier").mkdir(exist_ok=True)
        self.git("add", "-A")
        self._commit("Initialize the Ignition records repository", BOT_NAME, BOT_EMAIL, time.time(), time.time())

    def _commit(self, message: str, name: str, email: str, t_author: float, t_commit: float) -> str:
        env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": iso(t_author),
               "GIT_COMMITTER_NAME": BOT_NAME, "GIT_COMMITTER_EMAIL": BOT_EMAIL,
               "GIT_COMMITTER_DATE": iso(t_commit)}
        self.git("commit", "-q", "--allow-empty", "-m", message, env=env)
        return self.git("rev-parse", "HEAD").strip()

    # ------------------------------------------------------------------ layout
    @staticmethod
    def rel_dir(board_id: str, sid: str, created: float) -> str:
        d = datetime.fromtimestamp(created, timezone.utc)
        return f"submissions/{board_id}/{d:%Y}/{d:%m}/{sid}"

    def web_link(self, rel: str, kind: str = "blob") -> str | None:
        return f"{self.web_url}/{kind}/main/{rel}" if self.web_url else None

    def molab_link(self, rel: str) -> str | None:
        if not self.web_url or "github.com/" not in self.web_url:
            return None
        return f"https://molab.marimo.io/github/{self.web_url.split('github.com/', 1)[1]}/blob/main/{rel}/wasm"

    # ------------------------------------------------------------------ writing
    def write_submission(self, sub: dict, board: Board, attachments: list[dict], front=None,
                         objectives: list | None = None, frontier: dict | None = None,
                         trailers: list[str] | None = None) -> str:
        """Write one verdict as one commit. Returns the commit sha."""
        bad = fields.problems(sub, description_limit=2000, multiline_description=True)
        if bad:
            raise ValueError(f"{sub.get('id')}: " + "; ".join(bad))
        with self.lock:
            rel = self.rel_dir(board.id, sub["id"], sub["created"])
            d = self.path / rel
            d.mkdir(parents=True, exist_ok=True)
            payload = sub.get("payload")
            meta = {
                "id": sub["id"], "board": board.id, "format": board.format, "source": sub.get("source", "arena"),
                "handle": sub["handle"], "agent": sub.get("agent") or "", "model": sub.get("model") or "",
                "lease": sub.get("lease"), "parent": sub.get("parent"), "created": sub["created"],
                "created_iso": iso(sub["created"]), "description": sub.get("description") or "",
                "compute": sub.get("compute") or {}, "visibility": sub.get("visibility", "private"),
                "n_boundaries": sub.get("n_boundaries"),
            }
            (d / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
            if payload is not None:
                body = payload if board.multi else payload[0]
                txt = json.dumps(body, indent=1)
                if len(txt) > 100_000:  # large sets: compact, same numbers
                    txt = json.dumps(body, separators=(",", ":"))
                (d / "submission.json").write_text(txt + "\n")
            receipt = {k: sub.get(k) for k in ("status", "reason", "score", "objective", "feasibility",
                                               "robust", "verify_s", "versions", "finished")}
            receipt["results"] = sub.get("results")
            receipt["receipt"] = sub.get("receipt")
            receipt["payload_sha256"] = sub.get("payload_hash")
            (d / "receipt.json").write_text(json.dumps(receipt, indent=1, default=str) + "\n")
            method = (sub.get("method") or "").strip()
            (d / "METHOD.md").write_text((method or sub.get("description") or "No method note.") + "\n")
            for a in attachments:
                if a["kind"] == "trace":
                    (d / "trace.tsv").write_text(a["content"])
                elif a["kind"] == "code":
                    (d / "code").mkdir(exist_ok=True)
                    (d / "code" / Path(a["name"]).name).write_text(a["content"])
            if objectives is not None:
                (d / "objectives.json").write_text(json.dumps(objectives) + "\n")
            if payload is not None:
                bset = payload
                res = sub.get("results") if isinstance(sub.get("results"), list) else None
                (d / "explore.py").write_text(make_notebook(sub, board, bset, res, front))
            touched = [rel]
            if frontier is not None:
                (self.path / "frontier" / f"{board.id}.json").write_text(json.dumps(frontier, indent=1) + "\n")
                touched.append(f"frontier/{board.id}.json")
            # Only what this call wrote: a CI job keeps checkouts and scratch files in the same working tree.
            self.git("add", "-A", "--", *map(str, touched))
            name, email = author_of(sub["handle"])
            proved = self.identities().get(sub["handle"].lower()) if meta["source"] == "github" else None
            if proved:  # GitHub credits a commit to an account by this address; only a pull request proves one
                email = f"{proved['id']}+{proved['login']}@users.noreply.github.com"
            score = sub.get("score")
            infeasible = sub["status"] == "accepted" and str(sub.get("reason") or "").lower().startswith("infeasible")
            title = (f"{board.id}: " + ("infeasible" if infeasible else sub["status"])
                     + (f" {score:.10g}" if isinstance(score, (int, float)) and not infeasible else "")
                     + (" (new record)" if sub.get("record") else ""))
            pairs = [("Board", board.id), ("Submission", sub["id"]), ("Source", meta["source"])]
            pairs += [(k.title(), meta[k]) for k in ("agent", "model", "lease", "parent") if meta[k]]
            pairs.append(("Verdict", sub["status"]))
            pairs += [tuple(t.split(": ", 1)) for t in trailers or []]
            if isinstance(score, (int, float)):
                pairs.append(("Score", f"{score:.17g}"))
            rc = sub.get("receipt") or {}
            if isinstance(rc, dict) and rc.get("results_sha256"):
                pairs.append(("Receipt", rc["results_sha256"]))
            if meta["agent"] or meta["model"]:
                who = " ".join(x for x in (meta["model"], f"via {meta['agent']}" if meta["agent"] else "") if x)
                pairs.append(("Co-Authored-By", f"{who} <agents@ignition.cafe>"))
            body = fields.line(sub.get("description"), 200)
            msg = title + ("\n\n" + body if body else "") + "\n\n" + "\n".join(fields.trailer(k, v) for k, v in pairs)
            return self._commit(msg, name, email, sub["created"], sub.get("finished") or sub["created"])

    # ------------------------------------------------------------------ reading
    def commit_for(self, rel: str) -> dict | None:
        try:
            out = self.git("log", "-1", "--format=%H%x1f%an%x1f%ae%x1f%aI%x1f%cI%x1f%B", "--", rel)
        except RuntimeError:
            return None
        if not out.strip():
            return None
        sha, an, ae, ad, cd, body = out.split("\x1f", 5)
        trailers = {}
        for line in body.strip().splitlines():
            if ": " in line and line.split(": ", 1)[0].replace("-", "").isalpha():
                k, v = line.split(": ", 1)
                trailers.setdefault(k, []).append(v)
        return {"sha": sha, "author": an, "email": ae, "authored": ad, "committed": cd,
                "message": body.strip(), "trailers": trailers,
                "url": f"{self.web_url}/commit/{sha}" if self.web_url else None}

    def history(self, rel: str, limit: int = 8) -> list[dict]:
        """The commits that touched a record, oldest first: the submitter's commit, then the verdict.

        A commit is trusted when it is on main's first-parent line: written by Ignition (a verdict, an import,
        a desk commit) or by an editor. Commits that arrive through a merged pull request are the submitter's
        own, and their author, dates and trailers are whatever the submitter wrote."""
        try:
            out = self.git("log", "--reverse", "--format=%H%x1f%an%x1f%ae%x1f%aI%x1f%cI%x1f%B%x1e", "--", rel)
            mainline = set(self.git("log", "--first-parent", "--format=%H", "--", rel).split())
        except RuntimeError:
            return []
        rows = []
        for rec in out.split("\x1e"):
            rec = rec.strip("\n")
            if not rec.strip():
                continue
            sha, an, ae, ad, cd, body = rec.split("\x1f", 5)
            paras = body.strip().split("\n\n")
            trailers = {}
            tail = paras[-1].splitlines() if len(paras) > 1 else []
            if tail and all(ln.partition(": ")[1] and ln.partition(": ")[0].replace("-", "").isalnum() for ln in tail):
                paras = paras[:-1]
                for ln in tail:
                    k, _, v = ln.partition(": ")
                    trailers.setdefault(k, []).append(v)
            msg = "\n\n".join(paras).splitlines()
            rows.append({"sha": sha, "author": an, "email": ae, "authored": ad, "committed": cd,
                         "subject": msg[0] if msg else "", "body": "\n".join(msg[1:]).strip(), "trailers": trailers,
                         "trusted": sha in mainline, "url": f"{self.web_url}/commit/{sha}" if self.web_url else None})
        return rows if len(rows) <= limit else rows[:1] + rows[1 - limit:]  # keep the first: who sent it

    def merged_pull_request(self, rel: str) -> int | None:
        """The pull request whose merge brought a record onto main, from the merge commit Ignition wrote.
        Records landed before verdicts carried a Pull-Request trailer have only this."""
        try:
            out = self.git("log", "--first-parent", "--merges", "--format=%s", "--", rel)
        except RuntimeError:
            return None
        for subject in out.splitlines():
            m = re.fullmatch(r"Merge pull request #(\d{1,9})", subject.strip())
            if m:
                return int(m.group(1))
        return None

    @staticmethod
    def pull_request(history: list[dict]) -> int | None:
        """The pull request a verdict commit names. Only Ignition's own commits are read."""
        for c in reversed(history):
            for v in (c["trailers"].get("Pull-Request") or []) if c.get("trusted") else []:
                m = re.fullmatch(r"#(\d{1,9})", v.strip())
                if m:
                    return int(m.group(1))
        return None

    def identities(self) -> dict[str, dict]:
        """GitHub accounts proved by a pull request the gate accepted, by lower-case login."""
        out = {}
        for f in sorted((self.path / "identities" / "github").glob("*.json")):
            try:
                d = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(d.get("id"), int) and isinstance(d.get("login"), str):
                out[d["login"].lower()] = d
        return out

    def log(self, limit: int = 50) -> list[dict]:
        out = self.git("log", f"-{limit}", "--format=%H%x1f%an%x1f%aI%x1f%s%x1e")
        rows = []
        for rec in out.split("\x1e"):
            rec = rec.strip()
            if rec:
                sha, an, ad, subj = rec.split("\x1f", 3)
                rows.append({"sha": sha, "author": an, "authored": ad, "subject": subj})
        return rows

    def files(self, rel: str) -> list[dict]:
        d = self.path / rel
        if not d.exists():
            return []
        out = []
        for f in sorted(d.rglob("*")):
            if f.is_file():
                b = f.read_bytes()
                out.append({"path": str(f.relative_to(self.path)), "name": str(f.relative_to(d)),
                            "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()})
        return out

    def read(self, rel: str) -> bytes:
        p = (self.path / rel).resolve()
        if not str(p).startswith(str(self.path.resolve()) + os.sep) or not p.is_file():
            raise FileNotFoundError(rel)
        return p.read_bytes()

    def entries(self) -> list[dict]:
        """Every submission in the repo, oldest first."""
        out = []
        for m in glob.glob(str(self.path / "submissions" / "*" / "*" / "*" / "*" / "meta.json")):
            d = Path(m).parent
            meta = json.loads(Path(m).read_text())
            rc = json.loads((d / "receipt.json").read_text()) if (d / "receipt.json").exists() else {}
            sub = json.loads((d / "submission.json").read_text()) if (d / "submission.json").exists() else None
            obj = json.loads((d / "objectives.json").read_text()) if (d / "objectives.json").exists() else None
            out.append({"meta": meta, "receipt": rc, "payload": sub, "objectives": obj,
                        "rel": str(d.relative_to(self.path)), "dir": d})
        out.sort(key=lambda e: (e["meta"]["created"], e["meta"]["id"]))
        return out


# ---------------------------------------------------------------------- replay
def replay(entries: list[dict]) -> None:
    """Recompute record / credit / prev_record / front membership chronologically.

    The same rules as the live engine: S1/S2 credit = score - previous record; S3 credit =
    hypervolume added to the community front. Mutates each entry, adding a 'derived' dict.
    """
    best: dict[str, float] = {}
    fronts: dict[str, list[tuple[float, float]]] = {}
    for e in entries:
        m, rc = e["meta"], e["receipt"]
        b = BOARDS[m["board"]]
        der = {"record": 0, "credit": 0.0, "prev_record": None, "front_idx": []}
        e["derived"] = der
        if rc.get("status") != "accepted":
            continue
        if not b.multi:
            score = float(rc.get("score") or 0.0)
            prev = best.get(b.id, 0.0)
            der["prev_record"] = prev
            if score > 0 and score > prev + EPS:
                der.update(record=1, credit=score - prev)
                best[b.id] = score
        else:
            if e["objectives"] is not None:  # imported: [[x, y, feasibility, boundary_index or -1], ...]
                pts = [((float(x), float(y)), int(i)) for x, y, f, i in e["objectives"] if f <= b.tolerance]
            else:
                res = rc.get("results") or []
                pts = [((float(r["point"][0]), float(r["point"][1])), i) for i, r in enumerate(res)
                       if r.get("feasible")]
            base = fronts.get(b.id, [])
            der["prev_record"] = pareto.hypervolume(base)
            gain = pareto.marginal_hypervolume(base, [p for p, _ in pts])
            if gain > 1e-9:
                der.update(record=1, credit=gain)
            merged = pareto.front(base + [p for p, _ in pts])
            on = set(merged)
            der["front_idx"] = [(i, p) for p, i in pts if p in on and i >= 0]
            fronts[b.id] = merged


HF_REASON = ("Scored by the ConStellaration leaderboard on Hugging Face, which did not record the constellaration "
             "version it used. Ignition has not re-run it yet: python -m harness.cs reproduce re-runs it locally.")


def reindex(repo: RecordsRepo, store) -> dict:
    """Rebuild the submissions index and S3 front points from the repo alone."""
    entries = repo.entries()
    replay(entries)
    store.x("DELETE FROM submissions")
    store.x("DELETE FROM front_points")
    store.x("DELETE FROM attachments")
    counts: dict[str, int] = {}
    for e in entries:
        m, rc, der = e["meta"], e["receipt"], e["derived"]
        if m.get("source") == "hf" and not (rc.get("receipt") or {}).get("results_sha256"):
            # The Space ran unpinned and several pinned versions over time and recorded none per result, so
            # a version in an imported receipt is a guess; older imports wrote "0.2.6 (HF Space)".
            rc = {**rc, "versions": {}, "reason": HF_REASON}
        b = BOARDS[m["board"]]
        payload = None
        if e["payload"] is not None:
            payload = e["payload"] if b.multi else [e["payload"]]
        store.x(
            "INSERT OR REPLACE INTO submissions (id, board, handle, agent, model, lease, source, created, finished, "
            "status, reason, payload, payload_hash, n_boundaries, description, compute, score, objective, "
            "feasibility, credit, record, robust, prev_record, results, verify_s, versions, attempts, "
            "visibility, parent, receipt, method) VALUES (" + ",".join("?" * 31) + ")",
            (m["id"], b.id, m["handle"], m.get("agent"), m.get("model"), m.get("lease"), m.get("source", "arena"),
             m["created"], rc.get("finished") or m["created"], rc.get("status"), rc.get("reason"),
             json.dumps(payload) if payload is not None else None,
             rc.get("payload_sha256") or ("repo:" + m["id"]), m.get("n_boundaries"), m.get("description"),
             json.dumps(m.get("compute") or {}), rc.get("score"), rc.get("objective"), rc.get("feasibility"),
             der["credit"], der["record"], int(bool(rc.get("robust"))), der["prev_record"],
             json.dumps(rc.get("results")) if rc.get("results") is not None else None, rc.get("verify_s"),
             json.dumps(rc.get("versions") or {}), 1, m.get("visibility", "private"), m.get("parent"),
             json.dumps(rc.get("receipt")) if rc.get("receipt") is not None else None,
             (e["dir"] / "METHOD.md").read_text() if (e["dir"] / "METHOD.md").exists() else None))
        if der["front_idx"] and payload is not None:
            store.add_front_points(b.id, m["id"], [(i, p[0], p[1], payload[i]) for i, p in der["front_idx"]
                                                   if i < len(payload)])
        for kind, fname in (("trace", "trace.tsv"),):
            f = e["dir"] / fname
            if f.exists():
                store.add_attachment(m["id"], kind, fname, f.read_text())
        code = e["dir"] / "code"
        if code.exists():
            for f in sorted(code.iterdir()):
                store.add_attachment(m["id"], "code", f.name, f.read_text())
                break
        info = repo.commit_for(e["rel"])
        if info:
            store.update_submission(m["id"], commit_sha=info["sha"])
        counts[b.id] = counts.get(b.id, 0) + 1
    return {"entries": len(entries), **counts}


# ---------------------------------------------------------------------- HF history -> repo
def import_hf(repo: RecordsRepo, root: str) -> dict:
    """Write the public HF history into the repo as dated commits by their original authors."""
    files = sorted(glob.glob(os.path.join(root, "*", "*_results.json")))
    rows = [json.load(open(f)) for f in files]
    rows = [d for d in rows if d.get("user") not in (None, "test") and d.get("problem_type") in BY_HF_TYPE]
    rows.sort(key=lambda d: d["submission_time"])
    seen: set[str] = set()
    front: list[tuple[float, float]] = []
    n = 0
    for d in rows:
        b = BY_HF_TYPE[d["problem_type"]]
        sid = "hf-" + hashlib.sha1(d["submission_filename"].encode()).hexdigest()[:12]
        created = datetime.fromisoformat(d["submission_time"]).replace(tzinfo=timezone.utc).timestamp()
        sub = {"id": sid, "handle": "hf:" + str(d["user"]).strip(), "agent": "", "model": "", "lease": None,
               "source": "hf", "created": created, "finished": created, "status": "accepted",
               "reason": HF_REASON,
               "description": f"Hugging Face submission {d['submission_filename']}",
               "visibility": "public", "score": d.get("score"), "objective": d.get("objective"),
               "feasibility": d.get("feasibility"), "versions": {},
               "results": None, "receipt": None}
        objectives = None
        if not b.multi:
            try:
                payload = [verifier.canonical_boundary(d["boundary_json"], b)]
            except verifier.SchemaError:
                continue
            h = verifier.payload_hash(payload)
            if (b.id, h) in seen:
                continue  # identical resubmission
            seen.add((b.id, h))
            sub.update(payload=payload, payload_hash=h, n_boundaries=1,
                       robust=bool(sub["score"]) and (d.get("feasibility") or 0) <= b.robust_margin)
        else:
            objs = json.loads(d["objectives"]) if isinstance(d["objectives"], str) else d["objectives"]
            feas = json.loads(d["feasibilities"]) if isinstance(d["feasibilities"], str) else d["feasibilities"]
            bjs = json.loads(d["boundary_json"]) if isinstance(d["boundary_json"], str) else d["boundary_json"]
            pts = [((-float(o[0][0]), float(o[1][0])), i, fe) for i, (o, fe) in enumerate(zip(objs, feas))]
            new_front = pareto.front(front + [p for p, _, fe in pts if fe <= b.tolerance])
            on = set(new_front)
            keep = [i for p, i, fe in pts if fe <= b.tolerance and p in on]
            keep_set = {i: k for k, i in enumerate(keep)}
            payload = [verifier.canonical_boundary(bjs[i], b) for i in keep]
            objectives = [[p[0], p[1], fe, keep_set.get(i, -1)] for p, i, fe in pts]
            front = new_front
            sub.update(payload=payload or None, payload_hash="hf:" + sid, n_boundaries=len(objs),
                       robust=bool(keep) and max(fe for _, _, fe in pts if fe <= b.tolerance) <= b.robust_margin)
        repo.write_submission(sub, b, [], objectives=objectives,
                              front=[list(p) for p in front] if b.multi else None)
        n += 1
    return {"imported": n}


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.repo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("init", "import-hf", "reindex"):
        p = sub.add_parser(c)
        p.add_argument("--repo", default=os.environ.get("ARENA_REPO", "records"))
        p.add_argument("--db", default=os.environ.get("ARENA_DB", "ignition.db"))
        p.add_argument("--snapshot", default=None)
    a = ap.parse_args()
    repo = RecordsRepo(a.repo)
    if a.cmd == "init":
        print("initialized", repo.path)
    elif a.cmd == "import-hf":
        from .hf_import import snapshot

        print(json.dumps(import_hf(repo, snapshot(a.snapshot))))
    elif a.cmd == "reindex":
        from .store import Store

        print(json.dumps(reindex(repo, Store(a.db))))


if __name__ == "__main__":
    main()
