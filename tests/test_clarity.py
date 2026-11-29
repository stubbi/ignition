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
import subprocess
import sys
import warnings
from collections import Counter
from pathlib import Path

import pytest

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import engine, pareto, verifier  # noqa: E402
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
    """tests/clarity/heldout.json was written before the rules were last changed and is not used to tune them.
    The figures are published in principles.md; these floors only catch a rule change that makes them worse."""
    s = clarity.heldout_scores(DATA / "heldout.json")
    warnings.warn(f"clarity, held out: precision {s['precision']:.2f}, recall {s['recall']:.2f} "
                  f"({s['caught']} of {s['tells']} tells, {len(s['false'])} of {s['honest']} honest flagged)",
                  stacklevel=1)
    assert s["precision"] >= 0.85 and s["recall"] >= 0.8, s


def block(text, heading="", el="main > p", tag="p", data=False, region="main", hidden=False, section=None):
    return {"text": text, "heading": heading, "section": heading if section is None else section, "el": el,
            "tag": tag, "data": data, "region": region, "hidden": hidden, "content": False, "heading_el": False}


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
             "/live/": {"blocks": [block(S + " Again."), block("Twice on one route, the same sentence is here."),
                                   block("Twice on one route, the same sentence is here.")]}}
    found = clarity.duplicates(pages)
    gated = sorted((d["page_type"], d["sentence"]) for d in found if d["gate"])
    assert gated == [("/faq/", S), ("/how/", S), ("/live/", S)]
    assert [d["routes"] for d in found if not d["gate"]] == [["/live/"]]
    pages["/library/"] = {"blocks": [block(S)]}
    keys = {d["key"] for d in clarity.duplicates(pages) if d["gate"]}
    assert f"/library/ | {S}" in keys, "a known sentence that spreads to a new page type is a new entry"


def test_the_word_budget_is_per_page_type():
    def page(n):
        return {"blocks": [block("One two three four five.", heading="Shape"),
                           block(" ".join(["word"] * n), heading="Method"),
                           block("0.69 0.70 0.71 0.72", heading="Method", data=True, tag="td"),
                           block("Hidden words behind a disclosure.", heading="Method", hidden=True)]}

    counts = clarity.word_counts({"/s/S-aaaa1111aaaa/": page(10), "/s/S-bbbb2222bbbb/": page(30)})
    assert counts["/s/*/ § whole page"] == {"words": 35, "route": "/s/S-bbbb2222bbbb/"}
    assert counts["/s/*/ § Method"]["words"] == 30  # sections are in the report
    over, under = clarity.budget_check(counts, {"/s/*/ § whole page": 30, "/s/*/ § Method": 1})
    assert over == ["/s/*/ § whole page: 35 words, budget 30 (+5), largest on /s/S-bbbb2222bbbb/; cut as many as "
                    "you add, or list the budget in tests/clarity/reviewed.json with the reason"]
    assert clarity.budget_check(counts, {"/s/*/ § whole page": 40}) == ([], ["/s/*/ § whole page: 35 words, budget 40"])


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


def test_a_drop_passes_a_new_entry_fails_and_a_reviewed_one_passes():
    base = {"layout": ["a", "b", "x"], "duplicates": [], "parity": [], "footer_words": 40}
    now = {"layout": ["b", "c", "d"], "duplicates": [], "parity": [], "footer_words": 41}
    reviewed = {"layout": [{"key": "c", "why": "the copy button joins its command"}, {"key": "d", "why": ""}]}
    new, fixed, unexplained = clarity.compare(now, base, reviewed)
    assert new["layout"] == [] and fixed["layout"] == ["a", "x"] and unexplained == ["layout: d"]
    assert new["footer_words"] == [41]
    assert clarity.ratchet(now, base)["layout"] == ["b"]


def test_ci_lists_every_addition_and_refuses_growth(tmp_path):
    base, head = tmp_path / "base", tmp_path / "head"
    for d, lay, budget, rev in ((base, ["a"], {"/ § whole page": 100}, {}),
                                (head, ["a", "z"], {"/ § whole page": 120, "/new/ § whole page": 5},
                                 {"layout": [{"key": "q", "why": "joined control"}]})):
        d.mkdir()
        (d / "baseline.json").write_text(json.dumps({"layout": lay, "footer_words": 62}))
        (d / "budget.json").write_text(json.dumps(budget))
        (d / "reviewed.json").write_text(json.dumps(rev))
    grown, added = clarity.growth(base, head)
    assert grown == ["baseline.json layout gains: z", "budget.json raises / § whole page: 100 -> 120",
                     "budget.json gains /new/ § whole page: 5"]
    assert added == ["reviewed.json layout: q (why: joined control)"]
    assert clarity.growth(head, base) == ([], [])
    grown, added = clarity.growth(tmp_path / "missing", head)
    assert grown == [] and "baseline.json layout: z" in added, "a first baseline is listed whole for review"


def test_propose_writes_a_table_a_person_can_read(tmp_path):
    rep = {"now": {"layout": ["k1"], "duplicates": [], "parity": [], "footer_words": 3},
           "words": {"/new/ § whole page": {"words": 7, "route": "/new/"}},
           "layout": [{"key": "k1", "kind": "small-target", "el": "nav > a", "detail": "12 x 12 px", "gate": True,
                       "page_type": "/new/", "routes": ["/new/"], "views": ["390-light"]}],
           "duplicates": [], "parity": []}
    md = clarity.Files(tmp_path).update("propose", rep)
    reviewed = json.loads((tmp_path / "reviewed.json").read_text())
    assert reviewed["layout"] == [{"key": "k1", "why": "", "check": "small-target", "page_type": "/new/",
                                   "what": "nav > a: 12 x 12 px", "example": "/new/"}]
    assert "| small-target | /new/ | nav > a: 12 x 12 px | /new/ |" in md and "| word budget | /new/ |" in md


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
    assert heads and all(b["data"] for b in heads), heads
    assert "h2 Confinement Shape a magnetic field that holds the plasma." in synthetic["structure"]["headings"]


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
           ("hf-c2c2c2c2c2c2", "s3-mhd-stable", "hf:importer8", [bnd(0.001, 33)])]
PULLS = [("S-aaaa1111aaaa", "s1-geometrical", "alice", 4242, bnd(0.001, 14, minor=0.3), False),
         ("S-aaaa2222aaaa", "s1-geometrical", "alice", 4242, bnd(0.002, 15, minor=0.3), False),
         ("S-aaaa3333aaaa", "s1-geometrical", "bob", 5151, bnd(0.002, 16), False),
         ("S-bbbb1111bbbb", "s2-simple-to-build", "bob", 5151, bnd(0.005, 24, zs=0.0), False),
         ("S-bbbb2222bbbb", "s2-simple-to-build", "carol", 6161, bnd(0.004, 25, zs=0.0), True),
         ("S-bbbb3333bbbb", "s2-simple-to-build", "bob", 5151, bnd(0.003, 26), False),
         ("S-cccc1111cccc", "s3-mhd-stable", "alice", 4242, [bnd(0.002, 34, minor=0.3), bnd(0.0015, 35, minor=0.3)],
          False),
         ("S-cccc2222cccc", "s3-mhd-stable", "bob", 5151, [bnd(0.001, 36, minor=0.3)], False)]
STATES = {"s1-geometrical | record", "s1-geometrical | accepted", "s1-geometrical | infeasible",
          "s2-simple-to-build | record", "s2-simple-to-build | accepted", "s2-simple-to-build | infeasible",
          "s3-mhd-stable | record", "s3-mhd-stable | accepted"}


def records(tmp: Path) -> Path:
    repo = RecordsRepo(tmp / "records")
    for n, (sid, board, handle, payload) in enumerate(IMPORTS):
        imported(repo, sid, board, handle, payload, n, tamper=0.002 if sid == "hf-b2b2b2b2b2b2" else 0.0)
    for n, (sid, board, handle, gid, payload, old) in enumerate(PULLS, start=3):
        pull_request(repo, tmp, sid, handle, n, gid, board=board, payload=payload, old=old)
    _cycle(repo, tmp)  # re-run the imports: all match but one, whose published score was tampered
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
