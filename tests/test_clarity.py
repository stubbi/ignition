"""The clarity checks of scripts/clarity.py: the rules on their own, then a fixture build with an import and a
pull-request submission on each track, every page at 1280 and 390 px.

What gates CI: the copy rules in clarity.GATE, sentences repeated across or within routes, the footer's own
words, the word budget per page and per section, the layout patterns that do not depend on fonts, and parity.
Every other copy rule is a report for a person (warnings and the JSON report), not a gate.

Known violations of 2026-11-29 are in tests/clarity/baseline.json and the budgets in tests/clarity/budget.json.
Both may only shrink, and CI fails a pull request that grows either (clarity.py --growth). A fix that leaves an
entry behind passes with a warning. A new violation fails unless tests/clarity/reviewed.json lists it with the
reason a reviewer accepted it.

    CLARITY_BASELINE=ratchet python -m pytest tests/test_clarity.py   # drop what is fixed from both files
    CLARITY_BASELINE=propose python -m pytest tests/test_clarity.py   # write new entries into reviewed.json,
                                                                      # each with an empty reason to fill in
    CLARITY_REPORT=/tmp/clarity.json python -m pytest tests/test_clarity.py   # keep the full report
"""

import json
import os
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import engine  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.repo import RecordsRepo  # noqa: E402
from scripts import clarity  # noqa: E402
from tests.test_core import _boundary  # noqa: E402
from tests.test_web_identity import GitHub, pull_request, serve  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "clarity"
CLOCK = 1796083200.0  # 2026-12-01 00:00 UTC: the pages' clock, so dates and charts do not move with the calendar
# CI always has Chrome; a missing one there is a failure, not a skip.
chrome = pytest.mark.skipif(not clarity.CHROME and not os.environ.get("CI"), reason="needs headless Chrome")

IMPORTS = {"s1-geometrical": ("hf-a1a1a1a1a1a1", 0.9702), "s2-simple-to-build": ("hf-b2b2b2b2b2b2", 0.5),
           "s3-mhd-stable": ("hf-c3c3c3c3c3c3", 120.5)}
PULLS = {"s1-geometrical": ("S-aaaa1111aaaa", "alice", 4242), "s2-simple-to-build": ("S-bbbb2222bbbb", "bob", 5151),
         "s3-mhd-stable": ("S-cccc3333cccc", "carol", 6161)}


# ------------------------------------------------------------------------------------------ the copy rules
CAUGHT = [
    ("The line is the record.", "explains-ui"),
    ("The dashed line is the record.", "explains-ui"),
    ("Each grey dot is another accepted result.", "explains-ui"),
    ("The x-axis shows the date of each record.", "explains-ui"),
    ("Higher is better.", "explains-ui"),
    ("Point at the chart, tap it or use the arrow keys to read a date.", "explains-ui"),
    ("Moving the frontier counts, not absolute scores.", "not-x-but-y"),
    ("This is not a leaderboard but a record of verified results.", "not-x-but-y"),
    ("Credit follows the gain over the record rather than the score.", "not-x-but-y"),
    ("Ignition cannot check this.", "product-subject"),
    ("Results keep the leaderboard's score until Ignition re-runs them.", "qualifier"),
    ("Colour is height.", "explains-ui"),
    ("The shaded area shows the hypervolume.", "explains-ui"),
    ("The largest steps are named on the chart where they fit.", "qualifier"),
]
CLEAN = [
    "The point at the magnetic axis has a rotational transform of 0.42.",
    "The plasma domain is simply connected.",
    "Minimise blanket thickness at a tritium breeding ratio of at least 1.10.",
    "A robust design sits on the floor of the optimization landscape.",
    "Which field keeps fusion-born alpha particles inside the plasma until they have heated it?",
    "Each boundary is a Fourier series in two angles.",
    "The tolerance is 0.01 on each normalized violation.",
    "The open question is the cheapest model whose ranking agrees with full gyrokinetics.",
    "Until it is pinned, no scores are kept.",
    "Each step is checked twice by the verifier.",
    "Use GET /api/board/s3-mhd-stable/gaps to see where on the front area is missing.",
    "Every interface colour is an emission line of a deuterium-tritium plasma.",
]


def test_the_copy_rules_catch_the_tells():
    for sentence, rule in CAUGHT:
        assert rule in [h[0] for h in clarity.lint_sentence(sentence)], (sentence, clarity.lint_sentence(sentence))


def test_only_the_rules_that_were_right_nine_times_in_ten_gate():
    # Measured on the live site, 2026-11-29: every distinct flag of these three was right (13, 10 and 4). The
    # contrast rule was right 7 times in 10, captions 3 in 10, colon labels 5 in 10: a report for a person.
    assert clarity.GATE == {"explains-ui", "product-subject", "qualifier"}


def test_the_copy_rules_leave_the_physics_alone():
    for sentence in CLEAN:
        hits = [h[0] for h in clarity.lint_sentence(sentence) if h[0] in clarity.GATE]
        assert not hits, (sentence, hits)


def block(text, heading="", el="main > p", tag="p", data=False, region="main", hidden=False, section=None):
    return {"text": text, "heading": heading, "section": heading if section is None else section, "el": el,
            "tag": tag, "data": data, "region": region, "hidden": hidden, "content": False, "heading_el": False}


def test_a_question_under_a_problem_title_is_not_a_caption():
    pages = {"/": {"blocks": [block("Which shape lowers the turbulent heat flux at fixed gradients?",
                                    heading="Turbulent heat transport")]}}
    assert not [f for f in clarity.copy_lint(pages) if f["rule"] == "caption-restates-heading"]


def test_a_sentence_repeated_within_one_route_is_found():
    s = "Records are re-run in a fresh process and audited at random by the verifier."
    pages = {"/how/": {"blocks": [block(s), block("Something else entirely here."), block(s)]}}
    found = clarity.duplicates(pages)
    assert [d["kind"] for d in found] == ["within a route"] and found[0]["routes"] == 1


def test_the_word_budget_counts_prose_per_section_and_page():
    def page(n):
        return {"blocks": [block("One two three four five.", heading="Shape"),
                           block(" ".join(["word"] * n), heading="Method"),
                           block("0.69 0.70 0.71 0.72", heading="Method", data=True, tag="td"),
                           block("Hidden words behind a disclosure.", heading="Method", hidden=True)]}

    counts = clarity.word_counts({"/s/S-aaaa1111aaaa/": page(10), "/s/S-bbbb2222bbbb/": page(30)})
    assert counts["/s/*/ § Shape"]["words"] == 5 and counts["/s/*/ § Method"]["words"] == 30
    assert counts["/s/*/ § whole page"] == {"words": 35, "route": "/s/S-bbbb2222bbbb/"}
    over, under = clarity.budget_check(counts, {"/s/*/ § Shape": 5, "/s/*/ § Method": 40, "/s/*/ § whole page": 30})
    assert over == ["/s/*/ § whole page: 35 words, budget 30 (+5), largest on /s/S-bbbb2222bbbb/; cut as many as "
                    "you add, or list the budget in tests/clarity/reviewed.json with the reason"]
    assert under == ["/s/*/ § Method: 30 words, budget 40"]


# ------------------------------------------------------------------------------------------- the baseline
FAULT = {"kind": "off-scale-gap", "el": "main > div.kpis", "detail": "vertical gap of 6 px after main > div.bar",
         "gap": 6, "region": "main"}


def test_layout_is_keyed_by_pattern_not_by_count():
    pages = {r: {"layout": {"1280-light": {"faults": [FAULT, FAULT], "styled": 0, "styles": {}, "errors": []}}}
             for r in ("/s/S-aaaa1111aaaa/", "/s/S-bbbb2222bbbb/")}
    rows = clarity.layout_faults(pages)
    assert [r["key"] for r in rows] == ["/s/*/ | 1280 | off-scale-gap | main > div.kpis | vertical gap of 6 px after "
                                        "main > div.bar"]
    assert rows[0]["routes"] == ["/s/S-aaaa1111aaaa/", "/s/S-bbbb2222bbbb/"]


def test_a_drop_passes_a_new_entry_fails_and_a_reviewed_one_passes():
    base = {"copy": ["a", "b"], "duplicates": [], "parity": [], "layout": ["x"], "footer_words": 40}
    now = {"copy": ["b", "c", "d"], "duplicates": [], "parity": [], "layout": [], "footer_words": 38}
    reviewed = {"copy": [{"key": "c", "why": "a defined term, see the glossary"}, {"key": "d", "why": ""}]}
    new, fixed, unexplained = clarity.compare(now, base, reviewed)
    assert new["copy"] == [] and fixed["copy"] == ["a"] and fixed["layout"] == ["x"]
    assert unexplained == ["copy: d"]
    assert clarity.ratchet(now, base) == {"copy": ["b"], "duplicates": [], "parity": [], "layout": [],
                                          "footer_words": 38}
    new, _, _ = clarity.compare({**now, "copy": ["b", "e"]}, base, {})
    assert new["copy"] == ["e"]


def test_ci_refuses_a_baseline_or_budget_that_grows(tmp_path):
    base, head = tmp_path / "base", tmp_path / "head"
    for d, copy, budget in ((base, ["a"], {"/ § whole page": 100}),
                            (head, ["a", "z"], {"/ § whole page": 120, "/new/ § whole page": 5})):
        d.mkdir()
        (d / "baseline.json").write_text(json.dumps({"copy": copy, "footer_words": 62}))
        (d / "budget.json").write_text(json.dumps(budget))
    assert clarity.growth(base, head) == ["baseline.json copy gains: z",
                                          "budget.json raises / § whole page: 100 -> 120",
                                          "budget.json gains /new/ § whole page: 5"]
    assert clarity.growth(head, base) == []
    assert clarity.growth(tmp_path / "missing", head) == []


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
<div class="wide"></div></body></html>"""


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


@chrome
def test_text_inside_a_heading_belongs_to_the_heading(synthetic):
    heads = [b for b in synthetic["blocks"] if "Confinement" in b["text"] or "Shape a magnetic" in b["text"]]
    assert heads and all(b["data"] for b in heads), heads
    assert "h2 Confinement Shape a magnetic field that holds the plasma." in synthetic["structure"]["headings"]


# ------------------------------------------------------------------------------------------ the fixture
def records(tmp: Path) -> Path:
    repo = RecordsRepo(tmp / "records")
    for i, (board, (sid, score)) in enumerate(IMPORTS.items()):
        b = BOARDS[board]
        payload = [_boundary(0.001, 10 + i), _boundary(0.0015, 20 + i)] if b.multi else [_boundary(0.001, 10 + i)]
        objectives = [[-3.0 - i, 6.0 + i, 0.0, 0], [-5.0 - i, 8.0 + i, 0.002, 1]] if b.multi else None
        repo.write_submission({"id": sid, "handle": f"hf:importer{i}", "source": "hf", "created": 1751400000.0 + i,
                               "finished": 1751400000.0 + i, "status": "accepted", "score": score,
                               "visibility": "public",
                               "reason": "Imported (scored there with constellaration 0.2.6).",
                               "versions": {"constellaration": "0.2.6 (HF Space)"}, "payload": payload,
                               "payload_hash": f"hf:{i}", "n_boundaries": len(payload)}, b, [], objectives=objectives)
    for n, (board, (sid, handle, gid)) in enumerate(PULLS.items(), start=3):
        pull_request(repo, tmp, sid, handle, n, gid, board=board, scale=0.002 + 0.0005 * n)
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
    rep = clarity.run(out, workers=min(4, (os.cpu_count() or 2) + 1), clock=CLOCK)
    if os.environ.get("CLARITY_REPORT"):
        Path(os.environ["CLARITY_REPORT"]).write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    rep["now"] = clarity.baseline_of(rep)
    files = clarity.Files(DATA)
    mode = os.environ.get("CLARITY_BASELINE")
    if mode:
        files.update(mode, rep)
    rep["files"] = files
    return rep


def _judge(rep: dict, check: str, describe) -> None:
    """Fail on what is new and on reviewed entries without a reason; warn about what is known or fixed."""
    files = rep["files"]
    new, fixed, unexplained = clarity.compare(rep["now"], files.baseline, files.reviewed)
    if new[check]:
        pytest.fail(f"{len(new[check])} new {check} violations. Fix them, or run CLARITY_BASELINE=propose and give "
                    "each a reason in tests/clarity/reviewed.json:\n"
                    + "\n".join("  " + describe(k) for k in new[check][:40]))
    mine = [u for u in unexplained if u.startswith(check + ":")]
    if mine:
        pytest.fail("tests/clarity/reviewed.json lists entries without a reason:\n" + "\n".join("  " + u for u in mine))
    if fixed[check]:
        warnings.warn(f"clarity, {check}: {len(fixed[check])} fixed; drop them with CLARITY_BASELINE=ratchet",
                      stacklevel=2)
    known = rep["now"][check]
    if known:
        n = (f"{known} words of its own (limit {clarity.FOOTER_WORDS})" if isinstance(known, int)
             else f"{len(known)} known")
        warnings.warn(f"clarity, {check}: {n}", stacklevel=2)


@chrome
def test_copy_reads_like_a_person_who_knows_the_field(report):
    by_key = {clarity.copy_key(f): f for f in report["copy"] if f["gate"]}

    def describe(k):
        f = by_key[k]
        return f"{f['route']} [{f['rule']}] \"{f['sentence']}\" ({f['where']}): {f['message']}; instead: {f['instead']}"

    _judge(report, "copy", describe)
    reported = sorted({f["rule"] for f in report["copy"] if not f["gate"]})
    warnings.warn(f"clarity, copy report for a person (not a gate): {', '.join(reported)}", stacklevel=1)


@chrome
def test_each_sentence_has_one_home(report):
    by_key = {d["key"]: d for d in report["duplicates"]}

    def describe(k):
        d = by_key[k]
        return f"\"{d['sentence']}\" {d['kind']}, on {', '.join(d['example_routes'])}; give it one home and link to it"

    _judge(report, "duplicates", describe)


@chrome
def test_the_footer_holds_navigation_licence_and_contact(report):
    f = report["footer"]
    if f["words"] > report["files"].baseline.get("footer_words", clarity.FOOTER_WORDS):
        pytest.fail(f"the footer has {f['words']} words of its own, more than before: {f['text']}")
    _judge(report, "footer_words", str)


@chrome
def test_no_page_or_section_grows_beyond_its_word_budget(report):
    files = report["files"]
    over, under = clarity.budget_check(report["words"], files.budget, files.reviewed.get("budget", {}))
    if over:
        pytest.fail("over the word budget (tests/clarity/budget.json):\n" + "\n".join("  " + x for x in over))
    if under:
        warnings.warn(f"clarity, budget: {len(under)} under budget; lower them with CLARITY_BASELINE=ratchet",
                      stacklevel=1)


@chrome
def test_layout_aligns_to_one_grid_and_one_scale(report):
    by_key = {f["key"]: f for f in report["layout"]}

    def describe(k):
        f = by_key[k]
        return f"{f['routes'][0]} at {', '.join(f['views'])}: {f['kind']} `{f['el']}`: {f['detail']}"

    _judge(report, "layout", describe)


@chrome
def test_every_submission_gets_the_same_view_whatever_its_source(report):
    assert set(report["pairs"]) == set(BOARDS), report["pairs"]
    _judge(report, "parity", str)


@chrome
def test_the_checks_see_what_they_claim_to_see(report):
    """Guards against a lint that silently reads nothing."""
    assert len(report["routes"]) >= 30
    assert all(set(p["layout"]) == set(clarity.VIEWS) for p in report["pages"].values())
    assert report["footer"]["words"] > 0 and report["words"]["/how/ § whole page"]["words"] > 100
    assert {f["rule"] for f in report["copy"] if f["gate"]} >= {"explains-ui", "product-subject"}
