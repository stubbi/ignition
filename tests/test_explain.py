"""The generated explanation must state only what the data says.

Most tests build a small records repository from real entries (tests/fixtures/records-sample, copied from the
public records) and read the explanation through the API, then recompute each claim from the files on their own.
Set IGNITION_RECORDS to a full records clone to run the same checks over every entry.
"""

import importlib
import json
import math
import os
import re
import shutil
import subprocess
from datetime import datetime
from html import unescape
from pathlib import Path

import pytest

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import explain as ex  # noqa: E402
from arena import pareto  # noqa: E402
from arena.boards import BOARDS  # noqa: E402

S1, S2, S3 = BOARDS["s1-geometrical"], BOARDS["s2-simple-to-build"], BOARDS["s3-mhd-stable"]
SAMPLE = Path(__file__).parent / "fixtures" / "records-sample"


def _files(root: Path) -> dict[str, Path]:
    return {p.parent.name: p.parent for p in root.glob("submissions/*/*/*/*/meta.json")}


def _client(tmp_path, monkeypatch, src: Path):
    """The real server over a git copy of `src`, re-indexed on start."""
    from arena.repo import RecordsRepo

    rec = tmp_path / "records"
    RecordsRepo(rec)
    shutil.copytree(src / "submissions", rec / "submissions", dirs_exist_ok=True)
    subprocess.run(["git", "-C", str(rec), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(rec), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "sample"],
                   check=True)
    monkeypatch.setenv("ARENA_REPO", str(rec))
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "index.db"))
    monkeypatch.setenv("ARENA_NO_WORKERS", "1")
    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    return TestClient(srv.app)


def _modes(path: Path) -> tuple[int, int]:
    """Highest m and n with a coefficient above a millionth of the major radius, computed here on its own."""
    b = json.loads(path.read_text())
    b = b[0] if isinstance(b, list) else b
    rc, zs = b["r_cos"], b["z_sin"]
    n0 = (len(rc[0]) - 1) // 2
    th = 1e-6 * abs(rc[0][n0])
    used = [(m, abs(j - n0)) for m in range(len(rc)) for j in range(len(rc[0]))
            if abs(rc[m][j]) > th or abs(zs[m][j]) > th]
    return max(m for m, _ in used), max(n for _, n in used)


BAD = re.compile(r"\b(nan|unknown|undefined)\b|(?<!^)(?<!\. )\bNone\b")  # a leaked Python None, not "None of"


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    c = _client(tmp_path_factory.mktemp("sample"), mp, SAMPLE)
    with c:
        yield c
    mp.undo()


def get(c, sid):
    r = c.get(f"/api/submissions/{sid}?payload=true")
    assert r.status_code == 200, r.text
    return r.json()


def test_mode_counts_ignore_float_residue(sample):
    """The S2 record carries 1e-14 in m = 14; its real shape stops at m = 6, n = 6."""
    s = get(sample, "hf-ce3dcfd9032e")
    shp = s["explain"]["shape"]
    assert (shp["max_m"], shp["max_n"]) == (6, 6)
    assert (shp["max_m"], shp["max_n"]) == _modes(_files(SAMPLE)["hf-ce3dcfd9032e"] / "submission.json")
    assert "m = 6, n = 6" in " ".join(s["explain"]["summary"])
    dil = get(sample, "hf-005848d1ec6f")["explain"]["shape"]
    assert (dil["max_m"], dil["max_n"]) == (8, 12)


def test_every_single_boundary_summary_matches_its_files(sample):
    for sid, d in _files(SAMPLE).items():
        meta = json.loads((d / "meta.json").read_text())
        b = BOARDS[meta["board"]]
        s = get(sample, sid)
        e = s["explain"]
        text = " ".join(e["summary"])
        assert not BAD.search(text), (sid, text)
        assert e["summary"][0] == ex.TRACK_ASK[b.id]
        if meta["source"] == "hf" and not (d / "rerun").exists():
            assert "scored on the Hugging Face leaderboard" in text and "not been checked here" in text
        elif meta["source"] == "hf":
            assert "checked here: the pinned verifier re-ran it" in text, (sid, text)
        else:
            assert "Checked here: the pinned verifier scored it" in text
        if b.multi:
            continue
        infeasible = s["feasibility"] is not None and s["feasibility"] > b.tolerance
        assert ("so it scores 0." in text) == infeasible, sid
        assert ("not feasible" in e["headline"]) == infeasible, sid
        if not infeasible:
            assert ex.sig(s["objective"]) in text and ex.sig(s["score"]) in text
        m, n = _modes(d / "submission.json")
        assert f"m = {m}, n = {n}" in text, sid


def test_robust_means_no_violation_above_the_margin(sample):
    """S-2e741a5aca27 is robust while three constraints are over their bound, inside the tolerance."""
    s = get(sample, "S-2e741a5aca27")
    e = s["explain"]
    assert s["robust"] and 0 < max(s["results"][0]["violations"]) <= S2.robust_margin
    assert [c["state"] for c in e["checks"]].count("within tolerance") == 3
    assert "It is robust: every normalised violation is at most 0.008." in e["summary"]
    meaning = next(t["meaning"] for t in e["terms"] if t["term"] == "Robust")
    assert "0.008" in meaning and "room to spare" not in meaning and "holds" not in meaning
    assert all("within the 0.01 tolerance" in c["sentence"] for c in e["checks"] if c["state"] == "within tolerance")


def test_what_was_tried_and_the_parent_come_from_the_record(sample):
    s = get(sample, "S-d4bb65522d70")
    e = s["explain"]
    meta = json.loads((_files(SAMPLE)["S-d4bb65522d70"] / "meta.json").read_text())
    assert e["description"] == meta["description"]
    par = e["context"]["parent"]
    assert par["id"] == meta["parent"] == "hf-78bac4a2c875"
    assert ex.delta(s["score"] - par["score"]) == "0.0000536"
    assert any("a score 0.0000536 below its parent" in x and "hf-78bac4a2c875" in x for x in e["summary"])
    page = sample.get("/s/S-d4bb65522d70").text
    desc = unescape(re.search(r'<meta name="description" content="([^"]*)"', page).group(1))
    assert desc.startswith(meta["description"] + ".")
    assert get(sample, "hf-ce3dcfd9032e")["explain"]["description"] is None
    assert [ex.delta(v) for v in (0.0019786, -0.36531, 0.012655)] == ["0.00198", "0.3653", "0.0127"]


def test_a_value_near_a_threshold_shows_the_digits_that_decide_it(sample):
    marks = (S2.tolerance, S2.robust_margin)
    assert ex.num_near(0.008000009402904773, marks) == "0.00800001"
    assert ex.num_near(0.0100001, marks) == "0.0100001"
    assert ex.num_near(0.0077, marks) == "0.0077" and ex.num_near(0.008, marks) == "0.008"
    s = get(sample, "hf-ce3dcfd9032e")
    assert not s["robust"] and any("0.00800001" in c["sentence"] for c in s["explain"]["checks"])


def test_a_parent_that_is_the_record_is_compared_once(sample):
    s = get(sample, "S-2e741a5aca27")
    text = " ".join(s["explain"]["summary"])
    par = s["explain"]["context"]["parent"]
    assert par["id"] == s["explain"]["context"]["record_before"]["id"] == "hf-ce3dcfd9032e"
    assert text.count("hf-ce3dcfd9032e") == 1 and text.count(ex.delta(par["score"] - s["score"])) == 1
    assert "0.002 more" not in text
    assert "aspect ratio is furthest past its bound" in text and "closest to its bound" not in text


def _rerun_doc(sid: str) -> tuple[dict, str]:
    f = next((_files(SAMPLE)[sid] / "rerun").glob("4*.json"))
    return json.loads(f.read_text()), f.name


def test_a_completed_rerun_gives_an_import_what_a_pull_request_shows(sample):
    """Ignition's re-run holds every metric and violation; the API, the checks, the receipt and the notebook use it."""
    import hashlib

    from arena import notebooks as nb

    for sid in ("hf-ce3dcfd9032e", "hf-8b951f076bdd"):
        doc, name = _rerun_doc(sid)
        ours = doc["results"][0]["result"]
        s = get(sample, sid)
        assert s["results"][0]["metrics"] == ours["metrics"] and s["results"][0]["violations"] == ours["violations"]
        assert len(s["explain"]["checks"]) == len(BOARDS[s["board"]].constraints), sid
        rr = s["rerun_receipt"]
        f = _files(SAMPLE)[sid] / "rerun" / name
        assert rr["file"].endswith(name) and rr["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
        assert rr["verifier"] == doc["verifier"]["versions"] and rr["run_url"].endswith(doc["runner"]["run_id"])
        served = nb.data_of(sample.get(s["repo"]["notebook"]).text)
        assert served["results"][0]["metrics"] == ours["metrics"] and served["submission"]["receipt"]["rerun_file"]
    assert get(sample, "hf-8b951f076bdd")["kind"] == "infeasible", "a re-run that confirms 0 is not a verified design"
    assert ex.num(8.881784197001252e-16) == "8.9 × 10⁻¹⁶" and ex.num(-2.5e-7) == "−2.5 × 10⁻⁷" and ex.num(0.00012) == "0.00012"
    bad = get(sample, "hf-8b951f076bdd")["explain"]
    broken = [c for c in bad["checks"] if c["state"] == "broken"]
    assert max(c["violation"] for c in broken) == 1.0099502487562195
    assert f"It breaks the constraints on {ex._and([c['label'] for c in broken])}" in " ".join(bad["summary"])


def test_record_today_is_given_as_a_physical_quantity(sample):
    s = get(sample, "hf-73a7c1cfb78c")
    today = s["explain"]["context"]["record_today"]
    text = " ".join(s["explain"]["summary"])
    if today["id"] != s["id"]:
        assert f"max elongation {ex.sig(today['objective'])} (score {ex.sig(today['value'])})" in text


def _s3_points(d: Path) -> list[tuple[float, float, int]]:
    """Feasible boundaries of an imported S3 set as (-L-grad-B, aspect ratio, payload position)."""
    return [(o[0], o[1], int(o[3])) for o in json.loads((d / "objectives.json").read_text())
            if o[2] <= S3.tolerance]


def check_s3_fronts(c, root: Path) -> None:
    """Replays every S3 set in landing order from its files alone. A point joins the front only when its
    coordinates are new; a copy of a point already on the front never counts as joining, and adds no area."""
    sets = sorted((json.loads((d / "meta.json").read_text())["created"], sid, d) for sid, d in _files(root).items()
                  if "s3-mhd-stable" in str(d) and (d / "objectives.json").exists())
    seen: list = []
    g = lambda v: float(f"{v:.6g}")  # noqa: E731  (the API rounds to 6 significant digits)
    for _, sid, d in sets:
        s = get(c, sid)
        if s["status"] != "accepted":
            continue
        own = {(x, y) for x, y, i in _s3_points(d) if i >= 0}
        had = set(pareto.front(seen))
        after = set(pareto.front(list(had) + [(x, y) for x, y, _ in _s3_points(d)]))
        new, copies = (own & after) - had, own & had & after
        r = c.get(f"/api/submissions/{sid}/set").json()
        assert sorted(map(tuple, r["front_before"])) == sorted((g(y), g(-x)) for x, y in had), sid
        assert sum(1 for p in r["points"] if p[6]) == len(new), sid
        assert sum(1 for p in r["points"] if p[7]) == len(copies), sid
        assert not any(p[6] and p[7] for p in r["points"]), sid
        e = s["explain"]
        ctx = e["context"]
        assert ctx["points_on_front_then"] == len(new) and ctx.get("points_already_on_front", 0) == len(copies), sid
        assert ctx["points_on_front_now"] <= ctx["points_on_front_then"], sid
        # Area and new points go together: a set adds area exactly when one of its points is new to the front.
        assert (s["credit"] > 0) == bool(new), (sid, s["credit"], len(new))
        text = " ".join(e["summary"])
        if not new:
            assert "It added no new area" in text and "joined the community front;" not in text, (sid, text)
        else:
            assert f"When it landed, {len(new):,} of its points joined the community front;" in text, (sid, text)
        if copies:
            assert f"{len(copies):,} of its points {'was a copy' if len(copies) == 1 else 'were copies'}" in text, sid
        seen += [(x, y) for x, y, _ in _s3_points(d)]


def check_s3_counting(c, root: Path) -> None:
    """A boundary counts when it lies inside the scored region (aspect ratio below the reference) and within the
    tolerance; the summary, the set endpoint and the context agree on how many do."""
    for sid, d in _files(root).items():
        if "s3-mhd-stable" not in str(d) or not (d / "objectives.json").exists():
            continue
        s = get(c, sid)
        if s["status"] != "accepted":
            continue
        objs = json.loads((d / "objectives.json").read_text())
        inside = [pareto.in_box((o[0], o[1])) for o in objs]
        n_count = sum(1 for o, ok in zip(objs, inside) if ok and o[2] <= S3.tolerance)
        n_out = sum(1 for ok in inside if not ok)
        ctx, text = s["explain"]["context"], " ".join(s["explain"]["summary"])
        assert (ctx["n_counting"], ctx["n_outside_box"]) == (n_count, n_out), sid
        pts = c.get(f"/api/submissions/{sid}/set").json()["points"]
        assert sum(1 for p in pts if p[8]) == n_count, sid
        n = s["n_boundaries"]
        word = "all of them count" if n_count == n else "none of them count" if n_count == 0 else \
            f"{n_count:,} of them count"
        assert word in text, (sid, text)
        if n_out:
            assert f"{n_out:,} {'has' if n_out == 1 else 'have'} an aspect ratio of 20 or more" in text, sid
        if s.get("robust") and n_count:
            assert f"The {n_count:,} that count are robust" in text, sid


def check_descriptions(c, root: Path) -> None:
    """Meta and Open Graph descriptions stop at the end of a sentence, never inside a number."""
    for sid in _files(root):
        html = c.get(f"/s/{sid}").text
        desc = unescape(re.search(r'<meta name="description" content="([^"]*)"', html).group(1))
        og = unescape(re.search(r'<meta property="og:description" content="([^"]*)"', html).group(1))
        assert desc == og and 0 < len(desc) <= 300, (sid, desc)
        assert desc.endswith((".", "…")), (sid, desc)
        assert not re.search(r"\d[.,]?…$", desc), (sid, desc)


def check_traces(c, root: Path) -> None:
    """The trace sentence never shows a change that its digits cannot show, and the log is flagged against the
    verdict only when no feasible run at the verifier's fidelity has the verified score."""
    for sid, d in _files(root).items():
        if not (d / "trace.tsv").exists():
            continue
        s = get(c, sid)
        t, warn = s["explain"].get("trace"), s["explain"].get("trace_check")
        if not t:
            continue
        m = re.search(r"from ([\d.−-]+) to ([\d.−-]+)", t["sentence"])
        if m:
            assert m.group(1) != m.group(2), (sid, t["sentence"])
        vals = [x["value"] for x in t["improvements"]]
        assert all(ex.sig(a) != ex.sig(b) for a, b in zip(vals, vals[1:])), sid
        if warn and "not feasible" not in warn:
            assert not t.get("verdict_run"), (sid, warn)
            assert ex.sig(s["score"]) in warn


def test_s3_growth_shows_digits_that_differ(sample):
    s = get(sample, "hf-d7c0358b930c")
    text = " ".join(s["explain"]["summary"])
    m = re.search(r"grew from ([\d.]+) to ([\d.]+)", text)
    if s["credit"] and s["prev_record"]:
        assert m and m.group(1) != m.group(2), text


def test_s3_front_at_the_time_is_recomputed_from_the_files(sample):
    check_s3_fronts(sample, SAMPLE)


def test_s3_counts_only_boundaries_inside_the_scored_region(sample):
    check_s3_counting(sample, SAMPLE)
    s = get(sample, "hf-306ce78ec45a")
    assert s["explain"]["context"]["n_counting"] < s["n_boundaries"]


def test_s3_copies_of_front_points_never_join_the_front(tmp_path, monkeypatch):
    """A set that resends points already on the front adds nothing; its page says so and claims no new points."""
    src = tmp_path / "src"
    shutil.copytree(SAMPLE, src)
    d = _files(src)["hf-d7c0358b930c"]
    meta = json.loads((d / "meta.json").read_text())
    copy = d.parent / "hf-c0ffee000001"
    shutil.copytree(d, copy)
    meta.update(id="hf-c0ffee000001", created=meta["created"] + 3600, handle="hf:copier")
    (copy / "meta.json").write_text(json.dumps(meta))
    (copy / "receipt.json").write_text((copy / "receipt.json").read_text().replace("hf-d7c0358b930c", "hf-c0ffee000001"))
    with _client(tmp_path / "run", monkeypatch, src) as c:
        s = get(c, "hf-c0ffee000001")
        ctx, text = s["explain"]["context"], " ".join(s["explain"]["summary"])
        assert s["credit"] == 0 and ctx["points_on_front_then"] == 0 and ctx["points_already_on_front"] > 0
        assert "None of its points joined the community front when it landed." in text
        pts = c.get("/api/submissions/hf-c0ffee000001/set").json()["points"]
        assert not any(p[6] or p[4] for p in pts) and sum(p[7] for p in pts) == ctx["points_already_on_front"]
        check_s3_fronts(c, src)


def test_descriptions_end_at_a_sentence(sample):
    check_descriptions(sample, SAMPLE)
    from arena.snippet import clip
    cut = clip("A set of 1,365 boundaries. " * 20)
    assert len(cut) <= 300 and cut.endswith(" 1,365 boundaries.")
    long = "word " * 100
    assert clip(long).endswith("…") and len(clip(long)) <= 300


def test_constraint_list_reads_as_english():
    s = {"status": "accepted", "objective": 1.3, "score": 0.0, "feasibility": 0.3}
    cs = [{"label": "log10 QI residual", "state": "broken"}, {"label": "edge mirror ratio", "state": "broken"}]
    text = " ".join(ex.summary(s, S1, {"checks": cs}))
    assert "It breaks the constraints on log10 QI residual and edge mirror ratio:" in text
    text = " ".join(ex.summary(s, S1, {"checks": cs[:1]}))
    assert "It breaks the constraint on log10 QI residual:" in text


def test_citation_is_valid_bibtex(sample):
    c = get(sample, "hf-ce3dcfd9032e")["explain"]["citation"]
    bib = c["bibtex"]
    assert re.search(r"^  month = [a-z]{3},$", bib, re.M)
    assert re.search(r"title = \{\{(First|New) S2 record: L\$\\nabla\$B 13\.9116\}\}", bib), bib
    assert "ConStellaration leaderboard on Hugging Face" in bib and "\\url{" in bib
    assert "∇" not in bib and "−" not in bib
    dil = get(sample, "hf-005848d1ec6f")["explain"]["citation"]["bibtex"]
    assert "author = {{DIL (T06)}}" in dil


def test_imported_citation_gives_both_dates(sample):
    """An import names the day it was sent to Hugging Face and the day Ignition imported it, never one as the other."""
    s = get(sample, "hf-ce3dcfd9032e")
    c, imp = s["explain"]["citation"], s["repo"]["imported"]
    assert datetime.fromisoformat(imp["not_before"]) >= datetime.fromisoformat(s["repo"]["history"][0]["committed"])
    assert "Scored on the ConStellaration leaderboard on Hugging Face, 13 Nov 2026; imported into Ignition " in c["text"]
    assert "submitted to Hugging Face 13 Nov 2026, imported into Ignition " in c["bibtex"]
    assert "recorded by Ignition, 13 Nov 2026" not in c["text"]


def test_headlines_reach_record_and_artifact_rows(sample):
    lb = sample.get("/api/board/s1-geometrical/leaderboard").json()
    assert lb["records"] and all(r.get("headline") for r in lb["records"])
    art = sample.get("/api/artifacts").json()
    assert all(d.get("headline") for d in art["designs"])


@pytest.mark.parametrize("status,state,phrase", [
    ("matched", "reran-matched", "matched the imported result"),
    ("differs", "reran-differs", "the results differ by up to 0.002"),
    ("failed", "reran-failed", "re-run here failed"),
    ("unstable", "reran-unstable", "not settled"),
    ("unfinished", "reran-partial", "3 of 10 boundaries checked so far"),
    (None, "imported", "not been checked here yet"),
])
def test_every_rerun_status_has_its_own_wording(status, state, phrase):
    s = {"id": "hf-x", "source": "hf", "status": "accepted",
         "reverify": {"status": status, "delta": 0.002, "done": 3, "total": 10} if status else None}
    e = ex.evidence(s)
    assert e["state"] == state and phrase in e["text"]


def test_trace_counts_only_feasible_official_runs_and_is_labelled_self_reported():
    tsv = "step\tfidelity\tdamping\tscore\tfeasible\tnote\n" + "".join(
        f"{i}\tlow\t0.0{i}\t{v}\tyes\tsweep\n" for i, v in enumerate([0.69, 0.6931, 0.6944, 0.6961]))
    t = ex.trace_summary(tsv, tolerance=0.01)
    assert t["self_reported"] and t["improvements"] == [] and t["best_other"]["value"] == 0.6961
    assert t["sentence"].startswith("The submitter's own log")
    assert "None of its runs is a feasible run at the verifier's fidelity" in t["sentence"]
    s = {"status": "accepted", "score": 0.0, "feasibility": 0.30}
    assert "not feasible" in ex.trace_check(t, s, S2)

    v1 = ("step\ttime\tfidelity\tobjective\tscore\tmax_violation\tstatus\tnote\n"
          "1\t2026-11-28T10:00:00Z\tlow_fidelity\t2.9\t0.79\t0.004\tfeasible\t\n"
          "2\t2026-11-28T10:10:00Z\tofficial\t2.6\t0.8222\t0.002\tfeasible\t\n"
          "3\t2026-11-28T10:20:00Z\tofficial\t2.5\t0.8333\t0.02\tinfeasible\t\n"
          "4\t2026-11-28T10:30:00Z\tofficial\t2.5\t0.8322\t0.002\tfeasible\tadd m=3\n")
    t = ex.trace_summary(v1, tolerance=0.01)
    assert [x["value"] for x in t["improvements"]] == [0.8222, 0.8322]
    assert t["duration_s"] == 1800 and t["by_fidelity"] == {"low_fidelity": 1, "official": 3}
    assert ex.trace_check(t, {"status": "accepted", "score": 0.8322, "feasibility": 0.0}, S1) is None
    assert "0.8222" not in ex.trace_check(t, {"status": "accepted", "score": 0.81, "feasibility": 0.0}, S1)


S2E7 = ("environment\tvariant\tfidelity\tstatus\tfeasible\tscore\tobjective\tmax_normalized_violation\tnote\n"
        "macos-arm64\tbaseline\tofficial\tok\tTrue\t0.6955790169539802\t13.9\t0.008\t\n"
        "macos-arm64\tblend-10\tofficial\tok\tTrue\t0.6936004084510176\t13.8\t0.0077\t\n"
        "macos-arm64\tdamp-high-modes\tofficial\tok\tTrue\t0.6955790248733464\t13.9\t0.008\t\n"
        "linux-amd64\tblend-10\tofficial\tok\tTrue\t0.6936004100085861\t13.8\t0.0077\t\n"
        "linux-amd64\tblend-18\tofficial\tfault\t\t\t\t\tWorker exited -9\n")


def test_trace_matches_the_submitted_run_and_hides_invisible_changes():
    """S-2e741a5aca27: the log's linux blend-10 row is the verdict to all 16 digits, and its 'best' moved by 8e-9."""
    verdict = 0.6936004100085861
    t = ex.trace_summary(S2E7, tolerance=0.01, verified=verdict)
    assert len(t["improvements"]) == 1 and t["verdict_run"]["step"] == "linux-amd64 blend-10"
    assert "improved" not in t["sentence"] and "from 0.6956 to 0.6956" not in t["sentence"]
    assert "Its run linux-amd64 blend-10 has the same score as the verifier, 0.6936." in t["sentence"]
    assert ex.trace_check(t, {"status": "accepted", "score": verdict, "feasibility": 0.0077}, S2) is None
    other = ex.trace_summary(S2E7, tolerance=0.01, verified=0.69)
    assert "0.69" in ex.trace_check(other, {"status": "accepted", "score": 0.69, "feasibility": 0.0077}, S2)


def test_number_pairs_and_significant_digits():
    assert ex.num_pair(285.2477, 285.2709) == ("285.2477", "285.2709")
    assert ex.num_pair(285.25, 285.250566)[0] != ex.num_pair(285.25, 285.250566)[1]
    assert ex.sig(1.1730452) == "1.17305" and ex.sig(13.91162) == "13.9116"


def test_static_site_keeps_one_small_copy_of_each_boundary(sample, tmp_path):
    """The static build stores each distinct boundary once, rounded to a millionth of its major radius, and a set
    page finds every stored boundary of the set by key; the server returns one boundary by its index."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import build_static

    d = _files(SAMPLE)["hf-d7c0358b930c"]
    stored = json.loads((d / "submission.json").read_text())
    rel = d.relative_to(SAMPLE).as_posix()
    shapes: dict = {}
    one = build_static.shape_keys({"stored": {"path": f"{rel}/submission.json"}}, SAMPLE, shapes)
    twice = build_static.shape_keys({"stored": {"path": f"{rel}/submission.json"}}, SAMPLE, shapes)
    assert "stored" not in one and one["shapes"] == twice["shapes"] and len(shapes) == len(set(one["shapes"]))
    build_static.write_shapes(tmp_path, shapes)
    for i, k in enumerate(one["shapes"]):
        got = json.loads((tmp_path / "files" / "shapes" / f"{k[:build_static.SHAPE_SHARD]}.json").read_text())[k]
        rc = stored[i]["r_cos"]
        r00 = abs(rc[0][(len(rc[0]) - 1) // 2])
        for key in ("r_cos", "z_sin"):
            assert max(abs(a - b) for ra, rb in zip(got[key], stored[i][key]) for a, b in zip(ra, rb)) <= 1e-6 * r00
        assert sample.get(f"/api/submissions/hf-d7c0358b930c/payload?index={i}").json() == stored[i]
    r = sample.get(f"/api/submissions/hf-d7c0358b930c/payload?index={len(stored)}")
    assert r.status_code == 404 and "payload_index" in r.text


def _page_js(*names: str) -> str:
    """Top-level definitions from web/index.html, to run the page's own number code in node."""
    src = (Path(__file__).parents[1] / "web" / "index.html").read_text()
    out = []
    for n in names:
        i = (src.find(f"\nconst {n} = ") + 1) or src.index(f"\nfunction {n}(") + 1
        j = re.compile(r"\n(?=const |function |async function |/\*|let )").search(src, i).start()
        out.append(src[i:j])
    return "\n".join(out)


def _node(script: str, data) -> list:
    r = subprocess.run(["node", "-e", script], input=json.dumps(data), capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


COMPARE_JS = _page_js("fmt", "numPair", "SCORED_AR", "counts") + """
let buf = ""; process.stdin.on("data", d => buf += d).on("end", () => { const q = JSON.parse(buf);
  const pairs = q.pairs.map(([x, y, d]) => numPair(x, y, d));
  const sets = q.sets.map(st => { const k = st.points.filter(p => counts(p, st));
    return [k.length, k.length ? Math.min(...k.map(p => p[1])) : null, k.length ? Math.max(...k.map(p => p[2])) : null]; });
  console.log(JSON.stringify({pairs, sets})); });
"""


def check_compare_numbers(c, root: Path) -> None:
    """What /compare shows for each record and the one before it, computed by the page's own code: two values
    that differ never print the same, each printed value rounds correctly, and an S3 set's 'that count' figures
    use only boundaries inside the scored region and within the tolerance."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    pairs, sets, truth = [], [], []
    for b in BOARDS.values():
        recs = sorted(c.get(f"/api/board/{b.id}/leaderboard").json()["records"], key=lambda r: r["created"])
        subs = {r["id"]: get(c, r["id"]) for r in recs}
        for prev, r in zip(recs, recs[1:]):
            x, y = subs[r["id"]], subs[prev["id"]]
            keys = (("score", 4),) if b.multi else (("score", 6), ("objective", 5), ("feasibility", 4))
            pairs += [(x[k], y[k], d) for k, d in keys if x[k] is not None and y[k] is not None]
        if b.multi:
            for sid in subs:
                d = _files(root)[sid]
                objs = json.loads((d / "objectives.json").read_text())
                ok = [o for o in objs if pareto.in_box((o[0], o[1])) and o[2] <= b.tolerance]
                truth.append((sid, len(ok), min((o[1] for o in ok), default=None), max((-o[0] for o in ok), default=None)))
                sets.append(c.get(f"/api/submissions/{sid}/set").json())
    out = _node(COMPARE_JS, {"pairs": pairs, "sets": sets})
    for (x, y, _), (sx, sy) in zip(pairs, out["pairs"]):
        if x != y:
            assert sx != sy, (x, y, sx, sy)
        for v, sv in ((x, sx), (y, sy)):
            dec = len(sv.split(".")[1]) if "." in sv else 0
            assert abs(float(sv.replace("−", "-")) - v) <= 0.5 * 10 ** -dec + 1e-15, (v, sv)
    g = lambda v: None if v is None else float(f"{v:.6g}")  # noqa: E731
    for (sid, n, lo, hi), (pn, plo, phi) in zip(truth, out["sets"]):
        assert (pn, plo, phi) == (n, g(lo), g(hi)), (sid, (pn, plo, phi), (n, lo, hi))


def test_compare_numbers_on_the_sample(sample):
    check_compare_numbers(sample, SAMPLE)
    assert _node(COMPARE_JS, {"pairs": [[1.17297206047778, 1.1729894969492944, 5]], "sets": []})["pairs"] == \
        [["1.17297", "1.17299"]]


SECTIONS_JS = _page_js("EX", "compareTargets", "subSections") + """
let buf = ""; process.stdin.on("data", d => buf += d).on("end", () => {
  console.log(JSON.stringify(JSON.parse(buf).map(([s, b, has]) => [subSections(s, b, has), compareTargets(s)]))); });
"""


def check_parity(c, root: Path) -> None:
    """The sections of a submission page follow from its track and data, never from its source: the same entry
    with its source changed gets the same sections and the same entries to compare with."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    cases = []
    for sid in _files(root):
        s = get(c, sid)
        s["payload"] = (s.get("payload") or [])[:1]
        for src in ("hf", "github", "arena"):
            cases.append([{**s, "source": src}, s["board_spec"], {"trace": False, "code": False}])
    out = _node(SECTIONS_JS, cases)
    for i in range(0, len(cases), 3):
        assert out[i] == out[i + 1] == out[i + 2], cases[i][0]["id"]


def test_every_source_gets_the_same_view(sample):
    check_parity(sample, SAMPLE)
    real = {sid: get(sample, sid) for sid in ("hf-78bac4a2c875", "S-d4bb65522d70", "S-2e741a5aca27", "hf-ce3dcfd9032e")}
    for s in real.values():
        s["payload"] = (s.get("payload") or [])[:1]
    out = dict(zip(real, _node(SECTIONS_JS, [[s, s["board_spec"], {}] for s in real.values()])))
    # An S2 import and the owner's pull request on S2: the same sections, the record chart and the comparison
    # with the record included.
    views = {"tiles", "compare", "shape", "torus", "record"}
    assert views <= set(out["hf-78bac4a2c875"][0]) and views <= set(out["S-d4bb65522d70"][0])
    assert set(out["S-d4bb65522d70"][0]) - set(out["hf-78bac4a2c875"][0]) == {"method"}
    today = real["S-d4bb65522d70"]["explain"]["context"]["record_today"]["id"]
    for sid in ("S-d4bb65522d70", "hf-78bac4a2c875"):
        assert any(i == today and "Record" in label for i, label in out[sid][1]), (sid, out[sid][1])
    assert out["S-d4bb65522d70"][1][0] == ["hf-78bac4a2c875", "Parent"]
    assert out["S-2e741a5aca27"][1] == [["hf-ce3dcfd9032e", "Parent and record"]]
    assert not any("Parent" in label for _, label in out["hf-ce3dcfd9032e"][1])
    # No panel stands only to say that data is missing: an import has no constraint values, method or receipt.
    assert not {"method", "noshape"} & set(out["hf-ce3dcfd9032e"][0])
    assert {"checks", "receipt"} <= set(out["hf-ce3dcfd9032e"][0]), "its re-run supplies both"
    assert {"checks", "method", "receipt"} <= set(out["S-2e741a5aca27"][0])


PAGE_JS = _page_js("esc", "fmt", "numS", "sigS", "violS", "minus", "deltaS", "sig3", "sigPair", "niceTicks", "tickFmt", "placeMarks", "markSVG", "traceSVG") + """
let buf = ""; process.stdin.on("data", d => buf += d).on("end", () => { const q = JSON.parse(buf);
  const B = {tolerance: 0.01, robust_margin: 0.008};
  const marks = q.marks.map(m => placeMarks(m.marks, m.obstacles, m.frame));
  console.log(JSON.stringify({viol: q.viol.map(v => violS(v, B)), marks, svg: marks[0].map(markSVG),
    pairs: q.pairs.map(([x, y]) => sigPair(x, y)), small: q.small.map(sig3), tiny: [8.881784197001252e-16, 0.00012].map(numS),
    trace: q.trace.map(x => traceSVG(x.tsv, 600, 260, x.opts))})); });
"""
HIT = lambda a, b: a["x0"] < b["x1"] and b["x0"] < a["x1"] and a["y0"] < b["y1"] and b["y0"] < a["y1"]  # noqa: E731


def test_chart_labels_and_numbers_on_the_page():
    """Labels sit beside their own ring and cover no line, dot or other label; rings that touch share one label;
    a violation that would print as a threshold shows the digits that decide it; the trace names the submitted
    run and the parent, never a "best" that is the parent's."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    line = [{"x0": 0, "x1": 600, "y0": 98, "y1": 102}, {"x0": 548, "x1": 552, "y0": 40, "y1": 102}]
    dots = [{"x0": x - 4, "x1": x + 4, "y0": y - 4, "y1": y + 4} for x, y in ((520, 180), (575, 205), (590, 60))]
    frame = {"x0": 40, "x1": 600, "y0": 10, "y1": 240}
    apart = [{"x": 560, "y": 200, "label": "This entry"}, {"x": 470, "y": 196, "label": "Parent", "dash": True}]
    close = [{"x": 590, "y": 52, "label": "This entry"}, {"x": 584, "y": 50, "label": "Parent", "dash": True}]
    d = _files(SAMPLE)
    tsv4, tsv2 = ((d[k] / "trace.tsv").read_text() for k in ("S-d4bb65522d70", "S-2e741a5aca27"))
    out = _node(PAGE_JS, {"viol": [0.008000009402904773, 0.0091677944, 0.0077, -0.000168, 0.0100423],
                          "pairs": [[6.606214, 6.607286], [0.3303107068760219, 0.3303643252893392], [1.0000001, 1.0000002]],
                          "small": [1.71e-08, 0.0002],
                          "marks": [{"marks": apart, "obstacles": line + dots, "frame": frame},
                                    {"marks": close, "obstacles": line + dots, "frame": frame}],
                          "trace": [{"tsv": tsv4, "opts": {"verified": 0.3303107068760219, "parent": True}},
                                    {"tsv": tsv2, "opts": {"verified": 0.6936004100085861, "parent": True}}]})
    assert out["viol"] == ["0.00800001", "0.0092", "0.0077", "−0.00017", "0.01004"]
    assert out["pairs"] == [["6.60621", "6.60729"], ["0.330311", "0.330364"], ["1.0000001", "1.0000002"]]
    assert out["small"] == ["0.0000000171", "0.0002"] and out["tiny"] == ["8.9 × 10⁻¹⁶", "0.00012"]
    placed = out["marks"][0]
    assert [m["label"] for m in placed] == ["This entry", "Parent"]
    for m, other in ((placed[0], placed[1]), (placed[1], placed[0])):
        b = m["box"]
        assert not any(HIT(b, o) for o in line + dots + [other["box"]]), m
        near = lambda q: math.hypot(max(b["x0"] - q["x"], 0, q["x"] - b["x1"]), max(b["y0"] - q["y"], 0, q["y"] - b["y1"]))  # noqa: E731
        assert near(m) < 40 and near(m) + 4 <= near(other), m
    assert [m["label"] for m in out["marks"][1]] == ["This entry and parent"]
    # A name is drawn from its edge nearest the ring, so it ends where its box ends whatever the text's width.
    for m, svg in zip(placed, out["svg"]):
        b = m["box"]
        x, anchor = re.search(r'<text x="([\d.]+)" y="[\d.]+" text-anchor="(\w+)"', svg).groups()
        edge = {"end": b["x1"], "start": b["x0"], "middle": (b["x0"] + b["x1"]) / 2}[anchor]
        assert abs(float(x) - edge) < 0.1 and (anchor != "end" or b["x1"] < m["x"]) and (anchor != "start" or b["x0"] > m["x"])
    t4, t2 = out["trace"]
    assert ">submitted 0.330311<" in t4 and ">parent 0.330364<" in t4 and ">best " not in t4
    assert ">submitted 0.6936<" in t2 and ">parent 0.695579<" in t2


def test_pages_link_their_code_by_content_hash(sample):
    """Every page carries only its content: the stylesheet and the script are files named by their hash, cached
    for good, and no inline script runs."""
    import hashlib

    page = sample.get("/s/S-2e741a5aca27").text
    assert "<script>" not in page and "<style>" not in page and 'data-mode="path"' in page
    names = re.findall(r'/assets/(app-[0-9a-f]{16}\.(?:js|css))"', page)
    assert sorted(n.rsplit(".", 1)[1] for n in names) == ["css", "js"]
    for name in names:
        r = sample.get(f"/assets/{name}")
        assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
        assert name == f"app-{hashlib.sha256(r.content).hexdigest()[:16]}.{name.rsplit('.', 1)[1]}"
    assert sample.get("/assets/app-0000000000000000.js").status_code == 404


def test_notebooks_are_served_from_the_current_template(sample):
    from arena import notebooks as nb

    for sid, d in _files(SAMPLE).items():
        if not (d / "explore.py").exists():
            continue
        old = (d / "explore.py").read_text()
        s = get(sample, sid)
        if nb.stale(old):
            assert s["repo"]["molab"] is None, sid
        served = sample.get(s["repo"]["notebook"]).text
        assert not nb.stale(served) and "python -m harness.cs reproduce" in served
        assert "_rc.get('second_run')}" not in served
        assert nb.refresh(served) == served
        a, z = nb.data_of(old), nb.data_of(served)
        assert a["boundaries"] == z["boundaries"], sid
        assert a["results"] == z["results"] or (d / "rerun").exists(), sid
        assert z["submission"]["reason"] == (nb.IMPORT_REASON if s["source"] == "hf" else a["submission"]["reason"])
        assert not nb.stale(s["reason"] or "")


@pytest.mark.skipif(not os.environ.get("IGNITION_RECORDS"), reason="set IGNITION_RECORDS to a records clone")
def test_whole_records_repository(tmp_path, monkeypatch):
    """Every claim check above, over every entry of a full records clone."""
    src = Path(os.environ["IGNITION_RECORDS"])
    with _client(tmp_path, monkeypatch, src) as c:
        for sid, d in _files(src).items():
            s = get(c, sid)
            text = " ".join(s["explain"]["summary"])
            assert not BAD.search(text), (sid, text)
            if not BOARDS[s["board"]].multi and (d / "submission.json").exists() and s["status"] == "accepted":
                m, n = _modes(d / "submission.json")
                assert f"m = {m}, n = {n}" in text, sid
        check_s3_fronts(c, src)
        check_s3_counting(c, src)
        check_descriptions(c, src)
        check_traces(c, src)
        check_compare_numbers(c, src)
        check_parity(c, src)
