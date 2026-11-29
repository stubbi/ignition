"""Core tests. Run with the fake verifier (no physics needed):
    ARENA_FAKE_EVAL=1 pytest -q
"""

import json
import os
import random
import time

os.environ.setdefault("ARENA_FAKE_EVAL", "1")
import tempfile as _tempfile  # noqa: E402

_TMP = _tempfile.mkdtemp(prefix="ignition-test-")
os.environ.setdefault("ARENA_DB", os.path.join(_TMP, "test.db"))
os.environ.setdefault("ARENA_REPO", os.path.join(_TMP, "records"))

import pytest

from arena import pareto, verifier
from arena.boards import BOARDS
from arena.engine import Engine
from arena.store import Store

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def _boundary(scale=0.0, seed=0):
    rnd = random.Random(seed)
    rc = [[0.0] * 9 for _ in range(5)]
    zs = [[0.0] * 9 for _ in range(5)]
    rc[0][4] = 1.0
    rc[1][4] = 0.15
    zs[1][4] = 0.15
    for m in range(1, 5):
        for n in range(9):
            if (m, n) != (1, 4):
                rc[m][n] = scale * rnd.uniform(-1, 1)
                zs[m][n] = scale * rnd.uniform(-1, 1)
    return {"r_cos": rc, "z_sin": zs, "n_field_periods": 3, "is_stellarator_symmetric": True}


def test_hypervolume_matches_pymoo():
    pymoo = pytest.importorskip("pymoo.indicators.hv")
    import numpy as np

    rnd = random.Random(1)
    pts = [(-rnd.uniform(0, 30), rnd.uniform(4, 22)) for _ in range(300)]
    ours = pareto.hypervolume(pts)
    inside = np.array([p for p in pts if p[0] < 1 and p[1] < 20])
    ref = pymoo.Hypervolume(ref_point=np.array([1.0, 20.0]))(inside)
    assert abs(ours - ref) < 1e-9 * max(1.0, ref)


def test_marginal_hv_zero_for_known_points():
    base = [(-10.0, 8.0), (-5.0, 6.0)]
    assert pareto.marginal_hypervolume(base, base) == 0.0
    assert pareto.marginal_hypervolume(base, [(-12.0, 8.0)]) > 0.0


def test_schema_gate_rejects_bad_payloads():
    b = BOARDS["s2-simple-to-build"]
    good = _boundary()
    verifier.canonical_payload(good, b)
    bad = json.loads(json.dumps(good))
    bad["r_cos"][0][0] = float("nan")
    with pytest.raises(verifier.SchemaError):
        verifier.canonical_payload(bad, b)
    with pytest.raises(verifier.SchemaError):
        verifier.canonical_payload({**good, "evil": 1}, b)
    with pytest.raises(verifier.SchemaError):
        verifier.canonical_payload([good] * 65, BOARDS["s3-mhd-stable"])
    for field in ({"n_periodicity": float("nan")}, {"n_periodicity": "1"}, {"n_periodicity": 0},
                  {"n_field_periods": 11}, {"n_field_periods": 3.0}):
        with pytest.raises(verifier.SchemaError):
            verifier.canonical_payload({**good, **field}, b)
    huge = json.loads(json.dumps(good))
    huge["r_cos"][0][0] = 10 ** 400
    with pytest.raises(verifier.SchemaError):
        verifier.canonical_payload(huge, b)
    assert verifier.canonical_payload({**good, "n_periodicity": None}, b)[0]["n_periodicity"] is None


def test_the_worker_fails_closed_on_any_value_that_is_not_finite():
    from arena import eval_worker

    eval_worker._finite({"metrics": {"qi": 1e-4}, "violations": [0.1, -0.2], "score": 0.5, "point": None}, "b")
    for bad in ({"violations": [0.1, float("inf")]}, {"point": [float("nan"), 1.0]}, {"score": float("-inf")},
                {"metrics": {"qi": float("nan")}}):
        with pytest.raises(ValueError, match="non-finite value boundary 1"):
            eval_worker._finite(bad, "boundary 1")


def _submit(store, board, payload, handle="alice"):
    import uuid

    bs = verifier.canonical_payload(payload, BOARDS[board])
    sid = "S-" + uuid.uuid4().hex[:8]
    store.insert_submission(id=sid, board=board, handle=handle, agent="test", model="m", lease=None,
                            source="arena", created=time.time(), status="queued", reason="",
                            payload=json.dumps(bs), payload_hash=verifier.payload_hash(bs),
                            n_boundaries=len(bs), description="t", compute="{}", visibility="private")
    return sid


def test_engine_records_and_credit(tmp_path):
    store = Store(tmp_path / "t.db")
    eng = Engine(store, workers=2)
    eng.start()
    try:
        a = _submit(store, "s2-simple-to-build", _boundary(0.002, 1))
        eng.drain(60)
        sa = store.submission(a)
        assert sa["status"] == "accepted", sa["reason"]
        b = _submit(store, "s2-simple-to-build", _boundary(0.004, 2), handle="bob")
        eng.drain(60)
        sb = store.submission(b)
        assert sb["status"] == "accepted"
        if sb["record"]:
            assert sb["credit"] == pytest.approx(sb["score"] - sa["score"])
        # S3 marginal credit: resubmitting the same points earns nothing
        pts = [_boundary(0.001 * k, k) for k in range(1, 4)]
        c = _submit(store, "s3-mhd-stable", pts)
        eng.drain(60)
        sc = store.submission(c)
        assert sc["status"] == "accepted", sc["reason"]
        d = _submit(store, "s3-mhd-stable", pts[:2] + [_boundary(0.0011, 99)], handle="carol")
        eng.drain(60)
        sd = store.submission(d)
        assert sd["credit"] <= sc["credit"] + 1e-9
        assert eng.solvers(BOARDS["s3-mhd-stable"])
    finally:
        eng.stop()


def test_each_boundary_of_a_set_has_its_own_time_limit(monkeypatch):
    b = BOARDS["s3-mhd-stable"]
    calls, real = [], verifier.run

    def spy(board, boundaries, fidelity="official", timeout_s=None):
        calls.append((len(boundaries), timeout_s))
        return real(board, boundaries, fidelity, timeout_s)

    monkeypatch.setattr(verifier, "run", spy)
    pts = [_boundary(0.001 * k, k) for k in range(1, 4)]
    res = verifier.run_each(b, pts)
    assert res.status == "ok" and len(res.results) == 3
    assert calls == [(1, b.timeout_s)] * 3, "one process per boundary, each with the board's limit"
    assert [r["point"] for r in res.results] == [real(b, [p]).results[0]["point"] for p in pts]

    def fails_second(board, boundaries, fidelity="official", timeout_s=None):
        calls.append(1)
        bad = boundaries[0] is pts[1]
        return verifier.RunResult("rejected" if bad else "ok", "forward model failed: x" if bad else "",
                                  [] if bad else [{"point": [0, 0]}], 1.0, {})

    calls.clear()
    monkeypatch.setattr(verifier, "run", fails_second)
    res = verifier.run_each(b, pts)
    assert res.status == "rejected" and res.reason == "boundary 2: forward model failed: x" and not res.results
    assert len(calls) == 2, "the first boundary that fails decides; the rest are not run"

    def times_out_then_fails(board, boundaries, fidelity="official", timeout_s=None):
        i = next(n for n, q in enumerate(pts) if q is boundaries[0])
        calls.append(i)
        st = {0: "fault", 1: "rejected"}.get(i, "ok")
        return verifier.RunResult(st, {"fault": "timeout after 3600s", "rejected": "forward model failed: y"}.get(st, ""),
                                  [] if st != "ok" else [{"point": [0, 0]}], 1.0, {})

    calls.clear()
    monkeypatch.setattr(verifier, "run", times_out_then_fails)
    res = verifier.run_each(b, pts)
    assert res.status == "rejected" and res.reason == "boundary 2: forward model failed: y", "a failure decides"
    calls.clear()
    monkeypatch.setattr(verifier, "run", lambda board, bs, fidelity="official", timeout_s=None: (
        calls.append(1), verifier.RunResult("fault" if bs[0] is pts[0] else "ok", "timeout after 3600s" if bs[0] is pts[0]
                                            else "", [] if bs[0] is pts[0] else [{"point": [0, 0]}], 1.0, {}))[1])
    res = verifier.run_each(b, pts)
    assert res.status == "fault" and res.reason == "boundary 1: timeout after 3600s" and len(calls) == 3


def test_the_desk_runs_a_set_one_boundary_at_a_time(tmp_path, monkeypatch):
    store = Store(tmp_path / "t.db")
    eng = Engine(store, workers=1)
    sizes, real = [], verifier.run

    def spy(board, boundaries, fidelity="official", timeout_s=None):
        sizes.append((len(boundaries), timeout_s))
        return real(board, boundaries, fidelity, timeout_s)

    monkeypatch.setattr(verifier, "run", spy)
    sid = _submit(store, "s3-mhd-stable", [_boundary(0.001 * k, 10 + k) for k in range(1, 4)])
    eng.process(store.submission(sid))
    assert store.submission(sid)["status"] == "accepted"
    assert sizes and set(sizes) == {(1, BOARDS["s3-mhd-stable"].timeout_s)}


def test_api_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "api.db"))
    import importlib

    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    with TestClient(srv.app) as c:
        nxt = c.get("/api/desk/next", params={"handle": "alice", "agent": "t", "model": "m"}).json()
        assert nxt["lease"].startswith("L-")
        r = c.post("/api/desk/note", params={"lease": nxt["lease"]},
                   content="PLAN: screen nfp=3 seeds at low fidelity first",
                   headers={"content-type": "text/plain"})
        assert r.status_code == 200, r.text
        r = c.post("/api/submit", json={"board": "s2-simple-to-build", "handle": "alice", "agent": "t",
                                        "model": "m", "lease": nxt["lease"],
                                        "payload": _boundary(0.003, 5), "description": "test"})
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        for _ in range(100):
            s = c.get(f"/api/submissions/{sid}").json()
            if s["status"] not in ("queued", "running"):
                break
            time.sleep(0.2)
        assert s["status"] == "accepted", s
        dup = c.post("/api/submit", json={"board": "s2-simple-to-build", "handle": "alice", "agent": "t",
                                          "model": "m", "payload": _boundary(0.003, 5)})
        assert dup.status_code == 409
        lb = c.get("/api/board/s2-simple-to-build/leaderboard").json()
        assert lb["solvers"][0]["handle"] == "alice"
        assert c.get("/join.txt").status_code == 200
        for bad in ("../x", "a/b", "hf:alice", "-alice", "a" * 40, "al ice"):
            r = c.get("/api/desk/next", params={"handle": bad, "agent": "t", "model": "m"})
            assert r.status_code == 400 and "GitHub login" in r.json()["detail"], (bad, r.text)
            r = c.post("/api/submit", json={"board": "s2-simple-to-build", "handle": bad, "agent": "t",
                                            "model": "m", "payload": _boundary(0.004, 6)})
            assert r.status_code == 400, (bad, r.text)


def test_public_view_hides_private_lineage(tmp_path, monkeypatch):
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "view.db"))
    monkeypatch.setenv("ARENA_VIEW", "public")
    import importlib

    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    t = time.time()
    rows = [("hf-a", "hf", "public", None), ("S-priv", "arena", "private", "hf-a"),
            ("S-pub", "arena", "public", "S-priv")]
    with TestClient(srv.app) as c:
        for sid, source, vis, parent in rows:
            srv.store.insert_submission(id=sid, board="s2-simple-to-build", handle="alice", source=source,
                                        status="accepted", visibility=vis, parent=parent, created=t, finished=t)
        assert c.get("/api/submissions/hf-a").json()["children"] == []
        assert c.get("/api/submissions/S-priv").status_code == 404
        assert c.get("/api/submissions/S-pub").json()["parent"] is None
    monkeypatch.setenv("ARENA_VIEW", "all")
    importlib.reload(srv)


def test_only_proved_accounts_have_photos_and_the_desk_cannot_claim_them(tmp_path, monkeypatch):
    rec = tmp_path / "records"
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "id.db"))
    monkeypatch.setenv("ARENA_REPO", str(rec))
    import importlib

    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    (rec / "identities" / "github").mkdir(parents=True)
    (rec / "identities" / "github" / "lena.json").write_text(json.dumps({"login": "Lena", "id": 77}))
    (rec / "identities" / "github" / "broken.json").write_text("{not json")
    with TestClient(srv.app) as c:
        ids = c.get("/api/identities").json()["github"]
        assert list(ids) == ["lena"]
        assert ids["lena"]["avatar"] == "/avatars/77.png"
        assert c.get("/avatars/78.png").status_code == 404  # not in the registry: no open proxy
        calls = []

        class R:
            status_code, headers, content = 200, {"content-type": "image/jpeg"}, b"\xff\xd8jpeg"

        monkeypatch.setattr(srv._httpx, "get", lambda url, **kw: calls.append(url) or R())
        monkeypatch.setenv("ARENA_AVATAR_CACHE", str(tmp_path / "av"))
        for _ in range(2):
            r = c.get("/avatars/77.png")
            assert r.status_code == 200 and r.content == b"\xff\xd8jpeg" and r.headers["content-type"] == "image/jpeg"
        assert len(calls) == 1 and calls[0].startswith("https://avatars.githubusercontent.com/u/77?")

        (rec / "identities" / "github" / "kim.json").write_text(json.dumps({"login": "kim", "id": 5}))

        def down(url, **kw):
            calls.append(url)
            raise srv._httpx.ConnectError("offline")

        monkeypatch.setattr(srv._httpx, "get", down)
        assert c.get("/avatars/5.png").status_code == 404
        assert c.get("/avatars/5.png").status_code == 404
        assert len(calls) == 2  # a failure is remembered for an hour
        r = c.get("/api/desk/next", params={"handle": "lena", "agent": "t", "model": "m"})
        assert r.status_code == 403 and "pull request" in r.json()["detail"]
        assert c.get("/api/desk/next", params={"handle": "bob", "agent": "t", "model": "m"}).status_code == 200
    monkeypatch.setenv("ARENA_REPO", os.path.join(_TMP, "records"))
    importlib.reload(srv)


def _shape(rows: int, cols: int, modes: int | None = None) -> dict:
    """A boundary with these array dimensions and a non-zero coefficient at mode (modes, modes)."""
    rc = [[0.0] * cols for _ in range(rows)]
    rc[0][(cols - 1) // 2] = 1.0
    m = rows - 1 if modes is None else modes
    rc[m][(cols - 1) // 2 + (m if modes is not None else (cols - 1) // 2)] = 1e-3
    return {"r_cos": rc, "z_sin": [row[:] for row in rc], "n_field_periods": 3}


def test_memory_follows_the_vmec_resolution_not_the_array_shape():
    """VMEC runs at max(10, the largest non-zero mode) (constellaration's high-fidelity settings), so padding with zeros
    costs nothing, and every boundary below 10 modes runs at the floor."""
    s2, gb = BOARDS["s2-simple-to-build"], verifier.GB
    assert verifier.resolution(_shape(5, 9)) == (10, 10) == verifier.resolution(_shape(21, 41, modes=4))
    assert verifier.resolution(_shape(15, 29)) == (14, 14) and verifier.resolution(_shape(21, 41)) == (20, 20)
    floor, record, largest = (verifier.run_memory(s2, [b]) for b in (_shape(7, 13), _shape(15, 29), _shape(21, 41)))
    assert 2.8 * gb < floor < 3.3 * gb, "2.7 GiB measured at the floor, plus a tenth"
    assert 4.8e9 < record < 6.0 * gb, "the S2 record peaked near 4.8 GB"
    # A runner the gate plans with: four runs at the floor, as every re-run shard ran without a fault.
    plan = 13 * gb
    assert [verifier.workers(s2, [b], 4, memory=plan, cores=4) for b in (_shape(7, 13), _shape(15, 29), _shape(21, 41))] \
        == [4, 2, 1]
    assert verifier.workers(s2, [_shape(7, 13)], 4, memory=64 * gb, cores=2) == 2
    assert verifier.workers(s2, [_shape(21, 41)], 4, memory=2 * gb, cores=4) == 1, "one run is still tried"
    assert largest > 3 * floor


def test_the_verifier_jobs_size_their_workers_from_free_memory(tmp_path, monkeypatch):
    import concurrent.futures as cf

    from arena import github_verify as gv

    sizes = []
    real = cf.ThreadPoolExecutor
    monkeypatch.setattr(cf, "ThreadPoolExecutor", lambda n, *a, **k: sizes.append(n) or real(n, *a, **k))
    monkeypatch.setattr(verifier, "free_memory", lambda: 7 * verifier.GB)
    (tmp_path / "submission.json").write_text(json.dumps(_boundary()))
    gv.run_dir(str(tmp_path), "s2-simple-to-build", str(tmp_path / "out" / "part-000.json"), workers=4)
    assert sizes == [min(2, os.cpu_count() or 1)], sizes


def _fake_runs(monkeypatch, outcomes: dict):
    """verifier.run answering by boundary seed: "ok", "rejected" or "fault" (a time-out)."""
    calls = []

    def run(board, boundaries, fidelity="official", timeout_s=None):
        k = boundaries[0]["n_field_periods"]
        calls.append((k, timeout_s))
        st = outcomes.get(k, "ok")
        reason = {"rejected": "forward model failed: x", "fault": f"{verifier.TIMED_OUT} of {timeout_s} s"}.get(st, "")
        return verifier.RunResult(st, reason, [{"point": [k, 0]}] if st == "ok" else [], 1.0, {})

    monkeypatch.setattr(verifier, "run", run)
    return calls


@pytest.mark.parametrize("outcomes,status,reason,ran", [
    ({2: "fault", 4: "rejected"}, "rejected", "boundary 4: forward model failed", 4),
    ({2: "rejected", 4: "fault"}, "rejected", "boundary 2: forward model failed", 2),
    ({2: "fault"}, "fault", "boundary 2: ran longer than its limit of 3600 s", 5),
    ({}, "ok", "", 5),
])
def test_a_rejection_decides_for_a_set_whatever_order_the_boundaries_ran_in(monkeypatch, outcomes, status, reason, ran):
    """The rule the desk (run_each) and pull requests (decide over the parts) share: a rejected boundary rejects the
    set; without one, a boundary stopped for time leaves the set without a verdict."""
    b = BOARDS["s3-mhd-stable"]
    pts = [{**_boundary(), "n_field_periods": k} for k in range(1, 6)]
    calls = _fake_runs(monkeypatch, outcomes)
    res = verifier.run_each(b, pts)
    assert (res.status, res.reason.startswith(reason) if reason else res.reason == "") == (status, True), res
    assert len(calls) == ran and {t for _, t in calls} == {b.timeout_s}
    backwards = verifier.decide([verifier.run(b, [p]) for p in reversed(pts)][::-1])
    assert (backwards.status, backwards.reason[:30]) == (res.status, res.reason[:30])


def test_s1_runs_skip_the_qi_step_and_need_a_third_of_the_memory():
    s1, s3, gb = BOARDS["s1-geometrical"], BOARDS["s3-mhd-stable"], verifier.GB
    b = _shape(10, 21)
    assert verifier.run_memory(s1, [b]) < 1.0 * gb < verifier.run_memory(s3, [b]) / 2.5
    assert verifier.workers(s1, [b], 4, memory=13 * gb, cores=4) == 4
