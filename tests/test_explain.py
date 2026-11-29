"""The generated explanation must state only what the data says.

Most tests build a small records repository from real entries (tests/fixtures/records-sample, copied from the
public records) and read the explanation through the API, then recompute each claim from the files on their own.
Set IGNITION_RECORDS to a full records clone to run the same checks over every entry.
"""

import importlib
import json
import os
import re
import shutil
import subprocess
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
        assert "scored on the Hugging Face leaderboard" in text and "not been checked here" in text
        if b.multi:
            continue
        infeasible = s["feasibility"] is not None and s["feasibility"] > b.tolerance
        assert ("scores 0" in text) == infeasible, sid
        assert ("not feasible" in e["headline"]) == infeasible, sid
        if not infeasible:
            assert ex.sig(s["objective"]) in text and ex.sig(s["score"]) in text
        m, n = _modes(d / "submission.json")
        assert f"m = {m}, n = {n}" in text, sid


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


def test_s3_front_at_the_time_is_recomputed_from_the_files(sample):
    sets = sorted((json.loads((d / "meta.json").read_text())["created"], sid, d) for sid, d in _files(SAMPLE).items()
                  if "s3-mhd-stable" in str(d))
    seen: list = []
    for _, sid, d in sets:
        own = [(x, y) for x, y, _ in _s3_points(d)]
        after = set(pareto.front(pareto.front(seen) + own))
        then = sum(1 for p in set(own) if p in after)
        r = sample.get(f"/api/submissions/{sid}/set").json()
        g = lambda v: float(f"{v:.6g}")  # noqa: E731  (the API rounds to 6 significant digits)
        assert sorted(map(tuple, r["front_before"])) == sorted((g(y), g(-x)) for x, y in pareto.front(seen))
        assert sum(1 for p in r["points"] if p[6]) >= then  # tied duplicates may each count
        e = get(sample, sid)["explain"]
        assert e["context"]["points_on_front_then"] == sum(1 for p in r["points"] if p[6])
        seen += own


def test_s3_growth_shows_digits_that_differ(sample):
    s = get(sample, "hf-d7c0358b930c")
    text = " ".join(s["explain"]["summary"])
    m = re.search(r"grew from ([\d.]+) to ([\d.]+)", text)
    if s["credit"] and s["prev_record"]:
        assert m and m.group(1) != m.group(2), text


def test_s3_robust_counts_only_boundaries_that_count(sample):
    s = get(sample, "hf-306ce78ec45a")
    text = " ".join(s["explain"]["summary"])
    objs = json.loads((_files(SAMPLE)["hf-306ce78ec45a"] / "objectives.json").read_text())
    n_ok = sum(1 for o in objs if o[2] <= S3.tolerance)
    assert n_ok < len(objs)
    assert f"{n_ok:,} count" in text
    if s.get("robust"):
        assert f"The {n_ok:,} that count would still count" in text
        assert "It would still pass" not in text


def test_citation_is_valid_bibtex(sample):
    c = get(sample, "hf-ce3dcfd9032e")["explain"]["citation"]
    bib = c["bibtex"]
    assert re.search(r"^  month = [a-z]{3},$", bib, re.M)
    assert re.search(r"title = \{\{(First|New) S2 record: L\$\\nabla\$B 13\.9116\}\}", bib), bib
    assert "ConStellaration leaderboard on Hugging Face" in bib and "\\url{" in bib
    assert "∇" not in bib and "−" not in bib
    dil = get(sample, "hf-005848d1ec6f")["explain"]["citation"]["bibtex"]
    assert "author = {{DIL (T06)}}" in dil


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


def test_number_pairs_and_significant_digits():
    assert ex.num_pair(285.2477, 285.2709) == ("285.2477", "285.2709")
    assert ex.num_pair(285.25, 285.250566)[0] != ex.num_pair(285.25, 285.250566)[1]
    assert ex.sig(1.1730452) == "1.17305" and ex.sig(13.91162) == "13.9116"


@pytest.mark.skipif(not os.environ.get("IGNITION_RECORDS"), reason="set IGNITION_RECORDS to a records clone")
def test_whole_records_repository(tmp_path, monkeypatch):
    src = Path(os.environ["IGNITION_RECORDS"])
    with _client(tmp_path, monkeypatch, src) as c:
        for sid, d in _files(src).items():
            s = get(c, sid)
            text = " ".join(s["explain"]["summary"])
            assert not BAD.search(text), (sid, text)
            if not BOARDS[s["board"]].multi and (d / "submission.json").exists():
                m, n = _modes(d / "submission.json")
                assert f"m = {m}, n = {n}" in text, sid
