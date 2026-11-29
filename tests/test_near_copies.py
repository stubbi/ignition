"""A copy of a design already in the records cannot set a record, and a result near one must gain in proportion."""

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
    """The same surface in other conventions, each in the form constellaration accepts."""
    from tests.test_similarity import mirrored, rewrites

    out = {k: v for k, v in rewrites(b).items() if k != "another poloidal angle"}
    out["mirror image"] = mirrored(b)
    return out


# ---------------------------------------------------------------------------------------------------- the rule
def test_the_rule_on_its_own():
    near = engine_mod.near
    assert near(None, 0.9) is None
    assert near({"nearest": {"id": "S-a", "distance": 0.0}, "scored": None}, 0.9) == "copy"
    assert near({"nearest": {"id": "S-a", "distance": 2 * engine_mod.COPY}, "scored": None}, 0.9) is None
    d = 1e-4
    one = {"id": "S-a", "distance": d, "score": 0.5}
    low, high = engine_mod.GAIN_PER_DISTANCE
    assert near({"nearest": one, "scored": one}, 0.5 + 0.5 * low * d) == "small"
    assert near({"nearest": one, "scored": one}, 0.5 + 2 * high * d) == "large"
    assert near({"nearest": one, "scored": one}, 0.5 + 0.01 * d * 10) is None
    far = {**one, "distance": 2 * engine_mod.NEAR}
    assert near({"nearest": far, "scored": far}, 0.5 + 1e-12) is None, "far from earlier designs, no minimum"


def test_the_history_fits_the_rule_with_room():
    """Every S1 and S2 record step within NEAR of an earlier design gained between 0.0128 and 0.688 per minor
    radius (analysis/out/near_copies.json); the limits are ten times wider on both sides."""
    low, high = engine_mod.GAIN_PER_DISTANCE
    assert low * 10 <= 0.0128 and high / 10 >= 0.688
    assert engine_mod.COPY * 2 >= 4.95e-7 and engine_mod.COPY * 10 <= 1.49e-5


# -------------------------------------------------------------------------------------------------- the engine
@pytest.fixture
def scored(monkeypatch):
    """verifier.run with the score set per design, so the test decides who scores higher; 0 is infeasible."""
    scores: dict[str, float] = {}

    def run(board, boundaries, fidelity="official", timeout_s=None):
        out = []
        for b in boundaries:
            s = scores[verifier.payload_hash([b])]
            out.append({"metrics": {}, "violations": [0.0 if s else 1.0] * len(board.constraints),
                        "feasibility": 0.0 if s else 1.0, "feasible": bool(s), "objective": s, "score": s,
                        "point": None})
        return verifier.RunResult("ok", "", out, 0.01, {"constellaration": "test"})

    monkeypatch.setattr(engine_mod.verifier, "run", run)
    return scores


def submit(store, scores, b, score, handle="alice", visibility="public", key=""):
    payload = verifier.canonical_payload(b, S2)
    h = verifier.payload_hash(payload)
    scores[h] = score
    sid = f"S-{len(store.q('SELECT id FROM submissions')) + 1:012d}"
    # an exact copy shares the original's hash, which the desk and the gate refuse earlier; the engine is the
    # last line, so a test can give it one under its own key
    store.insert_submission(id=sid, board=S2.id, handle=handle, agent="t", model="m", lease=None, source="arena",
                            created=time.time(), status="queued", reason="", payload=json.dumps(payload),
                            payload_hash=h + key, n_boundaries=1, description="t", compute="{}",
                            visibility=visibility)
    return sid


def verdict(eng, store, sid):
    eng.process(store.submission(sid))
    return store.submission(sid)


def test_a_copy_however_written_is_scored_but_takes_no_record(tmp_path, scored):
    from tests.test_similarity import fewer_periods, refit

    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    original = design(7)
    first = verdict(eng, store, submit(store, scored, original, 0.5))
    assert first["record"] == 1
    copies = {"padding": padded(original), "an exact copy": json.loads(json.dumps(original)),
              "another poloidal angle": refit(original, mpol=12), "one period, n times three": fewer_periods(original, 3),
              **rewritten(original)}
    for k, (name, c) in enumerate(copies.items()):
        s = verdict(eng, store, submit(store, scored, c, 0.6 + k / 100, handle="mallory", key=str(k)))
        assert s["status"] == "accepted", (name, s["reason"])
        assert s["record"] == 0 and s["credit"] == 0.0, name
        assert "the same surface as" in s["reason"] and "cannot set a record" in s["reason"], name
        assert s["receipt"]["similar"]["nearest"]["distance"] <= engine_mod.COPY, name
    assert store.standing(S2.id)["id"] == first["id"]


def test_a_result_near_a_design_must_gain_in_proportion(tmp_path, scored):
    original, step = design(12), nudged(design(12), 4e-6)
    d = similarity.distance(original, step)
    assert engine_mod.COPY < d < 1e-4, "the size of the smallest refinement on S3"
    low, high = engine_mod.GAIN_PER_DISTANCE
    for k, (gain, record, words) in enumerate([(0.1 * low * d, 0, "between 0.001 and 10 per minor radius"),
                                               (100 * high * d, 0, "resolution"), (10 * low * d, 1, "")]):
        store = Store(tmp_path / f"t{k}.db")
        eng = engine_mod.Engine(store, workers=1)
        verdict(eng, store, submit(store, scored, original, 0.5))
        s = verdict(eng, store, submit(store, scored, step, 0.5 + gain, handle="bob"))
        assert s["record"] == record and words in s["reason"], (gain, s["reason"])
        assert s["receipt"]["similar"]["scored"]["distance"] == pytest.approx(d)
    assert s["credit"] == pytest.approx(10 * low * d)


def test_far_from_earlier_designs_any_gain_counts(tmp_path, scored):
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    original = design(8)
    verdict(eng, store, submit(store, scored, original, 0.5))
    other = nudged(original, 2e-2)
    assert similarity.distance(original, other) > engine_mod.NEAR
    s = verdict(eng, store, submit(store, scored, other, 0.5 + 1e-9, handle="bob"))
    assert s["record"] == 1 and s["credit"] == pytest.approx(1e-9, rel=1e-3)
    assert s["receipt"]["similar"] == {"nearest": None, "scored": None}


def test_near_an_infeasible_design_only_a_copy_is_refused(tmp_path, scored):
    original = design(13)
    for k, (c, record) in enumerate([(padded(original), 0), (nudged(original, 1e-5), 1)]):
        store = Store(tmp_path / f"t{k}.db")
        eng = engine_mod.Engine(store, workers=1)
        assert verdict(eng, store, submit(store, scored, original, 0.0))["record"] == 0
        s = verdict(eng, store, submit(store, scored, c, 0.7, handle="bob"))
        assert s["record"] == record, s["reason"]
    assert s["receipt"]["similar"]["scored"] is None, "the band judges gains over a design with a score only"


def test_a_private_original_is_not_named(tmp_path, scored):
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    original = design(14)
    sid = submit(store, scored, original, 0.5, visibility="private")
    verdict(eng, store, sid)
    s = verdict(eng, store, submit(store, scored, padded(original), 0.6, handle="mallory"))
    assert s["record"] == 0 and sid not in s["reason"] and "an earlier design" in s["reason"]
    assert s["receipt"]["similar"]["nearest"]["id"] is None and sid not in json.dumps(s["receipt"])


def test_an_s3_verdict_does_not_hold_up_another_track(tmp_path, scored):
    import threading

    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    assert eng._locks["s3-mhd-stable"] is not eng._locks[S2.id]
    sid = submit(store, scored, design(15), 0.5)
    with eng._locks["s3-mhd-stable"]:
        t = threading.Thread(target=eng.process, args=(store.submission(sid),))
        t.start()
        t.join(30)
        assert not t.is_alive()
    assert store.submission(sid)["record"] == 1


def test_the_index_is_built_once(tmp_path, scored, monkeypatch):
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    for k in range(4):
        verdict(eng, store, submit(store, scored, design(30 + k), 0.1 + k / 10))
    built = []
    real = similarity.Shape.__init__

    def count(self, b):
        built.append(1)
        real(self, b)

    monkeypatch.setattr(similarity.Shape, "__init__", count)
    verdict(eng, store, submit(store, scored, design(40), 0.9))
    assert len(built) <= 2, "only the new design is measured"


# -------------------------------------------------------------------------------------------------- the replay
def entry(sid, b, score, board="s2-simple-to-build", similar=None):
    rc = {"status": "accepted", "score": score}
    if similar is not None:
        rc["similar"] = similar
    return {"meta": {"id": sid, "board": board}, "receipt": rc, "payload": b, "objectives": None,
            "rerun_overrides": {}}


def test_replay_measures_what_no_receipt_holds():
    original = design(9)
    es = [entry("S-a", original, 0.5), entry("S-pad", padded(original), 0.6),
          entry("S-step", nudged(original, 4e-6), 0.5 + 1e-12 + 1e-9),
          entry("S-new", nudged(original, 2e-2), 0.5 + 1e-9), entry("S-low", design(10), 0.1)]
    repo_mod.replay(es, history={})
    d = {e["meta"]["id"]: e["derived"] for e in es}
    assert [d[k]["record"] for k in ("S-a", "S-pad", "S-step", "S-new", "S-low")] == [1, 0, 0, 1, 0]
    assert d["S-pad"]["near"]["why"] == "copy" and d["S-pad"]["near"]["nearest"]["id"] == "S-a"
    assert d["S-step"]["near"]["why"] == "small"
    assert d["S-new"]["credit"] == pytest.approx(1e-9, rel=1e-3)


def test_replay_reads_what_the_receipts_hold(monkeypatch):
    original = design(9)
    stored = {"nearest": {"id": "S-a", "distance": 0.0}, "scored": {"id": "S-a", "distance": 0.0, "score": 0.5}}
    es = [entry("S-a", original, 0.5, similar={"nearest": None, "scored": None}),
          entry("S-pad", padded(original), 0.6, similar=stored), entry("S-hist", padded(original, 1e-13), 0.7)]

    def no(*a, **k):
        raise AssertionError("measured again")

    monkeypatch.setattr(similarity, "Shape", no)
    repo_mod.replay(es, history={"S-hist": stored})
    assert [e["derived"]["record"] for e in es] == [1, 0, 0]


def s3_entry(sid, payload, points, similar=None):
    rc = {"status": "accepted"}
    if similar is not None:
        rc["similar"] = similar
    return {"meta": {"id": sid, "board": "s3-mhd-stable"}, "receipt": rc, "payload": payload,
            "objectives": [[x, y, 0.0, i] for i, (x, y) in enumerate(points)], "rerun_overrides": {}}


def test_s3_points_that_copy_the_front_add_nothing():
    a, b = design(20), design(21)
    first = s3_entry("S-first", [a, b], [(-5.0, 10.0), (-4.0, 8.0)])
    # the copies score a little better, as padding can make them do
    copies = s3_entry("S-copies", [padded(a), json.loads(json.dumps(b))], [(-5.1, 10.0), (-4.0, 7.9)])
    new = s3_entry("S-new", [nudged(a, 2e-3)], [(-5.0 - 1e-6, 10.0)])
    es = [first, copies, new]
    repo_mod.replay(es, history={})
    assert first["derived"]["record"] == 1
    assert copies["derived"]["record"] == 0 and copies["derived"]["front_idx"] == []
    assert sorted(copies["derived"]["copies"]) == ["0", "1"]
    assert copies["derived"]["copies"]["0"]["of"] == "S-first#0"
    assert new["derived"]["record"] == 1 and new["derived"]["credit"] > 0, "a different shape still adds area"
    stored = [s3_entry(e["meta"]["id"], e["payload"], [(o[0], o[1]) for o in e["objectives"]],
                       similar={"copies": e["derived"].get("copies", {})}) for e in es]
    repo_mod.replay(stored, history={})
    assert [e["derived"]["credit"] for e in stored] == [e["derived"]["credit"] for e in es]


def test_s3_engine_drops_copies_of_front_points(tmp_path, monkeypatch):
    S3 = BOARDS["s3-mhd-stable"]
    points: dict[str, list[float]] = {}

    def run(board, boundaries, fidelity="official", timeout_s=None):
        out = [{"metrics": {}, "violations": [0.0] * len(board.constraints), "feasibility": 0.0, "feasible": True,
                "objective": None, "score": None, "point": points[verifier.payload_hash([b])]} for b in boundaries]
        return verifier.RunResult("ok", "", out, 0.01, {"constellaration": "test"})

    monkeypatch.setattr(engine_mod.verifier, "run", run)
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)

    def send(sid, bs, pts):
        payload = verifier.canonical_payload(bs, S3)
        for b, p in zip(payload, pts):
            points[verifier.payload_hash([b])] = p
        store.insert_submission(id=sid, board=S3.id, handle="h", agent="t", model="m", lease=None, source="arena",
                                created=time.time(), status="queued", reason="", payload=json.dumps(payload),
                                payload_hash=verifier.payload_hash(payload), n_boundaries=len(payload),
                                description="t", compute="{}", visibility="public")
        eng.process(store.submission(sid))
        return store.submission(sid)

    a = design(22)
    assert send("S-000000000001", [a], [[-5.0, 10.0]])["record"] == 1
    s = send("S-000000000002", [padded(a)], [[-5.2, 9.9]])
    assert s["record"] == 0 and s["credit"] == 0.0
    assert s["receipt"]["similar"]["copies"]["0"]["of"] == "S-000000000001#0"
    assert "copy of points already on the front" in s["reason"]
    assert len(store.front_points(S3.id)) == 1
    s = send("S-000000000003", [nudged(a, 2e-3)], [[-5.2, 9.9]])
    assert s["record"] == 1 and s["credit"] > 0


def test_the_history_file_gives_the_replay_its_numbers(tmp_path):
    rp = repo_mod.RecordsRepo(tmp_path / "records")
    original = design(23)
    for k, (b, score) in enumerate([(original, 0.5), (padded(original), 0.6), (nudged(original, 4e-6), 0.5 + 1e-9),
                                    (design(24), 0.7)]):
        rp.write_submission({"id": f"hf-{k:012d}", "handle": "hf:someone", "source": "hf", "created": 1751400000.0 + k,
                             "finished": 1751400000.0 + k, "status": "accepted", "score": score,
                             "visibility": "public", "reason": "imported", "versions": {}, "payload": [b],
                             "payload_hash": f"hf:{k}", "n_boundaries": 1}, S2, [])
    out = tmp_path / "history.json"
    assert repo_mod.write_similar_history(rp, str(out))["entries"] == 4
    doc = json.loads(out.read_text())
    assert doc["copy"] == engine_mod.COPY and doc["entries"]["hf-000000000001"]["nearest"]["id"] == "hf-000000000000"
    es, again = rp.entries(), rp.entries()
    repo_mod.replay(es, history=doc["entries"])
    repo_mod.replay(again, history={})
    assert [e["derived"]["record"] for e in es] == [1, 0, 0, 1]
    assert [e["derived"] for e in es] == [e["derived"] for e in again]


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


def test_the_gate_refuses_a_copy_before_any_compute(tmp_path):
    from tests.test_github_verify import BOUNDARY, _land_fixture
    from tests.test_similarity import refit

    repo, _, head, _ = _land_fixture(tmp_path)
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
    main = repo.git("rev-parse", "HEAD").strip()
    for k, c in enumerate([padded(BOUNDARY), refit(BOUNDARY, mpol=8), *rewritten(BOUNDARY).values()]):
        res = gv.gate(str(repo.path), main, _pr(repo, f"S-00000000001{k}", c), "mallory")
        assert not res["ok"] and res["jobs"] == [], k
        msg = next(e for e in res["errors"] if "same surface" in e)
        assert "as S-0123456789ab, which is already in the records" in msg
        assert "name S-0123456789ab as parent in meta.json" in msg
        assert "minor radi" not in msg and "1e-06" not in msg, "the message does not teach the threshold"
    res = gv.gate(str(repo.path), main, _pr(repo, "S-00000000000c", BOUNDARY), "mallory")
    assert sum("S-0123456789ab" in e for e in res["errors"]) == 1, "an exact copy gets one message, not two"
    res = gv.gate(str(repo.path), main, _pr(repo, "S-00000000000d", nudged(BOUNDARY, 2e-3, m=1, n=1)), "mallory")
    assert res["ok"], res["errors"]


def test_the_desk_refuses_a_copy_and_hides_a_private_original(tmp_path, monkeypatch):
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
        assert got["status"] == "near_copy" and got["id"] is None and "distance" not in got
        assert sid not in got["detail"] and "a design already submitted" in got["detail"]
        srv.store.x("UPDATE submissions SET visibility='public' WHERE id=?", (sid,))
        r = c.post("/api/submit", json={**body, "handle": "mallory", "payload": rewritten(original)["mirror image"]})
        assert r.status_code == 409 and r.json()["id"] == sid and f"name {sid} as parent" in r.json()["detail"]
        r = c.post("/api/submit", json={**body, "handle": "mallory", "payload": nudged(original, 2e-3, m=1, n=1)})
        assert r.status_code == 200, r.text


def test_the_history_file_was_measured_under_this_rule():
    doc = json.loads(repo_mod.SIMILAR_HISTORY.read_text())
    assert doc["copy"] == engine_mod.COPY and doc["near"] == engine_mod.NEAR, "run python -m arena.repo similar"
    assert len(doc["entries"]) >= 172
