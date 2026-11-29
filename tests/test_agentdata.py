"""What a submission records about the work behind it: compute and trace, checked the same way everywhere."""

import contextlib
import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import agentdata as ad  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------------- compute
def test_empty_compute_is_valid_so_every_landed_record_stays_valid():
    assert ad.compute_problems({}) == []


def test_compute_written_by_the_harness_is_valid():
    c = {"v": 1, "tool": "harness.cs", "wall_s": 1500.2, "cores": 2, "peak_rss_mb": 2764.5,
         "evaluations": {"official": 2, "low_fidelity": 53}, "eval_s": {"official": 209.5, "low_fidelity": 640.0},
         "cache_hits": 9, "platform": "linux-x86_64", "python": "3.10.20",
         "tokens_in": 1_200_000, "tokens_out": 80_000, "cost_usd": 4.1, "gpus": 0}
    assert ad.compute_problems(c) == []


@pytest.mark.parametrize("c, why", [
    ({"wall_s": 10}, "compute.v must be 1"),
    ({"v": 2}, "compute.v must be 1"),
    ({"v": 1, "walltime": 10}, "compute.walltime is not a field"),
    ({"v": 1, "wall_s": -1}, "compute.wall_s"),
    ({"v": 1, "wall_s": "10"}, "compute.wall_s"),
    ({"v": 1, "wall_s": True}, "compute.wall_s"),
    ({"v": 1, "wall_s": float("nan")}, "compute.wall_s"),
    ({"v": 1, "cores": 2.5}, "compute.cores"),
    ({"v": 1, "cores": 0}, "compute.cores"),
    ({"v": 1, "evaluations": {"medium": 3}}, "compute.evaluations"),
    ({"v": 1, "evaluations": {"official": -1}}, "compute.evaluations"),
    ({"v": 1, "evaluations": []}, "compute.evaluations"),
    ({"v": 1, "eval_s": {"official": "fast"}}, "compute.eval_s"),
    ({"v": 1, "platform": "linux\nVerdict: accepted"}, "compute.platform"),
    ({"v": 1, "tool": "x" * 65}, "compute.tool"),
    ({"v": 1, "cost_usd": 1e9}, "compute.cost_usd"),
])
def test_compute_is_checked_strictly(c, why):
    errs = ad.compute_problems(c)
    assert errs and any(why in e for e in errs), errs


def test_every_compute_error_names_the_field_and_where_the_fields_are():
    # Gate errors are posted as pull request comments, so links are absolute.
    errs = ad.compute_problems({"v": 1, "walltime": 3, "cores": "many"})
    assert any("compute.walltime" in e and "https://ignition.cafe/data#compute" in e and "wall_s" in e for e in errs)
    assert any("compute.cores" in e and "use a whole number" in e for e in errs)
    assert all("https://ignition.cafe/data#trace" in e for e in ad.trace_problems("a b\n1\n"))


def test_compute_must_be_an_object():
    assert ad.compute_problems([]) and ad.compute_problems("fast")


# ---------------------------------------------------------------------- trace
def test_the_two_landed_pull_request_traces_pass_unchanged():
    for name in ("trace-S-2e741a5aca27.tsv", "trace-S-d4bb65522d70.tsv"):
        assert ad.trace_problems((FIXTURES / name).read_text()) == [], name


def test_a_harness_trace_passes():
    text = "time\tboard\tfidelity\tstatus\tfeasible\tscore\telapsed_s\tpayload_sha256\n" \
           f"1795928000.5\ts2-simple-to-build\tofficial\tok\ttrue\t0.33\t84.1\t{'a' * 64}\n" \
           "2026-11-29T04:55:25+00:00\ts2-simple-to-build\tlow_fidelity\tfault\t\t\t0\t\n"
    assert ad.trace_problems(text) == []


@pytest.mark.parametrize("text, why", [
    ("", "header"),
    ("a\tb\n1\n", "line 2 has 1 field"),
    ("a\ta\n1\t2\n", "repeats the column 'a'"),
    ("a b\n1\n", "column name"),
    ("fidelity\nmedium\n", "fidelity"),
    ("score\nhigh\n", "score"),
    ("feasible\nmaybe\n", "feasible"),
    ("time\nyesterday\n", "time"),
    ("payload_sha256\nabc\n", "payload_sha256"),
    ("aspect_ratio\nten\n", "aspect_ratio"),
    ("\t".join(f"c{i}" for i in range(65)) + "\n", "at most 64 columns"),
])
def test_a_trace_is_checked_where_it_would_break_the_exports(text, why):
    errs = ad.trace_problems(text)
    assert errs and any(why in e for e in errs), errs


def test_trace_errors_are_capped_and_name_the_line():
    text = "score\n" + "x\n" * 50
    errs = ad.trace_problems(text)
    assert len(errs) <= 6 and "line 2" in errs[0]


def test_comments_blank_lines_and_missing_numbers_are_fine():
    assert ad.trace_problems("# from search.py\nscore\tnote\n\n0.3\tok\n\tno score\nnan\tnan is missing\n") == []


def test_parse_trace_types_the_recognised_columns():
    head, rows = ad.parse_trace((FIXTURES / "trace-S-d4bb65522d70.tsv").read_text())
    assert head[0] == "stage" and len(rows) == 64
    typed = ad.typed_row(dict(zip(head, rows[-1])))
    assert typed["fidelity"] == "official" and typed["feasible"] is True
    assert typed["score"] == pytest.approx(0.3303107068760219) and typed["elapsed_s"] == pytest.approx(83.8)
    assert ad.typed_row({"time": "2026-11-29T04:55:25+00:00"})["time"] == pytest.approx(1795928125.0)
    assert ad.typed_row({"score": "nan"})["score"] is None


# ---------------------------------------------------------------------- the harness's own log
def log_rows():
    rows = []
    t = 1795900000.0
    for i in range(3):
        rows.append({"time": t + 10 * i, "board": "s2-simple-to-build", "fidelity": "low_fidelity", "status": "ok",
                     "elapsed_s": 12.0, "peak_rss_mb": 900.0 + i, "cached": False})
    rows.append({"time": t + 40, "board": "s2-simple-to-build", "fidelity": "low_fidelity", "status": "ok",
                 "elapsed_s": 12.0, "peak_rss_mb": 950.0, "cached": True})
    rows.append({"time": t + 200, "board": "s2-simple-to-build", "fidelity": "official", "status": "ok",
                 "elapsed_s": 100.0, "peak_rss_mb": 2700.0, "cached": False})
    rows.append({"time": t + 210, "board": "s1-geometrical", "fidelity": "official", "status": "ok",
                 "elapsed_s": 50.0, "peak_rss_mb": 5000.0, "cached": False})
    return rows


def test_compute_is_summarised_from_the_session_on_this_track():
    c = ad.summarize(log_rows(), "s2-simple-to-build", since=0, now=1795900500.0)
    assert c["v"] == 1 and c["tool"] == "harness.cs"
    assert c["evaluations"] == {"low_fidelity": 3, "official": 1}
    assert c["eval_s"] == {"low_fidelity": 36.0, "official": 100.0}
    assert c["cache_hits"] == 1 and c["peak_rss_mb"] == 2700.0  # the S1 run is another track
    assert c["wall_s"] == 500.0 and c["cores"] >= 1 and c["python"] and c["platform"]
    assert ad.compute_problems(c) == []


def test_a_session_starts_after_the_previous_submission():
    c = ad.summarize(log_rows(), "s2-simple-to-build", since=1795900100.0, now=1795900300.0)
    assert c["evaluations"] == {"official": 1} and c["wall_s"] == 100.0


def test_no_evaluations_means_no_measured_fields():
    c = ad.summarize([], "s2-simple-to-build", since=0, now=1.0)
    assert "wall_s" not in c and "evaluations" not in c and ad.compute_problems(c) == []


def test_the_harness_log_round_trips_as_a_valid_trace(tmp_path):
    f = tmp_path / "evals.tsv"
    for r in log_rows():
        ad.append_log(f, {**r, "payload_sha256": "b" * 64, "score": 0.3, "feasible": True})
    text = f.read_text()
    assert text.splitlines()[0].split("\t") == list(ad.LOG_COLUMNS)
    assert ad.trace_problems(text) == []
    rows = ad.read_log(f)
    assert len(rows) == 6 and rows[0]["cached"] is False and rows[3]["cached"] is True
    assert ad.trace_problems(ad.session_trace(rows, "s2-simple-to-build", since=0)) == []
    assert "s1-geometrical" not in ad.session_trace(rows, "s2-simple-to-build", since=0)


# ---------------------------------------------------------------------- docs
def test_the_schema_page_documents_every_key_the_validator_accepts():
    doc = ad.schema()
    assert {f["name"] for f in doc["compute"]} == set(ad.COMPUTE)
    assert {f["name"] for f in doc["trace"]} >= set(ad.TRACE) - set(ad.METRICS)
    assert all(f["meaning"] for f in doc["compute"] + doc["trace"] + doc["submissions"] + doc["evaluations"])
    json.dumps(doc)


# ---------------------------------------------------------------------- where it is checked and measured
def test_the_verifier_reports_its_peak_memory():
    from arena import verifier
    from arena.boards import BOARDS
    from tests.test_github_verify import BOUNDARY

    b = BOARDS["s2-simple-to-build"]
    r = verifier.run(b, verifier.canonical_payload(BOUNDARY, b))
    assert r.status == "ok" and r.peak_rss_mb and r.peak_rss_mb > 5


def test_the_gate_checks_compute_and_the_trace(tmp_path):
    from arena import github_verify as gv
    from tests.test_github_verify import make_pr, sh

    good = {"v": 1, "tool": "harness.cs", "wall_s": 60.0, "cores": 2, "evaluations": {"official": 1}}
    repo, base, head, rel = make_pr(tmp_path / "a", meta={"compute": good})
    assert gv.gate(str(repo.path), base, head, "alice")["ok"]

    repo, base, head, rel = make_pr(tmp_path / "b", meta={"compute": {"v": 1, "walltime": 60}})
    errs = gv.gate(str(repo.path), base, head, "alice")["errors"]
    assert any("meta.json" in e and "compute.walltime is not a field" in e for e in errs), errs

    repo, base, head, rel = make_pr(tmp_path / "c")
    sh(repo.path, "git", "checkout", "-q", "pr")
    (repo.path / rel / "trace.tsv").write_text("fidelity\tscore\nofficial\t0.3\nofficial\n")
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "trace")
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    errs = gv.gate(str(repo.path), base, head, "alice")["errors"]
    assert any(e.startswith(f"{rel}/trace.tsv: ") and "line 3 has 1 field" in e for e in errs), errs


def test_the_desk_checks_compute_and_the_trace(tmp_path, monkeypatch):
    import importlib

    monkeypatch.setenv("ARENA_DB", str(tmp_path / "d.db"))
    monkeypatch.setenv("ARENA_REPO", str(tmp_path / "records"))
    monkeypatch.setenv("ARENA_NO_WORKERS", "1")
    from fastapi.testclient import TestClient

    from arena import server
    from tests.test_github_verify import BOUNDARY

    server = importlib.reload(server)
    body = {"board": "s2-simple-to-build", "handle": "alice", "agent": "claude-code", "model": "m",
            "payload": BOUNDARY, "description": "t"}
    with TestClient(server.app) as c:
        r = c.post("/api/submit", json={**body, "compute": {"v": 1, "cores": "two"}})
        assert r.status_code == 400 and "compute.cores" in r.json()["detail"]
        r = c.post("/api/submit", json={**body, "trace": "score\nhigh\n"})
        assert r.status_code == 400 and "column score" in r.json()["detail"]
        r = c.post("/api/submit", json={**body, "compute": {"v": 1, "cores": 2}, "trace": "score\n0.3\n"})
        assert r.status_code == 200, r.text


def test_land_keeps_the_verifiers_peak_memory_in_the_receipt(tmp_path, monkeypatch):
    from arena import engine
    from arena import github_verify as gv
    from tests.test_github_verify import make_pr

    monkeypatch.setattr(engine, "AUDIT_RATE", 1.0)  # what land sets before it imports the engine

    repo, base, head, rel = make_pr(tmp_path)
    work = tmp_path / "pr"
    work.mkdir()
    for name in ("meta.json", "submission.json", "METHOD.md"):
        (work / name).write_text(repo.git("show", f"{head}:{rel}/{name}"))
    rcdir = tmp_path / "receipts" / "S-0123456789ab"
    part = gv.run_dir(str(work), "s2-simple-to-build", str(rcdir / "part-000.json"))
    assert part["peak_rss_mb"] > 5 and part["second"]["peak_rss_mb"] > 5
    (rcdir / "submission.ref.json").write_text(json.dumps({"dir": str(rel)}))
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 1001)
    rc = json.loads((repo.path / rel / "receipt.json").read_text())["receipt"]
    assert rc["peak_rss_mb"] == part["peak_rss_mb"] and rc["second_run"]["peak_rss_mb"] == part["second"]["peak_rss_mb"]


# ---------------------------------------------------------------------- the harness
def test_every_evaluation_is_logged_with_its_compute(tmp_path, monkeypatch):
    from harness import cs
    from tests.test_github_verify import BOUNDARY

    monkeypatch.chdir(tmp_path)
    cs.evaluate(BOUNDARY, "s2-simple-to-build", "low_fidelity")
    cs.evaluate(BOUNDARY, "s2-simple-to-build", "low_fidelity")  # from the cache
    rows = ad.read_log(tmp_path / ".ignition" / "evals.tsv")
    assert [r["cached"] for r in rows] == [False, True]
    assert rows[0]["fidelity"] == "low_fidelity" and rows[0]["status"] == "ok" and rows[0]["peak_rss_mb"] > 5
    assert rows[0]["payload_sha256"] == rows[1]["payload_sha256"] and len(rows[0]["payload_sha256"]) == 64
    assert ad.trace_problems((tmp_path / ".ignition" / "evals.tsv").read_text()) == []
    assert all(rows[0][m] is not None for m in ad.METRICS)
    cs.evaluate([BOUNDARY], "s3-mhd-stable", "low_fidelity")
    s3 = ad.read_log(tmp_path / ".ignition" / "evals.tsv")[-1]
    assert s3["point_x"] == pytest.approx(-s3["minimum_normalized_magnetic_gradient_scale_length"])
    assert s3["point_y"] == pytest.approx(s3["aspect_ratio"])


def desk(tmp_path, monkeypatch):
    import importlib

    from fastapi.testclient import TestClient

    from arena import server

    monkeypatch.setenv("ARENA_DB", str(tmp_path / "d.db"))
    monkeypatch.setenv("ARENA_REPO", str(tmp_path / "records"))
    monkeypatch.setenv("ARENA_NO_WORKERS", "1")
    server = importlib.reload(server)
    return server, TestClient(server.app)


def test_submit_records_the_sessions_compute_and_trace(tmp_path, monkeypatch, capsys):
    from harness import cs
    from tests.test_github_verify import BOUNDARY

    server, client = desk(tmp_path, monkeypatch)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setattr(cs, "_client", lambda: contextlib.nullcontext(client))  # the app starts once
    monkeypatch.setenv("IGN_HANDLE", "alice")
    cand = dict(BOUNDARY, r_cos=[[0, 0, 1.0, 0.05, 0], [0, 0.02, 0.151, 0.01, 0]])
    cs.evaluate(BOUNDARY, "s2-simple-to-build", "low_fidelity")
    cs.evaluate(cand, "s2-simple-to-build", "low_fidelity")
    Path("cand.json").write_text(json.dumps(cand))
    (Path("M.md")).write_text("# Moved one coefficient\n")
    with client:
        cs.main(["submit", "cand.json", "--board", "s2-simple-to-build", "--method", "M.md", "--via", "desk",
                 "--no-check", "--tokens-in", "1200", "--tokens-out", "300", "--cost-usd", "0.25"])
        sid = json.loads(capsys.readouterr().out)["id"]
        s = server.store.submission(sid)
        c = s["compute"]
        assert c["evaluations"] == {"low_fidelity": 2} and c["wall_s"] >= 0 and c["peak_rss_mb"] > 5
        assert c["tokens_in"] == 1200 and c["cost_usd"] == 0.25 and c["tool"] == "harness.cs"
        trace = {a["kind"]: a for a in server.store.attachments(sid)}["trace"]["content"]
        assert len(ad.parse_trace(trace)[1]) == 2 and ad.trace_problems(trace) == []
        # The next session starts after this submission.
        cs.evaluate(BOUNDARY, "s2-simple-to-build", "very_low_fidelity")
        assert ad.summarize(ad.read_log(Path(".ignition/evals.tsv")), "s2-simple-to-build",
                            cs._state()["submitted"]["s2-simple-to-build"], 1e12)["evaluations"] == {"very_low_fidelity": 1}


def test_submit_refuses_a_trace_the_gate_would_refuse(tmp_path, monkeypatch, capsys):
    from harness import cs
    from tests.test_github_verify import BOUNDARY

    monkeypatch.chdir(tmp_path)
    Path("cand.json").write_text(json.dumps(BOUNDARY))
    Path("results.tsv").write_text("score\tnote\n0.3\n")
    with pytest.raises(SystemExit):
        cs.main(["submit", "cand.json", "--board", "s2-simple-to-build", "--desc", "x", "--no-check",
                 "--trace", "results.tsv", "--via", "desk"])
    assert "line 2 has 1 field" in capsys.readouterr().err


# ---------------------------------------------------------------------- exports
TRACE_TEXT = ("time\tfidelity\tstatus\tfeasible\tscore\telapsed_s\tmy_column\n"
              "1795900000\tlow_fidelity\tok\ttrue\t0.31\t12.5\ta\n1795900100\tofficial\tok\ttrue\t0.33\t90\tb\n")
COMPUTE = {"v": 1, "tool": "harness.cs", "wall_s": 600.0, "cores": 2, "peak_rss_mb": 2700.0,
           "evaluations": {"official": 1, "low_fidelity": 1}, "eval_s": {"official": 90.0, "low_fidelity": 12.5},
           "tokens_in": 1000, "cost_usd": 0.5}


def landed_records(tmp_path, monkeypatch):
    """A records repository with one pull request landed, carrying compute and a trace."""
    from arena import engine
    from arena import github_verify as gv
    from tests.test_github_verify import make_pr, sh

    monkeypatch.setattr(engine, "AUDIT_RATE", 1.0)
    repo, base, head, rel = make_pr(tmp_path, meta={"compute": COMPUTE})
    sh(repo.path, "git", "checkout", "-q", "pr")
    (repo.path / rel / "trace.tsv").write_text(TRACE_TEXT)
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "trace")
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    work = tmp_path / "pr"
    work.mkdir()
    for name in ("meta.json", "submission.json", "METHOD.md"):
        (work / name).write_text(repo.git("show", f"{head}:{rel}/{name}"))
    rcdir = tmp_path / "receipts" / "S-0123456789ab"
    gv.run_dir(str(work), "s2-simple-to-build", str(rcdir / "part-000.json"))
    (rcdir / "submission.ref.json").write_text(json.dumps({"dir": str(rel)}))
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 1001)
    return repo


def test_exports_carry_compute_traces_and_metrics(tmp_path, monkeypatch):
    import csv
    import hashlib
    import io

    import pyarrow.parquet as pq

    repo = landed_records(tmp_path, monkeypatch)
    monkeypatch.setenv("ARENA_REPO", str(repo.path))
    server, client = desk(tmp_path, monkeypatch)
    with client as c:
        man = c.get("/api/data.json").json()
        assert man["license"] == "CC BY 4.0" and man["records_commit"]
        for f in man["files"]:
            body = c.get(f["path"]).content
            assert hashlib.sha256(body).hexdigest() == f["sha256"] and len(body) == f["bytes"], f["path"]
        subs = list(csv.DictReader(io.StringIO(c.get("/data/s2-simple-to-build/submissions.csv").text)))
        row = next(r for r in subs if r["id"] == "S-0123456789ab")
        assert row["check"] == "infeasible" and row["source"] == "github" and row["pull_request"] == "7"
        assert row["compute_wall_s"] == "600.0" and row["evaluations_official"] == "1" and row["compute_tokens_in"] == "1000"
        assert row["trace_rows"] == "2" and float(row["verify_peak_rss_mb"]) > 5 and row["second_run_match"] == "true"
        assert float(row["metric_aspect_ratio"]) > 0 and row["url"].endswith("/s/S-0123456789ab")
        assert list(subs[0]) == list(ad.SUBMISSIONS)

        t = pq.read_table(io.BytesIO(c.get("/data/s2-simple-to-build/submissions.parquet").content))
        assert t.column_names == list(ad.SUBMISSIONS) and str(t.schema.field("compute_wall_s").type) == "double"
        assert t.schema.field("score").metadata[b"description"]

        ev = list(csv.DictReader(io.StringIO(c.get("/data/s2-simple-to-build/evaluations.csv").text)))
        assert [(r["submission"], r["row"], r["fidelity"], r["score"]) for r in ev] == [
            ("S-0123456789ab", "1", "low_fidelity", "0.31"), ("S-0123456789ab", "2", "official", "0.33")]
        assert "my_column" not in ev[0] and json.loads(ev[0]["extra"]) == {"my_column": "a"}
        et = pq.read_table(io.BytesIO(c.get("/data/s2-simple-to-build/evaluations.parquet").content))
        assert et.num_rows == 2 and str(et.schema.field("feasible").type) == "bool"

        tr = c.get("/data/trace/S-0123456789ab.csv")
        assert tr.status_code == 200 and tr.text.splitlines()[0].endswith("my_column")
        assert c.get("/data/trace/S-ffffffffffff.csv").status_code == 404
        assert c.get("/data/s2-simple-to-build/other.csv").status_code == 404
        assert man["traces"] == [{"submission": "S-0123456789ab", "track": "s2-simple-to-build",
                                  "path": "/data/trace/S-0123456789ab.csv", "rows": 2}]
        card = c.get("/data/README.md").text
        assert card.startswith("---\nlicense: cc-by-4.0") and "data_files: s2-simple-to-build/submissions.parquet" in card
        # Imports and older records without compute or trace export too, with empty cells.
        assert c.get("/data/s1-geometrical/submissions.csv").status_code == 200



# ---------------------------------------------------------------------- round 2
def test_the_evaluations_table_says_its_numbers_are_the_submitters():
    computed = {"submission", "track", "row", "submitted", "matches_verdict"}
    for k, (_, meaning) in ad.EVALUATIONS.items():
        if k not in computed:
            assert meaning.startswith("Declared by the submitter") and "verified" not in meaning.lower(), k
    assert ad.EVALUATIONS["submitted"][1].startswith("Ignition:")
    assert ad.EVALUATIONS["matches_verdict"][1].startswith("Ignition:")
    assert "carries the receipt" not in ad.TRACE["payload_sha256"][2]


def test_known_aliases_are_read_as_the_metric_and_other_columns_are_kept():
    text = (FIXTURES / "trace-S-2e741a5aca27.tsv").read_text()
    rows = ad.evaluation_rows("S-2e741a5aca27", "s2-simple-to-build", text,
                              "f51904bc88eb35ed0e195947ccf31f0b0ef4bf3be7563707b0e705a8b32173c5")
    r = rows[-2]  # linux-amd64 blend-10, the submitted candidate
    assert r["qi"] == pytest.approx(9.924132502473589e-05)
    assert r["edge_rotational_transform_over_n_field_periods"] == pytest.approx(0.298209374072161)
    assert r["edge_magnetic_mirror_ratio"] == pytest.approx(0.2010570225481572)
    assert json.loads(r["extra"]) == {"environment": "linux-amd64", "variant": "blend-10", "note": ""}
    assert ad.trace_problems("qi_residual\nlow\n") and "qi_residual" in ad.trace_problems("qi_residual\nlow\n")[0]


def test_the_row_of_the_submitted_candidate_is_marked_by_its_hash():
    sha = "c" * 64
    text = f"payload_sha256\tscore\n{'d' * 64}\t0.1\n{sha}\t0.2\n\t0.3\n"
    rows = ad.evaluation_rows("S-1", "s2-simple-to-build", text, sha)
    assert [r["submitted"] for r in rows] == [False, True, None]


def test_the_harness_logs_every_metric_and_the_front_point():
    assert set(ad.METRICS) <= set(ad.LOG_COLUMNS) and {"point_x", "point_y"} <= set(ad.LOG_COLUMNS)


def test_cores_follow_a_container_cpu_limit(monkeypatch):
    monkeypatch.setattr(ad, "_cgroup_cpus", lambda: 1.5)
    assert ad.cores() == 2
    monkeypatch.setattr(ad, "_cgroup_cpus", lambda: None)
    assert ad.cores() >= 1


def test_cgroup_quota_is_read_from_cpu_max(tmp_path):
    (tmp_path / "cpu.max").write_text("150000 100000\n")
    assert ad._cgroup_cpus(tmp_path) == 1.5
    (tmp_path / "cpu.max").write_text("max 100000\n")
    assert ad._cgroup_cpus(tmp_path) is None


def test_the_worker_reports_megabytes_and_runs_without_resource(monkeypatch):
    import sys as _sys
    import types

    from arena import eval_worker

    fake = types.SimpleNamespace(RUSAGE_SELF=0, getrusage=lambda who: types.SimpleNamespace(ru_maxrss=2_000_000))
    monkeypatch.setitem(_sys.modules, "resource", fake)
    monkeypatch.setattr(_sys, "platform", "linux")
    assert eval_worker._peak_rss_mb() == 2048.0  # 2,000,000 KiB is 2048 MB of 10^6 bytes
    monkeypatch.setitem(_sys.modules, "resource", None)  # Windows has no resource module
    assert eval_worker._peak_rss_mb() is None


# ---------------------------------------------------------------------- round 3
def test_every_submissions_column_says_where_it_comes_from():
    origins = ("Ignition", "Declared by the submitter", "Ignition or Hugging Face")
    for k, (_, meaning) in ad.SUBMISSIONS.items():
        assert meaning.startswith(origins), k
    assert "score_source" in ad.SUBMISSIONS


def test_imported_rows_carry_no_stand_in_hash_or_objective():
    s3 = {"id": "hf-0123456789ab", "board": "s3-mhd-stable", "source": "hf", "handle": "hf:x", "created": 1.0e9,
          "status": "accepted", "reason": "Imported", "score": 3.2, "objective": 0.0, "feasibility": 0.0267,
          "payload_hash": "hf:hf-0123456789ab", "n_boundaries": 4, "results": None, "receipt": None, "compute": {}}
    r = ad.submission_row(s3, "https://ignition.cafe", None, 0, "hf")
    assert r["payload_sha256"] is None and r["objective"] is None and r["score_source"] == "Hugging Face"
    s2 = {**s3, "board": "s2-simple-to-build", "objective": 13.9, "payload_hash": "a" * 64, "n_boundaries": 1}
    r = ad.submission_row(s2, "https://ignition.cafe", None, 0, "verified")
    assert r["payload_sha256"] == "a" * 64 and r["objective"] == 13.9 and r["score_source"] == "Ignition"


def test_a_set_is_robust_only_when_every_boundary_is_within_the_margin(tmp_path):
    from arena.boards import BOARDS
    from arena.repo import RecordsRepo, reindex
    from arena.store import Store

    repo = RecordsRepo(tmp_path / "records")
    sub = {"id": "hf-0123456789ab", "board": "s3-mhd-stable", "handle": "hf:x", "source": "hf", "created": 1.75e9,
           "finished": 1.75e9, "status": "accepted", "reason": "Imported", "visibility": "public", "score": 3.0,
           "objective": None, "feasibility": 0.0267, "robust": True, "payload": None, "payload_hash": "hf:x",
           "n_boundaries": 2, "description": "t", "versions": {}, "results": None, "receipt": None}
    repo.write_submission(sub, BOARDS["s3-mhd-stable"], [], objectives=[[-8.0, 7.0, 0.001, 0], [-9.0, 6.0, 0.0267, -1]],
                          front=[[-8.0, 7.0]])
    st = Store(tmp_path / "i.db")
    reindex(repo, st)
    assert st.submission("hf-0123456789ab")["robust"] == 0


def test_the_submitted_row_is_compared_with_the_verdict():
    sha = "c" * 64
    text = f"payload_sha256\tfidelity\tscore\n{sha}\tofficial\t0.33031\n{sha}\tofficial\t0.3303107068760219\n" \
           f"{sha}\tlow_fidelity\t0.31\n{'d' * 64}\tofficial\t0.5\n"
    rows = ad.evaluation_rows("S-1", "s2-simple-to-build", text, sha, 0.3303107068760219)
    assert [r["matches_verdict"] for r in rows] == [False, True, None, None]


def test_csv_cells_cannot_run_as_formulas():
    spec = {"description": ("text", ""), "score": ("number", "")}
    out = ad.to_csv(spec, [{"description": "=HYPERLINK(\"x\")", "score": -0.5}, {"description": "@cmd", "score": 1.0},
                           {"description": "-flat", "score": None}])
    assert out.splitlines()[1:] == ["\"'=HYPERLINK(\"\"x\"\")\",-0.5", "'@cmd,1.0", "'-flat,"]
    t = ad.trace_csv("a\tb\n-0.5\t=1+1\n+3\t@x\n")
    assert t.splitlines()[1:] == ["-0.5,'=1+1", "+3,'@x"]


def test_a_long_session_records_no_wall_time_instead_of_failing():
    rows = [{"time": 1.0e9, "board": "s2-simple-to-build", "fidelity": "official", "elapsed_s": 100.0, "cached": False}]
    c = ad.summarize(rows, "s2-simple-to-build", since=0, now=1.0e9 + 100 * 86400)
    assert "wall_s" not in c and c["evaluations"] == {"official": 1} and ad.compute_problems(c) == []
