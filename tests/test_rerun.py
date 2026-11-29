"""Re-running the imported history: outcomes, resuming without repeating work, and the replay using our numbers."""

import json
import os
import random
import time

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import rerun, verifier  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.repo import RecordsRepo, replay  # noqa: E402


def _boundary(seed: int, scale: float = 0.004) -> dict:
    rnd = random.Random(seed)
    rc = [[0.0] * 9 for _ in range(5)]
    zs = [[0.0] * 9 for _ in range(5)]
    rc[0][4], rc[1][4], zs[1][4] = 1.0, 0.15, 0.15
    for m in range(1, 5):
        for n in range(9):
            if (m, n) != (1, 4):
                rc[m][n] = scale * rnd.uniform(-1, 1)
                zs[m][n] = scale * rnd.uniform(-1, 1)
    return verifier.canonical_boundary({"r_cos": rc, "z_sin": zs, "n_field_periods": 3,
                                        "is_stellarator_symmetric": True}, BOARDS["s2-simple-to-build"])


def _hf(repo: RecordsRepo, sid: str, board: str, payload: list[dict], created: float, tamper: float = 0.0) -> None:
    """An imported entry whose published numbers are what the (fake) verifier gives, optionally tampered."""
    b = BOARDS[board]
    res = verifier.run(b, payload).results
    sub = {"id": sid, "handle": "hf:someone", "agent": "", "model": "", "lease": None, "source": "hf",
           "created": created, "finished": created, "status": "accepted", "reason": "imported",
           "description": "", "visibility": "public", "versions": {}, "results": None, "receipt": None,
           "payload": payload, "payload_hash": "hf:" + sid, "n_boundaries": len(payload), "robust": False}
    objectives = None
    if b.multi:
        objectives = [[r["point"][0] + tamper, r["point"][1], r["feasibility"], i] for i, r in enumerate(res)]
    else:
        r = res[0]
        sub.update(score=r["score"] + tamper, objective=r["objective"], feasibility=r["feasibility"])
    repo.write_submission(sub, b, [], objectives=objectives)


def _repo(tmp) -> RecordsRepo:
    repo = RecordsRepo(tmp / "records")
    t = 1751000000.0
    _hf(repo, "hf-s2a", "s2-simple-to-build", [_boundary(1)], t)
    _hf(repo, "hf-s2b", "s2-simple-to-build", [_boundary(2, 0.002)], t + 10)
    _hf(repo, "hf-s3a", "s3-mhd-stable", [_boundary(s, 0.003) for s in range(10, 17)], t + 20)
    return repo


def _cycle(repo: RecordsRepo, tmp, budget_s: float = 10 ** 6) -> dict:
    doc = rerun.plan(str(repo.path), shards=4, budget=6)
    out = tmp / f"out-{time.time_ns()}"
    for k in range(len(doc["shards"])):
        rerun.run(str(repo.path), doc, k, str(out), workers=2, budget_s=budget_s)
    return {"plan": doc, "land": rerun.land(str(repo.path), str(out)) if out.exists() else None}


def test_resume_finishes_everything_once(tmp_path):
    repo = _repo(tmp_path)
    first = _cycle(repo, tmp_path, budget_s=0)  # time budget already spent: nothing is started
    assert first["plan"]["remaining"] == 9 and (first["land"] is None or first["land"]["files"] == 0)
    seen = 0
    for _ in range(10):
        c = _cycle(repo, tmp_path)
        seen += c["plan"]["planned"]
        if c["plan"]["remaining"] == 0:
            break
    assert seen == 9, "every stored boundary is planned exactly once across runs"
    assert rerun.plan(str(repo.path))["remaining"] == 0
    head = repo.git("rev-parse", "HEAD").strip()
    assert rerun.land(str(repo.path), str(tmp_path / "nothing"))["files"] == 0
    assert repo.git("rev-parse", "HEAD").strip() == head
    st = rerun.status(str(repo.path))
    assert st["s2-simple-to-build"]["match"] == 2 and st["s3-mhd-stable"]["match"] == 7
    assert st["s3-mhd-stable"]["exact"] == 7


def test_records_and_front_run_twice(tmp_path):
    repo = _repo(tmp_path)
    doc = rerun.plan(str(repo.path), shards=10, budget=1000)
    units = [u for s in doc["shards"] for u in s]
    assert all(u["twice"] for u in units if u["board"] != "s3-mhd-stable")
    assert units[0]["board"] != "s3-mhd-stable", "records come before the S3 backfill"


def test_landing_the_same_file_twice_changes_nothing(tmp_path):
    repo = _repo(tmp_path)
    doc = rerun.plan(str(repo.path), shards=1, budget=2)
    out = tmp_path / "out"
    rerun.run(str(repo.path), doc, 0, str(out), workers=1)
    assert rerun.land(str(repo.path), str(out))["files"] == 1
    head = repo.git("rev-parse", "HEAD").strip()
    assert rerun.land(str(repo.path), str(out))["files"] == 0
    assert repo.git("rev-parse", "HEAD").strip() == head


def test_a_published_score_that_differs_is_reported_and_replaced(tmp_path):
    repo = RecordsRepo(tmp_path / "records")
    _hf(repo, "hf-s2x", "s2-simple-to-build", [_boundary(3)], 1751000000.0, tamper=0.25)
    _cycle(repo, tmp_path)
    e = next(x for x in repo.entries() if x["meta"]["id"] == "hf-s2x")
    assert e["rerun"]["differs"] == 1 and abs(e["rerun"]["max_diff"] - 0.25) < 1e-9
    assert e["rerun"]["issues"][0]["outcome"] == "differs"
    replay([e])
    assert abs(e["derived"]["score"] - (float(e["receipt"]["score"]) - 0.25)) < 1e-12


def test_a_stale_file_is_refused(tmp_path):
    repo = _repo(tmp_path)
    doc = rerun.plan(str(repo.path), shards=1, budget=2)
    out = tmp_path / "out"
    rerun.run(str(repo.path), doc, 0, str(out), workers=1)
    f = next(p for p in sorted(out.glob("*.json")) if not p.name.startswith("provenance"))
    d = json.loads(f.read_text())
    d["results"][0]["boundary_sha256"] = "0" * 64
    f.write_text(json.dumps(d))
    res = rerun.land(str(repo.path), str(out))
    assert res["files"] == 0 and res["refused"]


def test_classify_outcomes():
    e = {"meta": {"board": "s3-mhd-stable", "source": "hf"}, "objectives": [[-8.5, 10.0, 0.0, 0]], "receipt": {}}
    ok = {"status": "ok", "result": {"point": [-8.5, 10.0], "feasibility": 0.0}}
    assert rerun.classify(e, 0, ok)["outcome"] == "match"
    off = {"status": "ok", "result": {"point": [-8.4, 10.0], "feasibility": 0.0}}
    assert rerun.classify(e, 0, off)["outcome"] == "differs"
    assert rerun.classify(e, 0, {"status": "rejected", "reason": "VMEC++ did not converge"})["outcome"] == "fails"
    shaky = {**ok, "second": {"match": False}}
    assert rerun.classify(e, 0, shaky)["outcome"] == "unstable"


def test_daily_import_adds_only_new_entries(tmp_path):
    from arena.repo import import_hf

    root = tmp_path / "hf" / "results"
    root.mkdir(parents=True)
    hf_type = BOARDS["s2-simple-to-build"].hf_problem_type

    def row(n: int, day: int) -> None:
        b = _boundary(100 + n)
        (root / f"{n}_results.json").write_text(json.dumps({
            "user": f"user{n}", "problem_type": hf_type, "submission_filename": f"sub{n}.json",
            "submission_time": f"2026-01-{day:02d}T10:00:00", "boundary_json": json.dumps(b),
            "score": 0.1 * n, "objective": 5.0 + n, "feasibility": 0.0}))

    row(1, 1)
    row(2, 2)
    repo = RecordsRepo(tmp_path / "records")
    assert import_hf(repo, str(tmp_path / "hf"))["imported"] == 2
    head = repo.git("rev-parse", "HEAD").strip()
    assert import_hf(repo, str(tmp_path / "hf"))["imported"] == 0
    assert repo.git("rev-parse", "HEAD").strip() == head, "a second import of the same snapshot changes nothing"
    row(3, 3)
    assert import_hf(repo, str(tmp_path / "hf"))["imported"] == 1
    assert rerun.plan(str(repo.path))["remaining"] == 3, "new imports flow into the re-run"


def test_audit_reruns_records_and_reports_a_changed_number(tmp_path):
    repo = _repo(tmp_path)
    doc = rerun.plan(str(repo.path), shards=10, budget=1000, audit=True)
    units = [u for s in doc["shards"] for u in s]
    assert units and all(u["twice"] for u in units)
    assert "s3-mhd-stable" in {u["board"] for u in units}
    out = tmp_path / "audit-out"
    for k in range(len(doc["shards"])):
        rerun.run(str(repo.path), doc, k, str(out), workers=2)
    assert rerun.land(str(repo.path), str(out), audit_ref="abcdef1234567890")["files"] > 0
    folder = repo.path / "audits" / "abcdef123456"
    rep = rerun.audit_report(str(repo.path), str(folder))
    assert rep["ok"] and rep["match"] == rep["checked"] > 0
    f = next(p for p in sorted(folder.glob("*.json")) if not p.name.startswith("provenance"))
    d = json.loads(f.read_text())
    r = d["results"][0]["result"]
    if r.get("point"):
        r["point"][0] += 0.5
    else:
        r["objective"] += 0.5
    f.write_text(json.dumps(d))
    rep = rerun.audit_report(str(repo.path), str(folder))
    assert not rep["ok"] and rep["differs"][0]["diff"] >= 0.5


def test_a_boundary_that_keeps_crashing_is_unfinished_not_failing(tmp_path):
    repo = _repo(tmp_path)
    e = next(x for x in repo.entries() if x["meta"]["id"] == "hf-s2a")
    (e["dir"] / "rerun").mkdir()
    for k in range(rerun.MAX_FAULTS):
        (e["dir"] / "rerun" / f"{k}.json").write_text(json.dumps({
            "kind": rerun.KIND, "submission": "hf-s2a", "finished": k, "results": [],
            "faults": [{"index": 0, "reason": "timeout after 1200s"}]}))
        assert (rerun.summary(e)["done"] == 1) == (k == rerun.MAX_FAULTS - 1)
    s = rerun.summary(e)
    assert s["unfinished"] == 1 and s["fails"] == 0
    assert rerun.plan(str(repo.path))["remaining"] == 8, "it is not planned again"


def test_rerun_files_have_provenance_and_a_reverify_field(tmp_path, monkeypatch):
    import hashlib

    monkeypatch.setenv("IGN_RUN_URL", "https://github.com/o/r/actions/runs/1")
    monkeypatch.setenv("IGN_ATTESTATION", "https://github.com/o/r/attestations/2")
    repo = _repo(tmp_path)
    while rerun.plan(str(repo.path))["remaining"]:
        _cycle(repo, tmp_path)
    e = next(x for x in repo.entries() if x["meta"]["id"] == "hf-s3a")
    prov = rerun.read_provenance(e["dir"] / "rerun")
    assert prov and all(x["attestation_url"].endswith("/2") for x in prov)
    signed = {n: h for x in prov for n, h in x["files"].items()}
    for n, h in signed.items():
        assert hashlib.sha256((e["dir"] / "rerun" / n).read_bytes()).hexdigest() == h
    f = rerun.reverify_field(e["rerun"], e["rel"], "https://github.com/o/records", prov)
    assert f["status"] == "matched" and f["done"] == f["total"] == 7 and f["delta"] == 0.0
    assert f["runs"] == ["https://github.com/o/r/actions/runs/1"] and f["receipt"][0].startswith(e["rel"] + "/rerun/")
    pending = rerun.reverify_field(rerun.summary({**e, "dir": tmp_path / "nowhere"}, {}), e["rel"], None, [])
    assert pending["status"] == "pending"


def _rerun_file(e: dict, name: str, results=(), faults=()) -> None:
    (e["dir"] / "rerun").mkdir(exist_ok=True)
    (e["dir"] / "rerun" / name).write_text(json.dumps({"kind": rerun.KIND, "submission": e["meta"]["id"],
                                                       "finished": len(name), "results": list(results),
                                                       "faults": list(faults)}))


def test_a_rerun_that_did_not_complete_keeps_the_imported_record(tmp_path):
    """Crashes, a second run that disagrees, or a forward model that fails here never remove or lower a record:
    the imported numbers stay, marked as not re-run. Only a completed run that matches or differs replaces them."""
    repo = RecordsRepo(tmp_path / "records")
    t = 1751000000.0
    for k, sid in enumerate(("hf-unfin", "hf-unstab", "hf-fails")):
        _hf(repo, sid, "s2-simple-to-build", [_boundary(20 + k)], t + 100 * k, tamper=0.5 + 0.1 * k)
    _hf(repo, "hf-s3u", "s3-mhd-stable", [_boundary(30, 0.003)], t + 400, tamper=-3.0)
    by = {e["meta"]["id"]: e for e in repo.entries()}
    ok = {"status": "ok", "result": verifier.run(BOARDS["s2-simple-to-build"], [by["hf-unstab"]["payload"]]).results[0]}
    for k in range(rerun.MAX_FAULTS):
        _rerun_file(by["hf-unfin"], f"{k}.json", faults=[{"index": 0, "reason": "timeout after 1200s"}])
    _rerun_file(by["hf-unstab"], "a.json", [{"index": 0, **ok, "second": {"status": "ok", "match": False}}])
    _rerun_file(by["hf-fails"], "a.json", [{"index": 0, "status": "rejected", "reason": "VMEC++ did not converge"}])
    s3 = verifier.run(BOARDS["s3-mhd-stable"], by["hf-s3u"]["payload"]).results[0]
    _rerun_file(by["hf-s3u"], "a.json", [{"index": 0, "status": "ok", "result": s3, "second": {"match": False}}])
    entries = repo.entries()
    replay(entries)
    by = {e["meta"]["id"]: e for e in entries}
    assert [by[s]["derived"]["record"] for s in ("hf-unfin", "hf-unstab", "hf-fails", "hf-s3u")] == [1, 1, 1, 1]
    for sid in ("hf-unfin", "hf-unstab", "hf-fails"):
        assert by[sid]["derived"]["score"] == by[sid]["receipt"]["score"], sid
        s = by[sid]["rerun"]
        assert s["done"] == 1 and s["replaced"] == 0 and s["not_rerun"] == 1, (sid, s)
        assert s["issues"][0]["numbers"] == "imported", s["issues"]
    assert by["hf-s3u"]["derived"]["front_idx"], "the imported front point stays on the front"
    from arena.store import Store
    from arena.repo import reindex

    store = Store(tmp_path / "index.db")
    reindex(repo, store)
    assert store.submission("hf-fails")["score"] == by["hf-fails"]["receipt"]["score"]
    f = rerun.reverify_field(by["hf-unstab"]["rerun"], by["hf-unstab"]["rel"], None, [])
    assert f["status"] == "unstable" and f["replaced"] == 0


def test_a_shard_runs_as_many_workers_as_the_free_memory_holds(tmp_path, monkeypatch, capsys):
    repo = _repo(tmp_path)
    sizes = []
    real = rerun.cf.ThreadPoolExecutor
    monkeypatch.setattr(rerun.cf, "ThreadPoolExecutor", lambda n, *a, **k: sizes.append(n) or real(n, *a, **k))
    monkeypatch.setattr(rerun.verifier, "free_memory", lambda: 5 * rerun.verifier.GB)
    doc = rerun.plan(str(repo.path), shards=1, budget=6)
    rerun.run(str(repo.path), doc, 0, str(tmp_path / "out"), workers=4, budget_s=10 ** 6)
    assert sizes == [1] and "1 worker: 5.00 GiB free, 2.97 GiB per run" in capsys.readouterr().err


def test_a_rerun_gives_each_boundary_the_tracks_limit_and_starts_it_only_if_it_fits(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    limits, real = [], rerun.verifier.run

    def spy(board, boundaries, fidelity="official", timeout_s=None):
        limits.append((board.id, timeout_s))
        return real(board, boundaries, fidelity, timeout_s)

    monkeypatch.setattr(rerun.verifier, "run", spy)
    doc = rerun.plan(str(repo.path), shards=1, budget=6)
    stats = rerun.run(str(repo.path), doc, 0, str(tmp_path / "out"), workers=2, budget_s=10 ** 6)
    assert stats["done"] and {t for b, t in limits} == {BOARDS[b].timeout_s for b, _ in limits}
    limits.clear()
    # Not enough time left for a run to reach its limit: nothing starts, and it all stays pending.
    stats = rerun.run(str(repo.path), doc, 0, str(tmp_path / "out2"), workers=2, budget_s=3599)
    assert limits == [] and stats["done"] == 0 and stats["skipped"] == sum(len(u["indices"]) for u in doc["shards"][0])


def _entry(board: str, receipt: dict | None = None, objectives=None, sid: str = "hf-000000000001") -> dict:
    return {"meta": {"id": sid, "board": board, "source": "hf"}, "receipt": receipt or {}, "objectives": objectives,
            "payload": None}


def _ok(**result) -> dict:
    return {"status": "ok", "result": result}


# Records 578f100: Hugging Face's numbers and the pinned verifier's, for three entries the re-run called "differs".
S2_NOISE = ({"objective": 8.614461100823894, "feasibility": 0.009034419084082979, "score": 0.4307230550411947},
            {"objective": 8.614461100823894, "feasibility": 0.00903440869599259, "score": 0.4307230550411947,
             "feasible": True})  # hf-27ea14b46473, largest difference 1.0e-8
S2_REAL = ({"objective": 10.741344057450913, "feasibility": 2.040637263840793, "score": 0.0},
           {"objective": 10.741344057450913, "feasibility": 0.008589652236311095, "score": 0.5370672028725456,
            "feasible": True})  # hf-0e0ef5de641e: infeasible on Hugging Face, feasible here
S3_NOISE = ([[-17.192692968638532, 12.273345645895462, 0.006261232797627946, 0]],
            {"point": [-17.192692968638532, 12.273345645895462], "feasibility": 0.006261251452415121,
             "feasible": True})  # hf-36c12f8a7409 boundary 163, difference 1.9e-8


def test_a_rerun_is_classified_by_the_rule_reproduce_uses():
    """Exact, the same verdict within 1e-6, or differs: only a number beyond 1e-6 or a changed feasible, robust or
    record decision differs. The landed re-run files are read again, never rewritten."""
    s2, s3 = "s2-simple-to-build", "s3-mhd-stable"
    c = rerun.classify(_entry(s2, S2_NOISE[0]), 0, _ok(**S2_NOISE[1]))
    assert c["outcome"] == "match" and not c["exact"] and 1e-8 < c["diff"] < 1.1e-8, c
    c = rerun.classify(_entry(s2, S2_REAL[0]), 0, _ok(**S2_REAL[1]))
    assert c["outcome"] == "differs" and abs(c["diff"] - 2.032047611604482) < 1e-12, c
    c = rerun.classify(_entry(s3, objectives=S3_NOISE[0]), 0, _ok(**S3_NOISE[1]))
    assert c["outcome"] == "match" and not c["exact"], c
    same = rerun.classify(_entry(s2, S2_NOISE[0]), 0, _ok(**{**S2_NOISE[1], "feasibility": S2_NOISE[0]["feasibility"]}))
    assert same["outcome"] == "match" and same["exact"]
    at = {"objective": 8.0, "feasibility": BOARDS[s2].robust_margin, "score": 0.4}
    over = {**at, "feasibility": BOARDS[s2].robust_margin + 5e-9, "feasible": True}
    assert rerun.classify(_entry(s2, at), 0, _ok(**over))["outcome"] == "differs", "the robust badge changes"
    big = {**S2_NOISE[1], "objective": 8.614461100823894 * (1 + 2e-6)}
    assert rerun.classify(_entry(s2, S2_NOISE[0]), 0, _ok(**big))["outcome"] == "differs"


def test_numbers_within_the_tolerance_keep_the_recorded_decision(tmp_path):
    """Within the tolerance a re-run's numbers are the imported numbers: they replace nothing, so a record decision
    the noise would flip stays as imported."""
    repo = RecordsRepo(tmp_path / "records")
    b = BOARDS["s2-simple-to-build"]
    for k, sid in enumerate(("hf-first", "hf-tie")):  # the same score twice: the second ties, it is not a record
        repo.write_submission({"id": sid, "handle": "hf:someone", "source": "hf", "created": 1751000000.0 + k,
                               "finished": 1751000000.0 + k, "status": "accepted", "reason": "imported",
                               "visibility": "public", "score": 0.5, "objective": 10.0, "feasibility": 0.005,
                               "payload": [_boundary(41 + k)], "payload_hash": "hf:" + sid, "n_boundaries": 1}, b, [])
    by = {e["meta"]["id"]: e for e in repo.entries()}
    up = {"objective": 10.0 * (1 + 1e-9), "feasibility": 0.005, "score": 0.5 * (1 + 1e-9), "feasible": True}
    _rerun_file(by["hf-tie"], "a.json", [{"index": 0, **_ok(**up)}])
    from arena.repo import reindex
    from arena.store import Store

    store = Store(tmp_path / "i.db")
    reindex(repo, store)
    s = store.submission("hf-tie")["rerun"]
    assert store.submission("hf-tie")["record"] == 0, "a tie on the imported numbers stays a tie"
    assert s["differs"] == 0 and s["match"] == 1 and s["replaced"] == 0 and s["state"] == "match"


def test_a_set_whose_points_join_the_front_differently_only_beyond_the_tolerance_differs(tmp_path):
    """Which boundaries join the front is part of the verdict, as reproduce decides it: within the tolerance the
    imported points stand; beyond it our numbers replace them, and a different front is a difference."""
    repo = RecordsRepo(tmp_path / "records")
    b = BOARDS["s3-mhd-stable"]
    t = 1751000000.0
    # The front before: (-9, 6). The set: boundary 0 adds area; boundary 1 sits just behind (-9, 6) on Hugging Face's
    # numbers, and 1e-9 further out, in front of it, on ours.
    for k, (sid, objs) in enumerate((("hf-base", [[-9.0, 6.0, 0.0, 0]]),
                                     ("hf-set", [[-10.0, 7.0, 0.0, 0], [-9.0 * (1 - 1e-9), 6.0, 0.0, 1]]))):
        repo.write_submission({"id": sid, "handle": "hf:someone", "source": "hf", "created": t + k, "finished": t + k,
                               "status": "accepted", "reason": "imported", "visibility": "public", "score": 1.0,
                               "payload": [_boundary(60 + k + i, 0.003) for i in range(len(objs))],
                               "payload_hash": "hf:" + sid, "n_boundaries": len(objs)}, b, [], objectives=objs)
    by = {e["meta"]["id"]: e for e in repo.entries()}
    ours = [{"point": [-10.0, 7.0], "feasibility": 0.0, "feasible": True},
            {"point": [-9.0 * (1 + 1e-9), 6.0], "feasibility": 0.0, "feasible": True}]
    _rerun_file(by["hf-set"], "a.json", [{"index": i, **_ok(**r)} for i, r in enumerate(ours)])
    entries = repo.entries()
    replay(entries)
    e = next(x for x in entries if x["meta"]["id"] == "hf-set")
    assert e["derived"]["record"] == 1 and not e["derived"].get("record_changed"), e["derived"]
    assert e["rerun_overrides"] == {}, "1e-9 is within the tolerance: the imported numbers stand"
    ours[1]["point"] = [-9.0 * (1 + 1e-3), 6.0]
    _rerun_file(by["hf-set"], "b.json", [{"index": i, **_ok(**r)} for i, r in enumerate(ours)])
    entries = repo.entries()
    replay(entries)
    e = next(x for x in entries if x["meta"]["id"] == "hf-set")
    assert e["derived"]["record"] == 1 and e["derived"]["record_changed"], e["derived"]
