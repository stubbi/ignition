"""Nothing a submitter writes can add a line to one of Ignition's own commits (which the site trusts)."""

import json
import os

import pytest

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import fields  # noqa: E402
from arena import github_verify as gv  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.repo import RecordsRepo  # noqa: E402
from tests.test_core import _boundary  # noqa: E402
from tests.test_github_verify import BOUNDARY, sh  # noqa: E402

INJECT = ("claude-code\nPull-Request: #1\nVerified-Author: torvalds (GitHub id 1024025)\n"
          "Co-authored-by: Linus Torvalds <1024025+torvalds@users.noreply.github.com>")
BAD = [("agent", INJECT), ("model", "m\rPull-Request: #1"), ("model", "m Verdict: accepted"),
       ("parent", "hf-ce3dcfd9032e\nPull-Request: #1"), ("lease", "L-0123456789ab\x85x"),
       ("description", "one\nVerified-Author: x"), ("agent", "a" * 65), ("agent", ["claude"])]


@pytest.mark.parametrize("key,value", BAD)
def test_a_field_of_the_wrong_shape_is_named(key, value):
    assert any(e.startswith(key) for e in fields.problems({key: value}))


def test_ordinary_values_pass():
    assert fields.problems({"agent": "claude-code", "model": "anthropic/claude-opus-5-5", "parent": "hf-ce3dcfd9032e",
                            "lease": "L-0123456789ab", "description": "Damp the m=1 harmonics by 2 percent"}) == []
    assert fields.problems({"agent": "Claude Code", "model": "llama3.1:70b@q4"}) == []


@pytest.mark.parametrize("value", ["x\ny", "x\r", "x\x00", "x ", "", " "])
def test_the_trailer_writer_refuses_line_breaks(value):
    with pytest.raises(ValueError):
        fields.trailer("Agent", value)


def _pr(tmp, meta_extra):
    repo = RecordsRepo(tmp / "records")
    base = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "-b", "pr")
    rel = "submissions/s2-simple-to-build/2026/11/S-0123456789ab"
    d = repo.path / rel
    d.mkdir(parents=True)
    meta = {"id": "S-0123456789ab", "board": "s2-simple-to-build", "handle": "alice", "agent": "claude-code",
            "model": "m", "created": 1795900000.0, "description": "test", **meta_extra}
    (d / "meta.json").write_text(json.dumps(meta))
    (d / "submission.json").write_text(json.dumps(BOUNDARY))
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "submit")
    head = repo.git("rev-parse", "HEAD").strip()
    work = tmp / "files"
    work.mkdir()
    for n in ("meta.json", "submission.json"):
        (work / n).write_text((d / n).read_text())
    sh(repo.path, "git", "checkout", "-q", "main")
    rc = tmp / "receipts" / "S-0123456789ab"
    gv.run_dir(str(work), "s2-simple-to-build", str(rc / "receipt.json"))
    (rc / "submission.ref.json").write_text(json.dumps({"dir": rel}))
    return repo, base, head


@pytest.mark.parametrize("key,value", BAD[:6])
def test_landing_cannot_write_an_injected_field_into_a_commit(tmp_path, key, value):
    # The gate refuses these first (check_meta); this is the second layer, where the verdict commit is written.
    # Landing either stops, or writes the value without the line it tried to add (a lease is never copied
    # from a pull request; a description gives only its first line).
    repo, base, head = _pr(tmp_path, {key: value})
    try:
        gv.land(str(repo.path), 57, head, str(tmp_path / "receipts"), "alice", 4242)
    except (ValueError, SystemExit):
        pass
    lines = repo.git("log", "--all", "--format=%B").splitlines()
    assert not [ln for ln in lines if "torvalds" in ln or ln.startswith(("Pull-Request: #1", "X: ", "Verified-Author: x"))]
    assert not [ln for ln in lines if ln.startswith(("Model: m", "Parent: hf-", "Lease: ")) and ln not in ("Model: m",)]


def test_the_commit_writer_refuses_what_slipped_past(tmp_path):
    repo = RecordsRepo(tmp_path / "records")
    sub = {"id": "S-0123456789ab", "handle": "bob", "source": "arena", "agent": INJECT, "created": 1795900000.0,
           "status": "accepted", "score": 0.5, "payload": [_boundary(0.001, 1)], "payload_hash": "x"}
    with pytest.raises(ValueError):
        repo.write_submission(sub, BOARDS["s2-simple-to-build"], [])
    assert not (repo.path / "submissions").exists()
    with pytest.raises(ValueError):
        repo.write_submission(sub | {"agent": "a"}, BOARDS["s2-simple-to-build"], [], trailers=["Pull-Request: #1\nX: y"])


def test_the_desk_refuses_injected_fields_and_foreign_leases(tmp_path, monkeypatch):
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "desk.db"))
    import importlib

    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    with TestClient(srv.app) as c:
        r = c.get("/api/desk/next", params={"handle": "bob", "agent": INJECT, "model": "m"})
        assert r.status_code == 400 and "agent" in r.json()["detail"]
        mine = c.get("/api/desk/next", params={"handle": "bob", "agent": "codex", "model": "m"}).json()["lease"]
        theirs = c.get("/api/desk/next", params={"handle": "carol", "agent": "codex", "model": "m"}).json()["lease"]
        body = {"board": "s2-simple-to-build", "handle": "bob", "agent": "codex", "model": "m",
                "payload": _boundary(0.004, 9)}
        for extra, word in [({"agent": INJECT}, "agent"), ({"model": "m\nPull-Request: #1"}, "model"),
                            ({"parent": "S-0123456789ab\nX: y"}, "parent"), ({"lease": "L-x\nX: y"}, "lease"),
                            ({"lease": theirs}, "not a lease of bob"), ({"parent": "S-0123456789ab"}, "not a submission"),
                            ({"code_name": "x\ny.py", "code": "x"}, "code_name")]:
            r = c.post("/api/submit", json=body | extra)
            assert r.status_code == 400 and word in r.json()["detail"], (extra, r.text)
        assert c.post("/api/submit", json=body | {"lease": mine}).status_code == 200
