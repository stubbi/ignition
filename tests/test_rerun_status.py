"""The re-run of an imported result shows on every list, not only on the submission's own page.

The store keeps the re-run summary in its `rerun` column. Lists used to look for a `reverify` column that does not
exist, so the home page said "0 records checked here" while /rerun showed every S1 and S2 entry re-run.
"""

import os

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import verdicts  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.engine import Engine, _check  # noqa: E402
from arena.repo import RecordsRepo, reindex  # noqa: E402
from arena.store import Store  # noqa: E402
from tests.test_rerun import _boundary, _cycle, _hf, _repo  # noqa: E402


def _indexed(tmp_path, repo: RecordsRepo) -> tuple[Store, Engine]:
    store = Store(str(tmp_path / "index.db"))
    reindex(repo, store)
    return store, Engine(store, workers=1)


def test_summary_status_names_every_state():
    assert verdicts.summary_status(None) is None
    assert verdicts.summary_status({}) is None
    assert verdicts.summary_status({"state": "match"}) == "matched"
    assert verdicts.summary_status({"state": "pending"}) == "pending"
    assert verdicts.summary_status({"state": "partial"}) == "partial"
    assert verdicts.summary_status({"state": "issues", "differs": 1, "fails": 0, "unstable": 0}) == "differs"
    assert verdicts.summary_status({"state": "issues", "differs": 0, "fails": 2, "unstable": 0}) == "failed"
    assert verdicts.summary_status({"state": "issues", "differs": 0, "fails": 0, "unstable": 1}) == "unstable"
    assert verdicts.summary_status({"state": "issues", "differs": 0, "fails": 0, "unstable": 0}) == "unfinished"
    assert verdicts.summary_status('{"state": "match"}') == "matched", "the store hands the column over as text"


def test_a_row_from_the_store_counts_like_the_submission_page():
    row = {"status": "accepted", "source": "hf", "receipt": None, "rerun": '{"state": "match", "done": 1, "total": 1}'}
    assert verdicts.kind(row) == "verified"
    assert verdicts.kind({**row, "rerun": None}) == "hf"
    assert verdicts.kind({**row, "rerun": '{"state": "partial", "done": 3, "total": 9}'}) == "hf"
    assert verdicts.kind({**row, "rerun": '{"state": "issues", "differs": 1}'}) == "hf-differs"
    assert _check(row)[0] == "matched"
    assert _check({**row, "rerun": None})[0] == "pending"
    assert _check({"source": "github", "receipt": 1})[0] == "here"


def test_lists_show_the_rerun_before_and_after(tmp_path):
    repo = _repo(tmp_path)
    s2, s3 = BOARDS["s2-simple-to-build"], BOARDS["s3-mhd-stable"]
    store, engine = _indexed(tmp_path, repo)
    assert [r["check"] for r in engine.records(s3)] == ["pending"], "imported and not re-run yet"
    assert {p["check"] for p in engine.progress(s2)["points"]} == {"pending"}
    assert verdicts.counts(store.q("SELECT * FROM submissions WHERE status='accepted'"))["verified"] == 0

    _cycle(repo, tmp_path)
    (tmp_path / "after").mkdir()
    store, engine = _indexed(tmp_path / "after", repo)
    recs = engine.records(s3)
    assert [r["check"] for r in recs] == ["matched"]
    assert recs[0]["reverify"]["status"] == "matched" and recs[0]["reverify"]["done"] == recs[0]["reverify"]["total"]
    assert "rerun" not in recs[0], "lists carry the status, not the raw column"
    assert engine.progress(s3)["records"][0]["check"] == "matched"
    assert {p["check"] for p in engine.progress(s2)["points"]} == {"matched"}
    rows = store.q("SELECT * FROM submissions WHERE status='accepted'")
    assert verdicts.counts(rows)["verified"] == len(rows) == 3, "the home page's count and the lists agree"


def test_a_rerun_that_differs_is_not_counted_as_checked(tmp_path):
    repo = RecordsRepo(tmp_path / "records")
    _hf(repo, "hf-s2x", "s2-simple-to-build", [_boundary(3)], 1751000000.0, tamper=0.25)
    _cycle(repo, tmp_path)
    store, engine = _indexed(tmp_path, repo)
    rows = store.q("SELECT * FROM submissions WHERE id='hf-s2x'")
    assert verdicts.kind(rows[0]) == "hf-differs"
    recs = engine.records(BOARDS["s2-simple-to-build"])
    assert [r["check"] for r in recs if r["id"] == "hf-s2x"] in ([], ["differs"])
