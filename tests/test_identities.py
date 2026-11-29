"""Pull requests that landed before identities/github/ existed: their number and their author's GitHub id."""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena.repo import RecordsRepo  # noqa: E402
from tests.test_github_verify import make_pr  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import backfill_identities  # noqa: E402

AUTHORS = {7: ("alice", 4242)}


class Pulls(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        n = int(self.path.rsplit("/", 1)[-1])
        login, gid = AUTHORS[n]
        body = json.dumps({"number": n, "merged": True, "user": {"login": login, "id": gid}}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def api():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Pulls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def landed_the_old_way(tmp_path):
    """Pull request #2 in production landed before land wrote one commit: the pull request was merged as
    "Merge pull request #N", then a verdict commit without a Pull-Request trailer followed."""
    repo, base, head, rel = make_pr(tmp_path)
    repo.git("-c", "user.name=Ignition verifier", "-c", "user.email=verifier@ignition.cafe",
             "merge", "--no-ff", "-q", "-m", "Merge pull request #7", head)
    meta = json.loads((repo.path / rel / "meta.json").read_text())
    (repo.path / rel / "meta.json").write_text(json.dumps({**meta, "source": "github", "visibility": "public"}))
    (repo.path / rel / "receipt.json").write_text(json.dumps({"status": "accepted", "score": 0.5, "feasibility": 0.0}))
    repo.git("add", "--", str(rel))
    repo._commit("s2-simple-to-build: accepted 0.5\n\nBoard: s2-simple-to-build\nSubmission: S-0123456789ab\n"
                 "Verdict: accepted", "Ignition verifier", "verifier@ignition.cafe", 1795900100.0, 1795900100.0)
    assert repo.identities() == {} and "Pull-Request" not in repo.git("log", "-1", "--format=%B")
    return repo, rel


def test_the_number_comes_from_ignitions_merge_commit(tmp_path):
    repo, rel = landed_the_old_way(tmp_path)
    hist = repo.history(str(rel))
    assert RecordsRepo.pull_request(hist) is None  # no trailer in verdicts of that time
    assert repo.merged_pull_request(str(rel)) == 7


def test_the_backfill_records_each_author_once(tmp_path):
    repo, rel = landed_the_old_way(tmp_path)
    srv, url = api()
    try:
        first = backfill_identities.backfill(repo, "o/r", url)
        assert first["problems"] == [] and first["commit"]
        assert repo.identities() == {"alice": {"login": "alice", "id": 4242, "first_pull_request": 7,
                                               "latest_pull_request": 7}}
        head = repo.git("rev-parse", "HEAD").strip()
        again = backfill_identities.backfill(repo, "o/r", url)
        assert again == {"changed": [], "problems": [], "commit": None}
        assert repo.git("rev-parse", "HEAD").strip() == head
        AUTHORS[7] = ("alice", 9999)  # the login now belongs to another account
        third = backfill_identities.backfill(repo, "o/r", url)
        assert third["problems"] and repo.identities()["alice"]["id"] == 4242
        AUTHORS[7] = ("mallory", 5)
        assert "opened by mallory" in backfill_identities.backfill(repo, "o/r", url)["problems"][0]
    finally:
        AUTHORS[7] = ("alice", 4242)
        srv.shutdown()


def test_the_page_says_the_workflow_checked_it(tmp_path, monkeypatch):
    repo, rel = landed_the_old_way(tmp_path)
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "ix.db"))
    monkeypatch.setenv("ARENA_REPO", str(repo.path))
    monkeypatch.setenv("ARENA_REPO_WEB", "https://github.com/o/r")
    import importlib

    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    from arena.repo import reindex

    with TestClient(srv.app) as c:
        reindex(srv.repo, srv.store)
        s = c.get("/api/submissions/S-0123456789ab").json()
        assert s["repo"]["pull_request"] == 7 and s["repo"]["pull_request_url"] == "https://github.com/o/r/pull/7"
    monkeypatch.setenv("ARENA_REPO", os.path.join(os.environ.get("TMPDIR", "/tmp"), "unused-records"))
    importlib.reload(srv)


def test_one_definition_of_verified():
    from arena import verdicts

    base = {"status": "accepted", "source": "github", "reason": ""}
    assert verdicts.kind(base) == "verified"
    assert verdicts.kind(base | {"reason": "infeasible: 'mirror ratio' 0.3 > 0.01"}) == "infeasible"
    assert verdicts.kind(base | {"status": "rejected"}) == "rejected"
    hf = base | {"source": "hf"}
    assert verdicts.kind(hf) == "hf"
    for st in ("differs", "failed", "unstable", "unfinished"):
        assert verdicts.kind(hf | {"reverify": st}) == f"hf-{st}"
        assert verdicts.kind(hf | {"reverify": json.dumps({"status": st})}) == f"hf-{st}"
    assert verdicts.kind(hf | {"reverify": {"status": "matched"}}) == "verified"
    assert verdicts.kind(hf | {"reverify": "nonsense"}) == "hf"
    summary = {"state": "issues", "differs": 1, "fails": 0, "unstable": 0}
    assert verdicts.kind(hf | {"rerun": summary}) == "hf-differs"
    assert verdicts.kind(hf | {"rerun": json.dumps(summary)}) == "hf-differs"
    assert verdicts.kind(hf | {"rerun": {"state": "match"}}) == "verified"
    for st in ("none", "pending", "partial"):
        assert verdicts.kind(hf | {"rerun": {"state": st}}) == "hf"
    rerun_matched = hf | {"rerun": {"state": "match"}, "board": "s1-geometrical"}
    assert verdicts.kind(rerun_matched | {"feasibility": 1.00995, "score": 0.0}) == "infeasible"
    assert verdicts.kind(rerun_matched | {"feasibility": 0.0099}) == "verified"
    assert verdicts.kind(hf | {"rerun": {"state": "match"}, "board": "s3-mhd-stable", "feasibility": 0.5}) == "verified"
    assert verdicts.counts([base, base | {"reason": "infeasible"}, hf, hf | {"status": "rejected"}]) == \
        {"verified": 1, "infeasible": 1, "hf": 1, "other": 1}


def test_no_commit_names_a_github_account_by_login(tmp_path):
    """GitHub credits <login>@users.noreply.github.com to whoever holds the login today."""
    import re

    root = Path(__file__).resolve().parent.parent
    for f in [*root.glob("arena/*.py"), *root.glob("harness/*.py"), *root.glob("scripts/*.py")]:
        for line in f.read_text().splitlines():
            if "users.noreply.github.com" in line and "{" in line:  # an address built from data, not prose
                assert re.search(r"\{[^}]*id[^}]*\}\+\{[^}]*\}@users\.noreply\.github\.com", line), (f.name, line)
    from arena import library
    from arena.boards import BOARDS
    from tests.test_core import _boundary

    repo = RecordsRepo(tmp_path / "records")
    (repo.path / "identities" / "github").mkdir(parents=True)
    (repo.path / "identities" / "github" / "lena.json").write_text(json.dumps({"login": "lena", "id": 77}))
    b = BOARDS["s2-simple-to-build"]
    common = {"status": "accepted", "score": 0.5, "created": 1795900000.0, "payload_hash": "x"}
    emails = {}
    for sid, handle, source in [("S-00000000000a", "lena", "arena"), ("S-00000000000b", "lena", "github"),
                                ("hf-00000000000c", "hf:Lena X", "hf"), ("S-00000000000d", "bob", "arena")]:
        repo.write_submission(common | {"id": sid, "handle": handle, "source": source,
                                        "payload": [_boundary(0.001 * len(emails) + 0.001, len(emails))]}, b, [])
        emails[sid] = repo.git("log", "-1", "--format=%ae").strip()
    library.write_repo(repo, {"id": "p-0", "kind": "paper", "title": "t", "status": "proposed", "added_by": "lena",
                              "added": 1795900000.0})
    assert emails == {"S-00000000000a": "lena@unverified.ignition.cafe",  # desk work before or after a proof
                      "S-00000000000b": "77+lena@users.noreply.github.com",
                      "hf-00000000000c": "hf-Lena-X@unverified.ignition.cafe",
                      "S-00000000000d": "bob@unverified.ignition.cafe"}
    assert repo.git("log", "-1", "--format=%ae").strip() == "lena@unverified.ignition.cafe"
