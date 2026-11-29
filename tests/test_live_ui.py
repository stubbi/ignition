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
    code = STUBS + _region("/* A time of day", "const enc =") + extra + _region("const STAGE = {", "async function pLive(){") + \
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
    h = _run("return inVerificationSection({in_verification: [], typical_s: {}, landed: [], github_error: 'URLError'});",
             extra="const window = {};")
    assert "could not be read" in h and "Nothing in verification" not in h
    h = _run(f"return inVerificationSection({{in_verification: [], typical_s: {{}}, landed: [{{created: {G}}}]}});")
    assert "Nothing in verification. Last verdict 05:00 UTC." in h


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


# ---------------------------------------------------------------------- round 3
def test_a_time_carries_its_date_unless_it_is_today():
    out = _run("return [at(1795928400, 1795929000), at(1795928400 - 2 * 86400, 1795929000), "
               "at(1764000000, 1795929000)];")
    assert out == ["05:00 UTC", "27 Nov 05:00 UTC", "24 Nov 2025 16:00 UTC"]
    assert '$("#mode").textContent = SNAP ? "Snapshot of " + day(SNAP.generated) : STATIC && window.IGN_BUILT ? ' \
           '"Updated " + at(window.IGN_BUILT, nowS())' in HTML


def test_the_static_live_page_says_when_it_last_changed():
    out = _run("""const flush = () => new Promise(r => setTimeout(r, 0));
      await pLive(); return $("#lvasof").textContent;""", extra=DOM + _region("async function pLive(){", "/* What the submitter's"))
    assert out == "Last change 05:00 UTC"


DOM = r"""
const focused = []; let writes = 0, html = "", said = [];
const mk = (href, key, i) => ({getAttribute: a => a === "href" ? href : null, focus: () => focused.push(key + ":" + i),
  closest: () => ({getAttribute: () => key})});
const rows = () => [mk("/solver/a", "pr-7", 0), mk("u7", "pr-7", 1), mk("/solver/a", "pr-9", 0), mk("u9", "pr-9", 1)];
let current = rows();
const body = {contains: () => html !== "", querySelectorAll: () => current,
  set innerHTML(v) { writes++; html = v; current = rows(); }, get innerHTML() { return html; }};
const nodes = {"#livebody": body, "#lvasof": {textContent: ""}, "#app": {innerHTML: ""},
  "#announcer": {set textContent(v) { said.push(v); }}};
const $ = q => nodes[q];
const document = {title: "", hidden: false, activeElement: null};
const IT = (n, stage) => ({source: "github", number: n, url: "u" + n, handle: "a", known: true, stage, since: 1795928300});
let data = {generated: 1795928400, static: true, in_verification: [IT(7, "queued"), IT(9, "queued")], typical_s: {}, landed: [], rerun: {}, desk: null};
const api = async p => p === "/api/live" ? data : p === "/api/activity" ? {notes: []} : {commits: []};
let tick = null; const setInterval = f => { tick = f; return 1; };
const window = {IGN_REPO_WEB: "https://github.com/o/records"};
"""


def test_focus_returns_to_the_same_link_of_the_same_row_and_changes_are_announced_once():
    out = _run("""const flush = () => new Promise(r => setTimeout(r, 0));
      await pLive();
      document.activeElement = current[2];  // the solver link of pull request #9, not the first one on the page
      data = {...data, generated: data.generated + 20, in_verification: [IT(7, "queued"), IT(9, "verifying")]};
      tick(); await flush();
      data = {...data, generated: data.generated + 20};  // a desk answers with a new time every 20 s
      tick(); await flush();
      return [writes, focused, said];""", extra=DOM + _region("async function pLive(){", "/* What the submitter's"))
    assert out[0] == 2 and out[1] == ["pr-9:0"]
    assert out[2] == ["Pull request #9: Verifying"]


def test_a_failed_read_says_so_plainly_and_links_the_open_pull_requests():
    h = _run("return inVerificationSection({in_verification: [], typical_s: {}, landed: [], "
             "github_error: 'HTTPError: HTTP Error 403: rate limit exceeded'});",
             extra="const window = {IGN_REPO_WEB: 'https://github.com/o/records'};")
    assert "The list of pull requests could not be read for this build." in h
    assert 'href="https://github.com/o/records/pulls"' in h and "403" not in h


def test_compute_rows_compare_like_with_like_and_small_costs_keep_their_digits():
    s = {"n_boundaries": 1, "compute": {"v": 1, "wall_s": 1500, "eval_s": {"official": 200, "low_fidelity": 640},
                                        "cost_usd": 0.004},
         "receipt": {"payload_sha256": "x", "elapsed_s": 73, "second_run": {"elapsed_s": 72}}}
    h = _run(f"return computePanel({json.dumps(s)});")
    assert "<th scope=\"row\">Wall time</th><td>25 min</td><td>–</td>" in h
    assert "<th scope=\"row\">Evaluation time</th><td>14 min</td><td>2 min in 2 runs</td>" in h
    assert "$0.004" in h


def test_the_error_links_point_at_sections_that_exist():
    from arena import agentdata as ad

    data = _region("async function pData(){", "\n}\n")
    for url in (ad.COMPUTE_URL, ad.TRACE_URL):
        assert f'id="{url.split("#")[1]}"' in data, url


def test_the_landed_list_names_tracks_the_way_the_rest_of_the_page_does():
    feed = _region("function feedHTML(act, n){", "function solverTable(")
    assert "on track ${TRACK[s.board] || esc(s.board)}" in feed


@pytest.mark.skipif(not (shutil.which("google-chrome") or shutil.which("chromium")), reason="needs headless Chrome")
def test_a_hidden_row_has_no_box(tmp_path):
    css = HTML[HTML.index("<style>"):HTML.index("</style>") + 8]
    page = tmp_path / "p.html"
    page.write_text(f"<!doctype html><html><head>{css}</head><body><dl class='kv'><dd><span class='dlrow' id='x' hidden>"
                    "evaluations <a href='#'>CSV</a></span></dd></dl><script>const b = document.getElementById('x')"
                    ".getBoundingClientRect(); document.title = 'h=' + b.height;</script></body></html>")
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    out = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--dump-dom", page.as_uri()],
                         capture_output=True, text=True, timeout=60).stdout
    assert "<title>h=0</title>" in out
