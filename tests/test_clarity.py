"""The clarity checks of scripts/clarity.py: the rules on their own, then a fixture build that renders every
state of the site (imports and pull requests as records, accepted and infeasible, re-run imports, submitters'
own commits, grouped handles, a report), every page at 1280 and 390 px in both themes.

Gates: style attributes, the page wider than a 390 px screen, targets under 24 px, contrast in both themes,
the footer's words, the words of each page type, exact sentences repeated across page types, and parity between
an import and a pull request in the same state. Everything that judges words or taste is a report: it is
written to clarity-report.md (and the CI step summary) and never fails.

Known entries of 2026-11-29 are in tests/clarity/baseline.json and budget.json; both only shrink, and CI fails
a pull request that grows them. A new entry fails unless tests/clarity/reviewed.json lists it with a reason.

    CLARITY_BASELINE=propose python -m pytest tests/test_clarity.py   # new entries into reviewed.json, with a
                                                                      # table of them in clarity-proposed.md
    CLARITY_BASELINE=ratchet python -m pytest tests/test_clarity.py   # drop what is fixed
    CLARITY_REPORT=/tmp/clarity.json python -m pytest tests/test_clarity.py   # keep the full report
"""

import json
import os
import shutil
import subprocess
import sys
import warnings
from collections import Counter
from pathlib import Path

import pytest

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import engine, pareto, rerun, verifier  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.repo import RecordsRepo  # noqa: E402
from scripts import clarity  # noqa: E402
from tests.test_core import _boundary  # noqa: E402
from tests.test_knowledge import REPORT  # noqa: E402
from tests.test_rerun import _cycle  # noqa: E402
from tests.test_web_identity import GitHub, pull_request, serve  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "clarity"
CLOCK = 1796083200.0  # 2026-12-01 00:00 UTC: the pages' clock, so dates and charts do not move with the calendar
# CI always has Chrome; a missing one there is a failure, not a skip.
chrome = pytest.mark.skipif(not clarity.CHROME and not os.environ.get("CI"), reason="needs headless Chrome")


# ------------------------------------------------------------------------------------------ the copy rules
CAUGHT = [
    ("The line is the record.", "explains-ui"),
    ("The dashed line is the record.", "explains-ui"),
    ("A dashed line marks the record.", "explains-ui"),
    ("Each grey dot is another accepted result.", "explains-ui"),
    ("The x-axis shows the date of each record.", "explains-ui"),
    ("Higher is better.", "explains-ui"),
    ("Colour is height.", "explains-ui"),
    ("Point at the chart, tap it or use the arrow keys to read a date.", "explains-ui"),
    ("Moving the frontier counts, not absolute scores.", "not-x-but-y"),
    ("This is not a leaderboard but a record of verified results.", "not-x-but-y"),
    ("Ignition cannot check this.", "product-subject"),
    ("Results keep the leaderboard's score until Ignition re-runs them.", "qualifier"),
    ("The largest steps are named on the chart where they fit.", "qualifier"),
]
CLEAN = [
    "The capsule is compressed until ignition.",
    "Ignition requires a triple product above the Lawson value.",
    "The plasma column is stable to the kink.",
    "The figure of merit is the fusion gain.",
    "Magnetic islands, if any, are smaller than the ion gyroradius.",
    "The point at the magnetic axis has a rotational transform of 0.42.",
    "The plasma domain is simply connected.",
    "Minimise blanket thickness at a tritium breeding ratio of at least 1.10.",
    "The open question is the cheapest model whose ranking agrees with full gyrokinetics.",
]


def test_the_copy_rules_catch_the_tells():
    for sentence, rule in CAUGHT:
        assert rule in [h[0] for h in clarity.lint_sentence(sentence)], (sentence, clarity.lint_sentence(sentence))


def test_the_copy_rules_leave_the_physics_alone():
    for sentence in CLEAN:
        hits = [h[0] for h in clarity.lint_sentence(sentence) if h[0] in clarity.TELLS]
        assert not hits, (sentence, hits)


def test_precision_and_recall_on_the_held_out_sentences():
    """tests/clarity/heldout.json: 76 sentences of the live site, drawn with a fixed seed and labelled once, kept
    apart from the unit lists above. Published in principles.md: 8 of 11 tells caught, no honest sentence flagged.
    The copy rules are a report, not a gate, so the floors allow one more miss and one false flag."""
    s = clarity.heldout_scores(DATA / "heldout.json")
    warnings.warn(f"clarity, held out: precision {s['precision']:.2f}, recall {s['recall']:.2f} "
                  f"({s['caught']} of {s['tells']} tells, {len(s['false'])} of {s['honest']} honest flagged)",
                  stacklevel=1)
    assert s["caught"] >= 7 and len(s["false"]) <= 1, s
    units = {x for x, _ in CAUGHT} | set(CLEAN)
    assert not units & {i["text"] for i in json.loads((DATA / "heldout.json").read_text())["sentences"]}


def block(text, heading="", el="main > p", tag="p", data=False, region="main", hidden=False, section=None,
          exempt=False):
    return {"text": text, "heading": heading, "section": heading if section is None else section, "el": el,
            "tag": tag, "data": data, "exempt": exempt, "region": region, "hidden": hidden, "content": False,
            "heading_el": False}


def test_a_question_under_a_problem_title_is_not_a_caption():
    pages = {"/": {"blocks": [block("Which shape lowers the turbulent heat flux at fixed gradients?",
                                    heading="Turbulent heat transport")]}}
    assert not [f for f in clarity.copy_lint(pages) if f["rule"] == "caption-restates-heading"]


# ------------------------------------------------------------------------------------- the gated checks
S = "Results imported from the leaderboard keep the leaderboard's score until they are re-run."


def test_repeated_sentences_count_page_types_and_the_chrome_once():
    footer = block("Point your agent at a star, the records live in a public git repository.", region="footer")
    pages = {"/how/": {"blocks": [block(S), footer]}, "/faq/": {"blocks": [block(S), footer]},
             "/s/S-aaaa1111aaaa/": {"blocks": [block("A template sentence that every submission page shows below.")]},
             "/s/S-bbbb2222bbbb/": {"blocks": [block("A template sentence that every submission page shows below.")]},
             "/problems/P1/v1.0/": {"blocks": [block(S)]},
             "/boards/": {"blocks": [block(S)], "path": "/problems"},
             "/live/": {"blocks": [block(S + " Again."), block("Twice on one route, the same sentence is here."),
                                   block("Twice on one route, the same sentence is here.")]}}
    found = clarity.duplicates(pages)
    gated = sorted((d["page_type"], d["sentence"]) for d in found if d["gate"])
    assert gated == [("/faq/", S), ("/how/", S), ("/live/", S)]
    assert [d["routes"] for d in found if not d["gate"]] == [["/live/"]]
    pages["/library/"] = {"blocks": [block(S)]}
    keys = {d["key"] for d in clarity.duplicates(pages) if d["gate"]}
    assert f"/library/ | {clarity.norm(S)}" in keys, "a known sentence that spreads to a new page type is new"


def test_repeated_sentences_are_compared_with_their_numbers_masked():
    a, b = "Checked here with the same result so far: 1 of 3 records on the track.", \
        "Checked here with the same result so far: 3 of 3 records on the track."
    keys = {d["key"] for d in clarity.duplicates({"/": {"blocks": [block(a)]}, "/records/": {"blocks": [block(b)]}})}
    assert len(keys) == 2 and all(clarity.norm(a) in k for k in keys)


def test_page_header_and_text_after_the_footer_are_prose_not_chrome():
    s = "Every verdict is a commit authored by its solver, with the agent and model as co-authors."
    pages = {"/faq/": {"blocks": [block(s, region="main", el="main > header > p")]},
             "/how/": {"blocks": [block(s, region="page", el="body > div")]},
             "/dead-ends/": {"blocks": [block(s, el="main > p.meta")]}}
    assert sorted(d["page_type"] for d in clarity.duplicates(pages) if d["gate"]) == ["/dead-ends/", "/faq/", "/how/"]


def test_the_word_budget_is_per_route_and_a_new_route_gets_its_page_types_largest():
    def page(n):
        return {"blocks": [block("One two three four five.", heading="Shape"),
                           block(" ".join(["word"] * n), heading="Method"),
                           block("0.69 0.70 0.71 0.72", heading="Method", data=True, tag="td"),
                           block("Hidden words behind a disclosure.", heading="Method", hidden=True),
                           block("Licence and contact.", region="footer")]}

    counts = clarity.word_counts({"/s/S-aaaa1111aaaa/": page(10), "/s/S-bbbb2222bbbb/": page(30)})
    assert counts["/s/S-aaaa1111aaaa/ § whole page"]["words"] == 15
    assert counts["/s/*/ § a new route"] == {"words": 35, "route": "/s/S-bbbb2222bbbb/"}
    assert counts["/s/*/ § Method"]["words"] == 30  # sections are in the report
    budget = {"/s/S-aaaa1111aaaa/ § whole page": 12, "/s/S-bbbb2222bbbb/ § whole page": 35,
              "/s/*/ § a new route": 35}
    over, _ = clarity.budget_check(counts, budget)
    assert over == ["/s/S-aaaa1111aaaa/ § whole page: 15 words, budget 12 (+3), on /s/S-aaaa1111aaaa/; cut as many "
                    "as you add, or list the budget in tests/clarity/reviewed.json with the reason"]
    counts = clarity.word_counts({"/s/S-cccc3333cccc/": page(40)})
    over, _ = clarity.budget_check(counts, budget)
    assert any(x.startswith("/s/S-cccc3333cccc/ § whole page: 45 words, budget 35") for x in over)
    counts = clarity.word_counts({"/problems/P1/": page(40), "/problems/P1/1.0/": page(50)})
    assert not any(k.startswith("/problems/*/*/") or "1.0" in k for k in counts), "a released version is a copy"


def view(faults=(), styles=None):
    return {"faults": list(faults), "styles": styles or {}, "styled": len(styles or {}), "errors": []}


def test_layout_gates_are_keyed_by_element_and_page_type():
    foot = {"footer footer > div.wrap > div > p {margin}": 1}
    pages = {"/how/": {"layout": {"390-light": view(styles={**foot, "main main.wrap > h1.page {font-size}": 1})}},
             "/faq/": {"layout": {"390-light": view(styles=foot),
                                  "1280-light": view([{"kind": "page-overflow", "el": "div.wide", "region": "main",
                                                       "detail": "x"}])}}}
    rows = {r["key"]: r for r in clarity.layout_faults(pages)}
    assert set(rows) == {"inline-style | site chrome | footer > div.wrap > div > p | style attribute {margin}",
                         "inline-style | /how/ | main.wrap > h1.page | style attribute {font-size}",
                         "page-overflow | /faq/ | 1280 | div.wide"}
    assert not rows["page-overflow | /faq/ | 1280 | div.wide"]["gate"], "only the 390 px overflow gates"
    pages["/live/"] = {"layout": {"390-light": view(styles={"main main.wrap > h1.page {font-size}": 1})}}
    assert "inline-style | /live/ | main.wrap > h1.page | style attribute {font-size}" in {
        r["key"] for r in clarity.layout_faults(pages)}, "the same style on a new page type is a new entry"


BASE = {"layout": ["a", "b", "x"], "duplicates": [], "parity": [], "footer_words": 40, "style_counts": {"b": 2}}


def test_a_drop_passes_a_new_entry_fails_and_a_reviewed_one_passes():
    now = {"layout": ["b", "c", "d"], "duplicates": [], "parity": [], "footer_words": 41, "style_counts": {"b": 3}}
    reviewed = {"layout": [{"key": "c", "why": "the copy button is joined to its command on purpose"},
                           {"key": "d", "why": "ok"}]}
    new, fixed, problems = clarity.compare(now, BASE, reviewed)
    assert new["layout"] == ["d"] and fixed["layout"] == ["a", "x"] and new["footer_words"] == ["40 -> 41"]
    assert new["style_counts"] == ["b: 2 -> 3 on one route"], "more instances of a known style are new"
    assert problems == ["layout: d: a reason of five words or more is needed"]
    assert clarity.ratchet(now, BASE)["layout"] == ["b"]


def test_a_reviewed_entry_can_raise_a_style_count_with_a_reason(tmp_path):
    now = {"layout": ["a", "b", "x"], "duplicates": [], "parity": [], "footer_words": 40, "style_counts": {"b": 3}}
    reviewed = {"style_counts": {"b": {"count": 3, "why": "the home page lists one more avatar now"}}}
    new, _, problems = clarity.compare(now, BASE, reviewed)
    assert new["style_counts"] == [] and problems == []
    new, _, problems = clarity.compare(now, BASE, {"style_counts": {"b": {"count": 3, "why": "ok"}}})
    assert new["style_counts"] == ["b: 2 -> 3 on one route"]
    assert problems == ["style_counts: b: a reason of five words or more is needed"]
    base, head = clarity.Files(tmp_path / "base"), clarity.Files(tmp_path / "head")
    head.reviewed = reviewed
    assert clarity.additions(base, head) == ["style_counts: b: 3 on one route (why: the home page lists one more "
                                             "avatar now)"]


def test_a_baseline_without_a_key_fails_instead_of_switching_the_gate_off():
    now = {"layout": [], "duplicates": [], "parity": [], "footer_words": 500, "style_counts": {}}
    _, _, problems = clarity.compare(now, {k: v for k, v in BASE.items() if k != "footer_words"})
    assert problems == ["baseline.json has no footer_words, which would switch its gate off"]


def test_a_pull_request_may_shrink_the_baseline_but_not_loosen_it(tmp_path):
    base, head = clarity.Files(tmp_path / "base"), clarity.Files(tmp_path / "head")
    base.baseline, base.budget = BASE, {"/how/ § whole page": 300, "/s/*/ § a new route": 200}
    head.baseline = {**BASE, "layout": ["a", "b"], "footer_words": 39}
    head.budget = {"/how/ § whole page": 290, "/s/*/ § a new route": 200}
    assert clarity.loosened(base, head, {"/how/ § whole page": {}}) == []
    head.baseline = {k: v for k, v in BASE.items() if k != "parity"} | {"layout": ["a", "x", "z"]}
    head.budget = {"/new/ § whole page": 120, "/s/*/ § a new route": 250, "/s/S-1/ § whole page": 120}
    assert clarity.loosened(base, head, {"/how/ § whole page": {}}) == [
        "tests/clarity/baseline.json has no parity, which would switch its gate off after the merge",
        "baseline.json adds layout: z; list it in tests/clarity/reviewed.json with the reason",
        "budget.json drops /how/ § whole page (300 words) while the route is still built",
        "budget.json adds /new/ § whole page: 120 words; list it in tests/clarity/reviewed.json with the reason",
        "budget.json raises /s/*/ § a new route: 200 -> 250 words"], "a route under its page type's budget is fine"


def test_the_judge_lists_each_reviewed_addition_as_an_annotation(tmp_path):
    base, head = clarity.Files(tmp_path / "base"), clarity.Files(tmp_path / "head")
    head.reviewed = {"layout": [{"key": "q", "why": "the avatar size is set from its data"}],
                     "budget": {"/how/ § whole page": {"words": 400, "why": "ok"}}}
    assert clarity.additions(base, head) == ["layout: q (why: the avatar size is set from its data)",
                                             "budget: /how/ § whole page: 400 words (why: ok)"]
    a = clarity.annotation("warning", "tests/clarity/reviewed.json", "Accepted in review", "line one\nline two")
    assert a == "::warning file=tests/clarity/reviewed.json,title=Accepted in review::line one%0Aline two"
    items = [(f"g{i % 12}", f"entry {i}") for i in range(40)]
    out = clarity.grouped("error", "f", "t", items)
    assert len(out) == 10 and out[-1].endswith("9 more in 3 groups: g7, g8, g9"), "GitHub shows ten per step"
    assert out[0] == "::error file=f,title=t::g0: 4%0Aentry 0%0Aentry 12%0Aentry 24%0Aentry 36"
    counts = {"/how/ § whole page": {"words": 400, "route": "/how/"}}
    over, _ = clarity.budget_check(counts, {"/how/ § whole page": 300}, head.reviewed["budget"])
    assert over == ["/how/ § whole page: listed in tests/clarity/reviewed.json without a reason of five words or more"]


def test_parity_asks_each_submission_to_show_the_data_it_holds(tmp_path):
    sub = tmp_path / "api" / "submissions"
    sub.mkdir(parents=True)
    rec = {"status": "accepted", "board": "s2-simple-to-build", "results": [], "receipt": None,
           "repo": {"files": [{"name": "trace.tsv"}]}}
    rerun = {"total": 1, "done": 1, "files": ["x"]}
    (sub / "hf-a.json").write_text(json.dumps({**rec, "source": "hf", "rerun": rerun}))
    (sub / "S-b.json").write_text(json.dumps({**rec, "source": "github", "receipt": {"payload_sha256": "h"},
                                              "results": [{"metrics": {}}], "repo": {"files": []}}))
    sec = lambda h, **k: {"heading": h, "text": "", "dl": False, "table": False, "chart": False, **k}  # noqa: E731
    pages = {"/s/hf-a/": {"structure": {"sections": [sec("Verification receipt", text="Not re-run yet.")]}},
             "/s/S-b/": {"structure": {"sections": [sec("Constraint activity", table=True),
                                                    sec("Verification receipt", dl=True)]}}}
    keys = {e["key"] for e in clarity.parity(pages, tmp_path)}
    assert keys == {f"{k} | held in the record, not shown | import" for k in ("results", "trace", "receipt")}
    pages["/s/S-b/"]["structure"]["sections"][0]["heading"] = "Every boundary in the set"
    assert "results | held in the record, not shown | pull request" not in {
        e["key"] for e in clarity.parity(pages, tmp_path)}, "a table of results shows them, whatever its heading"


def test_a_page_that_says_two_things_that_cannot_both_be_true_is_reported():
    page = {"blocks": [block("Re-run by Ignition's verifier: 131 of 138 boundaries so far."),
                       block("Ignition has not re-run this result yet.")]}
    assert [c["route"] for c in clarity.contradictions({"/s/hf-x/": page})] == ["/s/hf-x/"]


def test_propose_writes_a_table_a_person_can_read(tmp_path):
    (tmp_path / "baseline.json").write_text(json.dumps({"style_counts": {"inline-style | / | p | {margin}": 2}}))
    rep = {"now": {"layout": ["k1"], "duplicates": [], "parity": [], "footer_words": 3,
                   "style_counts": {"inline-style | / | p | {margin}": 3}},
           "words": {"/new/ § whole page": {"words": 7, "route": "/new/"}},
           "layout": [{"key": "k1", "kind": "small-target", "el": "nav > a", "detail": "12 x 12 px", "gate": True,
                       "page_type": "/new/", "routes": ["/new/"], "views": ["390-light"]}],
           "duplicates": [], "parity": []}
    md = clarity.Files(tmp_path).update("propose", rep)
    reviewed = json.loads((tmp_path / "reviewed.json").read_text())
    assert reviewed["layout"] == [{"key": "k1", "why": "", "check": "small-target", "page_type": "/new/",
                                   "what": "nav > a: 12 x 12 px", "example": "/new/"}]
    assert "| small-target | /new/ | nav > a: 12 x 12 px | /new/ |" in md and "| word budget | /new/ |" in md
    assert reviewed["style_counts"] == {"inline-style | / | p | {margin}": {"count": 3, "why": ""}}
    assert "| style count | / |" in md


# --------------------------------------------------------------------------------------- synthetic pages
FAULTS = """<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><style>
body{margin:0;font:16px/1.5 sans-serif;color:#111;background:#fff}#app{width:300px;padding:16px}
.box{border:1px solid #888;padding:8px}.a{margin:0 0 10px}.b{margin:0;padding-left:3px}
.out{width:340px;height:10px;background:#ccc}.wide{width:1400px;height:4px}
nav a{display:inline-block;width:12px;height:12px;font-size:9px}h3{margin:0}h3+p{margin:0}
.card{border:1px solid #888;padding:12px;margin-top:16px}.card p{margin:0}.card.off p{padding-left:3px}
.faint{color:#bbb}@media (prefers-color-scheme:dark){body{background:#111;color:#eee}.dim{color:#333}}
h2 span{display:block;font-size:14px}</style></head><body><div id="announcer">ready</div>
<main id="app"><p class="a">First paragraph.</p><p class="b">Ten px below the first and three px in.</p>
<div class="box">A box</div><div class="box">touching the box above</div><div class="out"></div>
<nav><a href="/x">x</a><a href="/y">y</a></nav><div style="color:red">styled</div>
<h3>A heading</h3><p>Its paragraph touches it.</p><p class="faint">Too faint to read.</p><p class="dim">Dim in dark.</p>
<div class="card"><p>Text in a card.</p></div><div class="card off"><p>Text three px further in.</p></div>
<h2>Confinement<span>Shape a magnetic field that holds the plasma.</span></h2></main>
<div class="wide"></div><footer><p>Licence.</p><div>A sentence in a div counts too.</div></footer></body></html>"""


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory):
    d = tmp_path_factory.mktemp("synthetic")
    (d / "index.html").write_text(FAULTS)
    srv, url = clarity.serve(d)
    try:
        yield clarity.collect(url, ["/"], workers=1)["/"]
    finally:
        srv.shutdown()


@chrome
def test_the_layout_lint_sees_each_fault(synthetic):
    found = [(f["kind"], f["el"], view) for view, m in synthetic["layout"].items() for f in m["faults"]]
    for kind, el, view in [("outside-parent", "div.out", "1280-light"), ("off-scale-gap", "p.b", "1280-light"),
                           ("near-miss-edge", "p.b", "1280-light"), ("touching", "div.box", "390-light"),
                           ("heading-touching", "h3", "1280-light"), ("small-target", "nav > a", "390-light"),
                           ("page-overflow", "div.wide", "390-light"),
                           ("near-miss-edge", "div.card.off > p", "1280-light"),
                           ("low-contrast", "p.faint", "1280-light"), ("low-contrast", "p.dim", "1280-dark")]:
        assert any(k == kind and e.endswith(el) and v == view for k, e, v in found), (kind, el, view, found)
    assert synthetic["layout"]["1280-light"]["styled"] == 1
    assert not any(k == "low-contrast" and e.endswith("p.dim") and v == "1280-light" for k, e, v in found)
    assert synthetic["footer"]["words"] == 8, synthetic["footer"]


@chrome
def test_text_inside_a_heading_belongs_to_the_heading(synthetic):
    heads = [b for b in synthetic["blocks"] if "Confinement" in b["text"] or "Shape a magnetic" in b["text"]]
    assert len(heads) == 1 and heads[0]["exempt"] and heads[0]["heading_el"], heads
    assert "h2 Confinement Shape a magnetic field that holds the plasma." in synthetic["structure"]["headings"]


# The examples of W3C's Understanding 2.5.8 (Target Size, Minimum), as pages: each button or link is a target.
WCAG = """<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><style>
body{margin:0;font:16px/1.5 sans-serif}#app{padding:20px}div{display:flex;margin:0 0 40px}button{all:unset;
display:block;background:#ccc}.big button{width:24px;height:24px}.spaced button{width:20px;height:20px;
margin-right:4px}.tight button{width:20px;height:20px;margin-right:2px}.alone button{width:16px;height:16px}
.files{display:block}.files a{display:block;line-height:19px;margin:0 0 3.5px}</style></head><body>
<div id="announcer">ready</div><main id="app">
<div class="big"><button id="big1">a</button><button id="big2">b</button></div>
<div class="spaced"><button id="sp1">a</button><button id="sp2">b</button></div>
<div class="tight"><button id="ti1">a</button><button id="ti2">b</button></div>
<div class="alone"><button id="al1">a</button></div>
<p>Read the <a id="inline" href="/x">statement</a> before you submit a result to the track.</p>
<div class="files"><a id="f1" href="/1">meta.json</a><a id="f2" href="/2">receipt.json</a></div>
</main></body></html>"""


@pytest.fixture(scope="module")
def wcag(tmp_path_factory):
    d = tmp_path_factory.mktemp("wcag")
    (d / "index.html").write_text(WCAG)
    srv, url = clarity.serve(d)
    try:
        yield clarity.collect(url, ["/"], workers=1)["/"]
    finally:
        srv.shutdown()


@chrome
def test_the_judge_fails_on_a_new_entry_and_on_a_missing_key_and_passes_a_reviewed_one(tmp_path, capsys):
    site, base, head = tmp_path / "site", tmp_path / "base", tmp_path / "head"
    site.mkdir()
    (site / "index.html").write_text(ROLES.replace("<main", '<main><p style="margin:0">Styled.</p'))
    (site / ".clarity.json").write_text(json.dumps({"clock": CLOCK}))
    assert clarity.site_clock(site) == CLOCK, "the judge measures with the fixture's clock"
    rep = clarity.run(site, clock=CLOCK)
    files = clarity.Files(base)
    files.update("record", {**rep, "now": clarity.baseline_of(rep)})
    styled = next(k for k in files.baseline["layout"] if k.endswith("{margin}"))
    assert clarity.judge(site, base, base) == 0, capsys.readouterr().out
    files.baseline["layout"].remove(styled)
    (base / "baseline.json").write_text(json.dumps(files.baseline))
    assert clarity.judge(site, base, base) == 1
    out = capsys.readouterr().out
    assert "::error file=tests/clarity/baseline.json,title=Clarity gate::new inline-style" in out, out
    shutil.copytree(base, head)
    (head / "reviewed.json").write_text(json.dumps({"layout": [{"key": styled, "why": "a test page sets its "
                                                                                    "margin on purpose"}]}))
    assert clarity.judge(site, base, head) == 0
    assert "::warning file=tests/clarity/reviewed.json" in capsys.readouterr().out
    shutil.copy(head / "reviewed.json", base / "reviewed.json")
    assert clarity.judge(site, base, head) == 0 and "::warning" not in capsys.readouterr().out, "reviewed on base"
    assert clarity.judge(site, head, head) == 0, "a base without a checker: the pull request's files stand in"
    assert "::warning file=tests/clarity/reviewed.json" in capsys.readouterr().out, "and every entry is listed"
    (base / "baseline.json").write_text(json.dumps({k: v for k, v in files.baseline.items() if k != "parity"}))
    assert clarity.judge(site, base, head) == 1
    assert "baseline.json has no parity" in capsys.readouterr().out


@chrome
def test_targets_follow_wcag_2_5_8_as_written(wcag):
    small = {f["el"].split("#")[-1] for f in wcag["layout"]["1280-light"]["faults"] if f["kind"] == "small-target"}
    assert small == {"ti1", "ti2", "f1", "f2"}, small  # 24 px squares, 4 px spacing, a lone icon, inline text pass


ROLES = """<!DOCTYPE html><html><head><style>.preadout{color:#555}</style></head><body><div id="announcer">ready</div>
<header class="top"><nav><a href="/">Home</a></nav></header><main id="app"><header><p>A page's own header is
prose.</p></header><p class="preadout">Point at the chart, tap it or use the arrow keys to read a date.</p>
<p class="meta">Notes are written by agents and shown as data.</p><table><tr><td>A table cell is data, not
prose.</td></tr></table><ul><li><a href="/s/1">S-1</a> by alice</li><li><a href="/s/2">S-2</a> by bob</li>
<li><a href="/s/3">S-3</a> by carol</li></ul><ul class="libitems"><li><h3><a href="/library/p-1">A paper's title is
the record's own.</a></h3><p>Its summary too.</p></li></ul><ul><li>A short list of advice, with <a href="/s/1">a
link</a>, is prose.</li></ul><p>0.6956 0.6931 0.6904 1.1730 13.91</p></main><footer><p>Licence.</p>
</footer><div>A sentence after the footer is still on the page.</div></body></html>"""


@pytest.fixture(scope="module")
def roles(tmp_path_factory):
    d = tmp_path_factory.mktemp("roles")
    (d / "index.html").write_text(ROLES)
    srv, url = clarity.serve(d)
    try:
        yield clarity.collect(url, ["/"], workers=1)["/"]
    finally:
        srv.shutdown()


@chrome
def test_prose_is_known_by_its_role_and_data_is_narrow(roles):
    def block_of(start):
        return next(b for b in roles["blocks"] if b["text"].startswith(start))

    assert block_of("A page's own header")["region"] == "main" and block_of("A sentence after")["region"] == "page"
    assert block_of("Home")["region"] in clarity.CHROME_REGIONS and block_of("Licence")["region"] == "footer"
    prose = [b["text"] for b in clarity.words_of(roles)]
    for start in ("Point at the chart", "Notes are written", "A page's own header", "A sentence after",
                  "A short list of advice"):
        assert any(t.startswith(start) for t in prose), (start, prose)
    for start in ("A table cell", "0.6956", "S-1 by alice", "A paper's title", "Its summary"):
        assert not any(t.startswith(start) for t in prose), (start, prose)


# ------------------------------------------------------------------------------------------ the fixture
T0 = 1751400000.0


def bnd(scale: float, seed: int, minor: float = 0.15, zs: float = 0.15) -> dict:
    """A boundary for the fake verifier: on S1 a minor radius of 0.3 is feasible, on S2 a zero z_sin[1][4] is."""
    b = _boundary(scale, seed)
    b["r_cos"][1][4], b["z_sin"][1][4] = minor, zs
    return verifier.canonical_boundary(b, BOARDS["s1-geometrical"])


def imported(repo: RecordsRepo, sid: str, board: str, handle: str, payload: list[dict], n: int,
             tamper: float = 0.0) -> None:
    """An import whose published numbers are the fake verifier's, so a re-run matches (or, tampered, differs)."""
    b = BOARDS[board]
    res = verifier.run(b, payload).results
    sub = {"id": sid, "handle": handle, "source": "hf", "created": T0 + n, "finished": T0 + n, "status": "accepted",
           "reason": "Imported (scored there with constellaration 0.2.6).", "visibility": "public",
           "versions": {"constellaration": "0.2.6 (HF Space)"}, "results": None, "receipt": None, "payload": payload,
           "payload_hash": "hf:" + sid, "n_boundaries": len(payload)}
    objectives = None
    if b.multi:
        objectives = [[r["point"][0] + tamper, r["point"][1], r["feasibility"], i] for i, r in enumerate(res)]
        sub.update(score=pareto.hypervolume([(o[0], o[1]) for o in objectives if o[2] <= b.tolerance]),
                   feasibility=max(r["feasibility"] for r in res))
    else:
        sub.update(score=res[0]["score"] + tamper, objective=res[0]["objective"], feasibility=res[0]["feasibility"])
    repo.write_submission(sub, b, [], objectives=objectives)


# Per track: an import and a pull request as a record, as an accepted non-record and, where the fake verifier
# allows, as infeasible. "hf:DIL" and "hf:DIL (NA)" are one solver in arena/aliases.json.
# The first record on each track is an import too, so the record the pairs compare has a record before it.
IMPORTS = [("hf-a9a9a9a9a9a9", "s1-geometrical", "hf:importer0", [bnd(0.006, 10, minor=0.3)]),
           ("hf-b9b9b9b9b9b9", "s2-simple-to-build", "hf:importer1", [bnd(0.001, 20, zs=0.0)]),
           ("hf-c9c9c9c9c9c9", "s3-mhd-stable", "hf:importer2", [bnd(0.0005, 30)]),
           ("hf-a1a1a1a1a1a1", "s1-geometrical", "hf:DIL", [bnd(0.003, 11, minor=0.3)]),
           ("hf-a2a2a2a2a2a2", "s1-geometrical", "hf:DIL (NA)", [bnd(0.004, 12, minor=0.3)]),
           ("hf-a3a3a3a3a3a3", "s1-geometrical", "hf:importer3", [bnd(0.003, 13)]),
           ("hf-b1b1b1b1b1b1", "s2-simple-to-build", "hf:importer4", [bnd(0.003, 21, zs=0.0)]),
           ("hf-b2b2b2b2b2b2", "s2-simple-to-build", "hf:importer5", [bnd(0.002, 22, zs=0.0)]),
           ("hf-b3b3b3b3b3b3", "s2-simple-to-build", "hf:importer6", [bnd(0.003, 23)]),
           ("hf-c1c1c1c1c1c1", "s3-mhd-stable", "hf:importer7", [bnd(0.002, 31), bnd(0.0015, 32)]),
           ("hf-c2c2c2c2c2c2", "s3-mhd-stable", "hf:importer8", [bnd(0.001, 33)]),
           ("hf-c3c3c3c3c3c3", "s3-mhd-stable", "hf:importer9", [bnd(0.03, 37)]),
           # a large dominated set, re-run in part by records()
           ("hf-c4c4c4c4c4c4", "s3-mhd-stable", "hf:importer10", [bnd(0.0008, 40 + i) for i in range(20)])]
def huge(b: dict) -> dict:
    """A boundary in the track's format that the verifier rejects: the fake model overflows on it."""
    b["z_sin"][2][3] = 40.0
    return b


PULLS = [("S-aaaa1111aaaa", "s1-geometrical", "alice", 4242, bnd(0.001, 14, minor=0.3), False),
         ("S-aaaa2222aaaa", "s1-geometrical", "alice", 4242, bnd(0.002, 15, minor=0.3), False),
         ("S-aaaa3333aaaa", "s1-geometrical", "bob", 5151, bnd(0.002, 16), False),
         ("S-bbbb1111bbbb", "s2-simple-to-build", "bob", 5151, bnd(0.005, 24, zs=0.0), False),
         ("S-bbbb2222bbbb", "s2-simple-to-build", "carol", 6161, bnd(0.004, 25, zs=0.0), True),
         ("S-bbbb3333bbbb", "s2-simple-to-build", "bob", 5151, bnd(0.003, 26), False),
         ("S-cccc1111cccc", "s3-mhd-stable", "alice", 4242, [bnd(0.002, 34, minor=0.3), bnd(0.0015, 35, minor=0.3)],
          False),
         ("S-cccc2222cccc", "s3-mhd-stable", "bob", 5151, [bnd(0.001, 36, minor=0.3)], False),
         ("S-cccc3333cccc", "s3-mhd-stable", "carol", 6161, [bnd(0.03, 38)], False),
         ("S-dddd4444dddd", "s2-simple-to-build", "alice", 4242, huge(bnd(0.003, 27, zs=0.0)), False)]
STATES = {"s1-geometrical | record", "s1-geometrical | accepted", "s1-geometrical | infeasible",
          "s2-simple-to-build | record", "s2-simple-to-build | accepted", "s2-simple-to-build | infeasible",
          "s3-mhd-stable | record", "s3-mhd-stable | accepted", "s3-mhd-stable | infeasible"}


def records(tmp: Path) -> Path:
    repo = RecordsRepo(tmp / "records")
    for n, (sid, board, handle, payload) in enumerate(IMPORTS):
        imported(repo, sid, board, handle, payload, n, tamper=0.002 if sid == "hf-b2b2b2b2b2b2" else 0.0)
    for n, (sid, board, handle, gid, payload, old) in enumerate(PULLS, start=3):
        pull_request(repo, tmp, sid, handle, n, gid, board=board, payload=payload, old=old)
    _cycle(repo, tmp)  # re-run the imports: all match but one, whose published score was tampered
    doc = rerun.plan(str(repo.path), shards=1000, budget=10**6)
    part = [dict(u, indices=u["indices"][:7]) for s in doc["shards"] for u in s if u["id"] == "hf-c4c4c4c4c4c4"]
    rerun.run(str(repo.path), dict(doc, shards=[part]), 0, str(tmp / "out-part"), workers=2)
    rerun.land(str(repo.path), str(tmp / "out-part"))  # 7 of its 20 boundaries: a partly re-run import
    d = repo.path / "reports" / "2026-05-state-of-fusion"
    d.mkdir(parents=True)
    (d / "report.md").write_text(REPORT)
    repo.git("add", "reports")
    repo._commit("Add a report", "Ignition editors", "editors@ignition.cafe", T0 + 99, T0 + 99)
    return repo.path


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clarity")
    # land() asks for a second run of every verdict through ARENA_AUDIT_RATE, which the engine reads once, when it
    # is first imported; an earlier test may have imported it, and a random audit would make pages differ.
    rate, engine.AUDIT_RATE = engine.AUDIT_RATE, 1.0
    try:
        rec = records(tmp)
    finally:
        engine.AUDIT_RATE = rate
    gh, gh_url = serve(GitHub)
    out = tmp / "site"
    env = {**os.environ, "ARENA_AVATAR_UPSTREAM": gh_url + "/u/", "ARENA_GITHUB_API": gh_url, "GITHUB_TOKEN": "",
           "GH_TOKEN": ""}
    p = subprocess.run([sys.executable, "scripts/build_static.py", "--records", str(rec), "--out", str(out),
                        "--base", "http://127.0.0.1"], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    gh.shutdown()
    assert p.returncode == 0, p.stderr[-2000:]
    if os.environ.get("CLARITY_SITE_OUT"):
        shutil.copytree(out, os.environ["CLARITY_SITE_OUT"], dirs_exist_ok=True)
        (Path(os.environ["CLARITY_SITE_OUT"]) / ".clarity.json").write_text(json.dumps({"clock": CLOCK}))
    if os.environ.get("CLARITY_BUILD_ONLY"):
        pytest.skip("CI judges this build with the base branch's checker in the next step")
    rep = clarity.run(out, clock=CLOCK)
    if os.environ.get("CLARITY_REPORT"):
        Path(os.environ["CLARITY_REPORT"]).write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    rep["now"] = clarity.baseline_of(rep)
    files = clarity.Files(DATA)
    mode = os.environ.get("CLARITY_BASELINE")
    if mode:
        proposed = files.update(mode, rep)
        if proposed:
            (ROOT / "clarity-proposed.md").write_text(proposed + "\n")
    rep["files"] = files
    new, _, _ = clarity.compare(rep["now"], files.baseline, files.reviewed)
    md = clarity.report_markdown(rep, new)
    (ROOT / "clarity-report.md").write_text(md)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(md)
    return rep


def _judge(rep: dict, check: str) -> None:
    """Fail on what is new and on reviewed entries without a reason, grouped by check and page type, with every
    entry in clarity-failures.md; warn about what is fixed."""
    files = rep["files"]
    new, fixed, unexplained = clarity.compare(rep["now"], files.baseline, files.reviewed)
    if new[check]:
        info = clarity.describe(rep)
        rows = [info.get(k, {"check": check, "page_type": "", "what": k, "example": ""}) for k in new[check]]
        (ROOT / "clarity-failures.md").write_text(f"# New {check} entries\n\n" + clarity.table(rows) + "\n")
        groups = Counter((r["check"], r["page_type"]) for r in rows)
        pytest.fail(f"{len(rows)} new {check} entries. Fix them, or run CLARITY_BASELINE=propose and give each a "
                    "reason in tests/clarity/reviewed.json. By check and page type:\n"
                    + "\n".join(f"  {n} x {c} on {t}" for (c, t), n in groups.most_common())
                    + "\nEvery entry, with an example route: clarity-failures.md\n" + clarity.table(rows, limit=3))
    mine = [u for u in unexplained if u.startswith(check + ":")]
    if mine:
        pytest.fail("tests/clarity/reviewed.json lists entries without a reason:\n" + "\n".join("  " + u for u in mine))
    if fixed[check]:
        warnings.warn(f"clarity, {check}: {len(fixed[check])} fixed; drop them with CLARITY_BASELINE=ratchet",
                      stacklevel=2)


@chrome
def test_the_fixture_renders_every_state(report):
    assert set(report["pairs"]) == STATES, sorted(report["pairs"])
    text = {r: " ".join(b["text"] for b in p["blocks"]) for r, p in report["pages"].items()}
    assert "Re-run by Ignition's verifier" in text["/s/hf-a1a1a1a1a1a1/"]
    assert "differ" in text["/s/hf-b2b2b2b2b2b2/"]
    assert "The submitter's own commit" in text["/s/S-bbbb2222bbbb/"]
    assert "2 handles" in text["/board/s1-geometrical/"] and "/reports/2026-05-state-of-fusion/" in report["pages"]
    assert "forward model failed" in text["/s/S-dddd4444dddd/"], "a pull request the verifier rejected"
    assert "of 20 boundaries" in text["/s/hf-c4c4c4c4c4c4/"], "a partly re-run import"


@chrome
def test_no_new_style_overflow_target_or_contrast_fault(report):
    _judge(report, "layout")


@chrome
def test_no_new_sentence_repeated_across_page_types(report):
    _judge(report, "duplicates")


@chrome
def test_the_footer_does_not_grow(report):
    f, known = report["footer"], report["files"].baseline.get("footer_words", report["footer"]["words"])
    if f["words"] > known:
        pytest.fail(f"the footer has {f['words']} words, {known} before; it holds navigation, licence and contact: "
                    f"{f['text']}")


@chrome
def test_no_page_type_grows_beyond_its_word_budget(report):
    files = report["files"]
    over, under = clarity.budget_check(report["words"], files.budget, files.reviewed.get("budget", {}))
    if over:
        pytest.fail("over the word budget (tests/clarity/budget.json):\n" + "\n".join("  " + x for x in over))
    if under:
        warnings.warn(f"clarity, budget: {len(under)} under budget; lower them with CLARITY_BASELINE=ratchet",
                      stacklevel=1)


@chrome
def test_an_import_and_a_pull_request_in_the_same_state_look_the_same(report):
    _judge(report, "parity")


@chrome
def test_the_report_is_written_and_the_checks_see_what_they_claim(report):
    assert (ROOT / "clarity-report.md").read_text().startswith("## Clarity")
    assert len(report["routes"]) >= 40
    assert all(set(p["layout"]) == set(clarity.VIEWS) for p in report["pages"].values())
    assert report["footer"]["words"] > 20 and report["words"]["/how/ § whole page"]["words"] > 100
    assert {f["rule"] for f in report["copy"]} >= {"explains-ui", "product-subject"}
