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
    from arena import pareto

    s3 = sorted((store.submission(i) for i in ids if store.submission(i)["board"] == "s3-mhd-stable"),
                key=lambda s: s["created"])
    seen = []
    for s in s3:  # the front each set was decided against: every earlier set's front points
        want = [list(p) for p in pareto.front(seen)]
        assert fresh.front_before(s["id"]) == want == store.front_before(s["id"]), s["id"]
        seen += [(p["x"], p["y"]) for p in fresh.front_points("s3-mhd-stable") if p["submission"] == s["id"]]
    assert fresh.front_before(ids[0]) is None, "single-boundary tracks have no front"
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


def test_reindex_skips_and_reports_a_record_it_cannot_read(tmp_path, capsys):
    """A link, a folder where a file belongs or broken JSON in one record leaves the rest of the site intact."""
    import json

    rp = repomod.RecordsRepo(tmp_path / "records")
    good = {"id": "S-00000000000a", "board": "s2-simple-to-build", "handle": "alice", "created": 1.0}
    bad = []
    for n, how in enumerate(("link", "folder", "code-folder", "json", "type", "nan")):
        sid = f"S-00000000010{n}"
        d = rp.path / "submissions" / "s2-simple-to-build" / "2026" / "11" / sid
        d.mkdir(parents=True)
        meta = d / "meta.json"
        if how == "folder":
            meta.mkdir()
        else:
            meta.write_text(json.dumps({**good, "id": sid}) if how != "json" else "{not json")
        if how == "link":
            (d / "trace.tsv").symlink_to("/etc/hostname")
        if how == "code-folder":
            (d / "code" / "sub").mkdir(parents=True)
        if how == "type":
            (d / "receipt.json").write_text(json.dumps({"status": "accepted", "score": "high"}))
        if how == "nan":  # the API could not answer for it (Starlette refuses NaN), and the site build stopped
            (d / "submission.json").write_text('{"r_cos": [[1.0]], "z_sin": [[0.0]], "n_field_periods": 3, '
                                               '"n_periodicity": NaN}')
        bad.append(str(d.relative_to(rp.path)))
    d = rp.path / "submissions" / "s2-simple-to-build" / "2026" / "11" / good["id"]
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps(good))
    (d / "receipt.json").write_text(json.dumps({"status": "accepted", "score": 0.5}))
    (d / "trace.tsv").write_text("step\tscore\n")
    store = Store(tmp_path / "index.db")
    out = repomod.reindex(rp, store)
    assert out["entries"] == 1 and store.submission(good["id"])["score"] == 0.5
    assert sorted(x["dir"] for x in out["skipped"]) == sorted(bad)
    reasons = {x["dir"].rsplit("/", 1)[1]: x["reason"] for x in out["skipped"]}
    assert "symbolic link" in reasons["S-000000000100"] and "not a plain file" in reasons["S-000000000100"]
    assert "submission.json" in reasons["S-000000000105"] and "holds NaN, which JSON does not allow" in reasons["S-000000000105"]
    err = capsys.readouterr().err
    assert all(f"skipped {b}" in err for b in bad), err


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


def _feasible_s2() -> dict:
    """Feasible under the fake verifier: a small z_sin keeps its QI residual below the S2 limit."""
    rc, zs = [[0.0] * 9 for _ in range(5)], [[0.0] * 9 for _ in range(5)]
    rc[0][4], rc[1][4], zs[1][4] = 1.0, 0.15, 0.05
    return {"r_cos": rc, "z_sin": zs, "n_field_periods": 3, "is_stellarator_symmetric": True}


def _land_feasible(tmp_path):
    from tests import test_github_verify as tgv

    repo, base, head, rels = tgv.make_pr_dirs(tmp_path, [("s2-simple-to-build", "S-0000000000a5", _feasible_s2())])
    return repo, tgv.gv.land(str(repo.path), 7, head, str(tgv._receipts(tmp_path, repo, head, rels[0])), "alice", 4242)


def test_land_replay_and_rerun_use_the_one_record_rule_in_the_engine(tmp_path, monkeypatch):
    """Swap the engine's rule for a stricter one: land, the replay and the re-run's plan all follow it."""
    from arena import engine, rerun

    repo, landed = _land_feasible(tmp_path / "real")
    assert landed[0]["score"] > 0 and landed[0]["record"] == 1, "a record under the real rule"
    real_single, real_multi = engine.single_record, engine.multi_record
    monkeypatch.setattr(engine, "single_record", lambda s, standing, feasible=True: real_single(s, standing + 10.0, feasible))
    monkeypatch.setattr(engine, "multi_record", lambda gain: real_multi(gain - 1e6))
    S2, S3 = "s2-simple-to-build", "s3-mhd-stable"
    entries = [{"meta": {"board": S2}, "receipt": {"status": "accepted", "score": 0.4}, "objectives": None},
               {"meta": {"board": S3}, "receipt": {"status": "accepted"}, "objectives": [[-5.0, 10.0, 0.0, 0]]}]
    repomod.replay(entries)
    assert [e["derived"]["record"] for e in entries] == [0, 0]
    repo, landed = _land_feasible(tmp_path / "strict")
    assert landed[0]["score"] > 0 and landed[0]["record"] == 0 and landed[0]["credit"] == 0.0
    assert "new record" not in repo.git("log", "-1", "--format=%s")
    assert rerun.plan(str(repo.path), audit=True)["planned"] == 0, "the audit re-runs records by the same rule"
    monkeypatch.setattr(engine, "single_record", real_single)
    assert rerun.plan(str(repo.path), audit=True)["planned"] == 1


def test_an_exact_tie_stays_with_the_entry_that_landed_first():
    S2 = "s2-simple-to-build"
    entries = [{"meta": {"board": S2, "created": t}, "receipt": {"status": "accepted", "score": s}, "objectives": None}
               for t, s in ((1.0, 0.5), (2.0, 0.5), (3.0, 0.5 + 5e-13), (4.0, 0.6))]
    repomod.replay(entries)
    assert [e["derived"]["record"] for e in entries] == [1, 0, 0, 1]
    assert abs(entries[3]["derived"]["credit"] - 0.1) < 1e-12


def test_the_site_build_leaves_out_a_record_it_cannot_serve_and_says_so(tmp_path):
    """One record the API cannot answer for must not stop the site. Its page and file are left out, links to it do
    not fail the build, and the build names it."""
    import json
    import subprocess
    import sys
    from pathlib import Path

    rp = repomod.RecordsRepo(tmp_path / "records")
    b = BOARDS["s2-simple-to-build"]
    for k, sid in enumerate(("S-00000000000a", "S-00000000000b", "S-00000000000c")):
        rp.write_submission({"id": sid, "handle": "alice", "source": "arena", "agent": "a", "model": "m",
                             "created": 1795000000.0 + k, "finished": 1795000000.0 + k, "status": "accepted",
                             "score": 0.1 + k / 10, "visibility": "public", "reason": "verified",
                             "parent": "S-0000000000ff" if k == 2 else None,
                             "payload": [_boundary(0.001, k + 1)], "payload_hash": sid, "n_boundaries": 1}, b, [])
    root = Path(__file__).resolve().parent.parent
    wrapper = tmp_path / "build.py"
    wrapper.write_text(f"""import sys
sys.path[:0] = [{str(root)!r}, {str(root / "scripts")!r}]
from arena import rerun
real = rerun.read_provenance
def broken(folder):
    if "S-00000000000b" in str(folder):
        raise RuntimeError("an error nobody expected")
    return real(folder)
rerun.read_provenance = broken
from arena.store import Store
real_sub = Store.submission
Store.submission = lambda self, sid: real_sub(self, sid) or (
    {{"id": sid, "source": "hf", "visibility": "public"}} if sid == "S-0000000000ff" else None)
sys.argv = ["build_static.py", "--records", {str(rp.path)!r}, "--out", {str(tmp_path / "site")!r},
            "--base", "http://127.0.0.1", "--cname", ""]
import build_static
build_static.main()
""")
    p = subprocess.run([sys.executable, str(wrapper)], capture_output=True, text=True, cwd=tmp_path,
                       env={**os.environ, "GITHUB_TOKEN": "", "GH_TOKEN": "", "ARENA_GITHUB_API": "http://127.0.0.1:9"})
    assert p.returncode == 0, p.stderr[-3000:]
    site = tmp_path / "site"
    assert (site / "s" / "S-00000000000a" / "index.html").exists()
    assert not (site / "s" / "S-00000000000b").exists()
    assert not (site / "api" / "submissions" / "S-00000000000b.json").exists()
    assert "left out S-00000000000b: an error nobody expected" in p.stderr, p.stderr[-2000:]
    assert "left out S-00000000000c: it links to S-0000000000ff, which this site does not publish" in p.stderr
    assert not (site / "s" / "S-00000000000c").exists() and not (site / "api" / "submissions" / "S-00000000000c.json").exists()
    built = json.loads((site / "build.json").read_text())
    assert [x["id"] for x in built["left_out"]] == ["S-00000000000b", "S-00000000000c"]
    assert built["served"] == ["S-00000000000a"]


def test_a_build_that_would_lose_a_served_record_or_many_records_does_not_deploy(tmp_path):
    import json
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import build_static as bs

    live = tmp_path / "live.json"
    live.write_text(json.dumps({"served": ["S-00000000000a", "S-00000000000b"]}))
    one = {"S-00000000000c": "new and broken"}
    assert bs.too_many_left_out(one, str(live)) == "" and bs.too_many_left_out(one, None) == ""
    from arena import github_verify as gv

    one_pull_request = {f"S-0000000001{k:02d}": "x" for k in range(gv.MAX_SUBMISSIONS)}
    assert bs.too_many_left_out(one_pull_request, str(live)) == "", "one pull request never stops the deploys"
    assert bs.MAX_LEFT_OUT >= 2 * gv.MAX_SUBMISSIONS
    assert "the live site serves S-00000000000b" in bs.too_many_left_out({"S-00000000000b": "x"}, str(live))
    many = {f"S-0000000000{k:02d}": "x" for k in range(bs.MAX_LEFT_OUT + 1)}
    assert f"more than {bs.MAX_LEFT_OUT}" in bs.too_many_left_out(many, None)
    live.write_text(json.dumps({"served": ["S-00000000000a"], "left_out": [{"id": k, "why": "x"} for k in many]}))
    assert bs.too_many_left_out({**many, **one}, str(live)) == "", "records the live site already leaves out do not add up"
    live.write_text("{}")
    assert bs.too_many_left_out(one, str(live)) == ""


def test_the_api_serves_the_front_each_set_was_added_to(tmp_path, monkeypatch):
    import importlib

    from fastapi.testclient import TestClient

    from arena import verifier

    rp = repomod.RecordsRepo(tmp_path / "records")
    b = BOARDS["s3-mhd-stable"]
    for k, sid in enumerate(("S-0000000000a1", "S-0000000000a2")):
        payload = [_boundary(0.0007 * (k + 1), 50 + k)]
        res = verifier.run(b, payload).results
        rp.write_submission({"id": sid, "handle": "alice", "source": "arena", "agent": "a", "model": "m",
                             "created": 1795000000.0 + k, "finished": 1795000000.0 + k, "status": "accepted",
                             "score": 1.0, "visibility": "public", "reason": "verified", "results": res,
                             "payload": payload, "payload_hash": sid, "n_boundaries": 1}, b, [])
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "api.db"))
    monkeypatch.setenv("ARENA_REPO", str(rp.path))
    monkeypatch.setenv("ARENA_NO_WORKERS", "1")
    import arena.server as srv

    importlib.reload(srv)
    with TestClient(srv.app) as c:
        first, second = (c.get(f"/api/front-before/{s}").json() for s in ("S-0000000000a1", "S-0000000000a2"))
        assert first["points"] == [] and first["hypervolume"] == 0.0
        own = [[p["x"], p["y"]] for p in srv.store.front_points(b.id) if p["submission"] == "S-0000000000a1"]
        assert second["points"] == own and own
        assert c.get("/api/front-before/S-0000000000zz").status_code == 404
        # Not below /api/submissions/<id>: on a static server that path would be a folder, not the file <id>.json.
        assert c.get("/api/submissions/S-0000000000a2/front-before").status_code == 404
