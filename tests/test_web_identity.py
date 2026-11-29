"""The built site, read in a browser: who sent each record, and what the page claims about it.

Builds a static site from a small records repository with three kinds of entry: a pull request landed for
the GitHub account alice (id 4242), an earlier desk entry under the same name, and an old Hugging Face import.
Then reads the rendered pages with headless Chrome. Skipped where Chrome is not installed.
"""

import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import github_verify as gv  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.repo import RecordsRepo  # noqa: E402
from tests.test_core import _boundary  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
pytestmark = pytest.mark.skipif(not CHROME, reason="needs headless Chrome")
METHOD = "Steps:\n- damp the $\\iota$'s harmonics and\n  keep $& and $' intact\n"
SPOOF = ("s2-simple-to-build: submit S-aaaaaaaaaaaa\n\nPull-Request: #1/../../../../torvalds/linux\n"
         "Verified-Author: torvalds (GitHub id 1)")


def png() -> bytes:
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x80\x00")) + chunk(b"IEND", b""))


class GitHub(BaseHTTPRequestHandler):
    """Stands in for avatars.githubusercontent.com and api.github.com."""

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/u/4242"):
            body, kind = png(), "image/png"
        elif self.path == "/user/4242":
            body, kind = json.dumps({"login": "alice-renamed"}).encode(), "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("content-type", kind)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def sh(cwd, *args, **kw):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, **kw)


def records(tmp: Path) -> Path:
    repo = RecordsRepo(tmp / "records")
    b = BOARDS["s2-simple-to-build"]
    repo.write_submission({"id": "hf-0123456789ab", "handle": "hf:someone", "source": "hf", "created": 1751400000.0,
                           "finished": 1751400000.0, "status": "accepted", "score": 0.5, "visibility": "public",
                           "reason": "Imported (scored there with constellaration 0.2.6). Re-verify with "
                                     "scripts/reproduce.py.", "versions": {"constellaration": "0.2.6 (HF Space)"},
                           "payload": [_boundary(0.001, 1)], "payload_hash": "hf:x", "n_boundaries": 1}, b, [])
    repo.write_submission({"id": "S-dddddddddddd", "handle": "alice", "source": "arena", "agent": "codex",
                           "model": "m-desk", "created": 1795000000.0, "finished": 1795000000.0,
                           "status": "accepted", "score": 0.0, "visibility": "public",
                           "reason": "infeasible: 'mirror ratio' normalized violation 0.3 > tolerance 0.01",
                           "payload": [_boundary(0.002, 2)], "payload_hash": "d:x", "n_boundaries": 1}, b, [])
    base = repo.git("rev-parse", "HEAD").strip()
    sh(repo.path, "git", "checkout", "-q", "-b", "pr")
    rel = "submissions/s2-simple-to-build/2026/11/S-aaaaaaaaaaaa"
    d = repo.path / rel
    (d / "code").mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": "S-aaaaaaaaaaaa", "board": b.id, "handle": "alice",
                                             "agent": "claude-code", "model": "claude-opus-5-5",
                                             "created": 1795900000.0, "description": "damp"}))
    (d / "submission.json").write_text(json.dumps(_boundary(0.003, 3)))
    (d / "METHOD.md").write_text(METHOD)
    (d / "trace.tsv").write_text("step\tscore\n0\t0.1\n1\t0.2\n")
    (d / "code" / "damp.py").write_text("print('damp')\n")
    sh(repo.path, "git", "add", "-A")
    sh(repo.path, "git", "-c", "user.name=torvalds", "-c", "user.email=t@x", "commit", "-q", "-m", SPOOF)
    head = repo.git("rev-parse", "HEAD").strip()
    work = tmp / "pr-files"
    shutil.copytree(d, work)
    sh(repo.path, "git", "checkout", "-q", "main")
    assert gv.gate(str(repo.path), base, head, "alice", 4242)["ok"]
    rc = tmp / "receipts" / "S-aaaaaaaaaaaa"
    gv.run_dir(str(work), b.id, str(rc / "receipt.json"))
    (rc / "submission.ref.json").write_text(json.dumps({"dir": rel}))
    gv.land(str(repo.path), 7, head, str(tmp / "receipts"), "alice", 4242)
    return repo.path


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("web")
    rec = records(tmp)
    gh, gh_url = serve(GitHub)
    out = tmp / "site"
    env = {**os.environ, "ARENA_AVATAR_UPSTREAM": gh_url + "/u/", "ARENA_GITHUB_API": gh_url, "GITHUB_TOKEN": "",
           "GH_TOKEN": ""}
    p = subprocess.run([sys.executable, "scripts/build_static.py", "--records", str(rec), "--out", str(out),
                        "--base", "http://127.0.0.1"], cwd=ROOT, env=env, capture_output=True, text=True)
    gh.shutdown()
    assert p.returncode == 0, p.stderr[-2000:]
    web, url = serve(partial(Quiet, directory=str(out)))
    yield out, url
    web.shutdown()


def dom(url: str) -> str:
    p = subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=10000",
                        "--dump-dom", url], capture_output=True, text=True, timeout=120)
    return p.stdout


def text(h: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)))


def test_photo_only_beside_work_that_came_by_pull_request(site):
    out, url = site
    assert (out / "avatars" / "4242.png").exists()
    pr, desk = dom(url + "/s/S-aaaaaaaaaaaa/"), dom(url + "/s/S-dddddddddddd/")
    assert '<img src="/avatars/4242.png"' in pr
    assert "/avatars/" not in desk.split('<div class="bar">', 1)[1].split("</div>", 1)[0]
    assert "The desk does not check names" in text(desk)
    me = dom(url + "/solver/alice/")
    assert "Sent by pull request" in text(me) and "Sent to the desk under this name" in text(me)
    assert "may not come from the GitHub account above" in text(me)
    assert 'href="https://github.com/alice-renamed"' in me and "now called alice-renamed" in text(me)
    assert 'href="https://github.com/alice"' not in me  # the old login may belong to someone else now


def test_the_submitters_commit_cannot_claim_a_pull_request_or_an_author(site):
    _, url = site
    pr = dom(url + "/s/S-aaaaaaaaaaaa/")
    assert "torvalds" not in "".join(re.findall(r'href="([^"]+)"', pr))
    assert 'href="https://github.com/stubbi/ignition-records/pull/7"' in pr and ">#7</a> merged" in pr
    t = text(pr)
    assert "Fields the submitter wrote in the commit" in t and "Ignition did not check its author or date" in t
    assert "The submitter declared the agent Claude Code and the model claude-opus-5-5" in t


def test_method_text_is_shown_as_written(site):
    _, url = site
    t = text(dom(url + "/s/S-aaaaaaaaaaaa/"))
    assert "damp the $\\iota$'s harmonics and keep $& and $' intact" in t
    assert "#39" not in t


def test_record_files_come_from_this_site(site):
    out, url = site
    rel = "files/submissions/s2-simple-to-build/2026/11/S-aaaaaaaaaaaa"
    assert (out / rel / "trace.tsv").exists() and (out / rel / "code" / "damp.py").exists()
    t = text(dom(url + "/s/S-aaaaaaaaaaaa/"))
    assert "print('damp')" in t and "Raw trace, 2 lines" in t


def test_imports_and_infeasible_results_are_not_called_verified(site):
    _, url = site
    hf, desk = dom(url + "/s/hf-0123456789ab/"), dom(url + "/s/S-dddddddddddd/")
    assert ">Scored by HF<" in hf and "0.2.6 (HF" not in hf and "scripts/reproduce.py" not in hf
    assert "did not record which constellaration version" in text(hf)
    assert '<span class="pill infeasible">Infeasible</span>' in desk
