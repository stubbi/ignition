"""The records repo is the source of truth: replaying it must reproduce the live engine exactly."""

import json
import os
import subprocess
import time

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import repo as repomod
from arena.boards import BOARDS
from arena.engine import Engine
from arena.store import Store
from tests.test_core import _boundary, _submit


def test_engine_commits_and_reindex_matches(tmp_path):
    rp = repomod.RecordsRepo(tmp_path / "records")
    store = Store(tmp_path / "live.db")
    eng = Engine(store, workers=1, repo=rp)
    eng.start()
    try:
        ids = [_submit(store, "s2-simple-to-build", _boundary(0.001 * k, k), handle=f"u{k % 3}")
               for k in range(1, 6)]
        ids += [_submit(store, "s3-mhd-stable", [_boundary(0.0007 * k, 50 + k), _boundary(0.0009 * k, 70 + k)],
                        handle=f"v{k}") for k in range(1, 4)]
        bad = _boundary(0.001, 999)
        bad["r_cos"][1][4] = 0.0  # degenerate minor radius -> fake metrics blow up but stay finite
        ids.append(_submit(store, "s1-geometrical", bad, handle="w"))
        eng.drain(120)
    finally:
        eng.stop()
    # every finished verdict is a commit authored by its solver
    log = rp.log(100)
    assert len(log) >= len(ids)
    s0 = store.submission(ids[0])
    info = rp.commit_for(rp.rel_dir("s2-simple-to-build", ids[0], s0["created"]))
    assert info["author"] == s0["handle"]
    assert info["trailers"]["Submission"] == [ids[0]]
    assert "Co-Authored-By" in info["trailers"]

    fresh = Store(tmp_path / "replayed.db")
    repomod.reindex(rp, fresh)
    for sid in ids:
        a, b = store.submission(sid), fresh.submission(sid)
        if a["status"] not in ("accepted", "rejected"):
            continue
        assert b is not None, sid
        for k in ("status", "score", "record", "handle", "board"):
            assert a[k] == b[k], (sid, k, a[k], b[k])
        assert abs((a["credit"] or 0) - (b["credit"] or 0)) < 1e-12, sid
    # community values agree
    e2 = Engine(fresh, 1)
    for bd in BOARDS.values():
        assert abs(eng.community_value(bd) - e2.community_value(bd)) < 1e-12


def test_verify_pr_writes_receipts(tmp_path):
    rp = repomod.RecordsRepo(tmp_path / "records")
    rp.git("checkout", "-q", "-b", "pr")
    t = time.time()
    rel = rp.rel_dir("s2-simple-to-build", "S-pr1", t)
    d = rp.path / rel
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": "S-pr1", "board": "s2-simple-to-build", "handle": "alice",
                                             "agent": "claude-code", "model": "m", "created": t}))
    (d / "submission.json").write_text(json.dumps(_boundary(0.002, 3)))
    rp.git("add", "-A")
    rp._commit("s2: submit", "alice", "alice@users.noreply.github.com", t, t)
    code = repomod.verify_pr(rp, "main")
    assert code == 0
    rc = json.loads((d / "receipt.json").read_text())
    assert rc["status"] == "accepted" and rc["score"] is not None
    assert (d / "explore.py").exists()
    out = subprocess.run(["git", "-C", str(rp.path), "log", "-1", "--format=%s"], capture_output=True, text=True)
    assert out.stdout.startswith("verifier: receipts")
