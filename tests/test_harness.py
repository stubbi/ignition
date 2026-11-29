"""The agent command line: reproduce compares a verdict field by field, frontier gives the seeds asked for."""

import copy
import json
import os

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

import pytest  # noqa: E402

from arena import verifier  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.engine import _results_hash  # noqa: E402
from harness import cs  # noqa: E402

S2, S3 = BOARDS["s2-simple-to-build"], BOARDS["s3-mhd-stable"]

# S-d4bb65522d70 (records pull request #4): the receipt from the GitHub runner, and the same request run on a
# 2-vCPU Xeon with the same pinned constellaration, vmecpp, numpy, scipy and booz_xform. Score, objective and
# feasible are identical; the QI residual differs by 9.4e-8 relative, and with it its constraint and feasibility.
RECEIPT = {"metrics": {"aspect_ratio": 9.998319999999996, "aspect_ratio_over_edge_rotational_transform": 10.770448354509083,
                       "max_elongation": 4.420934510374591,
                       "axis_rotational_transform_over_n_field_periods": 0.44171807047933226,
                       "edge_rotational_transform_over_n_field_periods": 0.4641552362030577,
                       "axis_magnetic_mirror_ratio": 0.17245934570339527, "edge_magnetic_mirror_ratio": 0.20097182332081326,
                       "average_triangularity": 0.057562914296733714, "vacuum_well": -0.03695399196582765,
                       "minimum_normalized_magnetic_gradient_scale_length": 6.606214137520437,
                       "qi": 0.00010881059315168085, "flux_compression_in_regions_of_bad_curvature": 1.0252875578045846},
           "violations": [-0.00016800000000039006, -0.8566209448122308, 0.009167794436525378, 0.004859116604066238,
                          -0.11581309792508172],
           "feasibility": 0.009167794436525378, "feasible": True, "objective": 6.606214137520437,
           "score": 0.3303107068760219, "point": None}
HERE = copy.deepcopy(RECEIPT)
HERE["metrics"].update(max_elongation=4.4209345103745905, qi=0.00010881058293251135)
HERE["violations"][2] = HERE["feasibility"] = 0.009167784239611176
HERE["violations"][4] = -0.1158130979250819


def test_float_noise_keeps_the_verdict_and_names_every_number_that_moved():
    code, lines = cs.compare_results([RECEIPT], [HERE], S2)
    assert code == cs.NOISE
    text = "\n".join(lines)
    for field in ("metrics.qi", "metrics.max_elongation", "violations[2] log10 QI residual", "violations[4]",
                  "feasibility"):
        assert field in text, (field, text)
    assert "relative difference 9.4e-8" in text and "difference 1.0e-8" in text
    assert len(lines) == 5 and not any(x.startswith(("score", "objective")) for x in lines)


S1 = BOARDS["s1-geometrical"]


def _moved(r, metric, factor, score):
    out = copy.deepcopy(r)
    out["metrics"][metric] *= factor
    out["objective"] = out["metrics"][metric]
    out["score"] = score(out["objective"])
    return out


def test_noise_in_the_objective_moves_the_score_and_keeps_the_verdict():
    """The score is a function of the objective, so its bits move with float noise in the objective."""
    s2 = _moved(RECEIPT, "minimum_normalized_magnetic_gradient_scale_length", 1 + 1e-13, lambda x: x / 20)
    assert s2["score"] != RECEIPT["score"]
    code, lines = cs.compare_results([RECEIPT], [s2], S2, {"record": 0, "prev_record": 0.6955790210928834})
    assert code == cs.NOISE and any(x.startswith("score:") and "relative difference" in x for x in lines), lines
    s1 = _moved(RECEIPT, "max_elongation", 1.0, lambda x: 1 - (x - 1) / 9)
    one_ulp = _moved(s1, "max_elongation", 1 + 2 ** -52, lambda x: 1 - (x - 1) / 9)
    assert one_ulp["score"] != s1["score"]
    assert cs.compare_results([s1], [one_ulp], S1, {"record": 0, "prev_record": 0.98})[0] == cs.NOISE


def test_the_robust_badge_must_match_like_the_feasible_decision():
    """A result is robust when its largest normalised violation is at most 8e-3; that badge is part of the verdict."""
    at = copy.deepcopy(RECEIPT)
    at["violations"][2] = at["feasibility"] = S2.robust_margin
    over = copy.deepcopy(at)
    over["violations"][2] = over["feasibility"] = S2.robust_margin + 5e-9
    code, lines = cs.compare_results([at], [over], S2)
    assert code == cs.MISMATCH and any(x.startswith("robust:") for x in lines), lines
    assert cs.compare_results([over], [copy.deepcopy(over)], S2)[0] == cs.SAME


def test_a_large_violation_may_carry_relative_noise():
    far = {**copy.deepcopy(RECEIPT), "feasible": False, "score": 0.0, "feasibility": 250.0}
    far["violations"][0] = 250.0
    here = copy.deepcopy(far)
    here["violations"][0] = here["feasibility"] = 250.0 * (1 + 1e-8)
    assert cs.compare_results([far], [here], S2)[0] == cs.NOISE


def test_within_the_tolerance_the_recorded_decision_stands():
    """A number within the tolerance of the recorded one is the same number, so the recorded record decision stands;
    noise can never remove a record or make one."""
    prev = RECEIPT["score"] * (1 + 1e-9)
    here = copy.deepcopy(RECEIPT)
    here["score"] = RECEIPT["score"] * (1 + 2e-9)
    code, lines = cs.compare_results([RECEIPT], [here], S2, {"record": 0, "prev_record": prev, "credit": 0.0})
    assert code == cs.NOISE and not any(x.startswith("record:") for x in lines), lines
    s1 = {"score": 0.9807808821691355, "objective": 1.172972060477833, "feasibility": 0.0, "feasible": True}
    lower = {**s1, "score": s1["score"] * (1 - 9.8e-7)}  # the S1 record hf-ace439211aa4, 9.8e-7 lower
    code, lines = cs.compare_results([s1], [lower], BOARDS["s1-geometrical"],
                                     {"record": 1, "prev_record": 0.9807789447834118, "credit": 1.94e-6})
    assert code == cs.NOISE, lines


def test_a_copy_re_run_bit_for_bit_matches():
    code, lines = cs.compare_results([RECEIPT], [copy.deepcopy(RECEIPT)], S2,
                                     {"record": 0, "prev_record": 0.1, "credit": 0.0}, copies=True)
    assert code == cs.SAME, lines


def test_beyond_the_tolerance_the_decision_is_taken_again_by_the_engine_rule():
    here = copy.deepcopy(RECEIPT)
    here["score"] = RECEIPT["score"] * 1.01
    sub = {"record": 0, "prev_record": RECEIPT["score"] * 1.005, "credit": 0.0}
    code, lines = cs.compare_results([RECEIPT], [here], S2, sub)
    assert code == cs.MISMATCH and any(x.startswith("record: not a record in the receipt, a record here") for x in lines)
    code, lines = cs.compare_results([RECEIPT], [here], S2, sub, copies=True)
    assert code == cs.MISMATCH and not any(x.startswith("record:") for x in lines), "a copy is no record either way"


def _s3(x, y, feasible=True):
    return {**copy.deepcopy(RECEIPT), "score": None, "objective": None, "point": [x, y], "feasible": feasible}


FRONT = [[-9.5, 6.2], [-8.6, 5.4], [-7.0, 5.0]]  # the community front the set was added to


def test_s3_decides_the_record_against_the_front_the_set_was_added_to():
    behind = [_s3(-9.0, 6.3), _s3(-8.0, 5.6), _s3(-3.0, 9.0, False)]
    for f in (1 + 1e-10, 1 + 1e-7):  # outward, but still behind the front: no record, as recorded
        here = [_s3(-9.0 * f, 6.3), _s3(-8.0, 5.6 / f), _s3(-3.0, 9.0, False)]
        code, lines = cs.compare_results(behind, here, S3, {"record": 0, "credit": 0.0}, front=FRONT)
        assert code == cs.NOISE, (f, lines)
    edge = [_s3(-8.6 * (1 - 1e-9), 5.4 * (1 + 1e-9))]  # just behind the front point (-8.6, 5.4)
    past = [_s3(-8.6 * (1 + 1e-9), 5.4)]  # 1e-9 further out: within the tolerance, the same point
    code, lines = cs.compare_results(edge, past, S3, {"record": 0, "credit": 0.0}, front=FRONT)
    assert code == cs.NOISE and not any(x.startswith(("record:", "front:")) for x in lines), lines
    far = [_s3(-8.6 * 1.01, 5.4)]  # beyond the tolerance it adds area that a re-run keeps: a record here
    code, lines = cs.compare_results(edge, far, S3, {"record": 0, "credit": 0.0}, front=FRONT)
    assert code == cs.MISMATCH and any(x.startswith("record:") for x in lines), lines
    code, lines = cs.compare_results(edge, far, S3, {"record": 0, "credit": 0.0}, front=FRONT, copies={0})
    assert code == cs.MISMATCH and not any(x.startswith("record:") for x in lines), "a copy adds nothing"


def test_an_unconfirmed_s3_set_re_run_bit_for_bit_matches():
    tiny = [_s3(-8.6 * (1 + 1e-9), 5.4)]  # adds about 1e-8 of area, which the tolerance takes away: no record
    code, lines = cs.compare_results(tiny, copy.deepcopy(tiny), S3, {"record": 0, "credit": 0.0}, front=FRONT)
    assert code == cs.SAME, lines


def test_reproduce_needs_the_front_to_decide_an_s3_record(monkeypatch, capsys):
    rec = [_s3(-9.0, 6.3)]
    sub = {"id": "S-0123456789ab", "board": S3.id, "source": "github", "status": "accepted", "results": rec,
           "receipt": {"results_sha256": "other"}, "record": 0, "credit": 0.0}
    monkeypatch.setattr(cs, "_front_before", lambda c, sid: None)
    code, out = _run_as(monkeypatch, capsys, sub, {"ok": True, "results": [_s3(-9.0 * (1 + 1e-10), 6.3)]}, raw=[BOUNDARY])
    assert code == 1 and "front" in out, out
    monkeypatch.setattr(cs, "_front_before", lambda c, sid: FRONT)
    code, out = _run_as(monkeypatch, capsys, sub, {"ok": True, "results": [_s3(-9.0 * (1 + 1e-10), 6.3)]}, raw=[BOUNDARY])
    assert code == cs.NOISE and "EXPLOIT" not in out, out


@pytest.mark.parametrize("change,field", [
    (lambda r: r.update(score=0.3303107068760219 * (1 + 3e-6)), "score"),
    (lambda r: r.update(feasible=False), "feasible"),
    (lambda r: r["metrics"].update(qi=0.00010881059315168085 * (1 + 3e-6)), "metrics.qi"),
    (lambda r: r["violations"].__setitem__(1, -0.8566209448122308 + 2e-6), "violations[1]"),
    (lambda r: r["metrics"].pop("vacuum_well"), "metrics.vacuum_well"),
])
def test_a_verdict_field_or_a_number_beyond_the_tolerance_is_a_mismatch(change, field):
    here = copy.deepcopy(HERE)
    change(here)
    code, lines = cs.compare_results([RECEIPT], [here], S2)
    assert code == cs.MISMATCH
    assert any(x.startswith(field) and ("exactly" in x or "above" in x or "missing" in x) for x in lines), lines


def test_s3_compares_each_boundary_on_its_own():
    a = {**copy.deepcopy(RECEIPT), "score": None, "objective": None, "point": [-6.606214137520437, 9.998319999999996]}
    b = copy.deepcopy(a)
    b["point"][0] *= 1 + 1e-4
    code, lines = cs.compare_results([a, a], [a, b], S3)
    assert code == cs.MISMATCH and lines == [lines[0]] and lines[0].startswith("boundary 2: point[0]")
    assert cs.compare_results([a], [a, a], S3)[0] == cs.MISMATCH


class _Response:
    def __init__(self, doc, path="/api/x"):
        self.doc = doc
        self.request = type("Request", (), {"url": type("URL", (), {"path": path})()})()

    def raise_for_status(self):
        return self

    def json(self):
        return self.doc


class _Site:
    """Answers every read with one document, as the static site's JSON files do."""

    def __init__(self, doc):
        self.doc = doc

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url, params=None):
        return _Response(self.doc)


BOUNDARY = {"r_cos": [[0.0, 0.0, 1.0, 0.05, 0.0], [0.0, 0.02, 0.15, 0.01, 0.0]],
            "z_sin": [[0.0, 0.0, 0.0, -0.05, 0.0], [0.0, 0.01, 0.15, 0.01, 0.0]], "n_field_periods": 3,
            "is_stellarator_symmetric": True}


def _verified(raw_payload):
    """What the verifier records: the pinned worker on the canonical payload."""
    return verifier.run(S2, verifier.canonical_payload(raw_payload, S2)).results


def _reproduce(monkeypatch, capsys, results, raw=BOUNDARY):
    sub = {"id": "S-0123456789ab", "board": S2.id, "status": "accepted", "results": results,
           "receipt": {"results_sha256": _results_hash(results)}}
    monkeypatch.setattr(cs, "_client", lambda: _Site(sub))
    monkeypatch.setattr(cs, "_payload", lambda c, sid: raw)
    code = cs.reproduce(sub["id"])
    return code, capsys.readouterr().out


def test_reproduce_has_three_outcomes_and_only_a_mismatch_asks_for_an_exploit_note(monkeypatch, capsys):
    exact = _verified(BOUNDARY)
    code, out = _reproduce(monkeypatch, capsys, exact)
    assert code == cs.SAME == 0 and "MATCH: the verdict reproduces bit for bit" in out and "EXPLOIT" not in out
    noisy = copy.deepcopy(exact)
    noisy[0]["metrics"]["qi"] *= 1 + 1e-8
    code, out = _reproduce(monkeypatch, capsys, noisy)
    assert code == cs.NOISE == 3 and "SAME VERDICT" in out and "metrics.qi" in out
    assert "not an exploit" in out and "EXPLOIT:" not in out
    assert out.index("results_sha256") < out.index("SAME VERDICT"), "the hash comparison comes first"
    wrong = copy.deepcopy(exact)
    wrong[0]["score"] = 0.5
    code, out = _reproduce(monkeypatch, capsys, wrong)
    assert code == cs.MISMATCH == 2 and "MISMATCH" in out and "score" in out and "EXPLOIT:" in out


class _StaticSite(_Site):
    """The static site: a fixed file of five seeds, whatever k the request asks for."""

    def __init__(self, n=5):
        super().__init__({"board": S2.id, "seeds": [{"submission": f"S-00000000000{i}", "handle": "a", "score": 0.5 - i / 10,
                                                      "boundary": BOUNDARY} for i in range(n)]})

    def get(self, url, params=None):
        return _Response(self.doc, url.split("?")[0] + ".json")


@pytest.mark.parametrize("k,n", [(3, 3), (1, 1), (5, 5), (8, 5)])
def test_frontier_gives_at_most_k_seeds_whatever_the_site_returns(monkeypatch, capsys, tmp_path, k, n):
    monkeypatch.setattr(cs, "_client", lambda: _StaticSite())
    cs.main(["frontier", "--board", S2.id, "-k", str(k), "--out", str(tmp_path)])
    out = capsys.readouterr()
    assert len(json.loads(out.out)) == n and len(list(tmp_path.glob("*.json"))) == n
    assert ("fewer than the" in out.err) == (k > n), out.err
    if k > n:
        assert "python -m harness.cs get" in out.err, "the note says how to reach the other results"


@pytest.mark.parametrize("k", ["0", "-1", "51", "60", "x"])
def test_frontier_takes_k_from_1_to_50_as_the_server_does(monkeypatch, capsys, k):
    monkeypatch.setattr(cs, "_client", lambda: _StaticSite())
    with pytest.raises(SystemExit) as e:
        cs.main(["frontier", "--board", S2.id, "-k", k])
    assert e.value.code == 1 and "a whole number from 1 to 50" in capsys.readouterr().err


def test_get_seeds_takes_k_from_1_to_50_on_the_static_site_too():
    import asyncio

    import httpx
    from mcp.server.mcpserver.exceptions import ToolError

    from arena import mcp_server

    seeds = {"seeds": [{"submission": f"S-00000000000{i}", "boundary": BOUNDARY} for i in range(5)]}

    def handler(req: httpx.Request) -> httpx.Response:
        ok = req.url.path == f"/api/board/{S2.id}/frontier.json"
        return httpx.Response(200, json=seeds) if ok else httpx.Response(404, text="no")

    api = mcp_server.Api("https://static.example", httpx.AsyncClient(base_url="https://static.example",
                                                                       transport=httpx.MockTransport(handler)))
    mcp = mcp_server.build(api)

    async def go():
        got = await mcp.call_tool("get_seeds", {"track": S2.id, "k": 3})
        for k in (0, 51):
            with pytest.raises(ToolError, match="from 1 to 50"):
                await mcp.call_tool("get_seeds", {"track": S2.id, "k": k})
        return got

    assert len(asyncio.run(go()).structured_content["result"]) == 3


def test_the_frontier_endpoint_honours_k(tmp_path, monkeypatch):
    import importlib

    from fastapi.testclient import TestClient

    monkeypatch.setenv("ARENA_DB", str(tmp_path / "frontier.db"))
    monkeypatch.setenv("ARENA_REPO", str(tmp_path / "records"))
    monkeypatch.setenv("ARENA_NO_WORKERS", "1")
    import arena.server as srv

    importlib.reload(srv)
    with TestClient(srv.app) as c:
        for i in range(7):
            b = copy.deepcopy(BOUNDARY)
            b["r_cos"][1][3] = 0.01 + i / 1000
            srv.store.insert_submission(id=f"S-00000000010{i}", board=S2.id, handle="a", created=float(i),
                                        status="accepted", score=0.1 + i / 100, payload=json.dumps([b]),
                                        payload_hash=f"h{i}", n_boundaries=1, visibility="public")
        for k, n in ((3, 3), (1, 1), (7, 7), (50, 7)):
            seeds = c.get(f"/api/board/{S2.id}/frontier", params={"k": k}).json()["seeds"]
            assert len(seeds) == n and seeds[0]["score"] == 0.16, (k, seeds)
        for k in (0, -1, 51):
            assert c.get(f"/api/board/{S2.id}/frontier", params={"k": k}).status_code == 422, k
        assert c.get("/api/board/s3-mhd-stable/frontier", params={"k": 0}).status_code == 422


def test_reproduce_runs_the_canonical_payload_when_submission_json_was_kept_as_sent(monkeypatch, capsys):
    raw = {"r_cos": [[0, 0, 1, 0.05, 0], [0, 0.02, 0.15, 0.01, 0]], "z_sin": [[0, 0, 0, -0.05, 0], [0, 0.01, 0.15, 0.01, 0]],
           "n_field_periods": 3}
    code, out = _reproduce(monkeypatch, capsys, _verified(raw), raw=raw)
    assert code == cs.SAME, out


def test_reproduce_still_runs_imported_history_beyond_the_submission_limits(monkeypatch, capsys):
    many = [copy.deepcopy(BOUNDARY) for _ in range(S3.max_boundaries + 1)]
    for i, b in enumerate(many):
        b["r_cos"][1][2] = 0.15 + i / 1000
    local = verifier.run(S3, many).results
    objectives = [[*r["point"], r["feasibility"], i] for i, r in enumerate(local)] + [[-1.0, 19.0, 0.5, -1]]
    sub = {"id": "hf-0123456789ab", "board": S3.id, "source": "hf", "status": "accepted", "score": None,
           "results": None, "receipt": None, "record": 0, "credit": 0.0}
    monkeypatch.setattr(cs, "_client", lambda: _Site(sub))
    monkeypatch.setattr(cs, "_payload", lambda c, sid: many)
    monkeypatch.setattr(cs, "_record_file", lambda c, s, name: objectives if name == "objectives.json" else None)
    monkeypatch.setattr(cs, "_front_before", lambda c, sid: [[-100.0, 0.1]])  # a front that dominates the set
    assert cs.reproduce(sub["id"]) == cs.SAME
    out = capsys.readouterr().out
    assert f"{len(many)} boundaries" in out and "Hugging Face" in out


def _run_as(monkeypatch, capsys, sub, worker, raw=BOUNDARY):
    """reproduce against a record, with the local worker answering `worker`."""
    import subprocess

    monkeypatch.setattr(cs, "_client", lambda: _Site(sub))
    monkeypatch.setattr(cs, "_payload", lambda c, sid: raw)
    monkeypatch.setattr(cs, "_record_file", lambda c, s, name: None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(worker) + "\n", ""))
    code = cs.reproduce(sub["id"])
    return code, capsys.readouterr().out


REJECTED = {"id": "S-0123456789ab", "board": S2.id, "source": "github", "status": "rejected",
            "reason": "forward model failed: RuntimeError: VMEC++ did not converge", "receipt": None, "results": None}
FAILED_HERE = {"ok": False, "error": "RuntimeError: VMEC++ did not converge"}


def test_a_rejection_that_passes_here_is_a_mismatch(monkeypatch, capsys):
    code, out = _run_as(monkeypatch, capsys, REJECTED, {"ok": True, "results": _verified(BOUNDARY)})
    assert code == cs.MISMATCH and "rejected" in out and "EXPLOIT:" in out, out
    assert "imported" not in out


def test_a_rejection_that_fails_here_too_reproduces(monkeypatch, capsys):
    code, out = _run_as(monkeypatch, capsys, REJECTED, FAILED_HERE)
    assert code == cs.SAME and "EXPLOIT" not in out, out
    code, out = _run_as(monkeypatch, capsys, {**REJECTED, "reason": "boundary 2: " + REJECTED["reason"]},
                        {"ok": False, "error": "RuntimeError: another message"})
    assert code == cs.NOISE and "EXPLOIT" not in out, out


def test_an_accepted_verdict_that_fails_here_is_a_mismatch(monkeypatch, capsys):
    results = _verified(BOUNDARY)
    sub = {"id": "S-0123456789ab", "board": S2.id, "source": "github", "status": "accepted", "results": results,
           "receipt": {"results_sha256": _results_hash(results)}, "record": 0, "prev_record": 0.9}
    code, out = _run_as(monkeypatch, capsys, sub, FAILED_HERE)
    assert code == cs.MISMATCH and "EXPLOIT:" in out, out
    code, out = _run_as(monkeypatch, capsys, sub, {"ok": False, "error": "ModuleNotFoundError: No module named 'vmecpp'"})
    assert code == 1 and "pip install -r requirements.txt" in out, out


@pytest.mark.parametrize("factor,code", [(1, cs.SAME), (1 + 1e-9, cs.NOISE), (1.01, cs.MISMATCH)])
def test_imported_history_compares_the_numbers_the_leaderboard_kept(monkeypatch, capsys, factor, code):
    r = _verified(BOUNDARY)[0]
    sub = {"id": "hf-0123456789ab", "board": S2.id, "source": "hf", "status": "accepted", "receipt": None,
           "results": None, "score": r["score"], "objective": r["objective"] * factor,
           "feasibility": r["feasibility"], "record": 0, "prev_record": 0.9}
    got, out = _run_as(monkeypatch, capsys, sub, {"ok": True, "results": [r]})
    assert got == code, out
    assert "Hugging Face" in out and "EXPLOIT" not in out


@pytest.mark.parametrize("argv", [["reproduce"], ["reproduce", "a", "b"], ["show"]])
def test_a_usage_error_exits_1_never_the_mismatch_code(argv, capsys):
    with pytest.raises(SystemExit) as e:
        cs.main(argv)
    assert e.value.code == 1 and "usage:" in capsys.readouterr().err


def test_every_command_the_site_shows_is_one_the_command_line_has(capsys):
    import re
    from pathlib import Path

    with pytest.raises(SystemExit):
        cs.main(["--help"])
    known = set(re.search(r"\{([a-z,]+)\}", capsys.readouterr().out).group(1).split(","))
    html = (Path(cs.__file__).resolve().parent.parent / "web" / "index.html").read_text()
    shown = set(re.findall(r"harness\.cs (\w+)", html))
    assert "reproduce" in shown and shown <= known, shown - known
    assert not re.search(r"(?<![.\w])cs (reproduce|submit|eval)\b", html), "a command is shown without python -m harness."


def _submit_file(monkeypatch, capsys, tmp_path, body: str):
    sent = []
    monkeypatch.setattr(cs, "submit_github", lambda payload, *a, **k: sent.append(payload) or "https://x/pull/1")
    (tmp_path / "cand.json").write_text(body)
    (tmp_path / "METHOD.md").write_text("# Damped one harmonic\n")
    try:
        cs.main(["submit", str(tmp_path / "cand.json"), "--board", S2.id, "--method", str(tmp_path / "METHOD.md"),
                 "--no-check", "--via", "github"])
        code = 0
    except SystemExit as e:
        code = e.code
    return code, sent, capsys.readouterr()


def test_submit_sends_the_canonical_payload_the_gate_will_read(monkeypatch, capsys, tmp_path):
    hand = {"r_cos": [[0, 0, 1, 0.05, 0], [0, 0.02, 0.15, 0.01, 0]], "z_sin": [[0, 0, 0, -0.05, 0], [0, 0.01, 0.15, 0.01, 0]],
            "n_field_periods": 3}
    code, sent, _ = _submit_file(monkeypatch, capsys, tmp_path, json.dumps(hand))
    assert code == 0 and sent == [verifier.canonical_payload(hand, S2)[0]]
    assert isinstance(sent[0]["r_cos"][0][2], float) and sent[0]["is_stellarator_symmetric"] is True


@pytest.mark.parametrize("body,why", [
    (json.dumps([BOUNDARY]), "remove the outer [ and ]"),
    (json.dumps(json.dumps(BOUNDARY)), "remove the outer quotes"),
    (json.dumps(BOUNDARY)[:-1] + ', "n_periodicity": NaN}', "holds NaN"),
])
def test_submit_refuses_before_the_pull_request_what_the_gate_would_refuse(monkeypatch, capsys, tmp_path, body, why):
    code, sent, out = _submit_file(monkeypatch, capsys, tmp_path, body)
    assert code == 1 and not sent and why in out.err, out.err


def test_the_desk_takes_the_shapes_the_gate_takes_and_finds_copies_the_same_way(tmp_path, monkeypatch):
    import importlib

    from fastapi.testclient import TestClient

    monkeypatch.setenv("ARENA_DB", str(tmp_path / "desk.db"))
    monkeypatch.setenv("ARENA_REPO", str(tmp_path / "records"))
    monkeypatch.setenv("ARENA_NO_WORKERS", "1")
    import arena.server as srv

    importlib.reload(srv)
    who = {"board": S2.id, "handle": "alice", "agent": "a", "model": "m"}
    with TestClient(srv.app) as c:
        for payload, why in (([BOUNDARY], "remove the outer [ and ]"), (json.dumps(BOUNDARY), "remove the outer quotes")):
            r = c.post("/api/submit", json={**who, "payload": payload})
            assert r.status_code == 422 and why in r.json()["detail"], r.text
        assert c.post("/api/submit", json={**who, "payload": BOUNDARY}).status_code == 200
        r = c.post("/api/submit", json={**who, "payload": {**BOUNDARY, "n_periodicity": 1}})
        assert r.status_code == 409 and r.json()["status"] == "duplicate", r.text


def test_a_local_run_stopped_for_time_has_no_verdict(monkeypatch, capsys):
    results = _verified(BOUNDARY)
    sub = {"id": "S-0123456789ab", "board": S2.id, "source": "github", "status": "accepted", "results": results,
           "receipt": {"results_sha256": _results_hash(results)}, "record": 0, "prev_record": 0.9}
    monkeypatch.setattr(cs, "_client", lambda: _Site(sub))
    monkeypatch.setattr(cs, "_payload", lambda c, sid: BOUNDARY)
    monkeypatch.setattr(verifier, "run", lambda board, b, fidelity="official", timeout_s=None:
                        verifier.RunResult("fault", f"{verifier.TIMED_OUT} of {timeout_s} s", [], float(timeout_s), {}))
    assert cs.reproduce(sub["id"]) == 1
    out = capsys.readouterr().out
    assert f"ran longer than its limit of {S2.timeout_s} s" in out and "no verdict" in out and "EXPLOIT" not in out


def test_reproduce_runs_boundaries_side_by_side_and_can_split_a_set_over_jobs(monkeypatch, capsys, tmp_path):
    """reproduce.yml runs one job per part, and a last one compares: a stored set of 1,363 boundaries fits."""
    import concurrent.futures as cf

    many = [copy.deepcopy(BOUNDARY) for _ in range(7)]
    for i, b in enumerate(many):
        b["r_cos"][1][2] = 0.15 + i / 1000
    results = verifier.run(S3, many).results
    sub = {"id": "S-0123456789ab", "board": S3.id, "source": "github", "status": "accepted", "results": results,
           "receipt": {"results_sha256": _results_hash(results)}, "record": 0, "credit": 0.0}
    monkeypatch.setattr(cs, "_client", lambda: _Site(sub))
    monkeypatch.setattr(cs, "_payload", lambda c, sid: many)
    monkeypatch.setattr(cs, "_front_before", lambda c, sid: [[-100.0, 0.1]])
    sizes, real = [], cf.ThreadPoolExecutor
    monkeypatch.setattr(cf, "ThreadPoolExecutor", lambda n, *a, **k: sizes.append(n) or real(n, *a, **k))
    plan = cs.reproduce_plan(S3, many)
    assert plan["parts"] == -(-7 // plan["per_job"]) and plan["per_job"] >= 1
    for k in range(3):
        assert cs.reproduce(sub["id"], part=k, parts=3, out=str(tmp_path / f"part-{k}.json")) == 0
    assert sizes and all(n >= 1 for n in sizes)
    capsys.readouterr()
    assert cs.reproduce(sub["id"], merged=str(tmp_path)) == cs.SAME
    out = capsys.readouterr().out
    assert "MATCH" in out and "3 jobs" in out and "minutes" in out, out
    (tmp_path / "part-1.json").unlink()
    assert cs.reproduce(sub["id"], merged=str(tmp_path)) == 1, "a missing part is not a verdict"


def test_any_stored_set_can_be_reproduced_within_the_job_limits():
    """The largest imported S3 set stores 1,363 boundaries; a reproduce job ends within its limit even if every run
    takes the track's limit, and GitHub runs at most 256 jobs from one matrix."""
    import yaml
    from pathlib import Path

    from arena import github_verify as gv
    from tests.test_core import _shape

    wf = yaml.safe_load((Path(cs.__file__).resolve().parent.parent / "records-workflows" / "reproduce.yml").read_text())
    assert wf["jobs"]["run"]["timeout-minutes"] * 60 == gv.JOB_LIMIT_S
    for shape, n in (((7, 13), 1363), ((21, 41), 64)):
        plan = cs.reproduce_plan(S3, [_shape(*shape)] * n)
        assert plan["parts"] <= 256 and -(-plan["per_job"] // plan["workers"]) * S3.timeout_s + gv.SETUP_S <= gv.JOB_LIMIT_S
