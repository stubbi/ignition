"""A copy of a design already in the records, however it is written down, cannot set a record."""

import json
import os
import random
import subprocess
import time

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from arena import engine as engine_mod  # noqa: E402
from arena import github_verify as gv  # noqa: E402
from arena import repo as repo_mod  # noqa: E402
from arena import similarity, verifier  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.store import Store  # noqa: E402

S2 = BOARDS["s2-simple-to-build"]


def design(seed=0, scale=0.01, nfp=3, mpol=5, ntor=4):
    rnd = random.Random(seed)
    rc = np.zeros((mpol, 2 * ntor + 1))
    zs = np.zeros_like(rc)
    rc[0, ntor], rc[1, ntor], zs[1, ntor] = 1.0, 0.12, 0.12
    for m in range(mpol):
        for n in range(-ntor, ntor + 1):
            if (m, n) not in ((0, 0), (1, 0)) and not (m == 0 and n < 0):
                rc[m, n + ntor] += scale * rnd.uniform(-1, 1) / (1 + m + abs(n))
                if not (m == 0 and n <= 0):
                    zs[m, n + ntor] += scale * rnd.uniform(-1, 1) / (1 + m + abs(n))
    return boundary(rc, zs, nfp)


def boundary(rc, zs, nfp=3):
    return {"r_cos": np.asarray(rc).tolist(), "z_sin": np.asarray(zs).tolist(), "n_field_periods": nfp,
            "is_stellarator_symmetric": True}


def arrays(b):
    return np.array(b["r_cos"]), np.array(b["z_sin"])


def padded(b, tiny=1e-14):
    rc, zs = arrays(b)
    m, k = rc.shape
    big_r, big_z = np.zeros((m + 4, k + 8)), np.zeros((m + 4, k + 8))
    big_r[:m, 4:4 + k], big_z[:m, 4:4 + k] = rc, zs
    big_r[-1, 0] = big_z[-1, -1] = big_r[m + 1, 2] = tiny
    return boundary(big_r, big_z, b["n_field_periods"])


def nudged(b, by, m=2, n=1):
    rc, zs = arrays(b)
    rc[m, (rc.shape[1] - 1) // 2 + n] += by
    return boundary(rc, zs, b["n_field_periods"])


def rewritten(b):
    """The same surface in other conventions: theta from the inboard side, theta reversed, half a period on,
    mirrored, and scaled."""
    rc, zs = arrays(b)
    ntor = (rc.shape[1] - 1) // 2
    m = np.arange(rc.shape[0])[:, None]
    n = np.arange(-ntor, ntor + 1)[None, :]
    nfp = b["n_field_periods"]
    return {"theta from the inboard side": boundary(rc * (-1.0) ** m, zs * (-1.0) ** m, nfp),
            "theta reversed": boundary(rc[:, ::-1], -zs[:, ::-1], nfp),
            "half a period on": boundary(rc * (-1.0) ** n, zs * (-1.0) ** n, nfp),
            "mirror image": boundary(rc[:, ::-1], zs[:, ::-1], nfp),
            "twice the size": boundary(2 * rc, 2 * zs, nfp)}


# ---------------------------------------------------------------------------------------------- the distance
def test_a_copy_is_at_distance_zero_however_it_is_written():
    b = design(1)
    assert similarity.distance(b, json.loads(json.dumps(b))) == 0.0
    assert similarity.distance(b, padded(b)) < 1e-12
    assert similarity.distance(b, nudged(b, 1e-9)) < 1e-7
    for name, c in rewritten(b).items():
        assert similarity.distance(b, c) < 1e-12, name


def test_a_different_shape_is_far_and_other_periods_never_match():
    b = design(1)
    assert similarity.distance(b, nudged(b, 2e-3)) > 1e-3
    assert similarity.distance(b, design(2)) > 1e-2
    assert similarity.distance(b, {**b, "n_field_periods": 4}) == float("inf")


def test_the_early_exit_agrees_with_the_full_distance():
    b = design(3)
    for c in [padded(b), nudged(b, 1e-9), nudged(b, 5e-5), nudged(b, 2e-3), design(4), *rewritten(b).values()]:
        full = similarity.distance(b, c)
        quick = similarity.distance(b, c, limit=similarity.NEAR)
        if full <= similarity.NEAR:
            assert quick <= similarity.NEAR and quick >= full - 1e-15
        else:
            assert quick > similarity.NEAR


def test_the_index_names_the_earliest_matching_design():
    idx = similarity.Index()
    b = design(5)
    idx.add("S-first", b)
    idx.add("S-second", padded(b))
    idx.add("S-other", design(6))
    assert idx.nearest(nudged(b, 1e-9))[0] == "S-first"
    assert idx.nearest(nudged(b, 2e-3)) is None
    assert idx.nearest({"r_cos": [[0.0]], "z_sin": [[0.0]], "n_field_periods": 3}) is None


# -------------------------------------------------------------------------------------------------- the engine
@pytest.fixture
def scored(monkeypatch):
    """verifier.run with the score set per design, so the test decides who scores higher."""
    scores: dict[str, float] = {}

    def run(board, boundaries, fidelity="official", timeout_s=None):
        out = []
        for b in boundaries:
            s = scores[verifier.payload_hash([b])]
            out.append({"metrics": {}, "violations": [0.0] * len(board.constraints), "feasibility": 0.0,
                        "feasible": True, "objective": s, "score": s, "point": None})
        return verifier.RunResult("ok", "", out, 0.01, {"constellaration": "test"})

    monkeypatch.setattr(engine_mod.verifier, "run", run)
    return scores


def submit(store, scores, b, score, handle="alice"):
    payload = verifier.canonical_payload(b, S2)
    h = verifier.payload_hash(payload)
    scores[h] = score
    sid = f"S-{len(scores):012d}"
    store.insert_submission(id=sid, board=S2.id, handle=handle, agent="t", model="m", lease=None, source="arena",
                            created=time.time(), status="queued", reason="", payload=json.dumps(payload),
                            payload_hash=h, n_boundaries=1, description="t", compute="{}", visibility="public")
    return sid


def test_a_near_copy_is_scored_but_cannot_take_the_record(tmp_path, scored):
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    original = design(7)
    copies = {"padding": padded(original), "a 1e-9 nudge": nudged(original, 1e-9),
              "an exact copy": json.loads(json.dumps(original)), **rewritten(original)}
    eng.process(store.submission(submit(store, scored, original, 0.5)))
    first = store.submission(store.accepted(S2.id)[0]["id"])
    assert first["record"] == 1
    for k, (name, c) in enumerate(copies.items()):
        sid = f"S-copy{k:08d}"
        payload = verifier.canonical_payload(c, S2)
        h = verifier.payload_hash(payload)
        scored[h] = 0.6 + k / 100
        # the exact copy shares the original's hash, which the desk and the gate refuse earlier; the engine is
        # the last line, so it is given one here under its own key
        store.insert_submission(id=sid, board=S2.id, handle="mallory", agent="t", model="m", lease=None,
                                source="arena", created=time.time(), status="queued", reason="",
                                payload=json.dumps(payload), payload_hash=h + sid, n_boundaries=1, description="t",
                                compute="{}", visibility="public")
        eng.process(store.submission(sid))
        s = store.submission(sid)
        assert s["status"] == "accepted", (name, s["reason"])
        assert s["record"] == 0 and s["credit"] == 0.0, name
        assert first["id"] in s["reason"] and "cannot set a record" in s["reason"], name
        assert s["receipt"]["near_copy_of"]["id"] == first["id"], name
    assert store.standing(S2.id)["id"] == first["id"]


def test_a_step_as_small_as_any_in_the_history_is_a_different_design(tmp_path, scored):
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    original = design(12)
    eng.process(store.submission(submit(store, scored, original, 0.5)))
    step = nudged(original, 4e-6)
    assert 1e-5 < similarity.distance(original, step) < 1e-4, "the size of the smallest refinement seen on S3"
    sid = submit(store, scored, step, 0.5 + 1e-7, handle="bob")
    eng.process(store.submission(sid))
    assert store.submission(sid)["record"] == 1


def test_a_different_shape_with_a_tiny_gain_is_still_a_record(tmp_path, scored):
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    original = design(8)
    eng.process(store.submission(submit(store, scored, original, 0.5)))
    other = nudged(original, 2e-3)
    assert similarity.distance(original, other) > 10 * similarity.NEAR
    sid = submit(store, scored, other, 0.5 + 1e-9, handle="bob")
    eng.process(store.submission(sid))
    s = store.submission(sid)
    assert s["record"] == 1 and s["credit"] == pytest.approx(1e-9, rel=1e-3)
    assert "near_copy_of" not in s["receipt"]


# -------------------------------------------------------------------------------------------------- the replay
def entry(sid, b, score, board="s2-simple-to-build"):
    return {"meta": {"id": sid, "board": board}, "receipt": {"status": "accepted", "score": score},
            "payload": b, "objectives": None, "rerun_overrides": {}}


def test_replay_applies_the_same_rule():
    original = design(9)
    es = [entry("S-a", original, 0.5), entry("S-pad", padded(original), 0.6), entry("S-nudge", nudged(original, 1e-9), 0.7),
          entry("S-new", nudged(original, 2e-3), 0.5 + 1e-9), entry("S-low", design(10), 0.1)]
    repo_mod.replay(es)
    d = {e["meta"]["id"]: e["derived"] for e in es}
    assert [d[k]["record"] for k in ("S-a", "S-pad", "S-nudge", "S-new", "S-low")] == [1, 0, 0, 1, 0]
    assert d["S-pad"]["near_copy_of"]["id"] == "S-a" and d["S-nudge"]["near_copy_of"]["id"] == "S-a"
    assert d["S-new"]["credit"] == pytest.approx(1e-9, rel=1e-3)
    assert "near_copy_of" not in d["S-low"], "only an entry that would set a record is compared"


# ---------------------------------------------------------------------------------------------- gate and desk
def _pr(repo, sid, b, base_branch="main"):
    subprocess.run(["git", "checkout", "-q", "-b", sid], cwd=repo.path, check=True)
    d = repo.path / f"submissions/s2-simple-to-build/2026/11/{sid}"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": sid, "board": "s2-simple-to-build", "handle": "mallory",
                                             "agent": "claude-code", "model": "m", "created": 1795900001.0,
                                             "description": "test"}))
    (d / "submission.json").write_text(json.dumps(b))
    subprocess.run(["git", "add", "-A"], cwd=repo.path, check=True)
    subprocess.run(["git", "-c", "user.name=m", "-c", "user.email=m@x", "commit", "-q", "-m", "submit"],
                   cwd=repo.path, check=True)
    head = repo.git("rev-parse", "HEAD").strip()
    subprocess.run(["git", "checkout", "-q", base_branch], cwd=repo.path, check=True)
    return head


def test_the_gate_refuses_a_near_copy_before_any_compute(tmp_path):
    from tests.test_github_verify import BOUNDARY, _land_fixture

    repo, _, head, _ = _land_fixture(tmp_path, 4242)
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
    main = repo.git("rev-parse", "HEAD").strip()
    res = gv.gate(str(repo.path), main, _pr(repo, "S-00000000000a", padded(BOUNDARY)), "mallory")
    assert not res["ok"] and res["jobs"] == []
    msg = next(e for e in res["errors"] if "same design" in e)
    assert "S-0123456789ab" in msg and "Change the shape" in msg and "parent" in msg
    res = gv.gate(str(repo.path), main, _pr(repo, "S-00000000000b", nudged(BOUNDARY, 1e-9, m=1, n=1)), "mallory")
    assert any("same design as S-0123456789ab" in e for e in res["errors"])
    res = gv.gate(str(repo.path), main, _pr(repo, "S-00000000000c", BOUNDARY), "mallory")
    assert sum("S-0123456789ab" in e for e in res["errors"]) == 1, "an exact copy gets one message, not two"
    res = gv.gate(str(repo.path), main, _pr(repo, "S-00000000000d", nudged(BOUNDARY, 2e-3, m=1, n=1)), "mallory")
    assert res["ok"], res["errors"]


def test_the_desk_refuses_a_near_copy_and_hides_a_private_original(tmp_path, monkeypatch):
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "desk.db"))
    import importlib

    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    body = {"board": "s2-simple-to-build", "handle": "alice", "agent": "t", "model": "m"}
    original = design(11, scale=0.002)
    with TestClient(srv.app) as c:
        sid = c.post("/api/submit", json={**body, "payload": original}).json()["id"]
        for _ in range(100):
            if c.get(f"/api/submissions/{sid}").json()["status"] not in ("queued", "running"):
                break
            time.sleep(0.2)
        r = c.post("/api/submit", json={**body, "handle": "mallory", "payload": padded(original)})
        assert r.status_code == 409, r.text
        got = r.json()
        assert got["status"] == "near_copy" and got["id"] is None and got["distance"] < 1e-12
        assert "an earlier submission" in got["detail"] and "Change the shape" in got["detail"]
        srv.store.x("UPDATE submissions SET visibility='public' WHERE id=?", (sid,))
        r = c.post("/api/submit", json={**body, "handle": "mallory", "payload": nudged(original, 1e-9, m=1, n=1)})
        assert r.status_code == 409 and r.json()["id"] == sid and sid in r.json()["detail"]
        r = c.post("/api/submit", json={**body, "handle": "mallory", "payload": nudged(original, 2e-3, m=1, n=1)})
        assert r.status_code == 200, r.text
