"""A published technical note is cut at a day, so a submission that arrives later does not rewrite it."""

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

from arena import reports
from arena.repo import RecordsRepo

ROOT = Path(__file__).resolve().parent.parent
BOARD = "s3-mhd-stable"
SLUG = "note-001-own-hypervolume"
NOTE = """---
kind: note
number: 1
title: Ranking by own hypervolume does not reward moving the frontier
published: 2026-11-28
status: published
summary: A note.
authors: [Ignition editors]
boards: [s3-mhd-stable]
---

## Summary

We replayed all 3<!--=note_001.accepted_submissions--> accepted submissions from 2<!--=note_001.solvers--> solvers.
"""


def _analysis():
    spec = importlib.util.spec_from_file_location("note_001_s3_credit", ROOT / "analysis" / "note_001_s3_credit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _submit(repo, sid: str, handle: str, when: str, points: list[tuple[float, float]]) -> None:
    """One accepted import as the records keep it: `when` is UTC, points are (-L_gradB, aspect ratio)."""
    t = datetime.fromisoformat(when).replace(tzinfo=timezone.utc).timestamp()
    d = repo.path / "submissions" / BOARD / when[:4] / when[5:7] / sid
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": sid, "board": BOARD, "source": "hf", "handle": handle,
                                             "created": t, "visibility": "public"}))
    (d / "receipt.json").write_text(json.dumps({"status": "accepted"}))
    (d / "objectives.json").write_text(json.dumps([[x, y, 0.0, 0] for x, y in points]))


def _records(tmp_path):
    repo = RecordsRepo(tmp_path / "records")
    _submit(repo, "hf-a", "hf:ada", "2025-07-02T10:00:00", [(-4.0, 9.0)])
    _submit(repo, "hf-b", "hf:bob", "2026-11-25T17:57:40", [(-5.0, 8.0), (-3.0, 6.0)])
    _submit(repo, "hf-c", "hf:ada", "2026-11-28T23:30:00", [(-6.0, 10.0)])
    folder = repo.path / "reports" / SLUG
    folder.mkdir(parents=True)
    (folder / "report.md").write_text(NOTE)
    return repo, folder


def _files(folder: Path) -> dict[str, str]:
    return {str(f.relative_to(folder)): f.read_text() for f in sorted(folder.rglob("*")) if f.is_file()}


def test_until_keeps_the_day_itself_and_drops_what_came_after(tmp_path):
    repo, _ = _records(tmp_path)
    _submit(repo, "hf-d", "hf:cy", "2026-11-29T00:00:00", [(-9.0, 5.0)])
    _submit(repo, "hf-e", "hf:cy", "2026-12-17T14:46:14", [(-9.5, 5.0)])
    note = _analysis()
    everything, _ = note.from_records(repo.path)
    assert [s["id"] for s in everything] == ["hf-a", "hf-b", "hf-c", "hf-d", "hf-e"]
    cut, points = note.from_records(repo.path, "2026-11-28")
    assert [s["id"] for s in cut] == ["hf-a", "hf-b", "hf-c"]
    assert set(points) == {"hf-a", "hf-b", "hf-c"}
    assert [s["id"] for s in note.from_records(repo.path, "2026-11-25")[0]] == ["hf-a", "hf-b"]


def test_a_note_is_cut_at_its_period_or_the_day_it_was_published():
    assert reports.cut_of({"published": "2026-11-28"}) == "2026-11-28"
    assert reports.cut_of({"published": "2026-11-28", "period": "2025-07-02 to 2026-11-25"}) == "2026-11-25"
    assert reports.cut_of({"status": "draft"}) is None
    assert reports.cut_of({"published": "soon"}) is None
    assert reports.cut_of({"published": "2026-11-28", "period": "November"}) == "2026-11-28"


def test_a_later_submission_does_not_rewrite_a_published_note(tmp_path):
    repo, folder = _records(tmp_path)
    assert f"reports/{SLUG}/data/note_001.json" in reports.build(repo, slug=SLUG)
    assert reports.build(repo, slug=SLUG, check=True) == []
    published = _files(folder)
    assert json.loads(published["data/note_001.json"])["accepted_submissions"] == 3

    _submit(repo, "hf-late", "hf:cy", "2026-12-17T14:46:14", [(-9.5, 5.0)])   # a new solver takes the front
    assert reports.build(repo, slug=SLUG, check=True) == []
    reports.build(repo, slug=SLUG)
    assert _files(folder) == published


def test_a_change_to_the_records_of_its_time_still_fails_the_check(tmp_path):
    repo, _ = _records(tmp_path)
    reports.build(repo, slug=SLUG)
    _submit(repo, "hf-found", "hf:cy", "2026-11-20T09:00:00", [(-9.5, 5.0)])   # an import found later, made before
    stale = reports.build(repo, slug=SLUG, check=True)
    assert f"reports/{SLUG}/data/note_001.json" in stale
    assert any("accepted_submissions: text says '3', data gives '4'" in s for s in stale)


def test_a_draft_note_follows_the_records_as_they_are(tmp_path):
    repo, folder = _records(tmp_path)
    (folder / "report.md").write_text(NOTE.replace("published: 2026-11-28\nstatus: published", "status: draft"))
    _submit(repo, "hf-late", "hf:cy", "2026-12-17T14:46:14", [(-9.5, 5.0)])
    reports.build(repo, slug=SLUG)
    assert json.loads((folder / "data" / "note_001.json").read_text())["accepted_submissions"] == 4
