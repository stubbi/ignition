"""Leaderboard and progress logic in web/index.html, run in node with small stand-ins for the page helpers."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HTML = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text()
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")

STUBS = r"""
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const nameOf = h => String(h).replace(/^hf:/, "");
const who = (h, src) => `<span class="who"><a class="handle">${esc(nameOf(h))}</a>${src === "hf" ? '<span class="src">imported from HF</span>' : ""}</span>`;
const ago = t => "ago"; const L = p => p; const enc = encodeURIComponent; const nowS = () => 1.8e9;
const fmt = (v, d = 5) => v == null ? "–" : String(+v.toFixed(d));
const TRACK = {"s1-geometrical": "S1", "s2-simple-to-build": "S2", "s3-mhd-stable": "S3"};
const subLink = id => id;
const agentChip = (a, m) => `<span class="chip">${esc(a || "")} ${esc(m || "")}</span>`;
"""


def _region(start: str, end: str) -> str:
    i = HTML.index(start)
    return HTML[i:HTML.index(end, i)]


def _run(body: str):
    code = STUBS + "\n".join([
        _region("const CODE_WEB =", "/* Handles that belong to one solver"),
        _region("/* Handles that belong to one solver", "function niceTicks("),
        _region("/* ---- the three tracks side by side", "function overviewBlock("),
        _region("/* S3: results after the last record", "/* ---- who moved it ---- */"),
        _region("/* ---- leaderboards ---- */", "function miniBoard("),
        _region("/* The ranking column comes right after the solver", "function trackBlock("),
    ]) + "\nconsole.log(JSON.stringify((() => {" + body + "})()));"
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


STATUSES = ["here", "matched", "differs", "failed", "unstable", "partial", "unfinished", "none", "pending"]


def test_every_rerun_status_has_words_and_only_same_results_count_as_checked():
    r = _run(f"""
      const out = {{}};
      for (const st of {json.dumps(STATUSES + ["bogus"])}) {{
        const x = {{source: "hf", reverify: {{status: st, done: 2, total: 5}}}};
        out[st] = {{of: checkOf(x), kind: checkKind(x), checked: checked(x), text: checkText(x)}};
      }}
      out.absent = {{of: checkOf({{source: "hf"}}), checked: checked({{source: "hf"}})}};
      out.pr = {{of: checkOf({{source: "github", check: "here"}}), checked: checked({{source: "github", check: "here"}})}};
      return out;""")
    for st in STATUSES:
        assert r[st]["text"] and "undefined" not in r[st]["text"], st
    assert {st for st in STATUSES if r[st]["checked"]} == {"here", "matched"}
    assert {st for st in STATUSES if r[st]["kind"] == "warn"} == {"differs", "failed", "unstable"}
    assert r["bogus"]["of"] == "pending" and not r["bogus"]["checked"]
    assert r["absent"] == {"of": "pending", "checked": False}
    assert r["pr"] == {"of": "here", "checked": True}
    assert "2 of 5" in r["partial"]["text"]


def test_overview_plots_each_track_in_its_own_physical_measure():
    r = _run("""
      const lb = (id, multi, vals) => ({board: {id, multi}, community_value: vals.at(-1), recent: [],
        records: vals.map((v, i) => ({id: id + i, created: 1.75e9 + i*1e6, value: v, credit: i ? v - vals[i-1] : 0, handle: "hf:a", source: "hf"}))});
      return overviewData([lb("s1-geometrical", false, [0.9694, 0.9807809]), lb("s2-simple-to-build", false, [0.4307, 0.6956]),
                           lb("s3-mhd-stable", true, [129.796, 285.2709])]).map(x => ({k: x.key, v: x.steps.map(s => s.v), line: x.T.tileLine(x.s0, x.last)}));""")
    s1, s2, s3 = r
    assert s1["v"][0] == pytest.approx(1 + 9 * (1 - 0.9694)) and s1["v"][1] == pytest.approx(1 + 9 * (1 - 0.9807809))
    assert s1["v"][1] < s1["v"][0] and "Lower is better" in s1["line"]
    assert s2["v"] == pytest.approx([20 * 0.4307, 20 * 0.6956])
    assert s3["v"] == pytest.approx([129.796, 285.2709]) and "2.2 times" in s3["line"]


def test_leaderboard_puts_the_ranking_number_next_to_the_solver():
    r = _run("""
      const mk = multi => ({board: {id: multi ? "s3-mhd-stable" : "s1-geometrical", multi}, aliases: [],
        solvers: [{handle: "hf:a", source: "hf", best: 0.98, credit: 0.01, records: 1, submissions: 3, last: 1.7e9, model: "m"}]});
      const head = html => [...html.matchAll(/<th[^>]*>([^<]*)<\\/th>/g)].map(m => m[1]);
      return {single: head(lbTable(mk(false))), multi: head(lbTable(mk(true)))};""")
    assert r["single"][:3] == ["Solver", "Best score", "Frontier moved"]
    assert r["multi"][:3] == ["Solver", "Area added to the front", "Own hypervolume"]


def test_small_s3_gains_keep_their_digits_and_ties_share_a_rank():
    r = _run("""
      const b3 = {multi: true}, b1 = {multi: false};
      const lb = {board: {id: "s1-geometrical", multi: false}, aliases: [], solvers: [
        {handle: "hf:a", best: 0.9807809, credit: 0, records: 0, submissions: 1, last: 1}, {handle: "hf:b", best: 0.9807809, credit: 0, records: 0, submissions: 1, last: 2},
        {handle: "hf:c", best: 0.9807790, credit: 0, records: 0, submissions: 1, last: 3}]};
      return {small: gv(b3, 0.00057), big: gv(b3, 18.2234), s1: gv(b1, 0.0000019), ranks: groupSolvers(lb).map(x => [x.handle, x.rank, x.tie])};""")
    assert r["small"] == "+0.00057" and r["big"] == "+18.22" and r["s1"] == "+0.000002"
    assert r["ranks"] == [["hf:a", 1, True], ["hf:b", 1, True], ["hf:c", 3, False]]


def test_related_handles_merge_in_the_solver_rows():
    r = _run("""
      const am = aliasMap([{key: "hf:DIL", label: "DIL", handles: ["hf:DIL", "hf:DIL (T04)"]}]);
      return groupSolverRows([{handle: "hf:DIL", share: 0.01, records: 1, submissions: 2, last: 5, boards: {"s1-geometrical": {best: 0.97, credit: 0.001}}},
                              {handle: "hf:DIL (T04)", share: 0.02, records: 2, submissions: 1, last: 9, boards: {"s1-geometrical": {best: 0.975, credit: 0.002}}},
                              {handle: "hf:x", records: 0, submissions: 1, last: 1, boards: {}}], am);""")
    dil = next(x for x in r if x["handle"] == "hf:DIL")
    assert dil["nHandles"] == 2 and dil["share"] == pytest.approx(0.03) and dil["records"] == 3
    assert dil["boards"]["s1-geometrical"] == {"best": 0.975, "credit": pytest.approx(0.003), "records": 0}
    assert len(r) == 2 and r[-1]["share"] == 0


def test_problem_pages_count_in_words_and_link_every_version_and_draft_track():
    code = STUBS + """
const WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
const PATHMODE = true, ST_LABEL = {live: "Accepting submissions", draft: "Statement in progress"};
""" + _region("function countLine(", "const termList") + _region("// The tracks of one problem", "function statusCard(") \
        + _region("// Every released text of a problem", "async function pProblemVersion(") + """
const p1 = {id: "P1", draft_tracks: [{id: "s4"}], tracks: [{id: "s1", label: "S1", name: "a", url: "/board/s1", status: "live"},
  {id: "s4", label: "S4", name: "b", url: null, status: "draft"}]};
const vs = [{key: "1.2", label: "Version 1.2", url: "/problems/P1/1.2", permalink: "/problems/P1/1.2", current: false},
  {key: "1.3", label: "Version 1.3", url: "/problems/P1", permalink: "/problems/P1/1.3", current: true}];
console.log(JSON.stringify({count: countLine({released: 4, live: 1, drafts: 7, waiting: 1}),
  rail: [...trackRail(p1, "s1").matchAll(/href="([^"]+)"/g)].map(m => m[1]),
  versions: [...versionsCard(vs, null, null).matchAll(/href="([^"]+)"/g)].map(m => m[1]),
  single: versionsCard([vs[1]], null, null).includes("/problems/P1/1.3"),
  own: versionsCard(vs, "1.2", null).match(/<dt>Permalink<\/dt><dd><a href="([^"]+)"/)[1]}));"""
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout)
    assert r["count"] == ("Four problems have a released statement, and one of them accepts submissions today. Seven "
                          "have a draft, and one waits for data.")
    assert r["rail"] == ["/board/s1", "/problems/P1#draft-s4"]
    assert r["versions"] == ["/problems/P1/1.2", "/problems/P1/1.3"] and r["single"]
    assert r["own"] == "/problems/P1/1.2", "a superseded version's page shows its own permalink"
    assert ".statement code{overflow-wrap:anywhere}" in HTML, "long file names in a statement wrap on a phone"


def _trace(tsv: str):
    code = STUBS + _region("function traceRows(", "/* ---------- progress charts") + \
        f"\nconst t = {json.dumps(tsv)};\nconsole.log(JSON.stringify({{svg: traceSVG(t), lines: traceRows(t).length - 1}}));"
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_trace_saved_with_windows_line_endings_is_charted_like_any_other():
    """Land keeps trace.tsv byte for byte, so a trace written on Windows reaches the page with CRLF line endings."""
    lf = "step\tscore\tstatus\n0\t0.1\tkeep\n1\t0.2\tdiscard\n2\t0.3\tkeep\n"
    for tsv in (lf, lf.replace("\n", "\r\n"), lf.replace("\n", "\r")):
        r = _trace(tsv)
        assert r["lines"] == 3 and r["svg"].startswith("<svg") and "score up" in r["svg"], (repr(tsv[:12]), r)
        assert r["svg"].count('fill="var(--halpha)"') == 2, "the status column is read too"
