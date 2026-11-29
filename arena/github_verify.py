"""Verification of pull requests to the records repository, run by GitHub Actions.

    gate    --repo R --base SHA --head SHA --author LOGIN   which new submissions a PR adds, and the verifier jobs
    run     --dir D --board B --part K --parts N --out F    one part of a submission, twice, in fresh processes
    land    --repo R --pr N --head SHA --receipts DIR ...   one new commit: the approved files and their verdicts
    comment --pr N --stage queued|started|done|failed       keep this run's status comment on the pull request current

The three run in different jobs. `gate` and `run` read the pull request as data and never execute anything from
it. `land` runs in the trusted job: it uses the same engine as the server, so credit, records, receipts and
commit messages are identical whichever way a submission arrives.
"""

from __future__ import annotations

import argparse
import functools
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
LIMITS = {"meta.json": 20_000, "METHOD.md": 64_000, "trace.tsv": 2_000_000}  # submission.json: payload_limit
CODE_LIMIT = 256_000
CODE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
MAX_CODE_FILES = 8
SUBMISSION_LIMIT = 10_000_000  # bytes of one submission directory, all files together
TEXT = ("METHOD.md", "trace.tsv")  # land stores these and code/* as text
MAX_SUBMISSIONS = 4  # submissions one pull request may add
# Verifier slots, verify.yml's concurrency groups verify-slot-<slot>, each running one job at a time over every pull
# request. A pull request's set jobs all run in one long slot, one after another, so no pull request holds more than
# one; the one-boundary tracks have short slots of their own, so they never wait behind a set.
LONG_SLOTS, SHORT_SLOTS = 3, 2
SLOTS = LONG_SLOTS + SHORT_SLOTS
JOB_LIMIT_S = 360 * 60  # verify.yml's timeout-minutes, GitHub's limit for one job
SETUP_S = 20 * 60  # checkouts, packages and the upload of one verifier job, with room
RUNNER_CORES = 4
# A standard runner has 16 GB. Four runs at the floor (4 x 2.7 GiB) ran in every re-run shard without a fault;
# the gate plans with 13 GiB so the jobs it sizes never need more than a runner has.
RUNNER_MEMORY = 13 << 30
SECONDS_PER_RUN = 150  # a typical official run at the floor on a runner with 4 at once (re-run shards), estimates only


def part_size(board, payload: list[dict]) -> tuple[int, int]:
    """Boundaries per verifier job and the workers it runs, so a job ends before its limit even if every run takes
    the track's whole time limit: each boundary runs twice, all runs queued on the workers at once."""
    from . import verifier

    w = verifier.workers(board, payload, RUNNER_CORES, memory=RUNNER_MEMORY, cores=RUNNER_CORES)
    waves = (JOB_LIMIT_S - SETUP_S) // board.timeout_s
    return max(1, waves * w // 2), w


def _largest_legal_jobs() -> int:
    """The jobs the largest payload P1 allows needs: every boundary of the largest set at the mode cap. A pull
    request may start that many, so any one legal set can be verified."""
    worst = 0
    for b in BOARDS.values():
        m = b.max_mode
        top = [[0.0] * (2 * m + 1) for _ in range(m + 1)]
        top[m][2 * m] = 1.0
        per_job, _ = part_size(b, [{"r_cos": top, "z_sin": top}])
        worst = max(worst, -(-b.max_boundaries // per_job))
    return worst


MAX_JOBS = _largest_legal_jobs()  # 32: 64 boundaries at 20 modes on S3, two per job with one worker
# Fixed first lines, so a tool can follow a pull request by its comments.
MARKERS = {"queued": "<!-- ignition-status queued v1 -->", "started": "<!-- ignition-status started v1 -->",
           "finished": "<!-- ignition-status finished v1 -->", "done": "<!-- ignition-verdict v1 -->",
           "refused": "<!-- ignition-verdict refused v1 -->", "failed": "<!-- ignition-verdict failed v1 -->",
           "cancelled": "<!-- ignition-status cancelled v1 -->"}
STATUS = "<!-- ignition-status "


def _git(repo: str, *args: str) -> str:
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def _blob(repo: str, sha: str) -> bytes:
    p = subprocess.run(["git", "-C", repo, "cat-file", "blob", sha], capture_output=True)
    if p.returncode:
        raise SystemExit(f"git cat-file blob {sha}: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout


META_KEYS = {"id": str, "board": str, "source": str, "handle": str, "agent": str, "model": str, "lease": (str, type(None)),
             "parent": (str, type(None)), "created": (int, float), "created_iso": str, "description": str,
             "compute": dict, "visibility": str, "n_boundaries": int, "format": str}
META_REQUIRED = ("id", "board", "handle", "agent", "model", "description")
TEXT_LIMITS = {"handle": 39, "agent": 64, "model": 128, "description": 2000, "created_iso": 40, "lease": 64,
               "parent": 32, "format": 64, "source": 16, "visibility": 16}
PARENT = re.compile(r"^(S-[0-9a-f]{12}|hf-[0-9a-f]{12})$")
CONTROL = re.compile(r"[\x00-\x1f\x7f\u0085\u2028\u2029]")
MAX_ACTIVE = 2  # pull requests one author may have in verification at once


def _known_id(repo: str, ref: str, login: str) -> int | None:
    """The GitHub id that earlier pull requests proved for this login, as recorded on ref."""
    try:
        return json.loads(_git(repo, "show", f"{ref}:identities/github/{login.lower()}.json"))["id"]
    except (SystemExit, ValueError, KeyError):
        return None


def check_meta(meta, d: dict, author: str, n: int | None) -> list[str]:
    """meta.json must be exactly what the harness writes: known keys, right types, sane lengths."""
    where = d["dir"]
    if not isinstance(meta, dict):
        return [f"{where}/meta.json must be a JSON object"]
    errs = [f"{where}/meta.json: missing {k}" for k in META_REQUIRED if k not in meta]
    for k, v in meta.items():
        if k not in META_KEYS:
            errs.append(f"{where}/meta.json: unknown field {k!r}")
        elif not isinstance(v, META_KEYS[k]) or isinstance(v, bool):
            errs.append(f"{where}/meta.json: {k} has the wrong type")
        elif isinstance(v, str) and len(v) > TEXT_LIMITS.get(k, 200):
            errs.append(f"{where}/meta.json: {k} is longer than {TEXT_LIMITS.get(k, 200)} characters")
        elif isinstance(v, str) and CONTROL.search(v):
            # These fields end up in commit messages and trailers; a line break would let a submitter add their own.
            errs.append(f"{where}/meta.json: {k} must be a single line without control characters")
    if errs:
        return errs
    board = BOARDS[d["board"]]
    if meta["id"] != d["id"] or meta["board"] != d["board"]:
        errs.append(f"{where}: meta.json id and board must match the directory")
    if meta["handle"].lower() != author.lower():
        errs.append(f"{where}: meta.json handle is {meta['handle']!r} but the pull request is by {author}")
    if meta.get("source", "github") != "github" or meta.get("visibility", "public") != "public":
        errs.append(f"{where}: meta.json source must be github and visibility public")
    if meta.get("format") not in (None, board.format):
        errs.append(f"{where}: meta.json format is {meta['format']!r}; this track takes {board.format}")
    if n is not None and meta.get("n_boundaries") not in (None, n):
        errs.append(f"{where}: meta.json says {meta['n_boundaries']} boundaries; submission.json has {n}")
    if meta.get("parent") and not PARENT.match(meta["parent"]):
        errs.append(f"{where}: meta.json parent must be a submission id such as S-0123456789ab")
    if not meta["agent"].strip() or not meta["model"].strip():
        errs.append(f"{where}: meta.json must name the agent and the model (co-authors of the result)")
    return errs


@functools.lru_cache(maxsize=None)
def payload_limit(board) -> int:
    """Bytes a submission.json may have on a track: the largest payload its schema allows, every number 24
    characters long and indented by 4 spaces, plus a quarter. Whitespace beyond that is never needed."""
    m, x = board.max_mode, -2.2250738585072014e-308
    one = {"r_cos": [[x] * (2 * m + 1)] * (m + 1), "z_sin": [[x] * (2 * m + 1)] * (m + 1), "n_field_periods": 10,
           "is_stellarator_symmetric": True, "n_periodicity": 10}
    return len(json.dumps([one] * board.max_boundaries if board.multi else one, indent=4)) * 5 // 4


def read_submission(data: bytes, board) -> tuple[list[dict] | None, str]:
    """The canonical payload of a submission.json as the gate reads it, or why the gate refuses it, with the fix.
    The command line runs the same check before it opens a pull request."""
    from . import verifier

    limit = payload_limit(board)
    if len(data) > limit:
        return None, (f"submission.json has {len(data)} bytes; a payload on this track has at most {limit}. "
                      "Remove the extra whitespace.")
    try:
        raw = verifier.read_json(data, "submission.json")
    except ValueError as e:
        return None, str(e)
    why = shape_error(raw, board)
    if why:
        return None, why
    try:
        return verifier.canonical_payload(raw, board), ""
    except verifier.SchemaError as e:
        return None, f"submission.json does not match the track's format: {e}. The formats are at {_site()}/developers"


def _show(repo: str, ref: str, path: str) -> bytes | None:
    """A file's bytes at ref, or None when it is not there."""
    p = subprocess.run(["git", "-C", repo, "show", f"{ref}:{path}"], capture_output=True)
    return p.stdout if p.returncode == 0 else None


def shape_error(raw, board) -> str | None:
    """Why submission.json is not in the shape land keeps byte for byte and every reader takes as it is: one JSON
    object on a single-boundary track, a JSON array of objects on a set track. Says how to fix it."""
    what = "array" if board.multi else "object"
    if isinstance(raw, str):
        return (f"submission.json is a JSON string that holds the boundar{'ies' if board.multi else 'y'}. Write the "
                f"{what} itself: remove the outer quotes and the backslashes inside.")
    if board.multi:
        if not isinstance(raw, list):
            return ('submission.json must be a JSON array of boundary objects on this track: '
                    '[{"r_cos": ..., "z_sin": ...}, ...]')
        bad = [i + 1 for i, b in enumerate(raw) if not isinstance(b, dict)]
        if bad:
            kind = "a JSON string" if isinstance(raw[bad[0] - 1], str) else "not a JSON object"
            return (f"boundary {bad[0]} in submission.json is {kind}. Write every boundary as an object: "
                    '{"r_cos": ..., ...}')
        return None
    if isinstance(raw, list):
        if len(raw) == 1:
            return ("submission.json is a list with one boundary. This track takes the boundary itself: remove the "
                    "outer [ and ].")
        return f"submission.json is a list of {len(raw)} boundaries. This track takes exactly one, as a JSON object."
    if not isinstance(raw, dict):
        return ('submission.json must be one boundary as a JSON object on this track: {"r_cos": ..., "z_sin": ..., '
                '"n_field_periods": ...}')
    return None


def _known_hashes(repo: str, public: set | None = None) -> dict[str, str]:
    """shape hash -> submission id, for every submission already in the records; the ids the site shows go into
    public."""
    from . import verifier
    from .repo import RecordsRepo

    out = {}
    for e in RecordsRepo(repo).entries():
        if public is not None and e["meta"].get("visibility", "public") == "public":
            public.add(e["meta"]["id"])
        b = BOARDS[e["meta"]["board"]]
        if e["payload"] is None:
            continue
        try:
            out[verifier.shape_hash(verifier.canonical_payload(e["payload"], b))] = e["meta"]["id"]
        except verifier.SchemaError:
            continue
    return out


def gate(repo: str, base: str, head: str, author: str, active: int = 0, author_id: int | None = None,
         pr: int = 0) -> dict:
    """Every changed path must be a new file inside one new submissions/<board>/<yyyy>/<mm>/<id>/ directory
    (or a new library entry); the meta must name the pull request's author; no payload may repeat one already in
    the records; an author may have at most MAX_ACTIVE pull requests in verification. "files" lists every approved
    submission file with its blob: exactly what land may put on main."""
    out = _git(repo, "diff", "--name-status", "--no-renames", f"{base}...{head}")
    dirs: dict[str, dict] = {}
    library, errors, files = [], [], []
    for line in out.splitlines():
        status, path = line.split("\t", 1)
        if status != "A":
            errors.append(f"{path}: a submission may only add files ({status})")
            continue
        entry = _git(repo, "ls-tree", head, "--", path).split("\t", 1)[0].split()
        if entry[:2] != ["100644", "blob"]:
            # Only plain files: a link or a submodule could point the trusted merge outside the submission folder.
            errors.append(f"{path}: must be a plain file (mode 100644), not {' '.join(entry[:2]) or 'missing'}")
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
        if name in LIMITS or name == "submission.json":
            limit = payload_limit(BOARDS[board]) if name == "submission.json" else LIMITS[name]
            if size > limit:
                errors.append(f"{path}: {size} bytes, limit {limit}")
        elif name.startswith("code/") and name.count("/") == 1 and CODE_NAME.match(name[5:]):
            if size > CODE_LIMIT:
                errors.append(f"{path}: {size} bytes, limit {CODE_LIMIT}")
        else:
            errors.append(f"{path}: not an allowed file name")
            continue
        d = dirs.setdefault("/".join(parts[:5]), {"dir": "/".join(parts[:5]), "board": board, "id": sid})
        d["bytes"] = d.get("bytes", 0) + size
        d["code"] = d.get("code", 0) + name.startswith("code/")
        if (name in TEXT or name.startswith("code/")) and size <= LIMITS.get(name, CODE_LIMIT):
            try:
                _blob(repo, entry[2]).decode("utf-8")
            except UnicodeDecodeError:
                errors.append(f"{path}: must be UTF-8 text")
        files.append({"path": path, "blob": entry[2]})
    from . import verifier

    public = {d["id"] for d in dirs.values()}  # this pull request's submissions land together
    known = _known_hashes(repo, public) if dirs else {}
    for d in dirs.values():
        size, ncode = d.pop("bytes"), d.pop("code")
        d["boundaries"] = 0
        if size > SUBMISSION_LIMIT:
            errors.append(f"{d['dir']}: {size} bytes in all, limit {SUBMISSION_LIMIT}")
        if ncode > MAX_CODE_FILES:
            errors.append(f"{d['dir']}: {ncode} files under code/; at most {MAX_CODE_FILES} files under code/")
        if _git(repo, "ls-tree", base, d["dir"]).strip():
            errors.append(f"{d['dir']}: already exists")
        board = BOARDS[d["board"]]
        docs = {}
        for name in ("meta.json", "submission.json"):
            data = _show(repo, head, f"{d['dir']}/{name}")
            if data is None:
                errors.append(f"{d['dir']}: {name} is missing. python -m harness.cs submit --via github writes it.")
            elif name == "meta.json" or len(data) <= payload_limit(board):  # a larger file is refused above
                docs[name] = data
        if len(docs) < 2:
            continue
        try:
            meta = verifier.read_json(docs["meta.json"], "meta.json")
        except ValueError as e:
            errors.append(f"{d['dir']}: {e}")
            continue
        payload, why = read_submission(docs["submission.json"], board)
        errors += check_meta(meta, d, author, len(payload) if payload else None)
        if isinstance(meta, dict) and PARENT.match(str(meta.get("parent"))) and meta["parent"] not in public:
            errors.append(f"{d['dir']}/meta.json: parent {meta['parent']} is not a public submission in the records. "
                          "Name one that is, or leave parent out.")
        if why:
            errors.append(f"{d['dir']}: {why}")
            continue
        d["boundaries"] = len(payload)
        d["per_job"], d["workers"] = part_size(board, payload)
        d["run_s"] = round(SECONDS_PER_RUN * verifier.run_memory(board, payload) / verifier.run_memory(board, []))
        h = verifier.shape_hash(payload)
        if h in known:
            errors.append(f"{d['dir']}: the same payload is already in the records as {known[h]}; "
                          "submit something new, or build on it and say so with parent")
        known[h] = d["id"]
    if len(dirs) > MAX_SUBMISSIONS:
        errors.append(f"{len(dirs)} submissions in one pull request; at most {MAX_SUBMISSIONS}")
    if dirs and library:
        errors.append("this pull request adds library entries and submissions. Send them in separate pull requests: "
                      "an editor merges library entries, and the verifier lands submissions")
    known_id = _known_id(repo, base, author)
    if author_id is not None and known_id is not None and known_id != author_id:
        errors.append(f"the handle {author} belongs to the GitHub account with id {known_id}, which submitted here before. "
                      "GitHub logins can change hands; ask an editor to look at this pull request.")
    if dirs and active >= MAX_ACTIVE:
        errors.append(f"{author} already has {active} pull requests in verification; at most {MAX_ACTIVE} at a time. "
                      "When one has its verdict, push a commit or close and reopen this pull request to queue it")
    jobs = []
    for d in dirs.values():
        per_job = d.pop("per_job", 1)
        parts = -(-d["boundaries"] // per_job)
        jobs += [{**d, "part": k, "parts": parts} for k in range(parts)]
    for j in jobs:
        multi = BOARDS[j["board"]].multi
        j["slot"] = f"long-{pr % LONG_SLOTS}" if multi else f"short-{pr % SHORT_SLOTS}"
        n = len(_part(j["boundaries"], j["part"], j["parts"]))
        j["minutes"] = round((-(-2 * n // j["workers"]) * j["run_s"] + 300) / 60)
    jobs.sort(key=lambda j: j["slot"].startswith("long"))  # verify.yml starts 2 at a time, in this order
    if len(jobs) > MAX_JOBS:
        errors.append(f"these submissions need {len(jobs)} verifier jobs; a pull request may start {MAX_JOBS}, enough "
                      "for any one set the track allows. Send each submission in its own pull request")
    return {"ok": not errors, "errors": errors, "submissions": list(dirs.values()), "jobs": jobs if not errors else [],
            "library": library, "files": files}


def _part(n: int, part: int, parts: int) -> range:
    size = -(-n // parts)
    return range(part * size, min(n, (part + 1) * size))


def run_dir(d: str, board_id: str, out: str, part: int = 0, parts: int = 1, workers: int = 4) -> dict:
    """The pinned verifier on one part of a submission, every boundary twice, each run in a fresh process."""
    import concurrent.futures as cf

    from . import verifier
    from .engine import _results_hash

    board = BOARDS[board_id]
    runner = {"os": os.environ.get("RUNNER_OS"), "image": os.environ.get("ImageOS"),
              "run_id": os.environ.get("GITHUB_RUN_ID"), "workflow_ref": os.environ.get("GITHUB_WORKFLOW_REF")}
    try:
        payload = verifier.canonical_payload(verifier.read_json(Path(d, "submission.json").read_bytes(),
                                                                "submission.json"), board)
    except (ValueError, FileNotFoundError) as e:
        rc = {"status": "rejected", "reason": f"schema: {e}", "results": [], "elapsed_s": 0.0, "versions": {},
              "second": None, "payload_sha256": None, "part": part, "parts": parts, "indices": [], "runner": runner}
    else:
        idx = list(_part(len(payload), part, parts))
        workers = verifier.sized(verifier.run_memory(board, [payload[i] for i in idx]), workers)
        with cf.ThreadPoolExecutor(workers) as pool:  # both runs of every boundary queued at once, as part_size assumes
            runs = [pool.submit(verifier.run, board, [payload[i]], "official", board.timeout_s) for i in idx * 2]
            runs = [f.result() for f in runs]
        firsts, seconds = runs[:len(idx)], runs[len(idx):]
        status, reason = _both(firsts, seconds, idx, len(payload) > 1)
        res1 = [r.results[0] for r in firsts] if status == "ok" else []
        res2 = [r.results[0] for r in seconds] if status == "ok" else []
        h1 = _results_hash(res1) if res1 else None
        h2 = _results_hash(res2) if res2 else None
        rc = {"status": status, "reason": reason, "results": res1,
              "elapsed_s": round(sum(r.elapsed_s for r in firsts), 3),
              "versions": next((r.versions for r in runs if r.versions), {}),
              "payload_sha256": verifier.payload_hash(payload), "part": part, "parts": parts, "indices": idx,
              "results_sha256": h1,
              "second": {"status": status, "results": res2, "elapsed_s": round(sum(r.elapsed_s for r in seconds), 3),
                         "results_sha256": h2, "match": status in ("ok", "rejected")},
              "runner": runner}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(rc, indent=1, default=str) + "\n")
    return rc


ORDER = ("rejected", "unstable", "fault")  # what decides a set first, after both runs of every boundary


def _both(firsts: list, seconds: list, idx: list[int], labelled: bool) -> tuple[str, str]:
    """The verdict of both runs of every boundary, and its reason. A boundary rejected in both runs rejects the set;
    then completed runs that disagree are a failed reproduction (unstable); then a time-out or fault in either run
    leaves the set without a verdict, as in verifier.decide."""
    from .engine import _results_hash

    per = []
    for a, b in zip(firsts, seconds):
        if a.status == b.status == "rejected":
            per.append(("rejected", a.reason))
        elif "fault" in (a.status, b.status):
            per.append(("fault", (a if a.status == "fault" else b).reason))
        elif a.status == b.status == "ok" and _results_hash(a.results) == _results_hash(b.results):
            per.append(("ok", ""))
        else:
            per.append(("unstable", "the two runs gave different results" if a.status == b.status else
                        "one run rejected it and the other did not"))
    for st in ORDER:
        k = next((k for k, (s_, _) in enumerate(per) if s_ == st), None)
        if k is not None:
            return st, (f"boundary {idx[k] + 1}: " if labelled else "") + per[k][1]
    return "ok", ""


def _merge(files: list[Path]) -> dict:
    """One receipt from the parts of a submission, in boundary order."""
    from .engine import _results_hash

    docs = sorted((json.loads(f.read_text()) for f in files), key=lambda x: x.get("part", 0))
    worst = next((x for st in ORDER for x in docs if x["status"] == st), None)  # as _both, over the parts
    status = "ok" if worst is None else worst["status"]
    res1 = [r for x in docs for r in x.get("results") or []] if status == "ok" else []
    res2 = [r for x in docs for r in ((x.get("second") or {}).get("results") or [])] if status == "ok" else []
    match = status in ("ok", "rejected")
    return {"status": status, "reason": worst["reason"] if worst else "", "results": res1,
            "elapsed_s": round(sum(x.get("elapsed_s") or 0 for x in docs), 3), "versions": docs[0].get("versions") or {},
            "payload_sha256": docs[0].get("payload_sha256"), "results_sha256": _results_hash(res1) if res1 else None,
            "second": {"status": "ok" if res2 else "rejected", "results": res2,
                       "elapsed_s": round(sum((x.get("second") or {}).get("elapsed_s") or 0 for x in docs), 3),
                       "results_sha256": _results_hash(res2) if res2 else None, "match": match}}


LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")  # a GitHub login
# Files land writes into a submission directory besides the ones the pull request added.
LAND_WRITES = re.compile(r"^(receipt\.json|explore\.py|METHOD\.md|verification/(part-\d{3}|provenance)\.json)$")


def _canonical(raw, board) -> list[dict] | None:
    """The payload the verifier scores, or None when it fails the schema."""
    from . import verifier

    try:
        return verifier.canonical_payload(raw, board)
    except verifier.SchemaError:
        return None


def _row(meta: dict, n_boundaries: int, landed_at: float) -> dict:
    """The fields of the submission row land makes from an approved meta.json. Credit is ordered by when the verdict
    lands, never by the time the submitter wrote into meta.json."""
    return {"id": meta["id"], "board": meta["board"], "handle": meta["handle"], "agent": meta.get("agent"),
            "model": meta.get("model"), "lease": None, "source": "github", "created": landed_at,
            "n_boundaries": n_boundaries, "description": meta.get("description", ""),
            "compute": meta.get("compute") or {}, "visibility": "public", "parent": meta.get("parent")}


def landed_meta(meta: dict, n_boundaries: int, landed_at: float) -> str:
    """meta.json as land writes it for an approved one: the record meta of the row land makes from it."""
    from .repo import meta_json, record_meta

    return meta_json(record_meta(_row(meta, n_boundaries, landed_at), BOARDS[meta["board"]]))


def check_landed(repo_path: str, before: str, files: list[dict], boards: set[str], login: str,
                 landed_at: float) -> list[str]:
    """What is wrong with HEAD as the landing of a pull request on top of before. It must be one commit whose changes
    are only additions of the approved files, the verdict files land writes into their directories, and changes to
    the author's identity record and the frontier of each track involved: plain files, nothing deleted or renamed.
    Every approved file must be the blob the gate approved, except meta.json, which must be exactly landed_meta of
    the approved one at landed_at."""
    problems = []
    if _git(repo_path, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:] != [before]:
        problems.append(f"HEAD is not one commit on top of {before[:12]}")
    gated = {f["path"] for f in files}
    dirs = {"/".join(p.split("/")[:5]) for p in gated}
    own = {f"identities/github/{login.lower()}.json"} | {f"frontier/{b}.json" for b in boards}
    raw = _git(repo_path, "diff", "--raw", "--no-renames", "-z", before, "HEAD").split("\0")
    for info, path in zip(raw[0::2], raw[1::2]):
        _, new_mode, _, _, status = info.lstrip(":").split()
        written = any(path.startswith(d + "/") and LAND_WRITES.match(path[len(d) + 1:]) for d in dirs)
        if status == "D":
            problems.append(f"{path}: deleted")
        elif status not in ("A", "M") or (status == "M" and path not in own):
            problems.append(f"{path}: changed ({status}); land only adds files")
        elif new_mode != "100644":
            problems.append(f"{path}: mode {new_mode}, not a plain file")
        elif path not in gated and path not in own and not written:
            problems.append(f"{path}: not approved by the gate")
    tree = _git(repo_path, "ls-tree", "-r", "-z", "HEAD", "--", *sorted(dirs)).split("\0") if dirs else []
    landed = {ln.split("\t", 1)[1]: ln.split()[2] for ln in tree if ln}
    approved = {f["path"]: f["blob"] for f in files}
    for path, blob in sorted(approved.items()):
        if path not in landed:
            problems.append(f"{path}: approved but missing")
        elif path.split("/", 5)[-1] == "meta.json":
            sub = approved.get(path.rsplit("/", 1)[0] + "/submission.json")
            try:
                meta = json.loads(_blob(repo_path, blob))
                payload = _canonical(json.loads(_blob(repo_path, sub)), BOARDS[meta["board"]]) if sub else None
                want = landed_meta(meta, len(payload or []), landed_at)
            except (ValueError, KeyError, TypeError) as e:
                problems.append(f"{path}: the approved meta.json cannot be read ({e})")
                continue
            if _blob(repo_path, landed[path]) != want.encode():
                problems.append(f"{path}: differs from the approved meta.json with the fields land sets (format, "
                                "source, lease, created, visibility, n_boundaries)")
        elif landed[path] != blob:
            problems.append(f"{path}: changed on landing (approved blob {blob[:12]}, landed blob {landed[path][:12]})")
    return problems


def _paths(files: list[dict]) -> list[tuple[str, str]]:
    return sorted((f["path"], f["blob"]) for f in files)


def _write_approved(repo, files: list[dict]) -> None:
    """Put the approved blobs at their paths: new files, below real folders only."""
    from .repo import odd_kind

    for f in files:
        target = repo.path / f["path"]
        for k in range(1, len(Path(f["path"]).parts)):
            p = repo.path.joinpath(*Path(f["path"]).parts[:k])
            if odd_kind(p) or (p.exists() and not p.is_dir()):
                raise SystemExit(f"not landing: {p.relative_to(repo.path)} in the records is not a plain folder")
        if os.path.lexists(target):
            raise SystemExit(f"not landing: {f['path']} already exists in the records")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_blob(str(repo.path), f["blob"]))


def _one_message(msgs: list[str], pr: int) -> str:
    """One verdict keeps its own message. Several get one title, their titles, and their trailers in order."""
    if len(msgs) == 1:
        return msgs[0]
    titles = [m.split("\n", 1)[0] for m in msgs]
    trailers: list[str] = []
    for m in msgs:
        for line in m.rsplit("\n\n", 1)[-1].splitlines():
            if line not in trailers or not line.startswith(("Pull-Request:", "Verified-Author:", "Co-Authored-By:")):
                trailers.append(line)
    return f"{len(msgs)} verdicts from pull request #{pr}\n\n" + "\n".join(titles) + "\n\n" + "\n".join(trailers)


def land(repo_path: str, pr: int, head: str, receipts: str, author: str, author_id: int,
         approved: list[dict] | None = None) -> list[dict]:
    """Land a verified pull request as one new commit on main, built from the files the gate approves against main
    as it is now (and, if given, exactly the gate job's list), plus the verdicts the engine writes. The commit is
    authored by the pull request's verified GitHub account; the pull request's own commits never reach main."""
    os.environ["ARENA_AUDIT_RATE"] = "1"  # every verdict carries its second run
    from . import engine as engine_mod
    from . import verifier
    from .repo import RecordsRepo, reindex
    from .store import Store

    if not isinstance(pr, int) or pr <= 0 or not LOGIN.match(author or "") or not isinstance(author_id, int) \
            or isinstance(author_id, bool) or author_id <= 0:
        raise SystemExit("cannot land: land needs the pull request number and its author's GitHub login and id")
    bad, groups = [], {}
    for f in sorted(Path(receipts).rglob("part-*.json")):
        groups.setdefault(f.parent, []).append(f)
    slow = []
    for folder, files in groups.items():
        docs = [json.loads(f.read_text()) for f in files]
        want = docs[0].get("parts", 1)
        if sorted(x.get("part", 0) for x in docs) != list(range(want)):
            bad.append(f"{folder.name}: {len(docs)} of {want} parts verified")
            continue
        rc = _merge(files)
        if rc["status"] == "fault" and verifier.TIMED_OUT in rc["reason"]:
            slow.append(f"{folder.name} {rc['reason']}")
        elif rc["status"] == "fault":
            bad.append(f"{folder.name}: the verifier stopped with an error ({rc['reason'][:200]})")
        elif rc["status"] == "unstable":
            bad.append(f"{folder.name} {rc['reason']}: the second run did not reproduce the first")
    if bad:
        raise SystemExit("cannot land: " + "; ".join(bad) + ". This is not about the submission.")
    if slow:  # P1: a run stopped for time gives no verdict
        raise SystemExit("not landing: " + "; ".join(slow) + ", so it has no verdict and nothing was recorded. "
                         "Change that boundary or leave it out.")
    repo = RecordsRepo(repo_path)
    before = repo.git("rev-parse", "HEAD").strip()
    if repo.git("status", "--porcelain", "--untracked-files=no").strip():
        raise SystemExit("cannot land: the records working tree has changes that are not committed")
    store = Store(Path(tempfile.mkdtemp()) / "index.db")
    reindex(repo, store)  # main as it stands, so credit is against the current front
    # Backstop for the gate's duplicate check: main may have moved while this pull request was verified.
    dups = []
    for folder, files in groups.items():
        h = json.loads(files[0].read_text()).get("payload_sha256")
        board_id = json.loads((folder / "submission.ref.json").read_text())["dir"].split("/")[1]
        same = store.by_hash(board_id, h) if h else None
        if same:
            dups.append(f"{folder.name} is identical to {same['id']}, already on {board_id}")
    if dups:
        raise SystemExit("not landing: " + "; ".join(dups) + ". Change the boundary or build on that submission.")
    known = _known_id(repo_path, "HEAD", author)
    if known is not None and known != author_id:
        raise SystemExit(f"not landing: {author} was proved for GitHub id {known} before, this pull request is "
                         f"from id {author_id}")
    g = gate(repo_path, before, head, author, 0, author_id, pr)
    if not g["ok"]:
        raise SystemExit("not landing: against main as it is now, " + "; ".join(g["errors"]))
    if g["library"]:
        raise SystemExit("not landing: library entries are merged by an editor, not by this workflow")
    if approved is not None and _paths(approved) != _paths(g["files"]):
        raise SystemExit("cannot land: these are not the files the gate job approved")
    refs = {folder: json.loads((folder / "submission.ref.json").read_text())["dir"] for folder in groups}
    if sorted(refs.values()) != sorted(d["dir"] for d in g["submissions"]):
        raise SystemExit("cannot land: the verified submissions are not the ones this pull request adds")
    boards = {d["board"] for d in g["submissions"]}
    idf = Path(repo_path) / "identities" / "github" / f"{author.lower()}.json"
    cleanup = [d["dir"] for d in g["submissions"]] + [str(idf.relative_to(repo_path))] + [f"frontier/{b}.json" for b in boards]
    try:
        _write_approved(repo, g["files"])
        trailers = [f"Pull-Request: #{pr}", f"Verified-Author: {author} (GitHub id {author_id})"]
        # The gate checked that every meta.json names this login; the id is what keeps the handle one person.
        old = json.loads(idf.read_text()) if idf.exists() else {}
        idf.parent.mkdir(parents=True, exist_ok=True)
        idf.write_text(json.dumps({"login": author, "id": author_id,
                                   "first_pull_request": old.get("first_pull_request", pr),
                                   "latest_pull_request": pr}, indent=2) + "\n")
        repo.git("add", "--", str(idf.relative_to(repo_path)))
        supplied: dict[str, set[str]] = {}
        for f in g["files"]:
            parts = f["path"].split("/", 5)
            supplied.setdefault("/".join(parts[:5]), set()).add(parts[5])
        out, msgs, landed_at = _verdicts(repo, store, engine_mod, verifier, groups, refs, trailers, supplied)
        repo._commit(_one_message(msgs, pr), author, f"{author_id}+{author}@users.noreply.github.com",
                     landed_at, time.time())
        problems = check_landed(repo_path, before, g["files"], boards, author, landed_at)
        if problems:
            raise SystemExit("cannot land: the landed commit would change more than the gate approved: "
                             + "; ".join(problems[:5]))
    except BaseException:
        repo.git("reset", "-q", "--hard", before)
        repo.git("clean", "-q", "-f", "-d", "--", *cleanup)
        raise
    sha = repo.git("rev-parse", "HEAD").strip()
    for x in out:
        store.update_submission(x["id"], commit_sha=sha)
        x["commit_sha"] = sha
    return out


def _verdicts(repo, store, engine_mod, verifier, groups, refs, trailers, supplied):
    """Finalize and stage each verdict from the scoring jobs' receipts, the way the engine does on the server.
    supplied: the approved file names in each submission directory, which stay as approved, except meta.json."""
    from .rerun import write_provenance

    eng = engine_mod.Engine(store, workers=0, repo=repo)
    out, msgs, landed_at = [], [], time.time()
    for folder, files in sorted(groups.items()):
        rel = refs[folder]
        d = repo.path / rel
        # The exact bytes the attestation signs, so anyone can check them against the files in the repository.
        (d / "verification").mkdir(exist_ok=True)
        for f in files:
            (d / "verification" / f.name).write_bytes(f.read_bytes())
        write_provenance(d / "verification", [f.name for f in files])
        meta = json.loads((d / "meta.json").read_text())
        rc = _merge(files)
        board = BOARDS[meta["board"]]
        payload = _canonical(json.loads((d / "submission.json").read_text()), board)
        sub = {**_row(meta, len(payload or []), landed_at), "compute": json.dumps(meta.get("compute") or {}),
               "status": "queued", "payload": json.dumps(payload) if payload else None,
               "payload_hash": rc.get("payload_sha256") or ("pr:" + meta["id"]),
               "method": (d / "METHOD.md").read_text() if (d / "METHOD.md").exists() else ""}
        store.insert_submission(**sub)
        if (d / "trace.tsv").exists():
            store.add_attachment(meta["id"], "trace", "trace.tsv", (d / "trace.tsv").read_text())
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
        verifier_run, verifier_run_each = verifier.run, verifier.run_each
        # The receipts are the verifier's output from the scoring jobs, one call for the whole set.
        verifier.run = verifier.run_each = lambda *a, **k: next(calls)
        try:
            stored = store.submission(meta["id"])
            if rc["status"] == "rejected" or payload is None:
                store.update_submission(meta["id"], status="rejected", reason=rc.get("reason") or "schema",
                                        finished=time.time(), versions=json.dumps(rc.get("versions") or {}))
            else:
                eng.process(stored)
            keep = frozenset(supplied.get(rel, set()) - {"meta.json"})
            msgs.append(eng.stage(meta["id"], trailers=trailers, keep=keep))
        finally:
            verifier.run, verifier.run_each = verifier_run, verifier_run_each
        s = store.submission(meta["id"])
        if s["status"] not in ("accepted", "rejected"):
            raise SystemExit(f"cannot land: {meta['id']} ended as {s['status']}: {s.get('reason')}")
        out.append({**{k: s.get(k) for k in ("id", "board", "status", "reason", "score", "objective", "feasibility",
                                               "credit", "record", "verify_s")},
                    "boundaries": len(payload or []), "second_match": rc["second"]["match"], "dir": rel})
    return out, msgs, landed_at


# ---------------------------------------------------------------------- pull request comments
def _gh(*args: str) -> str:
    p = subprocess.run(["gh", "api", *args], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"gh api {args[0]}: {p.stderr.strip()[:300]}")
    return p.stdout


def _comments(repo_full: str, pr: int) -> list[dict]:
    """Every comment on the pull request, all pages."""
    out = _gh(f"repos/{repo_full}/issues/{pr}/comments?per_page=100", "--paginate", "--jq", ".[] | tojson")
    return [json.loads(line) for line in out.splitlines() if line.strip()]


JOB_NAME = re.compile(r"\(((?:long|short)-\d+), (\d+) min\)$")  # verify.yml names each verifier job by its slot and plan


def _ahead(repo_full: str, run_id: str) -> dict[str, int]:
    """Planned minutes of the verifier jobs of other runs that have not finished, by slot."""
    runs = set()
    for st in ("in_progress", "queued"):
        for r in json.loads(_gh(f"repos/{repo_full}/actions/workflows/verify.yml/runs?status={st}&per_page=100"))[
                "workflow_runs"]:
            runs.add(str(r["id"]))
    out: dict[str, int] = {}
    for rid in sorted(runs - {str(run_id)}):
        for job in json.loads(_gh(f"repos/{repo_full}/actions/runs/{rid}/jobs?per_page=100"))["jobs"]:
            m = JOB_NAME.search(job.get("name") or "")
            if m and job.get("status") != "completed":
                out[m.group(1)] = out.get(m.group(1), 0) + int(m.group(2))
    return out


def _minutes(gate_doc: dict, ahead: dict | None = None) -> int:
    """A typical wait: in each slot, the jobs of other runs ahead of this one, then this run's jobs there."""
    by_slot = dict(ahead or {})
    for j in gate_doc["jobs"]:
        by_slot[j.get("slot", "short-0")] = by_slot.get(j.get("slot", "short-0"), 0) + j.get("minutes", 5)
    mine = {j.get("slot", "short-0") for j in gate_doc["jobs"]}
    return max((by_slot[k] for k in mine), default=0)


def _wait(minutes: int) -> str:
    return f"about {minutes} minutes" if minutes <= 90 else f"about {round(minutes / 60)} hours"


PUSH_AGAIN = ("To verify this pull request again, push a commit to its branch, or close and reopen the pull request. "
              "An empty commit is enough: `git commit --allow-empty -m \"Verify again\"`, then `git push`.")


def comment_body(stage: str, gate_doc: dict | None = None, landed: list | None = None, ahead: dict | None = None,
                 run_url: str = "", ref: str = "", repo_full: str = "", errors: list | None = None,
                 reason: str = "", next_step: str = "", sha: str = "", started: int = 1) -> str:
    subs = (gate_doc or {}).get("submissions", [])
    jobs = (gate_doc or {}).get("jobs", [])
    nb = sum(x.get("boundaries", 1) for x in subs)
    follow = f" [Follow the run]({run_url})." if run_url else ""
    if stage in ("cancelled", "failed", "stopped"):
        follow = f" [See the run]({run_url})." if run_url else ""
    if stage == "queued":
        return (f"{MARKERS['queued']}\n**Queued for verification.** {len(subs)} submission{'s' if len(subs) != 1 else ''}, "
                f"{nb} boundar{'ies' if nb != 1 else 'y'}, {len(jobs)} verifier job{'s' if len(jobs) != 1 else ''}; "
                f"every boundary runs twice. Each job is waiting for a verifier slot. Expect the verdict in "
                f"{_wait(_minutes(gate_doc, ahead))}.{follow}")
    if stage == "started":
        return (f"{MARKERS['started']}\n**Verifying.** {started} of {len(jobs)} verifier job{'s' if len(jobs) != 1 else ''} "
                f"started, the latest at {time.strftime('%H:%M', time.gmtime())} UTC, with the pinned verifier "
                f"(code `{ref[:12]}`).{follow}")
    if stage == "refused":
        items = "\n".join(f"- {e}" for e in errors or [])
        return (f"{MARKERS['refused']}\nThe gate refused this pull request:\n\n" + items + "\n\nA submission adds one new directory under "
                "`submissions/<board>/<yyyy>/<mm>/<id>/`, and its `meta.json` names you as `handle`. "
                "`python -m harness.cs submit --via github` writes it for you.")
    if stage == "cancelled":
        return (f"{MARKERS['cancelled']}\n**Cancelled.** The verification run stopped before it finished, so nothing "
                f"was recorded.{' ' + reason if reason else ''} {next_step or PUSH_AGAIN}{follow}")
    if stage == "stopped":
        ids = sorted({j["id"] for j in (gate_doc or {}).get("jobs", []) if j.get("id")})
        return (f"{MARKERS['done']}\n**Landed** on main as commit [`{sha[:12]}`](https://github.com/{repo_full}/commit/"
                f"{sha}), authored by your GitHub account. The run stopped before it posted the verdict table here; "
                "each record has its verdict: " + ", ".join(f"[`{i}`]({_site()}/s/{i})" for i in ids)
                + ". The site shows it after its next build, within about 10 minutes. This pull request is closed: its "
                f"files are in that commit.{follow}")
    if stage == "failed":
        return (f"{MARKERS['failed']}\n**Not merged.** {reason or VERIFIER_FAILED}{follow} "
                f"{next_step or 'Push a fix to this branch and the workflow runs again.'}")
    rows = []
    for x in landed or []:
        sc = "–" if x.get("score") is None else f"{x['score']:.10g}"
        fe = "–" if x.get("feasibility") is None else f"{x['feasibility']:.4g}"
        cr = f"+{x['credit']:.6g}" + (" (record)" if x.get("record") else "") if x.get("credit") else "0"
        rows.append(f"| [`{x['id']}`]({_site()}/s/{x['id']}) | {x['board']} | **{x['status']}** | {sc} | {fe} | "
                    f"{cr} | {'reproduced' if x.get('second_match') else 'did not reproduce'} | "
                    f"{round(x.get('verify_s') or 0)} s |")
    why = "".join(f"\n- `{x['id']}`: {x['reason']}" for x in landed or [] if x.get("status") == "rejected" and x.get("reason"))
    dirs = [x["dir"] for x in landed or [] if x.get("dir")]
    sha = next((x["commit_sha"] for x in landed or [] if x.get("commit_sha")), None)
    where = (f"\n\nLanded on main as commit [`{sha[:12]}`](https://github.com/{repo_full}/commit/{sha}), authored by "
             "your GitHub account. This pull request is closed: its files are in that commit, and its own commits "
             "are not part of the records.") if sha and repo_full else ""
    check = (f"\n\nThe verifier's output is kept byte for byte in each submission's `verification/` folder and signed with "
             f"a build provenance attestation. Check it yourself:\n\n```\ngh attestation verify "
             f"{dirs[0] if dirs else 'submissions/.../<id>'}/verification/part-000.json -R {repo_full}\n```") if repo_full else ""
    return (f"{MARKERS['done']}\n**Verdict** from the pinned verifier" + (f" (code `{ref[:12]}`)" if ref else "") + ":\n\n"
            "| Submission | Track | Verdict | Score | Feasibility | Credit | Second run | Verifier time |\n"
            "|---|---|---|---|---|---|---|---|\n" + "\n".join(rows) + (f"\n\nWhy:{why}" if why else "")
            + where + check + f"\n\nThe site shows it after its next build, within about 10 minutes.{follow}")


# What GitHub writes on the jobs of a stopped run, what the status comment says about it, and what to do next.
# Re-running the failed jobs of an older run would cancel a newer run of the same pull request (verify.yml's
# concurrency), so no message suggests it.
CANCEL_REASONS = ((re.compile(r"The run was cancell?ed by @([A-Za-z0-9-]{1,39})"), "The run was cancelled by {0}.", ""),
                  (re.compile(r"higher priority waiting request for 'verify-slot-"), "Too many jobs were waiting for "
                   "a verifier slot, so GitHub cancelled one of this run's.", ""),
                  (re.compile(r"higher priority waiting request"), "A newer run for this pull request replaced it.",
                   "The newer run posts the verdict here."))
TIMED_OUT_JOB = re.compile(r"exceeded the maximum execution time of (\d+) minutes")
VERIFIER_FAILED = "The verifier job stopped with an error, so nothing was recorded."
LANDING_FAILED = ("The verdicts were ready, but landing them on main failed before anything was written, so nothing "
                  "was recorded.")
LANDING_SKIPPED = "The verdicts were ready, but the landing job did not start, so nothing was recorded."


def _site() -> str:
    """The site that shows the records: vars.SITE_URL in verify.yml."""
    return (os.environ.get("SITE_URL") or "https://ignition.cafe").rstrip("/")


def _owner(repo_full: str) -> str:
    """Who looks after the pipeline: vars.MAINTAINER in verify.yml, or the repository's owner."""
    return os.environ.get("MAINTAINER") or repo_full.split("/")[0]


def for_the_owner(repo_full: str) -> str:
    """The next step of a failure that is not the submitter's: the owner looks; a new run is safe afterwards."""
    return (f"Nothing points to a problem with the submission. @{_owner(repo_full)}, please look at the run. "
            "Afterwards, closing and reopening this pull request verifies it again.")


def _run_notes(repo_full: str, run_id: str) -> tuple[str, str, int | None]:
    """Why the run stopped and what to do next, and the limit in minutes of a job that ran out of time, from the
    annotations GitHub puts on its unfinished jobs; a job that times out ends as a failure, not as cancelled."""
    try:
        for job in json.loads(_gh(f"repos/{repo_full}/actions/runs/{run_id}/jobs?per_page=100"))["jobs"]:
            if job.get("conclusion") not in ("cancelled", "failure"):
                continue
            for note in json.loads(_gh(f"repos/{repo_full}/check-runs/{job['id']}/annotations")):
                text = note.get("message") or ""
                m = TIMED_OUT_JOB.search(text)
                if m:
                    return "", "", int(m.group(1))
                for pattern, said, step in CANCEL_REASONS:
                    m = pattern.search(text)
                    if m:
                        return said.format(*m.groups()), step, None
    except (SystemExit, ValueError, KeyError, TypeError):
        pass
    return "", "", None


def final_stage(verify: str, land: str, timed_out: int | None = None) -> tuple[str, str]:
    """How a run that did not post its verdict ends, from the results of its verify and land jobs: the stage, and
    the reason. Every failure here is the pipeline's, not the submitter's."""
    if timed_out:
        return "failed", (f"A job ran longer than its limit of {timed_out} minutes, so nothing was recorded. Each "
                          "boundary has its own time limit, and jobs are sized to finish within theirs, so this is "
                          "not about the submission.")
    if verify == "failure":
        return "failed", VERIFIER_FAILED
    if land == "failure":
        return "failed", LANDING_FAILED
    if verify == "success" and land == "skipped":
        return "failed", LANDING_SKIPPED
    return "cancelled", ""


def _landed(repo_full: str, pr: int, dirs: list[str]) -> str | None:
    """The commit on main that landed this pull request's submissions, if one did: land pushes before it comments."""
    for d in dirs:
        for c in json.loads(_gh(f"repos/{repo_full}/commits?sha=main&path={d}&per_page=1")):
            if f"Pull-Request: #{pr}\n" in c["commit"]["message"] + "\n":
                return c["sha"]
    return None


def _report(repo_full: str, pr: int, mine: list[dict], run_id: str, verify: str, land: str, **kw) -> None:
    """End the status comment of a run that did not post its verdict. First main: a run stopped after its push has
    landed, so it says where and closes the pull request. Otherwise it says why it failed or was cancelled, while the
    status comment is still this run's."""
    own, newer = _own(mine, kw.get("run_url", ""))
    dirs = sorted({j["dir"] for j in (kw.get("gate_doc") or {}).get("jobs", []) if j.get("dir")})
    sha = _landed(repo_full, pr, dirs) if land in ("failure", "cancelled") else None
    if sha:
        _gh("-X", "PATCH", f"repos/{repo_full}/pulls/{pr}", "-f", "state=closed")
        out = os.environ.get("GITHUB_OUTPUT")
        if out:  # the report job then deletes the submit/ branch and asks the site to rebuild, as land does
            with open(out, "a") as f:
                f.write(f"landed={sha}\n")
    if (own and not _open(own)) or (not own and newer):
        print("left the status comments as they are: this run's result or a newer run has them")
        return
    said, step, timed_out = _run_notes(repo_full, run_id) if run_id and not sha else ("", "", None)
    if sha:
        stage, kw["sha"] = "stopped", sha
    else:
        stage, kw["reason"] = final_stage(verify, land, timed_out)
    if stage == "cancelled":
        kw["reason"], kw["next_step"] = said, step
    elif stage == "failed":
        kw["next_step"] = for_the_owner(repo_full)
    body = comment_body(stage, repo_full=repo_full, **kw)
    if not own:  # the queued comment could not be posted: the result is a new comment
        _gh("-X", "POST", f"repos/{repo_full}/issues/{pr}/comments", "-f", f"body={body}")
        return
    if stage == "cancelled" or newer:  # below a newer run's status, a new comment would read as about the new commit
        _gh("-X", "PATCH", f"repos/{repo_full}/issues/comments/{own['id']}", "-f", f"body={body}")
        return
    _finished(repo_full, own, kw.get("run_url", ""))
    _gh("-X", "POST", f"repos/{repo_full}/issues/{pr}/comments", "-f", f"body={body}")


RUN_ID = re.compile(r"/actions/runs/(\d+)")


def _own(mine: list[dict], run_url: str) -> tuple[dict | None, bool]:
    """This run's latest status comment, found by its link, and whether a newer run has posted one. A run edits
    only its own."""
    own = next((c for c in reversed(mine) if run_url and run_url in c["body"]), None)
    this = RUN_ID.search(run_url or "")
    newer = bool(this) and any(int(m.group(1)) > int(this.group(1)) for c in mine if (m := RUN_ID.search(c["body"])))
    return own, newer


def _open(comment: dict) -> bool:
    return comment["body"].startswith((MARKERS["queued"], MARKERS["started"]))


def _finished(repo_full: str, last: dict, run_url: str) -> None:
    follow = f" [See the run]({run_url})." if run_url else ""
    _gh("-X", "PATCH", f"repos/{repo_full}/issues/comments/{last['id']}", "-f",
        f"body={MARKERS['finished']}\n**Finished.** The result is in the next comment.{follow}")


def _started(repo_full: str, run_id: str) -> int:
    """Verifier jobs of this run that GitHub has started, from its jobs: the latest attempt of each."""
    jobs = json.loads(_gh(f"repos/{repo_full}/actions/runs/{run_id}/jobs?per_page=100"))["jobs"]
    return sum(1 for j in jobs if JOB_NAME.search(j.get("name") or "") and j.get("status") in ("in_progress", "completed"))


def comment(repo_full: str, pr: int, stage: str, run_id: str = "", verify: str = "", land: str = "", **kw) -> None:
    """queued and started update this run's status comment; the verdict, a refusal or a failure is a new comment. report
    ends the status comment of a run that did not post its verdict, from the results of its verify and land jobs
    (see _report)."""
    if stage == "queued" and run_id:
        kw["ahead"] = _ahead(repo_full, run_id)
    mine = [c for c in _comments(repo_full, pr) if c["body"].startswith(STATUS)]
    if stage == "report":
        _report(repo_full, pr, mine, run_id, verify, land, **kw)
        return
    own, newer = _own(mine, kw.get("run_url", ""))
    if stage in ("queued", "started") and (newer or own and not _open(own)):
        print("left the status comments as they are: this run's result or a newer run has them")
        return
    if stage == "started" and run_id:
        kw["started"] = _started(repo_full, run_id)
    body = comment_body(stage, repo_full=repo_full, **kw)
    if stage in ("queued", "started"):
        if own:
            _gh("-X", "PATCH", f"repos/{repo_full}/issues/comments/{own['id']}", "-f", f"body={body}")
        else:
            _gh("-X", "POST", f"repos/{repo_full}/issues/{pr}/comments", "-f", f"body={body}")
        return
    if own and _open(own):
        _finished(repo_full, own, kw.get("run_url", ""))
    _gh("-X", "POST", f"repos/{repo_full}/issues/{pr}/comments", "-f", f"body={body}")


def tell_left_out(repo_full: str, records: str, build: dict) -> None:
    """Say once on the pull request of each landed record the site leaves out why, from the site's build.json. The
    build deploys without such a record (scripts/build_static.py), so this is where anyone hears of it."""
    from .repo import RecordsRepo

    rp = RecordsRepo(records)
    for x in build.get("left_out") or []:
        sid = str(x.get("id"))
        found = sorted(rp.path.glob(f"submissions/*/*/*/{sid}")) if PARENT.match(sid) else []
        rel = str(found[0].relative_to(rp.path)) if found else ""
        pr = rel and (rp.pull_request(rp.history(rel)) or rp.merged_pull_request(rel))
        if not pr:
            continue
        mark = f"<!-- ignition-left-out {sid} -->"
        if any(c["body"].startswith(mark) for c in _comments(repo_full, pr)):
            continue
        why = " ".join(str(x.get("why") or "no reason given").replace("`", "'").split())
        _gh("-X", "POST", f"repos/{repo_full}/issues/{pr}/comments", "-f", f"body={mark}\n**Not on the site yet.** "
            f"`{sid}` is on main with its verdict, but the site build leaves it out: `{why}`. Nothing is lost, and "
            f"you need to do nothing. @{_owner(repo_full)}, please look at the site build; the first build after "
            "the fix shows the record.")


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.github_verify")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gate"); g.add_argument("--repo", default="."); g.add_argument("--base", required=True)
    g.add_argument("--head", required=True); g.add_argument("--author", required=True)
    g.add_argument("--active", type=int, default=0, help="other pull requests by this author in verification")
    g.add_argument("--pr", type=int, default=0, help="the pull request number, which picks its verifier slots")
    r = sub.add_parser("run"); r.add_argument("--dir", required=True); r.add_argument("--board", required=True)
    r.add_argument("--out", required=True); r.add_argument("--part", type=int, default=0)
    r.add_argument("--parts", type=int, default=1); r.add_argument("--workers", type=int, default=4)
    c = sub.add_parser("comment"); c.add_argument("--repo", required=True); c.add_argument("--pr", type=int, required=True)
    c.add_argument("--stage", required=True, choices=["queued", "started", "done", "refused", "failed", "report"])
    c.add_argument("--run-id", default="", help="this run: its jobs, the jobs ahead of it, and why it stopped")
    c.add_argument("--verify-result", default="", help="for --stage report: the result of the verify job")
    c.add_argument("--land-result", default="", help="for --stage report: the result of the land job")
    c.add_argument("--gate"); c.add_argument("--landed"); c.add_argument("--run-url", default="")
    c.add_argument("--ref", default="")
    c.add_argument("--reason-file", help="for --stage failed: the land step's error output")
    la = sub.add_parser("land"); la.add_argument("--repo", default="."); la.add_argument("--pr", type=int, required=True)
    la.add_argument("--head", required=True); la.add_argument("--receipts", required=True)
    g.add_argument("--author-id", type=int, default=None, help="the pull request author's numeric GitHub id")
    la.add_argument("--author-id", type=int, required=True, help="the pull request author's numeric GitHub id")
    la.add_argument("--author", required=True, help="the pull request author's login")
    la.add_argument("--approved", help="the gate job's approved files (its files output), which land must match")
    lo = sub.add_parser("left-out"); lo.add_argument("--repo", required=True); lo.add_argument("--records", default=".")
    lo.add_argument("--build", required=True, help="the live site's build.json")
    a = ap.parse_args()
    if a.cmd == "gate":
        res = gate(a.repo, a.base, a.head, a.author, a.active, a.author_id, a.pr)
        print(json.dumps(res))
        sys.exit(0 if res["ok"] else 1)
    elif a.cmd == "run":
        rc = run_dir(a.dir, a.board, a.out, a.part, a.parts, a.workers)
        print(json.dumps({k: rc.get(k) for k in ("status", "reason", "results_sha256")}))
    elif a.cmd == "comment":
        g = json.loads(Path(a.gate).read_text()) if a.gate and Path(a.gate).exists() else None
        landed = json.loads(Path(a.landed).read_text()) if a.landed and Path(a.landed).exists() else None
        reason, step = "", ""
        if a.reason_file and Path(a.reason_file).exists():
            lines = [ln for ln in Path(a.reason_file).read_text().splitlines() if "not landing:" in ln or "cannot land:" in ln]
            if lines:
                ours = "cannot land:" in lines[-1]
                reason = re.split(r"not landing:|cannot land:", lines[-1], maxsplit=1)[-1].strip().rstrip(".") + "."
                reason = reason[:1].upper() + reason[1:]
                step = for_the_owner(a.repo) if ours else ""
            else:
                reason, step = LANDING_FAILED, for_the_owner(a.repo)
        comment(a.repo, a.pr, a.stage, run_id=a.run_id, verify=a.verify_result, land=a.land_result, gate_doc=g,
                landed=landed, run_url=a.run_url, ref=a.ref, errors=(g or {}).get("errors"), reason=reason,
                next_step=step)
    elif a.cmd == "left-out":
        tell_left_out(a.repo, a.records, json.loads(Path(a.build).read_text() or "{}"))
    else:
        approved = json.loads(Path(a.approved).read_text()) if a.approved else None
        print(json.dumps(land(a.repo, a.pr, a.head, a.receipts, a.author, a.author_id, approved)))


if __name__ == "__main__":
    main()
