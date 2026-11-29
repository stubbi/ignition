"""What is happening now: submissions in verification, recent verdicts, the re-run of the imported history, and a
desk's queue and leases.

On the static site "now" is the build. The build reads GitHub's public API with its workflow token and writes
/api/live.json; the browser reads only that file, from the site itself. The pages workflow compares `digest` with
the live build's and deploys when a pull request or its verification run moved.

    python -I scripts/pinned.py arena.live digest --repo stubbi/ignition-records
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import threading
import time
import urllib.request
from datetime import datetime

BRANCH = re.compile(r"^submit/([a-z0-9-]{1,40})/(S-[0-9a-f]{12})$")
WAITING = ("action_required", "waiting", "pending")
QUEUED = ("queued", "requested")


def _get(path: str, token: str | None = None):
    api = os.environ.get("ARENA_GITHUB_API", "https://api.github.com").rstrip("/")
    req = urllib.request.Request(api + path, headers={"accept": "application/vnd.github+json",
                                                      **({"authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def fetch_github(slug: str, token: str | None = None) -> dict:
    """The answers summarize() needs: open pull requests, recent verify runs, the jobs of the runs that matter
    and the latest re-run. Never raises; an error is returned in the result."""
    now = time.time()
    try:
        pulls = _get(f"/repos/{slug}/pulls?state=open&per_page=100", token)
        runs = _get(f"/repos/{slug}/actions/workflows/verify.yml/runs?per_page=50", token)["workflow_runs"]
        heads = {p["head"]["sha"] for p in pulls}
        latest, jobs = {}, {}
        for r in runs:  # newest first
            latest.setdefault(r["head_sha"], r)
        for sha, r in list(latest.items())[:30]:
            if sha in heads or r["status"] != "completed":
                jobs[str(r["id"])] = _get(f"/repos/{slug}/actions/runs/{r['id']}/jobs?per_page=100", token)["jobs"]
        rerun = _get(f"/repos/{slug}/actions/workflows/rerun.yml/runs?per_page=10", token)["workflow_runs"]
        going = next((r for r in rerun if r.get("status") == "in_progress"), None)
        rerun_jobs = _get(f"/repos/{slug}/actions/runs/{going['id']}/jobs?per_page=100", token)["jobs"] if going else []
    except Exception as e:  # noqa: BLE001  the page says GitHub could not be read, and the build goes on
        return {"error": f"{type(e).__name__}: {e}"[:200], "fetched": now}
    return {"pulls": pulls, "runs": runs, "jobs": jobs, "rerun_runs": rerun, "rerun_jobs": rerun_jobs, "fetched": now}


def _t(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def stage_of(run: dict | None, jobs: list[dict] | None) -> tuple[str, int | None, int | None, float | None]:
    """(stage, verify parts done, verify parts, since) for one pull request's latest verification run."""
    if run is None:
        return "waiting", None, None, None
    st, jobs = run.get("status"), jobs or []
    if st in WAITING:
        return "waiting", None, None, _t(run.get("created_at"))
    if st in QUEUED:
        return "queued", None, None, _t(run.get("created_at"))
    by = {j["name"]: j for j in jobs}
    verify = [j for j in jobs if j["name"].startswith("verify")]
    if st == "completed":
        c = run.get("conclusion")
        if c == "cancelled":
            return "cancelled", None, None, _t(run.get("updated_at"))
        if c == "success":  # the run closes the pull request as its last step
            return "landing", None, None, _t(run.get("updated_at"))
        gate = by.get("gate")
        return ("refused" if gate and gate.get("conclusion") == "failure" else "failed"), None, None, \
            _t(run.get("updated_at"))
    gate, land = by.get("gate"), by.get("land")
    if not gate or gate.get("status") != "completed":
        return "checking", None, None, _t((gate or {}).get("started_at") or run.get("run_started_at"))
    if land and land.get("status") in ("in_progress", "queued"):
        return "landing", None, None, _t(land.get("started_at"))
    done = sum(1 for j in verify if j.get("status") == "completed")
    starts = [x for x in (_t(j.get("started_at")) for j in verify) if x]
    return "verifying", done, len(verify) or None, min(starts) if starts else _t(run.get("run_started_at"))


def summarize(raw: dict) -> dict:
    """The live view's GitHub part from fetch_github's answers."""
    if raw.get("error"):
        return {"in_verification": [], "typical_s": {}, "rerun_run": None, "github_error": raw["error"],
                "fetched": raw.get("fetched"), "digest": "unavailable"}
    latest: dict[str, dict] = {}
    for r in raw.get("runs") or []:
        latest.setdefault(r["head_sha"], r)
    items = []
    for p in raw.get("pulls") or []:
        if any(lb.get("name") == "library" for lb in p.get("labels") or []):
            continue
        m = BRANCH.match(p["head"]["ref"])
        r = latest.get(p["head"]["sha"])
        if not m and not r:
            continue
        stage, done, total, since = stage_of(r, (raw.get("jobs") or {}).get(str(r["id"])) if r else None)
        items.append({"source": "github", "number": p["number"], "sha": p["head"]["sha"], "url": p["html_url"],
                      "title": p["title"][:200],
                      "handle": p["user"]["login"], "board": m.group(1) if m else None, "id": m.group(2) if m else None,
                      "opened": _t(p["created_at"]), "stage": stage, "parts_done": done, "parts": total,
                      "since": since, "run_url": r["html_url"] if r else None})
    durations: dict[str, list[float]] = {}
    for r in raw.get("runs") or []:
        m = BRANCH.match(r.get("head_branch") or "")
        a, b = _t(r.get("run_started_at")), _t(r.get("updated_at"))
        if m and r.get("status") == "completed" and r.get("conclusion") == "success" and a and b and b > a:
            durations.setdefault(m.group(1), []).append(b - a)
    typical = {k: round(statistics.median(v[:10]), 1) for k, v in durations.items()}
    runs = raw.get("rerun_runs") or []  # newest first; a run in progress matters more than a newer queued one
    rr = next((r for r in runs if r.get("status") == "in_progress"), None) or (runs[0] if runs else None)
    rj = raw.get("rerun_jobs") or [] if rr and rr.get("status") == "in_progress" else []
    rerun = None if not rr else {"id": rr["id"], "status": rr["status"], "conclusion": rr.get("conclusion"),
                                 "url": rr["html_url"], "started": _t(rr.get("run_started_at")),
                                 "updated": _t(rr.get("updated_at")),
                                 "jobs_done": sum(1 for j in rj if j.get("status") == "completed") if rj else None,
                                 "jobs": len(rj) or None}
    state = sorted((x["number"], x["sha"], x["stage"], x["parts_done"], x["parts"]) for x in items)
    key = [state, [rerun["id"], rerun["status"]] if rerun else None]
    return {"in_verification": items, "typical_s": typical, "rerun_run": rerun, "github_error": None,
            "fetched": raw.get("fetched"),
            "digest": hashlib.sha256(json.dumps(key, default=str).encode()).hexdigest()[:16]}


def digest(raw: dict) -> str:
    """Changes when a submission pull request opens, closes or gets a new commit, when its verification moves to
    another stage or finishes a part, and when the re-run starts or ends."""
    return summarize(raw)["digest"]


# ---------------------------------------------------------------------- the API
def snapshot(store, visible, github: dict | None, desk: bool, lease_stale_s: float, now: float) -> dict:
    from . import verdicts

    gh = github or {"in_verification": [], "typical_s": {}, "rerun_run": None, "github_error": None, "digest": None}
    seen: dict[str, bool] = {}

    def known(h: str) -> bool:
        """A solver page exists once a submission by this handle is published."""
        if h not in seen:
            seen[h] = any(visible(r) for r in store.q("SELECT source, visibility FROM submissions WHERE handle=? "
                                                      "LIMIT 50", (h,)))
        return seen[h]

    items = [{**x, "known": known(x["handle"])} for x in gh["in_verification"]]
    if desk:
        for i, s in enumerate(store.q("SELECT id, board, handle, created, status, n_boundaries, source, visibility "
                                      "FROM submissions WHERE status IN ('queued','running') ORDER BY created")):
            items.append({"source": "desk", "id": s["id"] if visible(s) else None, "board": s["board"],
                          "handle": s["handle"] if visible(s) else None, "known": visible(s), "opened": s["created"],
                          "stage": "verifying" if s["status"] == "running" else "queued", "position": i + 1,
                          "boundaries": s["n_boundaries"], "since": s["created"]})
    landed = [{**{k: r[k] for k in ("id", "board", "handle", "agent", "model", "source", "score", "credit", "created")},
               "record": bool(r["record"]), "kind": verdicts.kind(r)}
              for r in store.q("SELECT * FROM submissions WHERE source != 'hf' AND status IN ('accepted','rejected') "
                               "ORDER BY COALESCE(finished, created) DESC LIMIT 60") if visible(r)][:20]
    done = total = 0
    for r in store.q("SELECT rerun FROM submissions WHERE source='hf' AND rerun IS NOT NULL"):
        s = json.loads(r["rerun"])
        done, total = done + (s.get("done") or 0), total + (s.get("total") or 0)
    leases = None
    if desk:
        leases = [{k: x[k] for k in ("board", "handle", "agent", "model", "created", "last_beat")}
                  for x in store.q("SELECT * FROM leases WHERE released IS NULL AND last_beat > ? ORDER BY created",
                                   (now - lease_stale_s,))]
    return {"generated": now, "static": not desk, "in_verification": items, "typical_s": gh["typical_s"],
            "landed": landed, "rerun": {"done": done, "total": total, "run": gh["rerun_run"]},
            "desk": {"leases": leases} if desk else None, "github_error": gh["github_error"], "digest": gh["digest"]}


def register(app, store, visible, lease_stale_s: float) -> None:
    """GET /api/live. With ARENA_LIVE_GITHUB=<owner/records> it adds that repository's pull requests, read at most
    once a minute with GITHUB_TOKEN."""
    cache: dict = {"t": 0.0, "v": None}
    lock = threading.Lock()

    def github() -> dict | None:
        slug = os.environ.get("ARENA_LIVE_GITHUB")
        if not slug:
            return None
        with lock:
            if cache["v"] is None or time.time() - cache["t"] > 60:
                tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
                cache["v"], cache["t"] = summarize(fetch_github(slug, tok)), time.time()
            return cache["v"]

    @app.get("/api/live")
    def api_live():
        """Submissions in verification with their stage, recent verdicts, the re-run, and a desk's leases."""
        return snapshot(store, visible, github(), os.environ.get("ARENA_STATIC") != "1", lease_stale_s, time.time())


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("digest", help="print the live state's digest, for the pages workflow")
    p.add_argument("--repo", required=True)
    a = ap.parse_args()
    print(digest(fetch_github(a.repo, os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))))


if __name__ == "__main__":
    main()
