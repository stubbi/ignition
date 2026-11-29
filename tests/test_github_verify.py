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


def make_pr(tmp: Path, handle="alice", extra=None, message="submit", git_author="alice"):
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
    sh(repo.path, "git", "-c", f"user.name={git_author}", "-c", "user.email=a@x", "commit", "-q", "-m", message)
    head = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "main")
    return repo, base, head, d.relative_to(repo.path)


def test_gate_accepts_one_new_submission(tmp_path):
    repo, base, head, rel = make_pr(tmp_path)
    res = gv.gate(str(repo.path), base, head, "alice")
    assert res["ok"], res["errors"]
    assert res["submissions"] == [{"dir": str(rel), "board": "s2-simple-to-build", "id": "S-0123456789ab"}]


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
    rc = gv.run_dir(str(work), "s2-simple-to-build", str(rcdir / "receipt.json"))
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
    assert receipt["status"] == out[0]["status"]
    log = repo.git("log", "--format=%s", "-3")
    assert "Merge pull request #7" in log
    assert repo.git("merge-base", "--is-ancestor", head, "HEAD") == ""


def _land_fixture(tmp_path, message="submit", author="alice"):
    repo, base, head, rel = make_pr(tmp_path, message=message, git_author=author)
    work = tmp_path / "pr"
    work.mkdir(exist_ok=True)
    for name in ("meta.json", "submission.json", "METHOD.md"):
        (work / name).write_text(repo.git("show", f"{head}:{rel}/{name}"))
    rcdir = tmp_path / "receipts" / "S-0123456789ab"
    gv.run_dir(str(work), "s2-simple-to-build", str(rcdir / "receipt.json"))
    (rcdir / "submission.ref.json").write_text(json.dumps({"dir": str(rel)}))
    return repo, base, head, rel


def test_land_records_the_verified_account_and_pull_request(tmp_path):
    repo, base, head, rel = _land_fixture(tmp_path)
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
    gv.run_dir(str(work2), "s2-simple-to-build", str(rc2 / "receipt.json"))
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
    res = gv.gate(str(repo.path), new_base, head, "alice", 4242)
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
    mine, verdict = hist[0], hist[-1]
    assert mine["author"] == "torvalds" and mine["trusted"] is False
    assert verdict["trusted"] is True and verdict["trailers"]["Verified-Author"] == ["alice (GitHub id 4242)"]
    assert RecordsRepo.pull_request(hist) == 7
    assert RecordsRepo.pull_request([{**mine, "trusted": True}]) is None  # "#1/../.." is not a number
    assert RecordsRepo.pull_request([mine]) is None


def test_history_keeps_the_first_commit(tmp_path):
    repo, base, head, rel = _land_fixture(tmp_path)
    gv.land(str(repo.path), 7, head, str(tmp_path / "receipts"), "alice", 4242)
    for i in range(10):
        (repo.path / rel / "METHOD.md").write_text(f"edit {i}\n")
        repo.git("add", "-A")
        repo._commit(f"edit {i}", "editor", "e@x", 1795900000.0 + i, 1795900000.0 + i)
    hist = repo.history(str(rel))
    assert len(hist) == 8 and hist[0]["subject"] == "submit" and hist[-1]["subject"] == "edit 9"


def test_unproved_names_never_get_a_github_address():
    from arena.repo import author_of

    assert author_of("bob") == ("bob", "bob@unverified.ignition.cafe")
    assert author_of("hf:Wenyang Li") == ("Wenyang Li (Hugging Face)", "hf-Wenyang-Li@unverified.ignition.cafe")
