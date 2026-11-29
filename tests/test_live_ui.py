"""The live view, the compute table and the download links in web/index.html, run in node with stand-ins."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HTML = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text()
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")

STUBS = r"""
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const who = h => `<span class="who"><a class="handle" href="/solver/${h}">${esc(h)}</a></span>`;
const avatar = h => `<img alt="">`; const enc = encodeURIComponent; const L = p => p; const nowS = () => 1795929000;
const TRACK = {"s1-geometrical": "S1", "s2-simple-to-build": "S2", "s3-mhd-stable": "S3"};
const subLink = id => id; const ago = t => "ago"; const nf = n => Number(n || 0).toLocaleString("en");
const when = t => new Date(t*1000).toISOString().replace("T", " ").slice(0, 16) + " UTC";
const feedHTML = () => "<ul></ul>"; const fixLinks = () => {}; const SNAP = null, STATIC = true;
let liveTimer = null;
"""


def _region(start: str, end: str) -> str:
    i = HTML.index(start)
    return HTML[i:HTML.index(end, i)]


def _run(body: str, extra: str = ""):
    code = STUBS + extra + _region("const STAGE = {", "async function pLive(){") + \
        _region("/* What the submitter's harness measured", "async function pData(){") + \
        "\n(async () => { const r = await (async () => {" + body + "})(); console.log(JSON.stringify(r)); })();"
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


G = 1795928400  # 05:00 UTC
ITEMS = [
    {"source": "github", "number": 7, "url": "u7", "title": "s3-mhd-stable: twelve points", "handle": "alice",
     "known": True, "board": "s3-mhd-stable", "stage": "verifying", "parts_done": 1, "parts": 2, "since": G - 600,
     "run_url": "r7"},
    {"source": "github", "number": 9, "url": "u9", "title": "s2-simple-to-build: first try", "handle": "newcomer",
     "known": False, "board": "s2-simple-to-build", "stage": "queued", "since": G - 60, "run_url": "r9"},
    {"source": "github", "number": 6, "url": "u6", "title": "s1: x", "handle": "alice", "known": True,
     "board": "s1-geometrical", "stage": "refused", "since": G - 3000, "run_url": "r6"},
]


def test_refused_pull_requests_are_not_in_verification_and_stages_use_the_verdict_palette():
    h = _run(f"return inVerificationSection({json.dumps({'in_verification': ITEMS, 'typical_s': {}, 'landed': []})});")
    now, stopped = h.split('id="lv-stop"')
    assert "Pull request #7" in now and "Pull request #9" in now and "Pull request #6" not in now
    assert "Pull request #6" in stopped and '<span class="pill rejected">Refused' in stopped
    assert '<span class="pill running">Verifying 1 of 2' in now and '<span class="pill queued">Queued' in now
    assert "Started 04:50 UTC" in now  # a time of day, not a count from the reader's clock
    assert 'href="https://github.com/newcomer"' in now and 'href="/solver/alice"' in now
    assert ": twelve points" in now and "s3-mhd-stable:" not in now


def test_a_failed_read_shows_the_error_and_no_empty_state():
    h = _run("return inVerificationSection({in_verification: [], typical_s: {}, landed: [], github_error: 'URLError'});")
    assert "could not be read" in h and "Nothing in verification" not in h
    h = _run(f"return inVerificationSection({{in_verification: [], typical_s: {{}}, landed: [{{created: {G}}}]}});")
    assert "Nothing in verification. Last verdict 05:00 UTC." in h


def test_the_live_page_redraws_only_when_something_changed_and_keeps_focus():
    dom = r"""
    const focused = []; let writes = 0, html = "";
    const link = href => ({getAttribute: () => href, focus: () => focused.push(href)});
    const body = {contains: () => html !== "", querySelectorAll: () => [link("u7"), link("u9")],
      set innerHTML(v) { writes++; html = v; }, get innerHTML() { return html; }};
    const nodes = {"#livebody": body, "#lvasof": {textContent: ""}, "#app": {innerHTML: ""}};
    const $ = q => nodes[q];
    const document = {title: "", hidden: false, activeElement: link("u9")};
    let data = {generated: 1795928400, in_verification: [], typical_s: {}, landed: [], rerun: {}, desk: null};
    const api = async p => p === "/api/live" ? data : p === "/api/activity" ? {notes: []} : {commits: []};
    let tick = null; const setInterval = f => { tick = f; return 1; };
    """
    out = _run("""const flush = () => new Promise(r => setTimeout(r, 0));
      await pLive(); tick(); await flush(); const same = writes;
      data = {...data, in_verification: [{source: "github", number: 9, url: "u9", handle: "a", known: true,
              stage: "queued", since: 1795928300}]};
      tick(); await flush();
      return [same, writes, focused, $("#lvasof").textContent];""",
               extra=dom + _region("async function pLive(){", "/* What the submitter's harness measured"))
    assert out[0] == 1 and out[1] == 2 and out[2] == ["u9"]
    assert out[3] == "As of 2026-11-29 05:00 UTC"


def test_the_verifier_column_counts_boundaries_and_sums_its_runs():
    s = {"n_boundaries": 12, "compute": {"v": 1, "peak_rss_mb": 2764.8},
         "receipt": {"payload_sha256": "x", "elapsed_s": 700, "peak_rss_mb": 2611.2,
                     "second_run": {"elapsed_s": 690, "peak_rss_mb": 2609.9}}}
    h = _run(f"return computePanel({json.dumps(s)});")
    assert "24 official" in h and "23 min in 2 runs" in h
    assert "2.8 GB" in h and "2.6 GB" in h


def test_the_evaluations_files_are_hidden_until_the_track_has_rows():
    h = _run("return downloadPanel({id: 'S-1', status: 'accepted', board: 's1-geometrical', repo: {files: []}});")
    assert '<span class="dlrow" id="dlev" hidden>' in h


def test_downloads_are_linked_from_the_footer_and_the_track_page():
    assert '<a href="/data" data-link>Downloads</a>' in HTML
    assert 'data-link>Download every submission</a>' in _region("async function pBoard(", "async function pRecords(")
