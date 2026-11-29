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
import io
import json
import os
import re
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import engine, fields, pareto, rerun, scratch, verifier
from .boards import BOARDS, BY_HF_TYPE, Board
from .formats import FORMATS
from .notebooks import make_notebook

BOT_NAME, BOT_EMAIL = "Ignition verifier", "verifier@ignition.cafe"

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
`verifier.lock.json` twice and signs the receipt. It then lands your files and the verdict as one new commit by
your GitHub account, with your credit, and closes the pull request. Rejected results land too: a documented dead
end is a result.

## Check a result yourself

    gh attestation verify submissions/<track>/<yyyy>/<mm>/<id>/verification/part-000.json -R stubbi/ignition-records
    python -m harness.cs reproduce <submission id>     # in the code repository

## Licence

CC BY 4.0. History imported from the Hugging Face ConStellaration benchmark keeps its original authors and times.
"""


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


class BadRecord(ValueError):
    pass


RECORD_FILES = ("meta.json", "submission.json", "receipt.json", "objectives.json", "METHOD.md", "trace.tsv",
                "explore.py")


def odd_kind(p: Path) -> str | None:
    """What p is when it is neither a regular file nor a directory (a link, a pipe, a device), else None."""
    try:
        mode = os.lstat(p).st_mode
    except FileNotFoundError:
        return None
    if stat.S_ISREG(mode) or stat.S_ISDIR(mode):
        return None
    return ("a symbolic link" if stat.S_ISLNK(mode) else "a named pipe" if stat.S_ISFIFO(mode)
            else "a socket" if stat.S_ISSOCK(mode) else "a device file")


def odd_files(root: Path, d: Path) -> list[str]:
    """Every path from root down to d, and everything under d, that is not a regular file or a directory."""
    out = []
    rel = d.relative_to(root)
    for k in range(1, len(rel.parts) + 1):
        p = root.joinpath(*rel.parts[:k])
        if odd_kind(p):
            out.append(f"{p.relative_to(root)} is {odd_kind(p)}")
    if out:
        return out
    for top, dirs, files in os.walk(d):  # does not follow links; a link to a folder is listed in dirs
        for name in sorted(dirs + files):
            p = Path(top, name)
            if odd_kind(p):
                out.append(f"{p.relative_to(root)} is {odd_kind(p)}")
    return out


def _number(v) -> bool:
    return v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))


def _check_entry(meta, rc, obj) -> None:
    """The shapes replay and reindex rely on; anything else would stop them for every record."""
    if not isinstance(meta, dict) or not isinstance(meta.get("id"), str) or meta.get("board") not in BOARDS:
        raise BadRecord("meta.json must be an object with an id and a known board")
    if not isinstance(meta.get("handle"), str) or not _number(meta.get("created")) or meta.get("created") is None:
        raise BadRecord("meta.json must have a handle and a numeric created time")
    if not isinstance(rc, dict) or not all(_number(rc.get(k)) for k in ("score", "objective", "feasibility")):
        raise BadRecord("receipt.json must be an object with numeric score, objective and feasibility")
    if obj is not None and not (isinstance(obj, list) and all(
            isinstance(p, list) and len(p) == 4 and all(_number(x) and x is not None for x in p) for p in obj)):
        raise BadRecord("objectives.json must be a list of [x, y, feasibility, index]")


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
    read_only = False  # a desk's mirror: the GitHub workflows are the only writer
    WRITES = {"add", "commit", "push", "merge", "rm", "mv", "tag", "rebase", "cherry-pick", "am", "apply", "stash",
              "clean", "checkout", "switch", "restore", "reset", "pull"}

    def git(self, *args: str, env: dict | None = None) -> str:
        if self.read_only and args and args[0] in self.WRITES:
            raise PermissionError(f"the records repository is read-only here (git {args[0]}): it changes only "
                                  "through pull requests")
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

    def dir_for(self, board_id: str, sid: str, created: float) -> str:
        """The folder a submission already has, else the one its time gives. A pull request names its folder
        before it lands, and land then records the landing time, which can fall in another month."""
        found = sorted(glob.glob(str(self.path / "submissions" / board_id / "*" / "*" / sid)))
        return str(Path(found[0]).relative_to(self.path)) if found else self.rel_dir(board_id, sid, created)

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
        """Write one verdict as one commit by its solver. Returns the commit sha."""
        with self.lock:
            msg = self.stage_submission(sub, board, attachments, front, objectives, frontier, trailers)
            name, email = author_of(sub["handle"])
            proved = self.identities().get(sub["handle"].lower()) if sub.get("source") == "github" else None
            if proved:  # GitHub credits a commit to an account by this address; only a pull request proves one
                email = f"{proved['id']}+{proved['login']}@users.noreply.github.com"
            return self._commit(msg, name, email, sub["created"], sub.get("finished") or sub["created"])

    def stage_submission(self, sub: dict, board: Board, attachments: list[dict], front=None,
                         objectives: list | None = None, frontier: dict | None = None,
                         trailers: list[str] | None = None) -> str:
        """Write and stage one verdict's files without committing. Returns its commit message."""
        bad = fields.problems(sub, description_limit=2000, multiline_description=True)
        if bad:
            raise ValueError(f"{sub.get('id')}: " + "; ".join(bad))
        with self.lock:
            rel = self.dir_for(board.id, sub["id"], sub["created"])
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
            return title + ("\n\n" + body if body else "") + "\n\n" + "\n".join(fields.trailer(k, v) for k, v in pairs)

    # ------------------------------------------------------------------ reading
    def commit_for(self, rel: str, rev: str = "HEAD") -> dict | None:
        try:
            out = self.git("log", "-1", "--format=%H%x1f%an%x1f%ae%x1f%aI%x1f%cI%x1f%B", rev, "--", rel)
        except RuntimeError:
            return None
        if not out.strip():
            return None
        sha, an, ae, ad, cd, body = out.split("\x1f", 5)
        trailers = {}
        paras = body.strip().split("\n\n")
        for line in paras[-1].splitlines() if len(paras) > 1 else []:  # trailers are the last paragraph only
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
            if f.is_file() and not odd_kind(f):
                b = f.read_bytes()
                out.append({"path": str(f.relative_to(self.path)), "name": str(f.relative_to(d)),
                            "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()})
        return out

    def read(self, rel: str) -> bytes:
        p = (self.path / rel).resolve()
        if not str(p).startswith(str(self.path.resolve()) + os.sep) or not p.is_file():
            raise FileNotFoundError(rel)
        return p.read_bytes()

    def entries(self, skipped: list | None = None) -> list[dict]:
        """Every submission in the repo, oldest first. A record that cannot be read (a link or another file that is
        not a plain file, broken JSON, wrong types) is left out, printed to stderr and added to skipped, so one bad
        record never stops the index or the site build."""
        return self._entries(self.path, sorted(Path(m).parent for m in glob.glob(
            str(self.path / "submissions" / "*" / "*" / "*" / "*" / "meta.json"))), skipped)

    def entries_at(self, rev: str, rels: list[str], root: Path, skipped: list | None = None) -> list[dict]:
        """The submissions in these directories as they are at commit `rev`, without moving the working tree: they
        are extracted under root (which must outlive the entries) and checked exactly as entries() checks them."""
        import tarfile

        there = set(self.git("ls-tree", "-d", "--name-only", rev, "--", *rels).split("\n")) if rels else set()
        rels = [r for r in rels if r in there]  # a removed directory has nothing to read
        if rels:
            tar = subprocess.run(["git", "-C", str(self.path), "archive", "--format=tar", rev, "--", *rels],
                                 capture_output=True, check=True).stdout
            with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
                for m in tf.getmembers():
                    name = m.name.rstrip("/")
                    if m.name.startswith("/") or ".." in Path(name).parts or name.split("/")[0] != "submissions":
                        raise BadRecord(f"unexpected path {m.name!r} in the records")
                    if m.issym() or m.islnk():  # kept as a plain marker file so the record is refused, not followed
                        (root / m.name).parent.mkdir(parents=True, exist_ok=True)
                        os.symlink("/nonexistent", root / m.name)
                        continue
                    tf.extract(m, root)
        return self._entries(root, [root / r for r in rels if (root / r / "meta.json").exists()], skipped)

    def _entries(self, root: Path, dirs: list[Path], skipped: list | None) -> list[dict]:
        out = []
        for d in dirs:
            rel = str(d.relative_to(root))
            try:
                out.append(self._entry(d, rel, root))
            except (BadRecord, OSError, ValueError, KeyError, TypeError) as err:
                print(f"skipped {rel}: {err}", file=sys.stderr)
                if skipped is not None:
                    skipped.append({"dir": rel, "reason": str(err)})
        out.sort(key=lambda e: (e["meta"]["created"], e["meta"]["id"]))
        return out

    def _entry(self, d: Path, rel: str, root: Path | None = None) -> dict:
        odd = odd_files(root or self.path, d)
        files = [d / n for n in RECORD_FILES] + (sorted((d / "code").iterdir()) if (d / "code").is_dir() else [])
        odd += [f"{f.relative_to(root or self.path)} is a folder" for f in files if f.is_dir()]
        if odd:
            raise BadRecord(", not a plain file; ".join(odd[:3]) + ", not a plain file")

        def load(name: str, default=None):
            try:
                return json.loads((d / name).read_text()) if (d / name).exists() else default
            except ValueError as err:
                raise BadRecord(f"{name} is not valid JSON ({err})") from None

        meta, rc, sub, obj = load("meta.json"), load("receipt.json", {}), load("submission.json"), load("objectives.json")
        _check_entry(meta, rc, obj)
        e = {"meta": meta, "receipt": rc, "payload": sub, "objectives": obj,
             "rel": rel, "dir": d, "rerun": None, "rerun_overrides": {}}
        if meta.get("source") == "hf":
            done = rerun.load(d)
            e["rerun"] = rerun.summary(e, done)
            e["rerun_overrides"] = rerun.overrides(e, done)
        return e


# ---------------------------------------------------------------------- replay
def replay(entries: list[dict], best: dict[str, float] | None = None,
           fronts: dict[str, list[tuple[float, float]]] | None = None) -> None:
    """Recompute record / credit / prev_record / front membership chronologically.

    The engine's record rule (engine.single_record, engine.multi_record), in landing order, so a tie stays with
    the entry that landed first: S1/S2 credit = score - previous record; S3 credit = hypervolume added to the
    community front. Mutates each entry, adding a 'derived' dict. `best` and `fronts` are the state before the
    first entry (empty for the whole history).
    Where our verifier completed a re-run of an imported boundary (matched or differs), its numbers replace the
    imported ones; any other outcome keeps the imported numbers.
    """
    best = dict(best or {})
    fronts = {k: list(v) for k, v in (fronts or {}).items()}
    for e in entries:
        m, rc = e["meta"], e["receipt"]
        b = BOARDS[m["board"]]
        der = {"record": 0, "credit": 0.0, "prev_record": None, "front_idx": []}
        e["derived"] = der
        if rc.get("status") != "accepted":
            continue
        ov = e.get("rerun_overrides") or {}
        if not b.multi:
            score = float(rc.get("score") or 0.0)
            if 0 in ov:
                score = ov[0][2]
            der["score"] = score
            prev = best.get(b.id, 0.0)
            der["prev_record"] = prev
            record, credit = engine.single_record(score, prev)
            if record:
                der.update(record=1, credit=credit)
                best[b.id] = score
        else:
            if e["objectives"] is not None:  # imported: [[x, y, feasibility, boundary_index or -1], ...]
                pts = []
                for x, y, f, i in e["objectives"]:
                    i = int(i)
                    if i in ov:
                        if ov[i][3]:
                            pts.append(((ov[i][0], ov[i][1]), i))
                    elif f <= b.tolerance:
                        pts.append(((float(x), float(y)), i))
            else:
                res = rc.get("results") or []
                pts = [((float(r["point"][0]), float(r["point"][1])), i) for i, r in enumerate(res)
                       if r.get("feasible")]
            base = fronts.get(b.id, [])
            der["prev_record"] = pareto.hypervolume(base)
            record, credit = engine.multi_record(pareto.marginal_hypervolume(base, [p for p, _ in pts]))
            if record:
                der.update(record=1, credit=credit)
            merged = pareto.front(base + [p for p, _ in pts])
            on = set(merged)
            der["front_idx"] = [(i, p) for p, i in pts if p in on and i >= 0]
            fronts[b.id] = merged


HF_REASON = ("Scored by the ConStellaration leaderboard on Hugging Face, which did not record the constellaration "
             "version it used. Ignition has not re-run it yet: python -m harness.cs reproduce re-runs it locally.")


def reindex(repo: RecordsRepo, store) -> dict:
    """Rebuild the submissions index and S3 front points from the repo. Records that cannot be read or indexed
    are left out and listed under "skipped".

    The new index is built in a separate database and compared with the current one there; _swap_in then writes
    only what differs, a few records per transaction, so no write holds the database for the seconds a copy of
    the whole index takes. Submissions that are not in the repo and not committed yet
    (queued, running, or private desk verdicts) are kept."""
    import shutil

    from .store import Store

    tmp = scratch.make("index")
    try:
        fresh = Store(tmp / "index.db")
        try:
            skipped: list[dict] = []
            entries = repo.entries(skipped)
            replay(entries)
            counts = _fill(repo, fresh, entries, skipped=skipped)
            fresh.x("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            fresh.close()
        rows, parts, gone = _differences(store, tmp / "index.db")
        _swap_in(store, tmp / "index.db", rows, parts, gone)
        counts["rewritten"] = len(rows | parts | gone)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return counts


DESK_ROW = "(source = 'arena' AND commit_sha IS NULL)"  # a desk's own submission: never one from the records
# What one swap transaction copies at most (a record with more goes in one of its own): measured on the real
# records, 1000 front points (about 10 MB of boundaries) or 142 S3 rows held the database about 1 s.
SWAP_ROWS = 300
SWAP_BYTES = 4_000_000
INDEXED = {"submissions": "id", "front_points": "submission", "attachments": "submission"}


def _differences(store, built: Path, only: set[str] | None = None) -> tuple[set[str], set[str], set[str]]:
    """What the index built at `built` changes in the store, among the ids `only` (default: every record of either):
    ids whose submission row is new or differs, ids whose front points or attachments differ, and ids of records
    the build no longer has. Read on a connection of its own: the store answers meanwhile."""
    import sqlite3

    from .store import BUSY_S

    con = sqlite3.connect(store.path, timeout=BUSY_S)
    try:
        con.execute("ATTACH DATABASE ? AS fresh", (str(built),))
        con.execute("CREATE TEMP TABLE scope (id TEXT PRIMARY KEY)")
        if only is None:
            con.execute(f"INSERT INTO temp.scope SELECT id FROM main.submissions WHERE NOT {DESK_ROW} "
                        "UNION SELECT id FROM fresh.submissions")
        else:
            con.executemany("INSERT OR IGNORE INTO temp.scope VALUES (?)", [(i,) for i in only])
        cols = [r[1] for r in con.execute("PRAGMA fresh.table_info(submissions)")]
        both = ", ".join(f"f.{c}" for c in cols), ", ".join(f"m.{c}" for c in cols)
        rows = {r[0] for r in con.execute(
            f"SELECT f.id FROM fresh.submissions f LEFT JOIN main.submissions m ON m.id = f.id "
            f"WHERE f.id IN (SELECT id FROM temp.scope) AND (m.id IS NULL OR ({both[0]}) IS NOT ({both[1]}))")}
        parts: set[str] = set()
        for table, keys in (("front_points", "board, submission, idx, x, y"),
                            ("attachments", "submission, kind, name, sha256")):
            for a, b in (("fresh", "main"), ("main", "fresh")):
                parts |= {r[0] for r in con.execute(
                    f"SELECT submission FROM (SELECT {keys} FROM {a}.{table} WHERE submission IN "
                    f"(SELECT id FROM temp.scope) EXCEPT SELECT {keys} FROM {b}.{table} WHERE submission IN "
                    "(SELECT id FROM temp.scope))")}
        gone = {r[0] for r in con.execute(
            f"SELECT id FROM main.submissions WHERE id IN (SELECT id FROM temp.scope) AND NOT {DESK_ROW} "
            "AND id NOT IN (SELECT id FROM fresh.submissions)")}
    finally:
        con.close()
    return rows, parts - gone, gone


def _swap_in(store, built: Path, rows: set[str], parts: set[str], gone: set[str]) -> None:
    """Copies what changed from the index built at `built`, in transactions of at most SWAP_ROWS rows and
    SWAP_BYTES bytes, so none holds the database long. First the front points and attachments of `parts` (those of
    `gone` deleted), a few records at a time; then the submission rows one track at a time, so a track's records
    and credit chain change together (a track with more changed rows than one transaction holds changes in
    parts)."""
    if not rows and not parts and not gone:
        return
    from collections import Counter

    def chunks(ids: list[str], rows_of: dict[str, int], bytes_of: dict[str, int]):
        batch, n, size = [], 0, 0
        for i in ids:
            if batch and (n + rows_of[i] > SWAP_ROWS or size + bytes_of[i] > SWAP_BYTES):
                yield batch
                batch, n, size = [], 0, 0
            batch.append(i)
            n, size = n + rows_of[i], size + bytes_of[i]
        if batch:
            yield batch

    with store._held():
        db = store._db
        db.execute("ATTACH DATABASE ? AS fresh", (str(built),))
        try:
            every = json.dumps(sorted(rows | parts | gone))
            track: dict[str, str] = {}
            for schema in ("main", "fresh"):
                track.update({r[0]: r[1] for r in db.execute(
                    f"SELECT id, board FROM {schema}.submissions WHERE id IN (SELECT value FROM json_each(?))",
                    (every,))})
            cost: Counter = Counter()  # rows and bytes of each record's parts, here and in the build
            size: Counter = Counter()
            for schema in ("main", "fresh"):
                for table, blob in (("front_points", "boundary"), ("attachments", "content")):
                    for r in db.execute(f"SELECT submission, COUNT(*), SUM(length({blob})) FROM {schema}.{table} "
                                        "WHERE submission IN (SELECT value FROM json_each(?)) GROUP BY submission",
                                        (every,)):
                        cost[r[0]] += r[1]
                        size[r[0]] += r[2] or 0
            row_size: Counter = Counter()
            for r in db.execute("SELECT id, COALESCE(length(payload), 0) + COALESCE(length(results), 0) + "
                                "COALESCE(length(receipt), 0) + COALESCE(length(method), 0) FROM fresh.submissions "
                                "WHERE id IN (SELECT value FROM json_each(?))", (every,)):
                row_size[r[0]] = r[1]

            def copy(tables: tuple[str, ...], ids: list[str]) -> None:
                j = json.dumps(ids)
                with store.tx():
                    for table in tables:
                        col = INDEXED[table]
                        cols = ",".join(r[1] for r in db.execute(f"PRAGMA fresh.table_info({table})"))
                        db.execute(f"DELETE FROM main.{table} WHERE {col} IN (SELECT value FROM json_each(?))", (j,))
                        db.execute(f"INSERT INTO main.{table} ({cols}) SELECT {cols} FROM fresh.{table} "
                                   f"WHERE {col} IN (SELECT value FROM json_each(?))", (j,))

            def order(ids) -> list[str]:
                return sorted(ids, key=lambda i: (track.get(i, ""), i))

            for batch in chunks(order(parts | gone), {i: max(1, cost[i]) for i in parts | gone}, size):
                copy(("front_points", "attachments"), batch)
            for board in sorted({track.get(i, "") for i in rows | gone}):
                ids = order(i for i in rows | gone if track.get(i, "") == board)
                for batch in chunks(ids, dict.fromkeys(ids, 1), row_size):
                    copy(("submissions",), batch)
        finally:
            db.execute("DETACH DATABASE fresh")


class NeedsFullIndex(Exception):
    """The change cannot be applied on top of the current index: rebuild it from the whole history."""


MAX_REPLAY = 300  # entries re-read for one incremental sync; past this a full rebuild is as cheap


def index_changed(repo: RecordsRepo, store, rev: str, changed: list[str], max_replay: int = MAX_REPLAY) -> dict:
    """Index submission directories that are new or changed at commit `rev`, on top of an index that is complete
    up to the commit before. Credit is replayed per track from the earliest changed entry, with every indexed
    entry after it read again, so the result equals a full reindex whether an entry lands last, out of order, or
    gains a re-run. Raises NeedsFullIndex when that would re-read more than max_replay entries. One short
    transaction: readers wait milliseconds, not the seconds a full swap takes."""
    import shutil

    root = scratch.make("entries")
    try:
        skipped: list[dict] = []
        new = repo.entries_at(rev, changed, root, skipped)
        ids = {e["meta"]["id"] for e in new} | {Path(x["dir"]).name for x in skipped}
        # Where each track's history changes: the earliest new entry, or where a changed entry used to be.
        start: dict[str, tuple] = {}
        old = store.q(f"SELECT id, board, created FROM submissions WHERE commit_sha IS NOT NULL AND id IN "
                      f"({','.join('?' * len(ids))})", tuple(ids)) if ids else []
        for b, key in [(e["meta"]["board"], (e["meta"]["created"], e["meta"]["id"])) for e in new] + \
                [(r["board"], (r["created"], r["id"])) for r in old]:
            start[b] = min(start.get(b, key), key)
        where = {r.split("/")[-1]: r for r in _submission_dirs(repo, rev)}
        later, best, fronts = [], {}, {}
        for b, (t0, i0) in sorted(start.items()):
            after = " AND (s.created > ? OR (s.created = ? AND s.id >= ?))"
            before = " AND (s.created < ? OR (s.created = ? AND s.id < ?))"
            rows = store.q("SELECT s.id FROM submissions s WHERE s.board=? AND s.commit_sha IS NOT NULL" + after,
                           (b, t0, t0, i0))
            later += [where[r["id"]] for r in rows if r["id"] not in ids and r["id"] in where]
            if BOARDS[b].multi:
                fronts[b] = pareto.front([(r["x"], r["y"]) for r in store.q(
                    "SELECT f.x, f.y FROM front_points f JOIN submissions s ON s.id = f.submission "
                    "WHERE f.board=? AND s.commit_sha IS NOT NULL" + before, (b, t0, t0, i0))])
            else:
                m = store.q("SELECT MAX(s.score) m FROM submissions s WHERE s.board=? AND s.record=1 "
                            "AND s.commit_sha IS NOT NULL" + before, (b, t0, t0, i0))[0]["m"]
                if m is not None:
                    best[b] = m
        if len(later) + len(changed) > max_replay:
            raise NeedsFullIndex(f"{len(later) + len(changed)} entries to replay")
        entries = sorted(new + repo.entries_at(rev, later, root, skipped),
                         key=lambda e: (e["meta"]["created"], e["meta"]["id"]))
        replay(entries, best, fronts)
        from .store import Store

        fresh = Store(root / "index.db")  # built outside the store: reading files and git needs no lock
        try:
            counts = _fill(repo, fresh, entries, rev=rev, skipped=skipped)
        finally:
            fresh.close()
        touched = ids | {e["meta"]["id"] for e in entries}
        _swap_in(store, root / "index.db", *_differences(store, root / "index.db", only=touched))
        counts["replayed"] = len(later)
        return counts
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _submission_dirs(repo: RecordsRepo, rev: str) -> list[str]:
    return [p for p in repo.git("ls-tree", "-d", "-r", "--name-only", rev, "--", "submissions/").split("\n")
            if p.count("/") == 4]


def _fill(repo: RecordsRepo, store, entries: list[dict], rev: str = "HEAD", skipped: list | None = None) -> dict:
    """Index replayed entries. One that cannot be indexed is left out and added to skipped."""
    skipped = [] if skipped is None else skipped
    counts: dict[str, int] = {}
    n = 0
    for e in entries:
        try:
            _index(repo, store, e, rev)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as err:
            for table, col in (("submissions", "id"), ("front_points", "submission"), ("attachments", "submission")):
                store.x(f"DELETE FROM {table} WHERE {col}=?", (e["meta"]["id"],))
            print(f"skipped {e['rel']}: {err}", file=sys.stderr)
            skipped.append({"dir": e["rel"], "reason": str(err)})
            continue
        n += 1
        counts[e["meta"]["board"]] = counts.get(e["meta"]["board"], 0) + 1
    return {"entries": n, **counts, "skipped": skipped}


def _index(repo: RecordsRepo, store, e: dict, rev: str = "HEAD") -> None:
    m, rc, der = e["meta"], e["receipt"], e["derived"]
    if m.get("source") == "hf" and not (rc.get("receipt") or {}).get("results_sha256"):
        # The Space ran unpinned and several pinned versions over time and recorded none per result, so
        # a version in an imported receipt is a guess; older imports wrote "0.2.6 (HF Space)".
        rc = {**rc, "versions": {}}
        if not (e.get("rerun") or {}).get("done"):
            rc["reason"] = HF_REASON
    b = BOARDS[m["board"]]
    payload = None
    if e["payload"] is not None:
        payload = e["payload"] if b.multi else [e["payload"]]
    score, objective, feasibility = rc.get("score"), rc.get("objective"), rc.get("feasibility")
    ours = (e.get("rerun_overrides") or {}).get(0, False)
    if not b.multi and ours is not False:
        score, objective, feasibility = ours[2], ours[0], ours[1]
    store.x(
        "INSERT OR REPLACE INTO submissions (id, board, handle, agent, model, lease, source, created, finished, "
        "status, reason, payload, payload_hash, n_boundaries, description, compute, score, objective, "
        "feasibility, credit, record, robust, prev_record, results, verify_s, versions, attempts, "
        "visibility, parent, receipt, method, rerun) VALUES (" + ",".join("?" * 32) + ")",
        (m["id"], b.id, m["handle"], m.get("agent"), m.get("model"), m.get("lease"), m.get("source", "arena"),
         m["created"], rc.get("finished") or m["created"], rc.get("status"), rc.get("reason"),
         json.dumps(payload) if payload is not None else None,
         rc.get("payload_sha256") or ("repo:" + m["id"]), m.get("n_boundaries"), m.get("description"),
         json.dumps(m.get("compute") or {}), score, objective, feasibility,
         der["credit"], der["record"], int(bool(rc.get("robust"))), der["prev_record"],
         json.dumps(rc.get("results")) if rc.get("results") is not None else None, rc.get("verify_s"),
         json.dumps(rc.get("versions") or {}), 1, m.get("visibility", "private"), m.get("parent"),
         json.dumps(rc.get("receipt")) if rc.get("receipt") is not None else None,
         (e["dir"] / "METHOD.md").read_text() if (e["dir"] / "METHOD.md").exists() else None,
         json.dumps(e["rerun"]) if e.get("rerun") else None))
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
    info = repo.commit_for(e["rel"], rev)
    # Pull request authors are checked by GitHub; imported history carries its Hugging Face users.
    store.update_submission(m["id"], commit_sha=info["sha"] if info else None,
                            verified=int(m.get("source") in ("github", "hf")))


# ---------------------------------------------------------------------- HF history -> repo
def import_hf(repo: RecordsRepo, root: str) -> dict:
    """Write the public HF history into the repo as dated commits by their original authors. Entries the
    repository already holds are skipped, so a daily run adds only new Hugging Face submissions."""
    existing = {e["meta"]["id"] for e in repo.entries()}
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
        if sid in existing:
            continue  # the running front above still includes it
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
