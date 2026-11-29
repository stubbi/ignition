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


def make_pr(tmp: Path, handle="alice", extra=None, meta=None, message="submit", git_author="alice"):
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
    sh(repo.path, "git", "-c", f"user.name={git_author}", "-c", "user.email=a@x", "commit", "-q", "-m", message)
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    return repo, base, head, d.relative_to(repo.path)


def test_gate_accepts_one_new_submission(tmp_path):
    repo, base, head, rel = make_pr(tmp_path)
    res = gv.gate(str(repo.path), base, head, "alice")
    assert res["ok"], res["errors"]
    assert res["submissions"] == [{"dir": str(rel), "board": "s2-simple-to-build", "id": "S-0123456789ab",
                                   "boundaries": 1, "workers": 4, "run_s": gv.SECONDS_PER_RUN}]
    assert res["jobs"] == [{**res["submissions"][0], "part": 0, "parts": 1, "slot": "short-0", "minutes": 8}]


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
    before = repo.git("rev-parse", "HEAD").strip()
    out = gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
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
    assert repo.git("rev-list", f"{before}..HEAD").split() == [out[0]["commit_sha"]], "one new commit"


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
    payload = [b(i) for i in range(19)]
    work = tmp_path / "in"
    work.mkdir()
    (work / "submission.json").write_text(json.dumps(payload))
    parts = 2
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
        gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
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
    return gv.land(str(repo.path), pr, head, str(tmp_path / f"receipts{pr}"), "alice", 4242)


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


@pytest.mark.parametrize("copy", [BOUNDARY, {**BOUNDARY, "n_periodicity": 1}, {**BOUNDARY, "n_periodicity": None}],
                         ids=["same", "n_periodicity added", "n_periodicity null"])
def test_gate_refuses_a_payload_already_in_the_records(tmp_path, copy):
    """n_periodicity does not change the shape, so a copy that adds it is still a copy."""
    repo, base, head, rel = make_pr(tmp_path)
    _land_one(tmp_path, repo, head, rel)
    base2 = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "-b", "pr2")
    d = repo.path / "submissions/s2-simple-to-build/2026/11/S-0123456789cd"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": "S-0123456789cd", "board": "s2-simple-to-build", "handle": "alice",
                                             "agent": "claude-code", "model": "m", "created": 2.0, "description": "copy"}))
    (d / "submission.json").write_text(json.dumps(copy))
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


def _land_fixture(tmp_path, message="submit", author="alice"):
    repo, base, head, rel = make_pr(tmp_path, message=message, git_author=author)
    work = tmp_path / "pr"
    work.mkdir(exist_ok=True)
    for name in ("meta.json", "submission.json", "METHOD.md"):
        (work / name).write_text(repo.git("show", f"{head}:{rel}/{name}"))
    rcdir = tmp_path / "receipts" / "S-0123456789ab"
    gv.run_dir(str(work), "s2-simple-to-build", str(rcdir / "part-000.json"))
    (rcdir / "submission.ref.json").write_text(json.dumps({"dir": str(rel)}))
    return repo, base, head, rel


def test_land_records_the_verified_account_and_pull_request(tmp_path):
    repo, base, head, rel = _land_fixture(tmp_path)
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
    ids = repo.identities()
    assert ids == {"alice": {"login": "alice", "id": 4242, "first_pull_request": 7, "latest_pull_request": 7}}
    hist = repo.history(str(rel))
    assert len(hist) == 1 and hist[0]["subject"] != "submit", "the pull request's own commit stays off main"
    verdict = hist[-1]["trailers"]
    assert verdict["Pull-Request"] == ["#7"] and verdict["Verified-Author"] == ["alice (GitHub id 4242)"]
    assert "Verdict" in verdict and verdict["Co-Authored-By"][0].endswith("<agents@ignition.cafe>")
    assert hist[-1]["email"] == "4242+alice@users.noreply.github.com"


def test_an_identical_payload_is_refused_before_merging(tmp_path):
    repo, base, head, rel = _land_fixture(tmp_path)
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
    repo, base, head, rel = _land_fixture(tmp_path)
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


def test_the_build_writes_proved_photos_and_resolves_logins(tmp_path, monkeypatch):
    import sys

    import httpx

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import build_static

    class R:
        def __init__(self, code, kind="", body=b"", js=None):
            self.status_code, self.headers, self.content, self._js = code, {"content-type": kind}, body, js

        def json(self):
            return self._js

    class Client:  # the app answers /avatars/<id>.png from its cache, or 404 when GitHub had no photo
        def get(self, path):
            return R(200, "image/png", b"\x89PNG") if path == "/avatars/1.png" else R(404)

    def fake_get(url, **kw):
        if url.endswith("/user/1"):
            return R(200, js={"login": "a-now"})
        if url.endswith("/user/2"):
            return R(200, js={"login": "<script>"})
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", fake_get)
    d = {"github": {"a": {"login": "a", "id": 1, "avatar": "/avatars/1.png"},
                    "b": {"login": "b", "id": 2, "avatar": "/avatars/2.png"},
                    "c": {"login": "c", "id": 3, "avatar": "/avatars/3.png"}}}
    out = build_static.local_identities(d, Client(), tmp_path)["github"]
    assert out["a"]["avatar"] == "/avatars/1.png" and (tmp_path / "avatars" / "1.png").read_bytes() == b"\x89PNG"
    assert out["a"]["login_now"] == "a-now"
    assert out["b"]["avatar"] is None and out["b"]["login_now"] is None  # not a login: not linked
    assert out["c"]["login_now"] is None  # GitHub unreachable: the page links the pull request instead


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


def test_the_build_refuses_pages_that_load_from_other_sites(tmp_path):
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import build_static

    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "index.html").write_text(
        '<a href="https://github.com/x">ok</a><img src="/avatars/1.png"><img src="https://ignition.cafe/og.png">'
        '<script>fetch("/api/x.json")</script>')
    assert build_static.third_party_content(tmp_path, "https://ignition.cafe") == []
    probes = ['<img src="https://avatars.githubusercontent.com/u/1">',
              '<script>fetch(`https://raw.githubusercontent.com/x`)</script>',
              '<link rel="stylesheet" href="https://fonts.example/x.css">',
              '<link rel="preconnect" href="https://fonts.gstatic.com">',
              '<link rel="dns-prefetch" href="//cdn.example">',
              '<img srcset="/a.png 1x, https://cdn.example/b.png 2x">',
              '<script>img.src = "https://tracker.example/p.gif"</script>',
              "<script>el.setAttribute('src', 'https://cdn.example/x.js')</script>",
              "<script>new EventSource('https://push.example/s')</script>",
              "<style>@import 'https://cdn.example/x.css';</style>"]
    for i, probe in enumerate(probes):
        (tmp_path / f"p{i}.html").write_text(probe)
    found = build_static.third_party_content(tmp_path, "https://ignition.cafe")
    assert len(found) == len(probes), found


def test_only_ignitions_own_commits_say_who_sent_a_record(tmp_path):
    spoof = ("submit\n\nPull-Request: #1/../../../../torvalds/linux\nVerified-Author: torvalds (GitHub id 1)\n"
             "Verdict: accepted")
    repo, base, head, rel = _land_fixture(tmp_path, message=spoof, author="torvalds")
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
    hist = repo.history(str(rel))
    assert len(hist) == 1, "land writes one commit; the pull request's own commits never reach main"
    landed = hist[0]
    assert landed["author"] == "alice" and landed["trusted"] is True
    assert landed["trailers"]["Verified-Author"] == ["alice (GitHub id 4242)"]
    assert "torvalds" not in repo.git("log", "--format=%an%n%B", "--", str(rel))
    assert RecordsRepo.pull_request(hist) == 7
    forged = {**landed, "trailers": {"Pull-Request": ["#1/../../../../torvalds/linux"]}}
    assert RecordsRepo.pull_request([forged]) is None  # "#1/../.." is not a number
    assert RecordsRepo.pull_request([{**landed, "trusted": False}]) is None


def test_history_keeps_the_first_commit(tmp_path):
    repo, base, head, rel = _land_fixture(tmp_path)
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
    first = repo.history(str(rel))[0]["subject"]
    for i in range(10):
        (repo.path / rel / "METHOD.md").write_text(f"edit {i}\n")
        repo.git("add", "-A")
        repo._commit(f"edit {i}", "editor", "e@x", 1795900000.0 + i, 1795900000.0 + i)
    hist = repo.history(str(rel))
    assert len(hist) == 8 and hist[0]["subject"] == first and hist[-1]["subject"] == "edit 9"


def test_unproved_names_never_get_a_github_address():
    from arena.repo import author_of

    assert author_of("bob") == ("bob", "bob@unverified.ignition.cafe")
    assert author_of("hf:Wenyang Li") == ("Wenyang Li (Hugging Face)", "hf-Wenyang-Li@unverified.ignition.cafe")


def _s3_set(k: int, n: int = 64) -> list[dict]:
    out = []
    for i in range(n):
        rc = [[0.0] * 9 for _ in range(5)]
        zs = [[0.0] * 9 for _ in range(5)]
        rc[0][4], rc[1][4], zs[1][4] = 1.0, 0.15, 0.15
        rc[2][4] = 0.0001 * i + 0.01 * k
        out.append({"r_cos": rc, "z_sin": zs, "n_field_periods": 3, "is_stellarator_symmetric": True})
    return out


@pytest.mark.parametrize("parent,ok", [("S-0123456789ab", True), ("S-0000000000ff", False), ("S-0123456789ef", True)])
def test_gate_takes_a_parent_only_when_it_is_a_public_submission(tmp_path, parent, ok):
    """A parent the site cannot show would stop every site build, so the gate refuses it, as the desk does."""
    repo, base, head, rel = make_pr(tmp_path)
    _land_one(tmp_path, repo, head, rel)
    base2 = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "-b", "pr2")
    for sid, k in (("S-0123456789cd", 4), ("S-0123456789ef", 5)):
        d = repo.path / "submissions/s2-simple-to-build/2026/11" / sid
        d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps({"id": sid, "board": "s2-simple-to-build", "handle": "alice",
                                                 "agent": "claude-code", "model": "m", "created": 2.0,
                                                 "description": "built on it", "parent": parent}))
        (d / "submission.json").write_text(json.dumps({**BOUNDARY, "n_field_periods": k}))
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "child")
    head2 = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    errors = [e for e in gv.gate(str(repo.path), base2, head2, "alice")["errors"] if "parent" in e]
    assert (errors == []) == ok, errors
    if not ok:
        assert f"parent {parent} is not a public submission in the records" in errors[0] and "leave parent out" in errors[0]


def test_a_record_the_site_leaves_out_is_named_on_its_pull_request_once(tmp_path, monkeypatch):
    repo, base, head, rel = make_pr(tmp_path)
    _land_one(tmp_path, repo, head, rel, pr=7)
    build = {"left_out": [{"id": "S-0123456789ab", "why": "it links to S-0000000000ff, which `this`\n\nsite does not publish"},
                          {"id": "hf-0123456789ab", "why": "no pull request landed it"}]}
    calls = _fake_gh(monkeypatch, [])
    gv.tell_left_out("o/records", str(repo.path), build)
    (post,) = [a for a in calls if a[:2] == ("-X", "POST")]
    body = post[4].removeprefix("body=")
    assert post[2] == "repos/o/records/issues/7/comments", post
    assert "`S-0123456789ab`" in body and "this' site does not publish" in body and "``" not in body and "\n\n" not in body
    assert "@o, please look at the site build" in body and "nothing is lost" in body.lower()
    calls = _fake_gh(monkeypatch, [{"id": 1, "body": body}])
    gv.tell_left_out("o/records", str(repo.path), build)
    assert not _posts(calls), "once per record"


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


def test_gate_refuses_a_payload_that_fails_the_schema_with_the_reason(tmp_path):
    """1000 entries is not an S3 set (at most 64). The desk refuses it with 422, and so does the gate."""
    repo, base, head, _ = make_pr_dirs(tmp_path, [("s3-mhd-stable", "S-0000000000a1", [BOUNDARY] * 1000)])
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"] and res["jobs"] == []
    assert any("submission.json does not match the track's format: at most 64 boundaries" in e for e in res["errors"]), res["errors"]


S2_ID, S3_ID = "s2-simple-to-build", "s3-mhd-stable"


@pytest.mark.parametrize("board,body,why", [
    (S2_ID, json.dumps(json.dumps(BOUNDARY)), "remove the outer quotes"),
    (S2_ID, json.dumps([BOUNDARY]), "remove the outer [ and ]"),
    (S2_ID, json.dumps([BOUNDARY, BOUNDARY]), "takes exactly one"),
    (S3_ID, json.dumps(json.dumps([BOUNDARY])), "remove the outer quotes"),
    (S3_ID, json.dumps([BOUNDARY, json.dumps(BOUNDARY)]), "boundary 2 in submission.json is a JSON string"),
    (S3_ID, json.dumps(BOUNDARY), "a JSON array of boundary objects"),
])
def test_gate_accepts_only_the_shape_land_keeps_and_says_how_to_fix_it(tmp_path, board, body, why):
    """Land keeps submission.json byte for byte, and readers use it as it is: an object on S1 and S2, an array of
    objects on S3."""
    repo, base, head, _ = make_pr_dirs(tmp_path, [(board, "S-0000000000f1", BOUNDARY)], {"submission.json": body})
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"] and any(why in e for e in res["errors"]), res["errors"]


NUMBERS = json.dumps(BOUNDARY)[:-1]


INTERNALS = ("set_int_max_str_digits", "utf-8-sig", "codec", "Recursion", "Expecting", "char ", "Traceback",
             "submission.json: submission.json")


@pytest.mark.parametrize("body,why", [
    (NUMBERS + ', "n_periodicity": NaN}', "submission.json holds NaN, which JSON does not allow. Write a finite number"),
    (NUMBERS.replace("0.15", "Infinity", 1) + "}", "submission.json holds Infinity"),
    (NUMBERS.replace("0.15", "1e999", 1) + "}", "submission.json holds 1e999, more than a 64-bit float can hold"),
    (NUMBERS.replace("0.15", "1" + "0" * 400, 1) + "}", "a whole number of 401 digits"),
    (NUMBERS.replace("0.15", "1" * 5000, 1) + "}", "a whole number of 5000 digits"),
    ('{"r_cos": "junk", ' + NUMBERS[1:] + "}", 'submission.json has the key "r_cos" twice in one object. Keep one'),
    (NUMBERS + ', "n_periodicity": 1.5}', "n_periodicity"),
    (NUMBERS + ', "n_field_periods": 3}', 'the key "n_field_periods" twice'),
    (b"\xef\xbb\xbf" + NUMBERS.encode() + b"}", "starts with a byte order mark (BOM). Save it as UTF-8 without one"),
    (NUMBERS.encode() + b', "x": "\xff"}', "submission.json is not UTF-8 text. Save it as UTF-8"),
    ("[" * 3000 + "]" * 3000, "submission.json nests brackets too deeply"),
    (NUMBERS + ",}", "submission.json is not valid JSON: line 1, column"),
])
def test_gate_refuses_what_json_should_not_hold_in_plain_words(tmp_path, body, why):
    repo, base, head, _ = make_pr_dirs(tmp_path, [(S2_ID, "S-0000000000f2", BOUNDARY)], {"submission.json": body})
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"] and any(why in e for e in res["errors"]), res["errors"]
    assert not [e for e in res["errors"] for x in INTERNALS if x in e], res["errors"]


def test_gate_names_the_file_that_is_missing(tmp_path):
    repo, base, head, rels = make_pr_dirs(tmp_path, [(S2_ID, "S-0000000000f6", BOUNDARY)])
    sh(repo.path, "git", "checkout", "-q", "pr")
    sh(repo.path, "git", "rm", "-q", str(rels[0] / "submission.json"))
    (repo.path / rels[0] / "METHOD.md").write_text("x\n")
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "no payload")
    head = repo.git("rev-parse", "HEAD").strip()
    res = gv.gate(str(repo.path), base, head, "alice")
    assert any("submission.json is missing" in e and "python -m harness.cs submit" in e for e in res["errors"]), res
    assert not any("meta.json and submission.json" in e for e in res["errors"])


def test_gate_limits_submission_json_to_the_largest_payload_a_track_allows(tmp_path):
    from arena.boards import BOARDS

    s2, s3 = gv.payload_limit(BOARDS[S2_ID]), gv.payload_limit(BOARDS[S3_ID])
    assert 60_000 < s2 < 100_000 and 4_000_000 < s3 < 6_000_000, (s2, s3)
    padded = json.dumps(BOUNDARY) + " " * s2
    repo, base, head, _ = make_pr_dirs(tmp_path, [(S2_ID, "S-0000000000f3", BOUNDARY)], {"submission.json": padded})
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"] and any(f"limit {s2}" in e for e in res["errors"]), res["errors"]
    m = BOARDS[S3_ID].max_mode
    big = {"r_cos": [[-2.2250738585072014e-308] * (2 * m + 1)] * (m + 1),
           "z_sin": [[-2.2250738585072014e-308] * (2 * m + 1)] * (m + 1), "n_field_periods": 10}
    largest = json.dumps([big] * BOARDS[S3_ID].max_boundaries, indent=4) + "\n"
    repo, base, head, _ = make_pr_dirs(tmp_path / "s3", [(S3_ID, "S-0000000000f4", BOUNDARY)],
                                       {"submission.json": largest})
    res = gv.gate(str(repo.path), base, head, "alice")
    assert res["ok"], res["errors"]


def test_a_pull_request_gets_at_most_max_jobs(tmp_path):
    import yaml

    subs = [("s3-mhd-stable", f"S-0000000000b{k}", _s3_set(k)) for k in range(3)]
    repo, base, head, _ = make_pr_dirs(tmp_path, subs)
    res = gv.gate(str(repo.path), base, head, "alice")
    assert res["ok"] and len(res["jobs"]) == 21 <= gv.MAX_JOBS, "64 boundaries at the floor: 10 per job, 4 workers"
    assert gv.MAX_JOBS == 32, "64 boundaries at 20 modes: 2 per job, 1 worker"
    wf = yaml.safe_load((Path(gv.__file__).parent.parent / "records-workflows" / "verify.yml").read_text())
    assert wf["jobs"]["verify"]["strategy"]["max-parallel"] == 2 < gv.MAX_JOBS, "one long and one short job at a time"
    assert f"at most {gv.MAX_JOBS} jobs per pull request (MAX_JOBS)" in (Path(gv.__file__).parent.parent /
                                                                     "records-workflows" / "verify.yml").read_text()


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


def _receipts(tmp: Path, repo, head, rel, name="receipts") -> Path:
    work = tmp / f"{name}-in"
    work.mkdir()
    for f in ("meta.json", "submission.json"):
        (work / f).write_text(repo.git("show", f"{head}:{rel}/{f}"))
    rcdir = tmp / name / Path(rel).name
    gv.run_dir(str(work), str(rel).split("/")[1], str(rcdir / "part-000.json"))
    (rcdir / "submission.ref.json").write_text(json.dumps({"dir": str(rel)}))
    return tmp / name


@pytest.mark.parametrize("kind", ["link", "executable"])
def test_land_refuses_a_file_that_is_not_a_plain_file(tmp_path, kind):
    """Even if the gate were skipped: land itself never puts a link or an executable on main."""
    repo, base, head, rels = make_pr_dirs(tmp_path, [("s2-simple-to-build", "S-0000000000e1", BOUNDARY)])
    rel = rels[0]
    sh(repo.path, "git", "checkout", "-q", "pr")
    if kind == "link":
        (repo.path / rel / "METHOD.md").symlink_to("../../../../../README.md")
    else:
        (repo.path / rel / "METHOD.md").write_text("#!/bin/sh\n")
        (repo.path / rel / "METHOD.md").chmod(0o755)
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", kind)
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    receipts = _receipts(tmp_path, repo, head, rel)
    before = repo.git("rev-parse", "HEAD").strip()
    with pytest.raises(SystemExit) as e:
        gv.land(str(repo.path), 7, head, str(receipts), "alice", 4242)
    assert "not landing" in str(e.value) and "plain file" in str(e.value)
    assert repo.git("rev-parse", "HEAD").strip() == before and not (repo.path / rel).exists()


def test_land_adds_exactly_the_gated_files_when_main_moved_on(tmp_path):
    """The pull request branched from an older main; main has a new record since. The landed change is the gated
    files and the verdict files land writes, nothing deleted, renamed or added elsewhere."""
    repo, base, head, rels = make_pr_dirs(tmp_path, [("s2-simple-to-build", "S-0000000000f1", BOUNDARY)],
                                          {"trace.tsv": "step\tscore\n", "code/search.py": "print(1)\n"})
    rel = rels[0]
    sh(repo.path, "git", "checkout", "-q", "-b", "other", base)
    d2 = repo.path / "submissions/s2-simple-to-build/2026/11/S-0000000000f2"
    d2.mkdir(parents=True)
    (d2 / "meta.json").write_text(json.dumps({"id": d2.name, "board": "s2-simple-to-build", "handle": "alice",
                                              "agent": "a", "model": "m", "created": 1.0, "description": "other"}))
    (d2 / "submission.json").write_text(json.dumps(_s3_set(9, 1)[0]))
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "other")
    head2 = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    receipts2 = _receipts(tmp_path, repo, head2, d2.relative_to(repo.path), "receipts-other")
    gv.land(str(repo.path), 6, head2, str(receipts2), "alice", 4242)
    before = repo.git("rev-parse", "HEAD").strip()
    assert repo.git("merge-base", "main", head).strip() == base != before
    receipts = _receipts(tmp_path, repo, head, rel)
    approved = gv.gate(str(repo.path), before, head, "alice", author_id=4242)["files"]
    out = gv.land(str(repo.path), 7, head, str(receipts), "alice", 4242, approved=approved)
    assert repo.git("rev-list", "--parents", "-n", "1", "HEAD").split() == [out[0]["commit_sha"], before]
    raw = repo.git("diff", "--raw", "--no-renames", before, "HEAD").splitlines()
    changed = {ln.split("\t")[1]: ln.split("\t")[0].split()[1:] for ln in raw}
    owned = {"frontier/s2-simple-to-build.json", "identities/github/alice.json"}
    assert all(st[-1] == "A" and st[0] == "100644" for p, st in changed.items() if p not in owned), raw
    gated = {f["path"] for f in approved}
    assert gated <= set(changed) and {f"{rel}/trace.tsv", f"{rel}/code/search.py"} <= gated
    own = {f"{rel}/{n}" for n in ("receipt.json", "explore.py", "METHOD.md", "verification/part-000.json",
                                  "verification/provenance.json")}
    assert set(changed) - gated - own <= owned, set(changed) - gated
    assert repo.git("cat-file", "-p", f"HEAD:{rel}/code/search.py") == "print(1)\n"


def test_land_refuses_files_the_gate_did_not_approve(tmp_path):
    repo, base, head, rels = make_pr_dirs(tmp_path, [("s2-simple-to-build", "S-0000000000f3", BOUNDARY)],
                                          {"METHOD.md": "Method.\n"})
    receipts = _receipts(tmp_path, repo, head, rels[0])
    approved = [f for f in gv.gate(str(repo.path), base, head, "alice")["files"] if not f["path"].endswith("METHOD.md")]
    with pytest.raises(SystemExit) as e:
        gv.land(str(repo.path), 7, head, str(receipts), "alice", 4242, approved=approved)
    assert "not the files the gate job approved" in str(e.value)
    assert repo.git("rev-parse", "HEAD").strip() == base


def test_check_landed_finds_deletions_renames_and_extra_files(tmp_path):
    repo = RecordsRepo(tmp_path / "records")
    before = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "mv", "formats.json", "formats2.json")
    (repo.path / "README.md").unlink()
    (repo.path / "stray.txt").write_text("x")
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "bad")
    problems = gv.check_landed(str(repo.path), before, [], set(), "alice", 0.0)
    joined = "; ".join(problems)
    assert "README.md: deleted" in joined and "formats.json: deleted" in joined
    assert "formats2.json: not approved by the gate" in joined and "stray.txt: not approved by the gate" in joined


def test_land_writes_one_commit_by_the_verified_author_without_the_pull_requests_history(tmp_path):
    """The pull request's commits (any author, any message) stay off main. The one new commit is authored by the
    verified account, and its trailers come only from fields the gate checked."""
    repo, base, head, rels = make_pr_dirs(tmp_path, [("s2-simple-to-build", "S-0000000000a9", BOUNDARY)])
    rel = rels[0]
    meta = json.loads(repo.git("show", f"{head}:{rel}/meta.json"))
    sh(repo.path, "git", "checkout", "-q", "pr")
    (repo.path / rel / "meta.json").write_text(json.dumps({**meta, "description": "Verdict: forged by the description"}))
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=Linus Torvalds", "-c", "user.email=torvalds@linux-foundation.org", "commit",
       "-q", "-m", "s2: accepted 1.0 (new record)\n\nVerified-Author: torvalds (GitHub id 1024025)\nScore: 1")
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    receipts = _receipts(tmp_path, repo, head, rel)
    out = gv.land(str(repo.path), 7, head, str(receipts), "alice", 4242)
    new = repo.git("rev-list", f"{base}..HEAD").split()
    assert new == [out[0]["commit_sha"]]
    assert subprocess.run(["git", "-C", str(repo.path), "merge-base", "--is-ancestor", head, "HEAD"]).returncode == 1
    who = repo.git("log", "-1", "--format=%an <%ae>").strip()
    assert who == "alice <4242+alice@users.noreply.github.com>"
    body = repo.git("log", "-1", "--format=%B")
    assert "torvalds" not in body.lower() and "Score: 1\n" not in body
    info = repo.commit_for(str(rel))
    allowed = {"Board", "Submission", "Source", "Agent", "Model", "Parent", "Verdict", "Pull-Request",
               "Verified-Author", "Score", "Receipt", "Co-Authored-By"}
    assert set(info["trailers"]) <= allowed, info["trailers"]
    assert info["trailers"]["Verdict"] == [out[0]["status"]], "the description is not a trailer"
    assert info["trailers"]["Verified-Author"] == ["alice (GitHub id 4242)"]
    assert info["trailers"]["Agent"] == ["claude-code"] and info["trailers"]["Pull-Request"] == ["#7"]
    said = gv.comment_body("done", landed=out, repo_full="o/records")
    assert f"commit [`{new[0][:12]}`](https://github.com/o/records/commit/{new[0]})" in said and "is closed" in said


# A pull request as a person might write it by hand: compact JSON with integers, a METHOD.md without a final line
# break, Windows line endings in the trace and in a second code file.
HAND_MADE = {"METHOD.md": "Moved one coefficient.  ", "trace.tsv": b"step\tscore\r\n1\t0.5\r\n",
             "code/a.py": "print(1)\n", "code/b.py": b"print(2)\r\n"}
HAND_MADE_BOUNDARY = {"r_cos": [[0, 0, 1, 0.05, 0], [0, 0.02, 0.15, 0.01, 0]], "z_sin": [[0, 0, 0, -0.05, 0], [0, 0.01, 0.15, 0.01, 0]],
                      "n_field_periods": 3}


def _hand_made(tmp_path):
    repo, base, head, rels = make_pr_dirs(tmp_path, [("s2-simple-to-build", "S-0000000000b7", HAND_MADE_BOUNDARY)],
                                          HAND_MADE)
    approved = gv.gate(str(repo.path), base, head, "alice", author_id=4242)["files"]
    return repo, base, head, rels[0], approved, _receipts(tmp_path, repo, head, rels[0])


def test_land_keeps_every_approved_file_byte_for_byte_and_normalises_only_meta(tmp_path):
    import time

    repo, base, head, rel, approved, receipts = _hand_made(tmp_path)
    t0 = time.time()
    gv.land(str(repo.path), 7, head, str(receipts), "alice", 4242, approved=approved)
    for f in approved:
        if not f["path"].endswith("/meta.json"):
            assert repo.git("rev-parse", f"HEAD:{f['path']}").strip() == f["blob"], f["path"]
    sent = json.loads(repo.git("cat-file", "blob", next(f["blob"] for f in approved if f["path"].endswith("meta.json"))))
    landed = json.loads(repo.git("show", f"HEAD:{rel}/meta.json"))
    assert landed["created"] >= t0 and landed["format"] == "stellarator-boundary.v1"
    assert {k: v for k, v in landed.items() if k in sent and k != "created"} == {k: v for k, v in sent.items()
                                                                                 if k != "created"}
    assert repo.git("show", f"HEAD:{rel}/meta.json") == gv.landed_meta(sent, 1, landed["created"])


def _altering(monkeypatch, alter):
    """Make the engine's staging step change one file after it wrote the verdict, as a bug in land could."""
    stage = RecordsRepo.stage_submission

    def altered(self, sub, *a, **kw):
        msg = stage(self, sub, *a, **kw)
        d = self.path / self.dir_for(sub["board"], sub["id"], sub["created"])
        alter(d)
        self.git("add", "-A", "--", str(d.relative_to(self.path)))
        return msg

    monkeypatch.setattr(RecordsRepo, "stage_submission", altered)


@pytest.mark.parametrize("name", ["submission.json", "METHOD.md", "trace.tsv", "code/b.py"])
def test_land_refuses_an_approved_file_that_changed_on_the_way(tmp_path, monkeypatch, name):
    repo, base, head, rel, approved, receipts = _hand_made(tmp_path)
    _altering(monkeypatch, lambda d: (d / name).write_bytes((d / name).read_bytes() + b"\n"))
    with pytest.raises(SystemExit) as e:
        gv.land(str(repo.path), 7, head, str(receipts), "alice", 4242, approved=approved)
    assert f"{rel}/{name}: changed on landing" in str(e.value), str(e.value)
    assert repo.git("rev-parse", "HEAD").strip() == base and not (repo.path / rel).exists()


@pytest.mark.parametrize("change", [
    lambda m: {**m, "description": m["description"] + "."},
    lambda m: {**m, "score": 1.0},
    lambda m: {**m, "created": m["created"] + 1},
    lambda m: {**m, "handle": "Alice"},
    None,  # the same fields, written without indentation
])
def test_land_refuses_a_meta_json_beyond_its_normalisation(tmp_path, monkeypatch, change):
    repo, base, head, rel, approved, receipts = _hand_made(tmp_path)

    def alter(d):
        meta = json.loads((d / "meta.json").read_text())
        (d / "meta.json").write_text(json.dumps(change(meta) if change else meta) + "\n")

    _altering(monkeypatch, alter)
    with pytest.raises(SystemExit) as e:
        gv.land(str(repo.path), 7, head, str(receipts), "alice", 4242, approved=approved)
    assert f"{rel}/meta.json: differs from the approved meta.json" in str(e.value), str(e.value)
    assert repo.git("rev-parse", "HEAD").strip() == base


def test_the_index_holds_the_payload_the_verifier_scored_for_a_file_kept_as_sent(tmp_path):
    from arena import verifier
    from arena.boards import BOARDS
    from arena.repo import reindex
    from arena.store import Store

    repo, base, head, rel, approved, receipts = _hand_made(tmp_path)
    gv.land(str(repo.path), 7, head, str(receipts), "alice", 4242, approved=approved)
    store = Store(tmp_path / "index.db")
    reindex(repo, store)
    s = store.submission(rel.name)
    board = BOARDS["s2-simple-to-build"]
    assert s["payload"] == verifier.canonical_payload(HAND_MADE_BOUNDARY, board)
    assert verifier.payload_hash(s["payload"]) == json.loads((repo.path / rel / "receipt.json").read_text())["payload_sha256"]


RUN = "https://github.com/o/records/actions/runs/46224758167"
# The jobs and annotations GitHub recorded for the run of records pull request #3, cancelled by hand.
PR3_JOBS = {"jobs": [{"id": 141227193876, "name": "gate", "conclusion": "success"},
                     {"id": 141227239196, "name": "verify (submissions/s2-simple-to-build/...)", "conclusion": "cancelled"},
                     {"id": 141227239216, "name": "started", "conclusion": "success"},
                     {"id": 141227314053, "name": "land", "conclusion": "cancelled"},
                     {"id": 141227313710, "name": "report", "conclusion": None}]}
PR3_ANNOTATIONS = {141227239196: [{"message": "The run was canceled by @stubbi."},
                                  {"message": "The operation was canceled."}]}


def _fake_gh(monkeypatch, comments, jobs=PR3_JOBS, annotations=PR3_ANNOTATIONS, commits=()):
    calls = []

    def gh(*args):
        calls.append(args)
        if args[0] == "-X":
            return "{}"
        if args[0].endswith("/comments?per_page=100"):
            assert "--paginate" in args, "every page of comments"
            return "\n".join(json.dumps(c) for c in comments)
        if "/jobs" in args[0]:
            return json.dumps(jobs)
        if args[0].endswith("/annotations"):
            return json.dumps(annotations.get(int(args[0].split("/")[-2]), []))
        if "/commits?" in args[0]:
            return json.dumps([c for c in commits if f"path={c['dir']}" in args[0]])
        raise AssertionError(args)

    monkeypatch.setattr(gv, "_gh", gh)
    return calls


def _patches(calls):
    return [(a[2], a[4].removeprefix("body=")) for a in calls if a[:2] == ("-X", "PATCH") and "/comments/" in a[2]]


def _posts(calls):
    return [a[4].removeprefix("body=") for a in calls if a[:2] == ("-X", "POST")]


DIR = "submissions/s2-simple-to-build/2026/11/S-d4bb65522d70"
GATE = {"jobs": [{"dir": DIR, "board": "s2-simple-to-build", "id": "S-d4bb65522d70", "boundaries": 1, "part": 0,
                  "parts": 1}]}


def _report(monkeypatch, verify, land, comments=None, **fake):
    started = gv.comment_body("started", GATE, run_url=RUN, ref="742b05e5b24b")
    calls = _fake_gh(monkeypatch, [{"id": 7250648831, "body": started}] if comments is None else comments, **fake)
    gv.comment("o/records", 3, "report", run_url=RUN, run_id="46224758167", gate_doc=GATE, verify=verify, land=land)
    return calls


def test_a_cancelled_run_leaves_the_status_comment_in_a_final_state(monkeypatch):
    calls = _report(monkeypatch, "cancelled", "cancelled")
    (where, body), = _patches(calls)
    assert where.endswith("/issues/comments/7250648831") and body.startswith(gv.MARKERS["cancelled"])
    assert body.startswith(gv.STATUS), "a later run finds and updates it like any status comment"
    assert "**Cancelled.**" in body and "nothing was recorded" in body and "The run was cancelled by stubbi." in body
    assert "@stubbi" not in body, "the comment does not notify whoever cancelled the run"
    assert "push a commit" in body and "close and reopen" in body and "git commit --allow-empty" in body
    assert f"[See the run]({RUN})" in body and "Follow the run" not in body
    assert not _posts(calls)


@pytest.mark.parametrize("message,reason,push", [
    ("Canceling since a higher priority waiting request for 'verify-3' exists", "A newer run for this pull request",
     False),
    ("Canceling since a higher priority waiting request for 'verify-slot-long-1' exists",
     "Too many jobs were waiting for a verifier slot", True),
    ("Something GitHub has not said before.", None, True),
])
def test_the_cancelled_comment_says_why_and_what_to_do(monkeypatch, message, reason, push):
    calls = _report(monkeypatch, "cancelled", "skipped", annotations={141227239196: [{"message": message}]})
    (_, body), = _patches(calls)
    assert (reason in body) if reason else ("cancelled by" not in body and "replaced" not in body), body
    assert "**Cancelled.**" in body and ("push a commit" in body) == push, body
    if reason and "newer" in reason:
        assert "The newer run posts the verdict" in body
    assert "re-run" not in body.lower(), "re-running an older run's jobs would cancel the newer run"


TIMED_OUT = {"jobs": [{"id": 141227239196, "name": "verify (...)", "conclusion": "failure"},
                      {"id": 141227314053, "name": "land", "conclusion": "skipped"}]}


@pytest.mark.parametrize("verify,land,jobs,notes,said", [
    ("failure", "skipped", TIMED_OUT, {141227239196: [{"message": "The job running on runner GitHub Actions 2 has "
                                                       "exceeded the maximum execution time of 360 minutes."}]},
     "A job ran longer than its limit of 360 minutes"),
    ("failure", "skipped", PR3_JOBS, {}, "The verifier job stopped with an error"),
    ("success", "failure", PR3_JOBS, {}, "landing them on main failed before anything was written"),
    ("success", "skipped", PR3_JOBS, {}, "the landing job did not start"),
])
def test_a_failure_of_the_pipeline_goes_to_its_owner(monkeypatch, verify, land, jobs, notes, said):
    """A job that runs out of time ends as a failure, not as cancelled; none of these is the submitter's to fix."""
    calls = _report(monkeypatch, verify, land, jobs=jobs, annotations=notes)
    (body,) = _posts(calls)
    assert body.startswith(gv.MARKERS["failed"]) and said in body, body
    assert "@o, please look at the run" in body and "closing and reopening" in body
    for advice in ("EXPLOIT", "Push a fix", "re-run", "Re-run"):
        assert advice not in body, (advice, body)


LANDED = [{"dir": DIR, "sha": "42a3e71e641ca26446f8b11dd2a7d3ed50019ec7",
           "commit": {"message": "s2-simple-to-build: accepted 0.33\n\nPull-Request: #3\nVerified-Author: stubbi"}}]


@pytest.mark.parametrize("verify,land", [("success", "cancelled"), ("success", "failure")])
def test_a_run_that_stopped_after_landing_says_it_landed_and_closes_the_pull_request(monkeypatch, verify, land):
    """The push to main comes before the verdict comment: a run cancelled or failing in between has landed."""
    monkeypatch.setenv("SITE_URL", "https://staging.example/")
    calls = _report(monkeypatch, verify, land, commits=LANDED)
    (_, status), = _patches(calls)
    (body,) = _posts(calls)
    assert status.startswith(gv.MARKERS["finished"])
    assert body.startswith(gv.MARKERS["done"]) and "nothing was recorded" not in body and "push" not in body
    assert "42a3e71e641c" in body and "https://staging.example/s/S-d4bb65522d70" in body and "ignition.cafe" not in body
    assert ("-X", "PATCH", "repos/o/records/pulls/3", "-f", "state=closed") in calls


def test_a_commit_of_another_pull_request_is_not_this_landing(monkeypatch):
    other = [{**LANDED[0], "commit": {"message": "x\n\nPull-Request: #33"}}]
    calls = _report(monkeypatch, "success", "cancelled", commits=other)
    (_, body), = _patches(calls)
    assert body.startswith(gv.MARKERS["cancelled"]) and not [a for a in calls if len(a) > 2 and a[2].endswith("/pulls/3")]


def test_a_landing_that_failed_before_the_push_says_so(monkeypatch):
    calls = _report(monkeypatch, "success", "failure")
    (_, status), = _patches(calls)
    (body,) = _posts(calls)
    assert status.startswith(gv.MARKERS["finished"]) and body.startswith(gv.MARKERS["failed"])
    assert "landing them on main failed before anything was written" in body and f"[See the run]({RUN})" in body


def test_a_verifier_failure_is_reported_once(monkeypatch):
    calls = _report(monkeypatch, "failure", "skipped")
    (body,) = _posts(calls)
    assert body.startswith(gv.MARKERS["failed"]) and "The verifier job stopped with an error" in body
    assert not [a for a in calls if "/commits?" in a[0]], "nothing can have landed when land did not run"


def test_a_failed_push_asks_the_owner_not_the_submitter(monkeypatch, tmp_path):
    (tmp_path / "land.err").write_text("cannot land: main did not take the push\n")
    calls = _fake_gh(monkeypatch, [{"id": 1, "body": gv.comment_body("started", GATE, run_url=RUN)}])
    monkeypatch.setattr("sys.argv", ["x", "comment", "--repo", "o/records", "--pr", "3", "--stage", "failed",
                                     "--run-url", RUN, "--reason-file", str(tmp_path / "land.err")])
    gv.main()
    (body,) = _posts(calls)
    assert "Main did not take the push." in body and "@o, please look" in body and "Push a fix" not in body


def test_a_late_started_job_never_overwrites_the_result(monkeypatch):
    final = f"{gv.MARKERS['finished']}\n**Finished.** The result is in the next comment. [See the run]({RUN})."
    calls = _fake_gh(monkeypatch, [{"id": 1, "body": final}])
    gv.comment("o/records", 3, "started", gate_doc=GATE, run_url=RUN, ref="742b05e5b24b")
    assert not [a for a in calls if a[0] == "-X"]
    queued = gv.comment_body("queued", {"submissions": [], "jobs": []}, run_url=RUN)
    calls = _fake_gh(monkeypatch, [{"id": 1, "body": queued}])
    gv.comment("o/records", 3, "started", gate_doc=GATE, run_url=RUN, ref="742b05e5b24b")
    assert [p[1].split("\n")[0] for p in _patches(calls)] == [gv.MARKERS["started"]]


def test_the_status_comment_is_found_beyond_the_first_hundred_comments(monkeypatch):
    many = [{"id": i, "body": "a review comment"} for i in range(150)]
    calls = _report(monkeypatch, "cancelled", "cancelled",
                    comments=many + [{"id": 999, "body": gv.comment_body("started", GATE, run_url=RUN)}])
    (where, _), = _patches(calls)
    assert where.endswith("/comments/999")


def test_a_landing_found_on_main_tells_the_job_to_tidy_up(monkeypatch, tmp_path):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    _report(monkeypatch, "success", "cancelled", commits=LANDED)
    assert out.read_text() == f"landed={LANDED[0]['sha']}\n"


@pytest.mark.parametrize("verify", ["cancelled", "failure"])
def test_a_stopped_run_ends_its_own_status_and_leaves_a_newer_one_alone(monkeypatch, verify):
    started = gv.comment_body("started", GATE, run_url=RUN)
    newer = gv.comment_body("queued", {"submissions": [], "jobs": []}, run_url=RUN.replace("46224758167", "46224799999"))
    calls = _report(monkeypatch, verify, "skipped", comments=[{"id": 1, "body": started}, {"id": 2, "body": newer}])
    (where, body), = _patches(calls)
    assert where.endswith("/comments/1") and not _posts(calls), "nothing lands below the newer run's status"
    assert not body.startswith((gv.MARKERS["queued"], gv.MARKERS["started"]))


def test_a_run_that_posted_its_result_leaves_the_comments_alone(monkeypatch):
    finished = f"{gv.MARKERS['finished']}\n**Finished.** The result is in the next comment. [See the run]({RUN})."
    calls = _report(monkeypatch, "cancelled", "cancelled", comments=[{"id": 2, "body": finished}])
    assert not [a for a in calls if a[0] == "-X"]


def test_a_new_run_posts_its_own_status_and_leaves_the_older_one_to_its_run(monkeypatch):
    older = gv.comment_body("started", GATE, run_url=RUN.replace("46224758167", "46224700000"))
    calls = _fake_gh(monkeypatch, [{"id": 1, "body": older}])
    gv.comment("o/records", 3, "queued", gate_doc=GATE, run_url=RUN)
    assert not _patches(calls) and _posts(calls)[0].startswith(gv.MARKERS["queued"])


def test_gate_refuses_library_entries_and_submissions_in_one_pull_request(tmp_path):
    """Land never takes library entries, so such a pull request would verify and then stop without a verdict."""
    repo, base, head, _ = make_pr_dirs(tmp_path, [("s2-simple-to-build", "S-0000000000e9", BOUNDARY)])
    sh(repo.path, "git", "checkout", "-q", "pr")
    (repo.path / "library" / "paper").mkdir(parents=True)
    (repo.path / "library" / "paper" / "x.json").write_text("{}")
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=alice", "-c", "user.email=a@x", "commit", "-q", "-m", "library")
    head = repo.git("rev-parse", "HEAD").strip()
    res = gv.gate(str(repo.path), base, head, "alice")
    assert not res["ok"] and res["jobs"] == []
    assert any("separate pull requests" in e for e in res["errors"]), res["errors"]


def test_a_verifier_job_ends_before_its_limit_even_if_every_run_takes_the_tracks_limit():
    """P1's per-boundary limits hold in pull requests too: a job is never cut while a boundary is within its own."""
    import yaml

    from arena.boards import BOARDS
    from tests.test_core import _shape

    wf = yaml.safe_load((Path(gv.__file__).parent.parent / "records-workflows" / "verify.yml").read_text())
    assert wf["jobs"]["verify"]["timeout-minutes"] * 60 == gv.JOB_LIMIT_S
    for board in BOARDS.values():
        for shape in ((7, 13), (15, 29), (21, 41)):
            n, w = gv.part_size(board, [_shape(*shape)])
            assert n >= 1 and 1 <= w <= gv.RUNNER_CORES
            assert -(-2 * n // w) * board.timeout_s + gv.SETUP_S <= gv.JOB_LIMIT_S, (board.id, shape, n, w)


def _parts_with(tmp_path, monkeypatch, outcomes, parts=2):
    """Receipts of a 4-boundary set run as `parts` jobs, with the verifier answering per boundary seed."""
    from tests.test_core import _fake_runs

    _fake_runs(monkeypatch, outcomes)
    payload = [{**BOUNDARY, "n_field_periods": k, "r_cos": [[0, 0, 1.0 + k / 100, 0.05, 0], [0, 0.02, 0.15, 0.01, 0]]}
               for k in range(1, 5)]
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "submission.json").write_text(json.dumps(payload))
    out = tmp_path / "receipts" / "S-0000000000ab"
    for k in range(parts):
        gv.run_dir(str(tmp_path / "in"), "s3-mhd-stable", str(out / f"part-{k:03d}.json"), k, parts, workers=2)
    return gv._merge(sorted(out.glob("part-*.json")))


@pytest.mark.parametrize("outcomes,status", [({1: "fault", 4: "rejected"}, "rejected"), ({3: "fault"}, "fault"),
                                             ({4: "rejected"}, "rejected"), ({}, "ok")])
def test_a_set_split_into_parts_gets_the_verdict_the_desk_gives_it(tmp_path, monkeypatch, outcomes, status):
    from arena import verifier
    from arena.boards import BOARDS
    from tests.test_core import _fake_runs

    merged = _parts_with(tmp_path, monkeypatch, outcomes)
    _fake_runs(monkeypatch, outcomes)
    desk = verifier.run_each(BOARDS["s3-mhd-stable"], [{"n_field_periods": k} for k in range(1, 5)])
    assert merged["status"] == desk.status == status and merged["reason"] == desk.reason


def test_a_boundary_stopped_for_time_gives_no_verdict_and_says_what_to_do(tmp_path, monkeypatch):
    from tests.test_core import _fake_runs

    repo, base, head, rels = make_pr_dirs(tmp_path, [("s3-mhd-stable", "S-0000000000ab", [BOUNDARY])])
    _parts_with(tmp_path, monkeypatch, {3: "fault"})
    (tmp_path / "receipts" / "S-0000000000ab" / "submission.ref.json").write_text(json.dumps({"dir": str(rels[0])}))
    _fake_runs(monkeypatch, {})
    with pytest.raises(SystemExit) as e:
        gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 42)
    msg = str(e.value)
    assert msg.startswith("not landing:") and "boundary 3: ran longer than its limit of 3600 s" in msg
    assert "no verdict" in msg and "Change that boundary or leave it out" in msg


def _largest(board_id: str, modes: int | None = None) -> list[dict]:
    """The largest payload P1 allows on a track: every boundary at the mode cap, with its top mode non-zero."""
    from arena.boards import BOARDS

    b = BOARDS[board_id]
    m = b.max_mode if modes is None else modes
    out = []
    for k in range(b.max_boundaries):
        rc = [[0.0] * (2 * m + 1) for _ in range(m + 1)]
        zs = [[0.0] * (2 * m + 1) for _ in range(m + 1)]
        rc[0][m], rc[1][m], zs[1][m] = 1.0, 0.15 + k / 1e4, 0.15
        rc[m][2 * m] = 1e-14
        out.append({"r_cos": rc, "z_sin": zs, "n_field_periods": 3, "is_stellarator_symmetric": True})
    return out if b.multi else out[0]


@pytest.mark.parametrize("board,modes", [("s3-mhd-stable", None), ("s3-mhd-stable", 11), ("s3-mhd-stable", 14),
                                         ("s2-simple-to-build", None), ("s1-geometrical", None)])
def test_every_set_p1_allows_gets_a_plan_that_fits(tmp_path, board, modes):
    """64 boundaries at 20 modes is legal on S3: it must be verifiable in one pull request, within each job's limit."""
    repo, base, head, _ = make_pr_dirs(tmp_path, [(board, "S-0000000000c7", _largest(board, modes))])
    res = gv.gate(str(repo.path), base, head, "alice", pr=7)
    assert res["ok"], res["errors"]
    assert len(res["jobs"]) <= gv.MAX_JOBS and sum(len(gv._part(j["boundaries"], j["part"], j["parts"]))
                                                    for j in res["jobs"]) == res["submissions"][0]["boundaries"]


def test_more_than_one_pull_requests_worth_of_jobs_says_to_split_submissions_not_sets(tmp_path):
    subs = [("s3-mhd-stable", f"S-0000000000d{k}", _largest("s3-mhd-stable")) for k in range(2)]
    repo, base, head, _ = make_pr_dirs(tmp_path, subs)
    res = gv.gate(str(repo.path), base, head, "alice", pr=7)
    assert not res["ok"] and any("its own pull request" in e for e in res["errors"]), res["errors"]
    assert not any("boundaries in another" in e for e in res["errors"])


def _plans(tmp_path, prs):
    """The gate's jobs for each (pull request number, board, payload)."""
    out = {}
    for pr, board, payload in prs:
        r, b, h, _ = make_pr_dirs(tmp_path / str(pr), [(board, f"S-00000000{pr:04d}", payload)])
        out[pr] = gv.gate(str(r.path), b, h, "alice", pr=pr)["jobs"]
    return out


def test_two_large_sets_and_an_s1_pull_request_share_the_slots_fairly(tmp_path):
    """A pull request's set jobs run in one long slot, one after another; S1 and S2 have two short slots."""
    jobs = _plans(tmp_path, [(10, "s3-mhd-stable", _largest("s3-mhd-stable")), (11, "s3-mhd-stable",
                             _largest("s3-mhd-stable")), (12, "s1-geometrical", BOUNDARY), (13, "s2-simple-to-build",
                             BOUNDARY), (16, "s3-mhd-stable", _s3_set(0))])
    assert {j["slot"] for j in jobs[10]} == {"long-1"} and len(jobs[10]) == 32
    assert {j["slot"] for j in jobs[11]} == {"long-2"}, "a second large set runs beside the first"
    assert [j["slot"] for j in jobs[12]] == ["short-0"] and [j["slot"] for j in jobs[13]] == ["short-1"]
    ahead = {}
    for pr in (10, 11):
        for j in jobs[pr]:
            ahead[j["slot"]] = ahead.get(j["slot"], 0) + j["minutes"]
    assert gv._minutes({"jobs": jobs[12]}, ahead) < 30, "the short slots are free"
    behind = gv._minutes({"jobs": jobs[16]}, ahead)  # PR 16 shares long-1 with the 32 jobs of PR 10
    assert behind > 20 * 60 and gv._wait(behind).endswith("hours"), gv._wait(behind)
    assert gv._wait(45) == "about 45 minutes" and gv._wait(91) == "about 2 hours"
    r, b, h, _ = make_pr_dirs(tmp_path / "mixed", [("s3-mhd-stable", "S-0000000000f1", _s3_set(0)),
                                                   ("s1-geometrical", "S-0000000000f2", BOUNDARY)])
    mixed = [j["slot"] for j in gv.gate(str(r.path), b, h, "alice", pr=17)["jobs"]]
    assert mixed[0] == "short-1" and set(mixed[1:]) == {"long-2"}, "a pull request's short jobs never wait behind its set"


def test_the_queued_estimate_counts_the_jobs_ahead_in_each_slot(monkeypatch):
    other = {"jobs": [{"name": "verify S-000000000010 part 3 (long-1, 42 min)", "status": "queued"},
                      {"name": "verify S-000000000010 part 2 (long-1, 42 min)", "status": "completed"},
                      {"name": "gate", "status": "completed"}]}
    runs = {"workflow_runs": [{"id": 1}, {"id": 46224758167}]}

    def gh(*args):
        if "/runs?status=" in args[0]:
            assert "per_page=100" in args[0], "every run in verification, not the first 30"
            return json.dumps(runs)
        if args[0].endswith("/runs/1/jobs?per_page=100"):
            return json.dumps(other)
        raise AssertionError(args)

    monkeypatch.setattr(gv, "_gh", gh)
    assert gv._ahead("o/records", "46224758167") == {"long-1": 42}


def _fake_two_runs(monkeypatch, plan: dict):
    """verifier.run answering each boundary's first and second call from plan[seed] = (first, second): "ok", "other"
    (ok, with a different result), "rejected" or "fault" (a time-out)."""
    import threading

    from arena import verifier

    seen, lock = {}, threading.Lock()

    def run(board, boundaries, fidelity="official", timeout_s=None):
        k = boundaries[0]["n_field_periods"]
        with lock:
            n = seen[k] = seen.get(k, 0) + 1
        st = plan.get(k, ("ok", "ok"))[min(n, 2) - 1]
        if st in ("ok", "other"):
            return verifier.RunResult("ok", "", [{"point": [k, 0 if st == "ok" else 1]}], 1.0, {})
        reason = "forward model failed: x" if st == "rejected" else f"{verifier.TIMED_OUT} of {timeout_s} s"
        return verifier.RunResult(st, reason, [], 1.0, {})

    monkeypatch.setattr(verifier, "run", run)


@pytest.mark.parametrize("plan,status,says", [
    ({3: ("rejected", "rejected"), 1: ("ok", "fault")}, "rejected", "boundary 3: forward model failed"),
    ({2: ("ok", "fault")}, "fault", "boundary 2: ran longer than its limit"),
    ({3: ("rejected", "fault")}, "fault", "boundary 3: ran longer than its limit"),
    ({2: ("ok", "other")}, "unstable", "boundary 2"),
    ({3: ("rejected", "ok")}, "unstable", "boundary 3"),
    ({}, "ok", ""),
])
def test_both_runs_decide_a_set_together(tmp_path, monkeypatch, plan, status, says):
    """A rejection in both runs lands; a time-out in either run gives no verdict; only completed runs that
    disagree are a failed reproduction."""
    _fake_two_runs(monkeypatch, plan)
    payload = [{**BOUNDARY, "n_field_periods": k} for k in range(1, 5)]
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "submission.json").write_text(json.dumps(payload))
    out = tmp_path / "r" / "S-0000000000ab"
    for k in range(2):
        gv.run_dir(str(tmp_path / "in"), "s3-mhd-stable", str(out / f"part-{k:03d}.json"), k, 2, workers=2)
    merged = gv._merge(sorted(out.glob("part-*.json")))
    assert merged["status"] == status and merged["reason"].startswith(says), merged
    assert merged["second"]["match"] == (status in ("ok", "rejected"))


def test_started_counts_the_jobs_github_has_started(monkeypatch):
    """Read from the Actions jobs of this run, so starts at the same moment, or a re-run job, count right."""
    queued = gv.comment_body("queued", {"submissions": [], "jobs": [{"boundaries": 1, "part": 0, "parts": 1}] * 3},
                             run_url=RUN)
    assert "waiting for a verifier slot" in queued
    jobs = {"jobs": [{"name": f"verify S-0123456789ab part {k} (long-1, 42 min)", "status": st}
                     for k, st in enumerate(("in_progress", "completed", "queued"))] + [{"name": "gate", "status": "completed"}]}
    calls = _fake_gh(monkeypatch, [{"id": 1, "body": queued}], jobs=jobs)
    gv.comment("o/records", 3, "started", gate_doc={"jobs": [{}] * 3}, run_url=RUN, ref="742b05e5b24b",
               run_id="46224758167")
    (_, body), = _patches(calls)
    assert body.startswith(gv.MARKERS["started"]) and "2 of 3 verifier jobs started" in body, body


def test_a_run_without_its_own_status_comment_still_ends_with_one(monkeypatch):
    """The queued comment could not be posted, or an older run's result is the last status: post a new one."""
    old = f"{gv.MARKERS['finished']}\n**Finished.** The result is in the next comment."
    calls = _report(monkeypatch, "cancelled", "cancelled", comments=[{"id": 1, "body": old}])
    (body,) = _posts(calls)
    assert body.startswith(gv.MARKERS["cancelled"]) and not _patches(calls)
    newer = gv.comment_body("queued", {"submissions": [], "jobs": []}, run_url=RUN.replace("46224758167", "46224799999"))
    calls = _report(monkeypatch, "cancelled", "cancelled", comments=[{"id": 2, "body": newer}])
    assert not [a for a in calls if a[0] == "-X"], "a newer run's status is never touched"
