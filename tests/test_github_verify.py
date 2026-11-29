"""A pull request travels gate -> run -> land and ends as the same commit the server would write."""

import json

import pytest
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


def make_pr(tmp: Path, handle="alice", extra=None, meta=None):
    repo = RecordsRepo(tmp / "records")
    base = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "-b", "pr")
    d = repo.path / "submissions/s2-simple-to-build/2026/11/S-0123456789ab"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": "S-0123456789ab", "board": "s2-simple-to-build", "handle": handle,
                                             "agent": "claude-code", "model": "m", "created": 1795900000.0,
                                             "description": "test", **(meta or {})}))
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
    import hashlib
    prov = json.loads((repo.path / rel / "verification" / "provenance.json").read_text())
    attested = hashlib.sha256((rcdir / "part-000.json").read_bytes()).hexdigest()
    assert prov["files"] == {"part-000.json": attested} == {"part-000.json": hashlib.sha256(signed.read_bytes()).hexdigest()}
    assert "verification/provenance.json" in repo.git("ls-files", str(rel)), "committed with the verdict"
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


def _land_fixture(tmp_path, author_id):
    repo, base, head, rel = make_pr(tmp_path)
    work = tmp_path / "pr"
    work.mkdir(exist_ok=True)
    for name in ("meta.json", "submission.json", "METHOD.md"):
        (work / name).write_text(repo.git("show", f"{head}:{rel}/{name}"))
    rcdir = tmp_path / "receipts" / "S-0123456789ab"
    gv.run_dir(str(work), "s2-simple-to-build", str(rcdir / "part-000.json"))
    (rcdir / "submission.ref.json").write_text(json.dumps({"dir": str(rel)}))
    return repo, base, head, rel


def test_land_records_the_verified_account_and_pull_request(tmp_path):
    repo, base, head, rel = _land_fixture(tmp_path, 4242)
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
    ids = repo.identities()
    assert ids == {"alice": {"login": "alice", "id": 4242, "first_pull_request": 7, "latest_pull_request": 7}}
    hist = repo.history(str(rel))
    assert [h["subject"] for h in hist][0] == "submit"
    verdict = hist[-1]["trailers"]
    assert verdict["Pull-Request"] == ["#7"] and verdict["Verified-Author"] == ["alice (GitHub id 4242)"]
    assert "Verdict" in verdict and verdict["Co-Authored-By"][0].endswith("<agents@ignition.cafe>")
    assert hist[-1]["email"] == "4242+alice@users.noreply.github.com"
    merge = repo.git("log", "--merges", "-1", "--format=%B")
    assert "Co-authored-by: alice <4242+alice@users.noreply.github.com>" in merge


def test_an_identical_payload_is_refused_before_merging(tmp_path):
    repo, base, head, rel = _land_fixture(tmp_path, 4242)
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
    main = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "-b", "pr2")
    d2 = repo.path / "submissions/s2-simple-to-build/2026/11/S-0123456789ac"
    d2.mkdir(parents=True)
    meta = json.loads((repo.path / rel / "meta.json").read_text()) | {"id": "S-0123456789ac"}
    (d2 / "meta.json").write_text(json.dumps(meta))
    (d2 / "submission.json").write_text(json.dumps(BOUNDARY))
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "again")
    head2 = repo.git("rev-parse", "HEAD").strip()
    work2 = tmp_path / "pr2"
    work2.mkdir()
    for name in ("meta.json", "submission.json"):
        (work2 / name).write_text((d2 / name).read_text())
    sh(repo.path, "git", "checkout", "-q", "main")
    rc2 = tmp_path / "receipts2" / "S-0123456789ac"
    gv.run_dir(str(work2), "s2-simple-to-build", str(rc2 / "part-000.json"))
    (rc2 / "submission.ref.json").write_text(json.dumps({"dir": "submissions/s2-simple-to-build/2026/11/S-0123456789ac"}))
    try:
        gv.land(str(repo.path), 8, head2, str(tmp_path / "receipts2"), "alice", 4242)
    except SystemExit as e:
        assert "identical to S-0123456789ab" in str(e)
    else:
        raise AssertionError("land accepted a duplicate")
    assert repo.git("rev-parse", "HEAD").strip() == main


def test_a_login_cannot_change_hands(tmp_path):
    repo, base, head, rel = _land_fixture(tmp_path, 4242)
    (repo.path / "identities" / "github").mkdir(parents=True)
    (repo.path / "identities" / "github" / "alice.json").write_text(json.dumps({"login": "alice", "id": 1}))
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=e", "-c", "user.email=e@x", "commit", "-q", "-m", "registry")
    new_base = repo.git("rev-parse", "HEAD").strip()
    res = gv.gate(str(repo.path), new_base, head, "alice", author_id=4242)
    assert not res["ok"] and any("belongs to the GitHub account with id 1" in e for e in res["errors"])
    try:
        gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
    except SystemExit as e:
        assert "proved for GitHub id 1" in str(e)
    else:
        raise AssertionError("land accepted a login that changed hands")
    assert repo.identities()["alice"]["id"] == 1


def test_a_photo_that_cannot_be_fetched_falls_back_to_initials(tmp_path, monkeypatch):
    import sys

    import httpx

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import build_static

    class Ok:
        status_code, headers, content = 200, {"content-type": "image/png"}, b"\x89PNG"

    def fake_get(url, **kw):
        if "u/1?" in url:
            return Ok()
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", fake_get)
    d = {"github": {"a": {"login": "a", "id": 1, "avatar": "https://avatars.githubusercontent.com/u/1?v=4&s=96"},
                    "b": {"login": "b", "id": 2, "avatar": "https://avatars.githubusercontent.com/u/2?v=4&s=96"}}}
    out = build_static.local_avatars(d, tmp_path)
    assert out["github"]["a"]["avatar"] == "/avatars/1.png" and (tmp_path / "avatars" / "1.png").read_bytes() == b"\x89PNG"
    assert out["github"]["b"]["avatar"] is None


def test_a_pull_request_landing_in_another_month_keeps_its_folder(tmp_path):
    """Land records the landing time; the verdict still goes into the folder the pull request named."""
    repo = RecordsRepo(tmp_path / "records")
    sh(repo.path, "git", "checkout", "-q", "-b", "pr")
    rel = Path("submissions/s2-simple-to-build/2025/01/S-00000000beef")
    d = repo.path / rel
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": "S-00000000beef", "board": "s2-simple-to-build", "handle": "alice",
                                             "agent": "claude-code", "model": "m", "created": 1736000000.0,
                                             "description": "old folder"}))
    (d / "submission.json").write_text(json.dumps(BOUNDARY))
    (d / "METHOD.md").write_text("Old folder.\n")
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "submit")
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    _land_one(tmp_path, repo, head, rel, pr=9)
    metas = [p for p in repo.git("ls-files").split() if p.endswith("S-00000000beef/meta.json")]
    assert metas == [f"{rel}/meta.json"] and (d / "receipt.json").exists()


@pytest.mark.parametrize("field,value", [
    ("agent", "claude-code\nPull-Request: #1"),
    ("model", "m\nCo-authored-by: Linus Torvalds <1024025+torvalds@users.noreply.github.com>"),
    ("description", "fine\r\nVerified-Author: torvalds (GitHub id 1024025)"),
    ("lease", "L-1\u2028Receipt: 0"),
])
def test_gate_refuses_line_breaks_that_would_forge_trailers(tmp_path, field, value):
    repo, base, head, _ = make_pr(tmp_path, meta={field: value})
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"]
    assert any(f"{field} must be a single line" in e for e in res["errors"]), res["errors"]


def test_gate_accepts_only_plain_files(tmp_path):
    repo, base, head, rel = make_pr(tmp_path)
    sh(repo.path, "git", "checkout", "-q", "pr")
    (repo.path / rel / "METHOD.md").unlink()
    (repo.path / rel / "METHOD.md").symlink_to("../../../../../README.md")
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "link")
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"]
    assert any("must be a plain file" in e for e in res["errors"]), res["errors"]


def _s3_set(k: int, n: int = 64) -> list[dict]:
    out = []
    for i in range(n):
        rc = [[0.0] * 9 for _ in range(5)]
        zs = [[0.0] * 9 for _ in range(5)]
        rc[0][4], rc[1][4], zs[1][4] = 1.0, 0.15, 0.15
        rc[2][4] = 0.0001 * i + 0.01 * k
        out.append({"r_cos": rc, "z_sin": zs, "n_field_periods": 3, "is_stellarator_symmetric": True})
    return out


def make_pr_dirs(tmp: Path, subs, files=None, handle="alice"):
    """A pull request adding one directory per (board, id, payload) and any extra files under the first one."""
    repo = RecordsRepo(tmp / "records")
    base = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "-b", "pr")
    rels = []
    for board, sid, payload in subs:
        d = repo.path / "submissions" / board / "2026" / "11" / sid
        d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps({"id": sid, "board": board, "handle": handle, "agent": "claude-code",
                                                 "model": "m", "created": 1795900000.0, "description": "test"}))
        (d / "submission.json").write_text(json.dumps(payload))
        rels.append(d.relative_to(repo.path))
    for name, body in (files or {}).items():
        f = repo.path / rels[0] / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(body if isinstance(body, bytes) else body.encode())
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "submit")
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    return repo, base, head, rels


def test_jobs_are_sized_from_a_payload_that_passed_the_schema(tmp_path):
    """1000 entries is not an S3 set (at most 64): it takes one job, which records the schema rejection."""
    repo, base, head, _ = make_pr_dirs(tmp_path, [("s3-mhd-stable", "S-0000000000a1", [BOUNDARY] * 1000)])
    res = gv.gate(str(repo.path), base, head, "alice")
    assert res["ok"], res["errors"]
    assert len(res["jobs"]) == 1 and res["submissions"][0]["boundaries"] == 1


def test_a_pull_request_gets_at_most_max_jobs(tmp_path):
    import yaml

    subs = [("s3-mhd-stable", f"S-0000000000b{k}", _s3_set(k)) for k in range(3)]
    repo, base, head, _ = make_pr_dirs(tmp_path, subs)
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"] and res["jobs"] == []
    assert any(f"at most {gv.MAX_JOBS} per pull request" in e for e in res["errors"]), res["errors"]
    two = make_pr_dirs(tmp_path / "two", subs[:2])
    res = gv.gate(str(two[0].path), two[1], two[2], "alice")
    assert res["ok"] and len(res["jobs"]) == 8 == gv.MAX_JOBS
    wf = yaml.safe_load((Path(gv.__file__).parent.parent / "records-workflows" / "verify.yml").read_text())
    assert wf["jobs"]["verify"]["strategy"]["max-parallel"] == gv.PARALLEL < gv.MAX_JOBS


def test_gate_caps_bytes_per_submission_and_files_under_code(tmp_path, monkeypatch):
    code = {f"code/step{i}.py": "print(1)\n" for i in range(gv.MAX_CODE_FILES + 1)}
    repo, base, head, rels = make_pr_dirs(tmp_path, [("s2-simple-to-build", "S-0000000000c1", BOUNDARY)], code)
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"] and any(f"at most {gv.MAX_CODE_FILES} files under code/" in e for e in res["errors"])
    monkeypatch.setattr(gv, "SUBMISSION_LIMIT", 600)
    repo, base, head, rels = make_pr_dirs(tmp_path / "big", [("s2-simple-to-build", "S-0000000000c2", BOUNDARY)],
                                          {"trace.tsv": "x" * 500})
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"] and any("bytes in all, limit 600" in e for e in res["errors"]), res["errors"]


@pytest.mark.parametrize("name,body,why", [
    ("code/..x", "x", "not an allowed file name"),
    ("code/.hidden", "x", "not an allowed file name"),
    ("trace.tsv", b"\xff\xfe binary", "UTF-8 text"),
])
def test_gate_refuses_files_land_could_not_write_or_read(tmp_path, name, body, why):
    repo, base, head, _ = make_pr_dirs(tmp_path, [("s2-simple-to-build", "S-0000000000d1", BOUNDARY)], {name: body})
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"] and any(why in e for e in res["errors"]), res["errors"]
