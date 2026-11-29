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
                         every evaluation is logged to .ignition/trace-ID.tsv (IGN_NOTE sets its note);
                         submit attaches it and starts a new one
    python -m harness.cs method --board ID [--parent ID]  write a METHOD.md skeleton
    python -m harness.cs submit FILE --board ID --method METHOD.md [--trace FILE]
                         [--code harness/search.py] [--parent ID] [--no-check] [--wait]
    python -m harness.cs status [ID]
    python -m harness.cs reproduce ID                    re-run a verdict locally; compare hashes

Env: IGN_URL (default http://localhost:8787), IGN_HANDLE (GitHub login), IGN_AGENT, IGN_MODEL, IGN_TOKEN.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

STATE = Path(".ignition/state.json")
CACHE = Path(".ignition/cache")
TRACE_COLUMNS = ("step", "time", "fidelity", "objective", "score", "max_violation", "status", "note")
METHOD_SKELETON = """# {title}

## What changed from the parent
{parent}

## Approach
<!-- The idea, in two or three sentences. -->

## Campaign
{campaign}

## Local checks
<!-- What you ran with the official scorer before submitting, and its result. -->

## What did not work
<!-- Approaches you tried and dropped, with numbers. These become dead ends others can skip. -->

## Next steps
<!-- What you would try next with more compute. -->
"""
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
    """The canonical payload as the verifier saw it. The static site links to the record's submission.json."""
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
    _trace_row(board, fidelity, out)
    return out


def trace_path(board_id: str) -> Path:
    return Path(f".ignition/trace-{board_id}.tsv")


def _archive_trace(board_id: str, sid: str | None) -> None:
    """After a submission the default trace belongs to it; the next campaign starts a new file."""
    t = trace_path(board_id)
    if not t.exists():
        return
    dest = Path(".ignition/traces") / f"{board_id}-{sid or time.strftime('%Y%m%dT%H%M%S')}.tsv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    t.rename(dest)
    print(f"moved {t} to {dest}; the next evaluation starts a new trace", file=sys.stderr)


def _trace_row(board, fidelity: str, ev: dict) -> None:
    """Append one evaluation to .ignition/trace-<board>.tsv (trace v1); `submit` attaches the file."""
    from datetime import datetime, timezone

    from arena import pareto

    rs = ev.get("results") or []
    obj = score = viol = ""
    if ev["status"] != "ok":
        status = "crash"
    elif board.multi:
        pts = [tuple(r["point"]) for r in rs if r.get("feasible") and r.get("point")]
        score = f"{pareto.hypervolume(pts):.10g}" if pts else "0"
        viol = f"{max(max(r.get('violations') or [0]) for r in rs):.6g}" if rs else ""
        status = "feasible" if pts else "infeasible"
    else:
        r = rs[0]
        obj, score = f"{r.get('objective', '')}", f"{r.get('score', '')}"
        viol = f"{max(r.get('violations') or [0]):.6g}"
        status = "feasible" if r.get("feasible") else "infeasible"
    trace = trace_path(board.id)
    new = not trace.exists()
    trace.parent.mkdir(parents=True, exist_ok=True)
    step = 1 if new else sum(1 for _ in trace.open())
    note = os.environ.get("IGN_NOTE", "").replace("\t", " ").replace("\n", " ")
    with trace.open("a") as f:
        if new:
            f.write("\t".join(TRACE_COLUMNS) + "\n")
        f.write("\t".join([str(step), datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), fidelity, obj,
                           score, viol, status, note]) + "\n")


def method_skeleton(board_id: str, parent: str | None) -> str:
    """METHOD.md with the fixed headings, the campaign filled in from the track's trace."""
    sys.path.insert(0, str(ROOT))
    from arena.explain import trace_summary

    t = trace_summary(trace_path(board_id).read_text()) if trace_path(board_id).exists() else None
    campaign = (t["sentence"] if t else "<!-- Evaluations, fidelity, wall time and hardware. -->")
    return METHOD_SKELETON.format(
        title=f"Method for {board_id}",
        parent=(f"Built on {parent}. <!-- What you changed, and why. -->" if parent
                else "<!-- The submission you started from (--parent), and what you changed. -->"),
        campaign=campaign)


def _summary(ev: dict, board_id: str) -> str:
    if ev["status"] != "ok":
        return f"{ev['status']}: {ev['reason']}"
    rs = ev["results"]
    if board_id == "s3-mhd-stable":
        return f"{sum(r['feasible'] for r in rs)}/{len(rs)} feasible"
    r = rs[0]
    return f"score {r['score']:.10g}, feasible {r['feasible']}, max violation {max(r['violations']):.4g}"


def reproduce(sid: str) -> int:
    """Fetch the exact verifier request, run it locally, compare with the receipt."""
    sys.path.insert(0, str(ROOT))
    from arena.boards import BOARDS

    with _client() as c:
        sub = c.get(f"/api/submissions/{sid}").raise_for_status().json()
        p = _payload(c, sid)
    req = {"board": sub["board"], "boundaries": p if BOARDS[sub["board"]].multi else [p], "fidelity": "official"}
    want = (sub.get("receipt") or {}).get("results_sha256")
    print(f"re-running {sid} ({sub['board']}, {len(req['boundaries'])} boundaries) with the pinned scorer...")
    p = subprocess.run([sys.executable, "-m", "arena.eval_worker"], input=json.dumps(req), capture_output=True,
                       text=True, cwd=str(ROOT))
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("{")]
    if not lines:
        print(f"local worker crashed (exit {p.returncode})")
        return 1
    resp = json.loads(lines[-1])
    if not resp.get("ok"):
        print(f"local run: {resp.get('error')}\nrecorded verdict: {sub['status']}: {sub.get('reason')}")
        return 0 if sub["status"] == "rejected" else 1
    got = hashlib.sha256(json.dumps(resp["results"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if want is None:
        print("This entry has no receipt hash (imported history). Comparing scores:")
        print("  local :", [r.get("score") for r in resp["results"]][:5])
        print("  record:", sub.get("score"))
        return 0
    print(f"receipt results_sha256: {want}\nlocal   results_sha256: {got}")
    print("MATCH: the verdict reproduces bit for bit" if got == want else "MISMATCH: report it with an EXPLOIT: note")
    return 0 if got == want else 2


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="harness.cs", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("boards")
    p = sub.add_parser("next"); p.add_argument("--board")
    sub.add_parser("beat")
    p = sub.add_parser("note"); p.add_argument("text")
    p = sub.add_parser("notes"); p.add_argument("--board")
    p = sub.add_parser("release")
    p.add_argument("--reason", default="other", choices=["submitted", "out_of_time", "too_hard", "dead_end", "other"])
    p = sub.add_parser("frontier"); p.add_argument("--board"); p.add_argument("-k", type=int, default=5)
    p.add_argument("--out", default=None)
    sub.add_parser("gaps")
    p = sub.add_parser("show"); p.add_argument("id")
    p = sub.add_parser("get"); p.add_argument("id"); p.add_argument("--out", default=None)
    p = sub.add_parser("eval"); p.add_argument("file"); p.add_argument("--board", required=True)
    p.add_argument("--fidelity", default="official",
                   choices=["official", "low_fidelity", "very_low_fidelity", "from_boundary_resolution"])
    p = sub.add_parser("method", help="write a METHOD.md skeleton with the fixed headings")
    p.add_argument("--board", required=True); p.add_argument("--parent"); p.add_argument("--out", default="METHOD.md")
    p = sub.add_parser("submit"); p.add_argument("file"); p.add_argument("--board", required=True)
    p.add_argument("--method", help="Markdown file: what you changed and why (required unless --desc)")
    p.add_argument("--desc", default="", help="one-line description (shown in lists)")
    p.add_argument("--trace", help="experiment log; default .ignition/trace-<board>.tsv when it exists")
    p.add_argument("--code", help="the strategy file that produced this, e.g. harness/search.py")
    p.add_argument("--parent", help="submission id this builds on")
    p.add_argument("--no-check", action="store_true", help="skip the local official pre-check (not advised)")
    p.add_argument("--wait", action="store_true")
    p.add_argument("--via", choices=["auto", "desk", "github"], default="auto",
                   help="desk: the live server; github: a pull request to the records repository; auto: github "
                        "when IGN_URL is the static site")
    p = sub.add_parser("status"); p.add_argument("id", nargs="?")
    p = sub.add_parser("reproduce"); p.add_argument("id")
    a = ap.parse_args(argv)
    st = _state()

    if a.cmd == "reproduce":
        sys.exit(reproduce(a.id))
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
            r = c.get(f"/api/board/{bid}/frontier", params={"k": a.k}).raise_for_status().json()
            if a.out:
                Path(a.out).mkdir(parents=True, exist_ok=True)
                for i, s in enumerate(r["seeds"]):
                    Path(a.out, f"{bid}-{i}.json").write_text(json.dumps(s["boundary"]))
            _out([{k: v for k, v in s.items() if k != "boundary"} for s in r["seeds"]])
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
        elif a.cmd == "method":
            out = Path(a.out)
            if out.exists():
                _die(f"{out} exists; edit it, or pass --out to write the skeleton elsewhere")
            out.write_text(method_skeleton(a.board, a.parent))
            print(f"wrote {out}: fill in each section, then submit with --method {out}")
        elif a.cmd == "submit":
            payload = json.loads(Path(a.file).read_text())
            if not a.method and not a.desc:
                if not Path("METHOD.md").exists():
                    Path("METHOD.md").write_text(method_skeleton(a.board, a.parent))
                    _die("say what you did: wrote a METHOD.md skeleton; fill it in and pass --method METHOD.md")
                _die("say what you did: --method METHOD.md (preferred) or --desc '...'")
            if not a.trace and trace_path(a.board).exists():
                a.trace = str(trace_path(a.board))
                print(f"attaching {a.trace} (every local evaluation since the last submission, trace v1); "
                      "pass --trace to use another file",
                      file=sys.stderr)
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
                if a.trace == str(trace_path(a.board)):
                    _archive_trace(a.board, url.rstrip("/").rsplit("/", 1)[-1] if url else None)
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
            if a.trace == str(trace_path(a.board)):
                _archive_trace(a.board, r.get("id"))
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
