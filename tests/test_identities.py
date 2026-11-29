"""Pull requests that landed before identities/github/ existed: their number and their author's GitHub id."""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import github_verify as gv  # noqa: E402
from arena.repo import RecordsRepo  # noqa: E402
from tests.test_github_verify import _land_fixture  # noqa: E402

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
    repo, base, head, rel = _land_fixture(tmp_path)
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"))  # no author: as before the registry
    # Verdicts of that time had no Pull-Request trailer (production records, pull request #2).
    msg = repo.git("log", "-1", "--format=%B").replace("Pull-Request: #7\n", "")
    repo.git("commit", "-q", "--amend", "-m", msg)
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
