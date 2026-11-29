"""The records repo is the source of truth: replaying it must reproduce the live engine exactly."""

import os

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


def test_an_imported_result_never_claims_a_verifier_version(tmp_path):
    rp = repomod.RecordsRepo(tmp_path / "records")
    b = BOARDS["s2-simple-to-build"]
    old = {"id": "hf-0123456789ab", "handle": "hf:someone", "source": "hf", "created": 1751400000.0,
           "finished": 1751400000.0, "status": "accepted", "score": 0.5, "visibility": "public",
           "reason": "Imported from the Hugging Face ConStellaration leaderboard (scored there with "
                     "constellaration 0.2.6). Re-verify with scripts/reproduce.py.",
           "versions": {"constellaration": "0.2.6 (HF Space)"}, "payload": [_boundary(0.001, 1)],
           "payload_hash": "hf:x", "n_boundaries": 1}
    rp.write_submission(old, b, [])
    store = Store(tmp_path / "ix.db")
    repomod.reindex(rp, store)
    s = store.submission("hf-0123456789ab")
    assert s["versions"] == {} and "0.2.6" not in s["reason"] and "harness.cs reproduce" in s["reason"]
