"""A pull request travels gate -> run -> land and ends as the same commit the server would write."""

import json
import os
import subprocess
from pathlib import Path

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import github_verify as gv  # noqa: E402
from arena.repo import RecordsRepo  # noqa: E402

BOUNDARY = {"r_cos": [[0, 0, 1.0, 0.05, 0], [0, 0.02, 0.15, 0.01, 0]],
            "z_sin": [[0, 0, 0, -0.05, 0], [0, 0.01, 0.15, 0.01, 0]], "n_field_periods": 3,
            "is_stellarator_symmetric": True}


def sh(cwd, *args):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def make_pr(tmp: Path, handle="alice", extra=None):
    repo = RecordsRepo(tmp / "records")
    base = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "-b", "pr")
    d = repo.path / "submissions/s2-simple-to-build/2026/11/S-0123456789ab"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": "S-0123456789ab", "board": "s2-simple-to-build", "handle": handle,
                                             "agent": "claude-code", "model": "m", "created": 1795900000.0,
                                             "description": "test"}))
    (d / "submission.json").write_text(json.dumps(BOUNDARY))
    (d / "METHOD.md").write_text("Perturbed the seed.\n")
    if extra:
        (repo.path / extra).write_text("x")
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "submit")
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    return repo, base, head, d.relative_to(repo.path)


def test_gate_accepts_one_new_submission(tmp_path):
    repo, base, head, rel = make_pr(tmp_path)
    res = gv.gate(str(repo.path), base, head, "alice")
    assert res["ok"], res["errors"]
    assert res["submissions"] == [{"dir": str(rel), "board": "s2-simple-to-build", "id": "S-0123456789ab",
                                   "boundaries": 1}]
    assert res["jobs"] == [{**res["submissions"][0], "part": 0, "parts": 1}]


def test_gate_refuses_wrong_author_and_stray_files(tmp_path):
    repo, base, head, _ = make_pr(tmp_path, extra="README.md")
    res = gv.gate(str(repo.path), base, head, "mallory")
    assert not res["ok"]
    assert any("README.md" in e for e in res["errors"])
    assert any("pull request is by mallory" in e for e in res["errors"])


def test_run_and_land_write_the_verdict(tmp_path):
    repo, base, head, rel = make_pr(tmp_path)
    work = tmp_path / "pr"
    work.mkdir()
    for name in ("meta.json", "submission.json", "METHOD.md"):
        (work / name).write_text(repo.git("show", f"{head}:{rel}/{name}"))
    rcdir = tmp_path / "receipts" / "S-0123456789ab"
    rc = gv.run_dir(str(work), "s2-simple-to-build", str(rcdir / "part-000.json"))
    assert rc["second"]["match"]
    (rcdir / "submission.ref.json").write_text(json.dumps({"dir": str(rel)}))
    # What the land job keeps in the same working tree: the pinned code checkout, receipts, its own output.
    code = repo.path / "ignition"
    subprocess.run(["git", "init", "-q", str(code)], check=True)
    (code / "x.py").write_text("")
    sh(code, "git", "add", "x.py")
    sh(code, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "code")
    (repo.path / "receipts").mkdir()
    (repo.path / "receipts" / "r.json").write_text("{}")
    (repo.path / "landed.json").write_text("")
    out = gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"))
    assert out[0]["status"] in ("accepted", "rejected") and out[0]["commit_sha"]
    tracked = repo.git("ls-files").split()
    assert not [f for f in tracked if f.split("/")[0] in ("ignition", "receipts", "landed.json")], tracked
    receipt = json.loads((repo.path / rel / "receipt.json").read_text())
    signed = repo.path / rel / "verification" / "part-000.json"
    assert signed.read_bytes() == (rcdir / "part-000.json").read_bytes(), "the attested bytes are kept unchanged"
    assert receipt["status"] == out[0]["status"]
    log = repo.git("log", "--format=%s", "-3")
    assert "Merge pull request #7" in log
    assert repo.git("merge-base", "--is-ancestor", head, "HEAD") == ""


def test_a_large_set_is_split_and_merged_in_order(tmp_path):
    """An S3 set runs as several jobs; land merges the parts back in boundary order and refuses a missing part."""
    import random

    from arena import verifier
    from arena.boards import BOARDS

    rnd = random.Random(4)
    def b(i):
        rc = [[0.0] * 9 for _ in range(5)]; zs = [[0.0] * 9 for _ in range(5)]
        rc[0][4], rc[1][4], zs[1][4] = 1.0, 0.15, 0.15
        rc[2][4] = 0.003 * rnd.uniform(-1, 1) + 0.0001 * i
        return {"r_cos": rc, "z_sin": zs, "n_field_periods": 3, "is_stellarator_symmetric": True}
    payload = [b(i) for i in range(gv.PART + 3)]
    work = tmp_path / "in"
    work.mkdir()
    (work / "submission.json").write_text(json.dumps(payload))
    parts = -(-len(payload) // gv.PART)
    out = tmp_path / "receipts" / "S-0000000000aa"
    for k in range(parts):
        gv.run_dir(str(work), "s3-mhd-stable", str(out / f"part-{k:03d}.json"), k, parts, workers=2)
    merged = gv._merge(sorted(out.glob("part-*.json")))
    whole = verifier.run(BOARDS["s3-mhd-stable"], verifier.canonical_payload(payload, BOARDS["s3-mhd-stable"]))
    assert merged["status"] == "ok" and merged["second"]["match"]
    assert merged["results"] == whole.results, "parts merge to exactly what one run of the whole set gives"


def test_land_refuses_a_submission_with_a_missing_part(tmp_path):
    repo, base, head, rel = make_pr(tmp_path)
    out = tmp_path / "receipts" / "S-0123456789ab"
    out.mkdir(parents=True)
    (out / "part-000.json").write_text(json.dumps({"status": "ok", "part": 0, "parts": 2, "results": [],
                                                   "second": {"match": True}}))
    (out / "submission.ref.json").write_text(json.dumps({"dir": str(rel)}))
    before = repo.git("rev-parse", "HEAD").strip()
    try:
        gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"))
    except SystemExit as e:
        assert "1 of 2 parts" in str(e)
    else:
        raise AssertionError("landed an incomplete submission")
    assert repo.git("rev-parse", "HEAD").strip() == before


def _land_one(tmp_path, repo, head, rel, pr=7):
    work = tmp_path / f"pr{pr}"
    work.mkdir()
    for name in ("meta.json", "submission.json", "METHOD.md"):
        (work / name).write_text(repo.git("show", f"{head}:{rel}/{name}"))
    rcdir = tmp_path / f"receipts{pr}" / rel.name
    gv.run_dir(str(work), "s2-simple-to-build", str(rcdir / "part-000.json"))
    (rcdir / "submission.ref.json").write_text(json.dumps({"dir": str(rel)}))
    return gv.land(str(repo.path), pr, head, str(tmp_path / f"receipts{pr}"))


def test_a_backdated_submission_is_ordered_by_when_it_landed(tmp_path):
    import time

    repo, base, head, rel = make_pr(tmp_path)  # meta.created is 1795900000, set by the submitter
    meta = json.loads(repo.git("show", f"{head}:{rel}/meta.json"))
    meta["created"] = 1.0  # claims to predate everything
    t0 = time.time()
    sh(repo.path, "git", "checkout", "-q", "pr")
    (repo.path / rel / "meta.json").write_text(json.dumps(meta))
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-qam", "backdate")
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    _land_one(tmp_path, repo, head, rel)
    landed = json.loads((repo.path / rel / "meta.json").read_text())
    assert landed["created"] >= t0, "the trusted landing time replaces the claimed one"
    assert repo.entries()[-1]["meta"]["id"] == "S-0123456789ab", "it replays after everything already landed"


def test_gate_refuses_a_payload_already_in_the_records(tmp_path):
    repo, base, head, rel = make_pr(tmp_path)
    _land_one(tmp_path, repo, head, rel)
    base2 = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "-b", "pr2")
    d = repo.path / "submissions/s2-simple-to-build/2026/11/S-0123456789cd"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": "S-0123456789cd", "board": "s2-simple-to-build", "handle": "alice",
                                             "agent": "claude-code", "model": "m", "created": 2.0, "description": "copy"}))
    (d / "submission.json").write_text(json.dumps(BOUNDARY))
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "copy")
    head2 = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    res = gv.gate(str(repo.path), base2, head2, "alice")
    assert not res["ok"] and any("already in the records as S-0123456789ab" in e for e in res["errors"])


def test_gate_checks_meta_strictly_and_limits_active_pull_requests(tmp_path):
    repo, base, head, rel = make_pr(tmp_path)
    d = {"dir": str(rel), "board": "s2-simple-to-build", "id": "S-0123456789ab"}
    good = json.loads(repo.git("show", f"{head}:{rel}/meta.json"))
    assert gv.check_meta(good, d, "alice", 1) == []
    for bad, why in (({**good, "visibility": "private"}, "visibility"), ({**good, "score": 1.0}, "unknown field"),
                     ({**good, "created": "yesterday"}, "wrong type"), ({**good, "agent": ""}, "agent"),
                     ({**good, "description": "x" * 3000}, "longer than"), ({**good, "n_boundaries": 2}, "boundaries"),
                     ({**good, "parent": "../../x"}, "parent")):
        assert any(why in e for e in gv.check_meta(bad, d, "alice", 1)), why
    assert gv.gate(str(repo.path), base, head, "alice", active=1)["ok"]
    res = gv.gate(str(repo.path), base, head, "alice", active=2)
    assert not res["ok"] and any("at most 2" in e for e in res["errors"])
