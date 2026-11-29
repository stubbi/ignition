"""A copy of a design already in the records cannot set a record, and a record gain must survive a re-run."""

import json
import os
import random
import subprocess
import time
from pathlib import Path

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from arena import engine as engine_mod  # noqa: E402
from arena import github_verify as gv  # noqa: E402
from arena import repo as repo_mod  # noqa: E402
from arena import pareto, similarity, verifier  # noqa: E402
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
    rec = engine_mod.single_record
    t = engine_mod.TOLERANCE
    assert rec(0.98, 0.0) == (True, 0.98)
    assert not rec(0.5 + 0.9 * t * 0.5, 0.5)[0], "below what a re-run elsewhere may move, no record"
    assert rec(0.5 + 1.1 * t * 0.5, 0.5)[0]
    assert not rec(0.9, 0.5, copy=True)[0] and not rec(0.9, 0.5, feasible=False)[0]
    assert engine_mod.multi_record(1e-3, 1e-3) == (True, 1e-3)
    assert engine_mod.multi_record(1e-3, 0.0) == (False, 0.0), "area a re-run could take away is no record"
    worse = pareto.worse([(-5.0, 10.0)], t)[0]
    assert worse[0] > -5.0 and worse[1] > 10.0


def test_every_record_in_the_history_keeps_its_place():
    """analysis/out/record_steps.json, at the records it names: the smallest S1 or S2 step is 1.98 times the
    tolerance, and every S3 record still adds area at the tolerance. No record changes; the seven S3 sets whose
    copies no longer count move by at most 2.4e-6 (the owner's decision of 2026-11-29)."""
    doc = json.loads((Path(__file__).parent.parent / "analysis/out/record_steps.json").read_text())
    assert doc["tolerance"] == engine_mod.TOLERANCE
    assert all(c["record"][0] == c["record"][1] for c in doc["changed"])
    assert len(doc["changed"]) == 7 and max(abs(c["credit"][0] - c["credit"][1]) for c in doc["changed"]) < 2.4e-6
    assert min(r["relative"] for r in doc["single"] if r["standing"]) > engine_mod.TOLERANCE
    assert min(r["confirmed"] for r in doc["s3"]) > engine_mod.GAIN_EPS
    assert abs(doc["credit"]["main"] - doc["credit"]["branch"]) < 1e-9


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
    assert first["record"] == 1 and first["receipt"]["copy_of"] is None
    copies = {"padding": padded(original), "an exact copy": json.loads(json.dumps(original)),
              "another poloidal angle": refit(original, mpol=12), "one period, n times three": fewer_periods(original, 3),
              **rewritten(original)}
    for k, (name, c) in enumerate(copies.items()):
        s = verdict(eng, store, submit(store, scored, c, 0.6 + k / 100, handle="mallory", key=str(k)))
        assert s["status"] == "accepted", (name, s["reason"])
        assert s["record"] == 0 and s["credit"] == 0.0, name
        assert f"the same surface as {first['id']}" in s["reason"], (name, s["reason"])
        assert "differs by more than 1e-6 minor radii" in s["reason"], name
        assert s["receipt"]["copy_of"]["id"] == first["id"] and s["receipt"]["copy_of"]["distance"] <= 1e-6, name
    assert store.standing(S2.id)["id"] == first["id"]


def test_a_gain_inside_the_tolerance_is_no_record(tmp_path, scored):
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    verdict(eng, store, submit(store, scored, design(12), 0.5))
    t = engine_mod.TOLERANCE
    s = verdict(eng, store, submit(store, scored, design(16), 0.5 + 0.5 * t * 0.5, handle="bob"))
    assert s["record"] == 0 and "less than 1e-6 of the new score" in s["reason"] and "A record needs a score above" in s["reason"]
    s = verdict(eng, store, submit(store, scored, nudged(design(12), 4e-6), 0.5 + 2 * t * 0.5, handle="bob"))
    assert s["record"] == 1, "a new shape 4e-6 away with a gain a re-run keeps is a record, however near"
    assert s["credit"] == pytest.approx(2 * t * 0.5)


def test_a_copy_of_an_infeasible_design_is_still_a_copy(tmp_path, scored):
    original = design(13)
    for k, (c, record) in enumerate([(padded(original), 0), (nudged(original, 1e-5), 1)]):
        store = Store(tmp_path / f"t{k}.db")
        eng = engine_mod.Engine(store, workers=1)
        assert verdict(eng, store, submit(store, scored, original, 0.0))["record"] == 0
        s = verdict(eng, store, submit(store, scored, c, 0.7, handle="bob"))
        assert s["record"] == record, s["reason"]


def test_a_private_original_stays_invisible(tmp_path, scored):
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    original = design(14)
    sid = submit(store, scored, original, 0.5, visibility="private")
    verdict(eng, store, sid)
    s = verdict(eng, store, submit(store, scored, padded(original), 0.6, handle="mallory"))
    assert s["record"] == 0 and sid not in s["reason"] and "not public" in s["reason"]
    assert s["receipt"]["copy_of"] == {"id": None}, "no id, no distance, no score"
    assert sid not in json.dumps(s["receipt"]) and "0.5" not in s["reason"]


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
def entry(sid, b, score, board="s2-simple-to-build", copy_of="unset"):
    rc = {"status": "accepted", "score": score}
    if copy_of != "unset":
        rc["copy_of"] = copy_of
    return {"meta": {"id": sid, "board": board}, "receipt": rc, "payload": b, "objectives": None,
            "rerun_overrides": {}}


def test_replay_measures_what_no_receipt_holds():
    original = design(9)
    t = engine_mod.TOLERANCE
    es = [entry("S-a", original, 0.5), entry("S-pad", padded(original), 0.6),
          entry("S-small", nudged(original, 2e-2), 0.5 + 0.5 * t * 0.5), entry("S-new", nudged(original, 2e-2, m=1), 0.6),
          entry("S-low", design(10), 0.1)]
    repo_mod.replay(es, history={})
    d = {e["meta"]["id"]: e["derived"] for e in es}
    assert [d[k]["record"] for k in ("S-a", "S-pad", "S-small", "S-new", "S-low")] == [1, 0, 0, 1, 0]
    assert d["S-pad"]["copy_of"]["id"] == "S-a"


def test_replay_reads_what_the_receipts_hold(monkeypatch):
    original = design(9)
    es = [entry("S-a", original, 0.5, copy_of=None), entry("S-pad", padded(original), 0.6, copy_of={"id": "S-a"}),
          entry("S-hist", padded(original, 1e-13), 0.7)]

    def no(*a, **k):
        raise AssertionError("measured again")

    monkeypatch.setattr(similarity, "Shape", no)
    monkeypatch.setattr(similarity, "summaries", no)
    repo_mod.replay(es, history={"S-hist": {"copy_of": {"id": "S-a", "distance": 0.0}}})
    assert [e["derived"]["record"] for e in es] == [1, 0, 0]


def test_a_missing_history_file_is_an_error(tmp_path):
    with pytest.raises(RuntimeError, match="python -m arena.repo similar"):
        repo_mod.similar_history(tmp_path / "none.json")
    (tmp_path / "bad.json").write_text("{")
    with pytest.raises(RuntimeError):
        repo_mod.similar_history(tmp_path / "bad.json")


def s3_entry(sid, payload, points, copies=None):
    rc = {"status": "accepted"}
    if copies is not None:
        rc["copies"] = copies
    return {"meta": {"id": sid, "board": "s3-mhd-stable"}, "receipt": rc, "payload": payload,
            "objectives": [[x, y, 0.0, i] for i, (x, y) in enumerate(points)], "rerun_overrides": {}}


def test_s3_copies_of_any_earlier_boundary_add_nothing():
    a, b, c = design(20), design(21), design(25)
    first = s3_entry("S-first", [a, b, c], [(-5.0, 10.0), (-4.0, 8.0), (-1.0, 19.0)])
    # the copies score a little better, as padding can make them do; c was dominated, its copy would not be
    copies = s3_entry("S-copies", [padded(a), json.loads(json.dumps(b)), padded(c)],
                      [(-5.1, 10.0), (-4.0, 7.9), (-6.0, 7.0)])
    new = s3_entry("S-new", [nudged(a, 2e-3)], [(-5.2, 10.0)])
    small = s3_entry("S-small", [nudged(b, 2e-3)], [(-4.0, 8.0 - 1e-7)])
    es = [first, copies, new, small]
    repo_mod.replay(es, history={})
    assert first["derived"]["record"] == 1
    assert copies["derived"]["record"] == 0 and copies["derived"]["front_idx"] == []
    assert sorted(copies["derived"]["copies"]) == ["0", "1", "2"]
    assert copies["derived"]["copies"]["2"]["id"] == "S-first#2", "a copy of a point that never was on the front"
    assert new["derived"]["record"] == 1 and new["derived"]["credit"] > 0, "a different shape still adds area"
    assert small["derived"]["record"] == 0, "area a re-run within the tolerance could take away"
    stored = [s3_entry(e["meta"]["id"], e["payload"], [(o[0], o[1]) for o in e["objectives"]],
                       copies=e["derived"].get("copies", {})) for e in es]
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
    assert s["receipt"]["copies"]["0"]["id"] == "S-000000000001#0"
    assert "the same surface as earlier ones" in s["reason"]
    assert len(store.front_points(S3.id)) == 1
    s = send("S-000000000003", [nudged(a, 2e-3)], [[-5.2, 9.9]])
    assert s["record"] == 1 and s["credit"] > 0


def _imported(rp, k, b, score):
    rp.write_submission({"id": f"hf-{k:012d}", "handle": "hf:someone", "source": "hf", "created": 1751400000.0 + k,
                         "finished": 1751400000.0 + k, "status": "accepted", "score": score, "visibility": "public",
                         "reason": "imported", "versions": {}, "payload": [b], "payload_hash": f"hf:{k}",
                         "n_boundaries": 1}, S2, [])


def test_the_history_file_is_the_same_when_measured_again(tmp_path):
    rp = repo_mod.RecordsRepo(tmp_path / "records")
    original = design(23)
    for k, (b, score) in enumerate([(original, 0.5), (padded(original), 0.6), (nudged(original, 4e-6), 0.7),
                                    (design(24), 0.8)]):
        _imported(rp, k, b, score)
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    assert repo_mod.write_similar_history(rp, str(one))["entries"] == 4
    repo_mod.write_similar_history(rp, str(two))
    assert one.read_bytes() == two.read_bytes()
    doc = json.loads(one.read_text())
    assert doc["records"] == rp.git("rev-parse", "HEAD").strip() and doc["copy"] == engine_mod.COPY
    assert doc["entries"]["hf-000000000001"] == {"copy_of": {"id": "hf-000000000000", "distance": 0.0}}
    assert doc["entries"]["hf-000000000002"] == {"copy_of": None}
    assert "score" not in one.read_text(), "nothing that a re-run can change"
    es, again = rp.entries(), rp.entries()
    repo_mod.replay(es, history=doc["entries"])
    repo_mod.replay(again, history={})
    assert [e["derived"]["record"] for e in es] == [1, 0, 1, 1]
    assert [e["derived"] for e in es] == [e["derived"] for e in again]


def test_the_history_file_matches_the_records_it_names():
    """With ARENA_REPO set to the records the file names, the S1 and S2 part measured again is the same."""
    doc = json.loads(repo_mod.SIMILAR_HISTORY.read_text())
    assert doc["copy"] == engine_mod.COPY and len(doc["entries"]) >= 173, "run python -m arena.repo similar"
    root = os.environ.get("ARENA_REPO")
    if not root or repo_mod.RecordsRepo(root).git("rev-parse", "HEAD").strip() != doc["records"]:
        pytest.skip("needs ARENA_REPO at the records the history file was measured at")
    import tempfile

    out = Path(tempfile.mkdtemp()) / "h.json"
    repo_mod.write_similar_history(repo_mod.RecordsRepo(root), str(out), boards=("s1-geometrical", "s2-simple-to-build"))
    got = json.loads(out.read_text())["entries"]
    assert got == {k: v for k, v in doc["entries"].items() if "copy_of" in v}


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
        assert "differs from S-0123456789ab by more than 1e-6 minor radii" in msg
        assert "name S-0123456789ab as parent in meta.json" in msg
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
        near = c.post("/api/similar", json={"board": body["board"], "payload": padded(original)}).json()
        assert near["boundaries"][0]["copy"] and near["boundaries"][0]["nearest"] == {"id": None}, near
        r = c.post("/api/submit", json={**body, "handle": "mallory", "payload": padded(original)})
        assert r.status_code == 409, r.text
        got = r.json()
        assert got["status"] == "near_copy" and got["id"] is None and "distance" not in got
        assert sid not in got["detail"] and "a design already submitted" in got["detail"]
        assert "more than 1e-6 minor radii" in got["detail"] and "1e-06" not in got["detail"]
        srv.store.x("UPDATE submissions SET visibility='public' WHERE id=?", (sid,))
        r = c.post("/api/submit", json={**body, "handle": "mallory", "payload": rewritten(original)["mirror image"]})
        assert r.status_code == 409 and r.json()["id"] == sid and f"name {sid} as parent" in r.json()["detail"]
        r = c.post("/api/submit", json={**body, "handle": "mallory", "payload": nudged(original, 2e-3, m=1, n=1)})
        assert r.status_code == 200, r.text


# ------------------------------------------------------------------------------------- S3 gains inside the tolerance
def test_an_unconfirmed_s3_set_earns_nothing_and_stays_off_the_front(tmp_path, monkeypatch):
    S3 = BOARDS["s3-mhd-stable"]
    points: dict[str, list[float]] = {}

    def run(board, boundaries, fidelity="official", timeout_s=None):
        out = [{"metrics": {}, "violations": [0.0] * len(board.constraints), "feasibility": 0.0, "feasible": True,
                "objective": None, "score": None, "point": points[verifier.payload_hash([b])]} for b in boundaries]
        return verifier.RunResult("ok", "", out, 0.01, {"constellaration": "test"})

    monkeypatch.setattr(engine_mod.verifier, "run", run)
    store = Store(tmp_path / "t.db")
    eng = engine_mod.Engine(store, workers=1)
    for k, (b, p) in enumerate([(design(50), [-5.0, 10.0]), (design(51), [-5.000003, 10.0])]):
        payload = verifier.canonical_payload([b], S3)
        points[verifier.payload_hash(payload)] = p
        sid = f"S-00000000005{k}"
        store.insert_submission(id=sid, board=S3.id, handle="h", agent="t", model="m", lease=None, source="arena",
                                created=time.time(), status="queued", reason="", payload=json.dumps(payload),
                                payload_hash=verifier.payload_hash(payload), n_boundaries=1, description="t",
                                compute="{}", visibility="public")
        eng.process(store.submission(sid))
    s = store.submission("S-000000000051")
    assert s["record"] == 0 and s["credit"] == 0.0 and "do not join the front" in s["reason"]
    assert [p["submission"] for p in store.front_points(S3.id)] == ["S-000000000050"]
    assert s["receipt"]["tolerance"] == engine_mod.TOLERANCE


def test_credits_add_up_to_the_front_when_a_gain_is_not_confirmed():
    es = [s3_entry("S-a", [design(52)], [(-5.0, 10.0)], copies={}),
          s3_entry("S-b", [design(53)], [(-5.000003, 10.0)], copies={})]
    repo_mod.replay(es, history={})
    assert es[1]["derived"]["record"] == 0 and es[1]["derived"]["front_idx"] == []
    front = pareto.front([p for e in es for _, p in e["derived"]["front_idx"]])
    assert sum(e["derived"]["credit"] for e in es) == pytest.approx(pareto.hypervolume(front), abs=1e-12)


def test_a_verdict_keeps_the_tolerance_it_was_decided_with():
    t = engine_mod.TOLERANCE
    step = 0.5 * 1.5 * t  # a record at the tolerance it landed with, not under one twice as large
    es = [entry("S-a", design(54), 0.5, copy_of=None),
          {**entry("S-b", design(55), 0.5 + step, copy_of=None)}]
    es[1]["receipt"]["tolerance"] = t
    repo_mod.replay(es, history={})
    assert es[1]["derived"]["record"] == 1
    es[1]["receipt"]["tolerance"] = 2 * t
    repo_mod.replay(es, history={})
    assert es[1]["derived"]["record"] == 0


def test_the_seed_import_applies_the_same_s3_rule(tmp_path):
    from arena import hf_import

    root = tmp_path / "hf" / "mhd_stable"
    root.mkdir(parents=True)
    for k, x in enumerate((5.0, 5.000003)):
        (root / f"{k}_results.json").write_text(json.dumps({
            "user": f"user{k}", "problem_type": "mhd_stable", "submission_time": f"2025-08-0{k + 1}T00:00:00",
            "submission_filename": f"mhd_stable/{k}.json", "score": 1.0, "objectives": [[[x], [10.0]]],
            "feasibilities": [0.0], "boundary_json": [design(56 + k)]}))
    store = Store(tmp_path / "s.db")
    hf_import.import_history(store, str(tmp_path / "hf"))
    rows = store.q("SELECT record, credit FROM submissions ORDER BY created")
    assert [r["record"] for r in rows] == [1, 0] and rows[1]["credit"] == 0.0
    assert len(store.front_points("s3-mhd-stable")) == 1


def test_the_command_line_tells_a_copy_before_submitting(tmp_path):
    from harness import cs

    rp = repo_mod.RecordsRepo(tmp_path / "records")
    original = design(57)
    _imported(rp, 0, original, 0.5)
    got = cs.similar(padded(original), S2.id, str(rp.path))
    assert got[0]["copy"] and got[0]["nearest"] == {"id": "hf-000000000000", "distance": 0.0}
    assert cs._similar_line(got[0], None).startswith("COPY of hf-000000000000")
    step = nudged(original, 1e-4)
    got = cs.similar(step, S2.id, str(rp.path))
    assert not got[0]["copy"] and 1e-6 < got[0]["nearest"]["distance"] < 1e-3
    assert "a new shape" in cs._similar_line(got[0], None)
    assert "1e-6" in cs._similar_line(cs.similar(padded(original), S2.id, str(rp.path))[0], None)


def test_the_history_file_keeps_only_ids_and_rounded_distances():
    import re

    doc = json.loads(repo_mod.SIMILAR_HISTORY.read_text())
    assert re.fullmatch(r"[0-9a-f]{40}", doc["records"]) and doc["copy"] == engine_mod.COPY
    for sid, v in doc["entries"].items():
        assert re.fullmatch(r"(hf|S)-[0-9a-f]{12}", sid), sid
        keys = set(v) - {"not_measured"}
        assert keys in ({"copy_of"}, {"copies"}), (sid, v)
        found = v.get("copy_of") or {}
        hits = [found] if found else list((v.get("copies") or {}).values())
        for h in hits:
            assert set(h) == {"id", "distance"} and repo_mod.rounded(h["distance"]) == h["distance"] <= 1e-6, (sid, h)
        if v.get("not_measured"):
            assert v.get("copy_of", v.get("copies")) is None


def test_an_entry_without_boundaries_is_marked_not_measured(tmp_path, capsys):
    es = [s3_entry("S-a", None, [(-5.0, 10.0)])]
    repo_mod.replay(es, history={}, measure=True)
    assert es[0]["derived"]["measured"] == {"copies": None, "not_measured": "no submission.json"}
    es = [entry("S-b", design(58), 0.5)]
    repo_mod.replay(es, history={"S-other": {"copy_of": None}})
    assert "replay measured 1 entries" in capsys.readouterr().err
