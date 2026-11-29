"""The live view: what is in verification, what landed, the re-run, the desk. Built from GitHub's answers at
build time on the static site; the browser reads only /api/live.json."""

import contextlib
import json
import os

import pytest

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import live  # noqa: E402

T0 = "2026-11-29T04:50:19Z"


def pr(n, branch, sha, labels=()):
    return {"number": n, "html_url": f"https://github.com/o/r/pull/{n}", "title": f"s2: try {n}",
            "user": {"login": "alice"}, "created_at": T0, "head": {"ref": branch, "sha": sha},
            "labels": [{"name": x} for x in labels]}


def run(i, sha, branch, status, conclusion=None, started="2026-11-29T04:50:22Z", updated="2026-11-29T04:55:34Z"):
    return {"id": i, "head_sha": sha, "head_branch": branch, "status": status, "conclusion": conclusion,
            "html_url": f"https://github.com/o/r/actions/runs/{i}", "created_at": started, "run_started_at": started,
            "updated_at": updated, "event": "pull_request_target"}


def job(name, status, conclusion=None, started="2026-11-29T04:50:25Z"):
    return {"name": name, "status": status, "conclusion": conclusion, "started_at": started, "completed_at": None}


B = "submit/s2-simple-to-build/S-"


def test_each_pull_request_gets_its_stage():
    raw = {"fetched": 1795928200.0, "rerun_runs": [], "pulls": [
        pr(1, B + "000000000001", "a1"), pr(2, B + "000000000002", "a2"), pr(3, B + "000000000003", "a3"),
        pr(4, B + "000000000004", "a4"), pr(5, B + "000000000005", "a5"), pr(6, "library/arxiv", "a6", ["library"]),
        pr(7, B + "000000000007", "a7")],
        "runs": [run(11, "a1", B + "000000000001", "queued"),
                 run(12, "a2", B + "000000000002", "in_progress"),
                 run(13, "a3", B + "000000000003", "in_progress"),
                 run(14, "a4", B + "000000000004", "completed", "failure"),
                 run(15, "a5", B + "000000000005", "in_progress"),
                 run(16, "a6", "library/arxiv", "in_progress"),
                 run(9, "old", B + "000000000009", "completed", "success")],
        "jobs": {"12": [job("gate", "in_progress")],
                 "13": [job("gate", "completed", "success"), job("started", "completed", "success"),
                        job("verify (a, s2, S-3, 0)", "completed", "success", "2026-11-29T04:50:39Z"),
                        job("verify (a, s2, S-3, 1)", "in_progress", None, "2026-11-29T04:50:40Z")],
                 "14": [job("gate", "completed", "failure")],
                 "15": [job("gate", "completed", "success"), job("verify (a)", "completed", "success"),
                        job("land", "in_progress", None, "2026-11-29T04:54:42Z")]}}
    s = live.summarize(raw)
    by = {x["number"]: x for x in s["in_verification"]}
    assert set(by) == {1, 2, 3, 4, 5, 7}  # the library pull request is not a submission
    assert by[1]["stage"] == "queued" and by[2]["stage"] == "checking"
    assert (by[3]["stage"], by[3]["parts_done"], by[3]["parts"]) == ("verifying", 1, 2)
    assert by[3]["since"] == pytest.approx(1795927839.0)  # the first verify job's start
    assert by[4]["stage"] == "refused" and by[5]["stage"] == "landing" and by[7]["stage"] == "waiting"
    assert by[3]["board"] == "s2-simple-to-build" and by[3]["id"] == "S-000000000003"
    assert by[3]["run_url"].endswith("/13") and by[3]["handle"] == "alice"
    # Pull request 9 landed in 5 min 12 s: the typical time for its track.
    assert s["typical_s"] == {"s2-simple-to-build": 312.0}


def test_a_github_error_leaves_an_empty_list_and_says_why():
    s = live.summarize({"error": "HTTPError: 403", "fetched": 1.0})
    assert s["in_verification"] == [] and s["github_error"] == "HTTPError: 403"


def test_the_digest_moves_with_every_stage_and_part():
    raw = {"pulls": [pr(1, B + "000000000001", "a1")], "runs": [run(11, "a1", B + "000000000001", "queued")],
           "rerun_runs": [], "jobs": {}, "fetched": 1.0}
    d = live.digest(raw)
    assert d == live.digest({**raw, "fetched": 2.0})
    assert d != live.digest({**raw, "pulls": []})
    going = {**raw, "runs": [run(11, "a1", B + "000000000001", "in_progress")]}
    stages = [live.digest({**going, "jobs": {"11": jobs}}) for jobs in (
        [job("gate", "in_progress")],
        [job("gate", "completed", "success"), job("verify (0)", "in_progress"), job("verify (1)", "in_progress")],
        [job("gate", "completed", "success"), job("verify (0)", "completed", "success"), job("verify (1)", "in_progress")],
        [job("gate", "completed", "success"), job("verify (0)", "completed", "success"),
         job("verify (1)", "completed", "success"), job("land", "in_progress")])]
    assert len(set(stages + [d])) == 5
    assert live.summarize({**going, "jobs": {}})["digest"] == live.digest({**going, "jobs": {}})


def test_the_rerun_block_shows_the_run_in_progress_first():
    raw = {"pulls": [], "runs": [], "jobs": {}, "fetched": 1.0,
           "rerun_runs": [run(2, "m", "main", "pending"), run(1, "m", "main", "in_progress"),
                          run(0, "m", "main", "completed", "success")]}
    assert live.summarize(raw)["rerun_run"]["status"] == "in_progress"
    assert live.summarize({**raw, "rerun_runs": raw["rerun_runs"][::2]})["rerun_run"]["status"] == "pending"


def test_fetch_never_raises(monkeypatch):
    def boom(*a, **k):
        raise OSError("no network")

    monkeypatch.setattr(live, "_get", boom)
    assert "no network" in live.fetch_github("o/r")["error"]


def test_the_live_api_on_the_static_build(tmp_path, monkeypatch):
    import importlib

    from fastapi.testclient import TestClient

    from tests.test_agentdata import landed_records

    repo = landed_records(tmp_path, monkeypatch)
    monkeypatch.setenv("ARENA_REPO", str(repo.path))
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "live.db"))
    monkeypatch.setenv("ARENA_NO_WORKERS", "1")
    monkeypatch.setenv("ARENA_STATIC", "1")
    monkeypatch.setenv("ARENA_LIVE_GITHUB", "o/r")
    first = pr(6, B + "000000000006", "a6")
    first["user"]["login"] = "newcomer"
    raw = {"fetched": 1795928200.0, "pulls": [pr(5, B + "000000000005", "a5"), first], "rerun_runs": [],
           "runs": [run(15, "a5", B + "000000000005", "in_progress")], "jobs": {"15": [job("gate", "in_progress")]}}
    monkeypatch.setattr(live, "fetch_github", lambda slug, token=None: raw)
    from arena import server

    server = importlib.reload(server)
    with TestClient(server.app) as c:
        d = c.get("/api/live.json").json()
    assert d["static"] is True and d["desk"] is None
    assert [x["stage"] for x in d["in_verification"]] == ["checking", "waiting"]
    # alice has a landed record, so a solver page; a first-time submitter has none yet.
    assert [x["known"] for x in d["in_verification"]] == [True, False]
    assert d["digest"] == live.digest(raw)  # the build keeps the digest of its own read
    assert d["landed"][0]["id"] == "S-0123456789ab" and d["landed"][0]["agent"] == "claude-code"
    assert d["generated"] > 0 and d["rerun"] == {"done": 0, "total": 0, "run": None}


def test_a_desk_shows_its_queue_and_leases(tmp_path, monkeypatch):
    from tests.test_agentdata import desk
    from tests.test_github_verify import BOUNDARY

    monkeypatch.delenv("ARENA_STATIC", raising=False)
    monkeypatch.delenv("ARENA_LIVE_GITHUB", raising=False)
    server, client = desk(tmp_path, monkeypatch)
    with client as c:
        lease = c.get("/api/desk/next", params={"handle": "bob", "agent": "codex", "model": "m"}).json()["lease"]
        r = c.post("/api/submit", json={"board": "s2-simple-to-build", "handle": "bob", "agent": "codex", "model": "m",
                                        "payload": BOUNDARY, "description": "t", "lease": lease})
        d = c.get("/api/live").json()
    assert d["static"] is False and d["github_error"] is None
    assert d["desk"]["leases"][0]["handle"] == "bob"
    q = d["in_verification"]
    assert len(q) == 1 and q[0]["stage"] == "queued" and q[0]["source"] == "desk"
    assert q[0]["id"] in (r.json()["id"], None)
    json.dumps(d)
    with contextlib.suppress(Exception):
        server.engine.stop()


def test_the_site_rebuilds_when_a_verification_moves():
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parent.parent
    pages = (root / ".github" / "workflows" / "pages.yml").read_text()
    assert "scripts/pinned.py arena.live digest" in pages
    assert '[ "$(jq -r .live <<<"$live")" = "$state" ]' in pages
    assert '--live-github "$RECORDS"' in pages and "--live-digest" not in pages
    verify = yaml.safe_load((root / "records-workflows" / "verify.yml").read_text())
    started = [s for s in verify["jobs"]["started"]["steps"] if "dispatches" in (s.get("run") or "")]
    assert started and started[0]["if"] == "vars.SITE_DISPATCH_ENABLED == 'true'"


def test_the_data_and_live_pages_render_for_crawlers(tmp_path, monkeypatch):
    from tests.test_agentdata import desk

    server, client = desk(tmp_path, monkeypatch)
    with client as c:
        for path, title in (("/data", "Data · "), ("/live", "Live · ")):
            r = c.get(path)
            assert r.status_code == 200 and f"<title>{title}" in r.text, path
        assert "/data" in c.get("/sitemap.xml").text and "/api/data.json" in c.get("/llms.txt").text



def test_a_failed_read_is_not_kept_as_the_live_state():
    assert live.digest({"error": "URLError", "fetched": 1.0}) == "unavailable"
    s = live.summarize({"error": "URLError", "fetched": 1.0})
    assert s["digest"] == "unavailable" and s["github_error"] == "URLError"


# ---------------------------------------------------------------------- round 3
def test_a_successful_run_on_an_open_pull_request_is_landing():
    raw = {"pulls": [pr(1, B + "000000000001", "a1")], "runs": [run(11, "a1", B + "000000000001", "completed", "success")],
           "jobs": {}, "rerun_runs": [], "fetched": 1.0}
    assert live.summarize(raw)["in_verification"][0]["stage"] == "landing"


def test_the_rerun_block_counts_finished_jobs():
    raw = {"pulls": [], "runs": [], "jobs": {}, "fetched": 1.0, "rerun_runs": [run(1, "m", "main", "in_progress")],
           "rerun_jobs": [job("plan", "completed", "success")] + [job(f"rerun ({i})", "completed", "success")
                                                                  for i in range(20)]
           + [job(f"rerun ({i})", "in_progress") for i in range(20, 48)]}
    r = live.summarize(raw)["rerun_run"]
    assert (r["jobs_done"], r["jobs"]) == (21, 49)


def test_the_mcp_tool_says_what_is_in_verification(tmp_path):
    import asyncio

    import httpx

    from arena import mcp_server

    files = {"/api/activity.json": {"submissions": [{"id": "S-1"}], "notes": []},
             "/api/live.json": {"generated": 1795928400.0, "static": True, "github_error": None, "typical_s": {},
                                "in_verification": [{"number": 7, "stage": "verifying", "parts_done": 1, "parts": 2}],
                                "rerun": {"done": 0, "total": 1, "run": None}}}

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=files[req.url.path]) if req.url.path in files else httpx.Response(404)

    api = mcp_server.Api("https://static.example", httpx.AsyncClient(base_url="https://static.example",
                                                                       transport=httpx.MockTransport(handler)))
    res = asyncio.run(mcp_server.build(api).call_tool("live_activity", {}))
    out = res.structured_content or json.loads(res.content[0].text)
    assert out["in_verification"][0]["stage"] == "verifying" and out["as_of"] == 1795928400.0 and out["static"] is True
    assert out["verdicts"] == [{"id": "S-1"}] and "notes" in out


def test_the_compare_step_reads_the_deployed_build_json_past_the_cache():
    from pathlib import Path

    pages = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "pages.yml").read_text()
    assert '-H "Cache-Control: no-cache" "$SITE/build.json?t=$(date +%s)"' in pages
