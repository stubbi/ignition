"""The clarity checks of scripts/clarity.py on a fixture build: an import and a pull-request submission on each
track, every page at 1280 and 390 px in both themes.

The violations known on 2026-11-29 are in tests/clarity/baseline.json and the words each route had that day in
tests/clarity/budget.json. Both may only shrink: a new violation or a route that grows fails, a fixed one asks
for the file to shrink. Known violations are reported as warnings until the site-wide pass removes them.

    CLARITY_BASELINE=ratchet python -m pytest tests/test_clarity.py   # shrink both files to what is left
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
pytestmark = pytest.mark.skipif(not clarity.CHROME, reason="needs headless Chrome")

IMPORTS = {"s1-geometrical": ("hf-a1a1a1a1a1a1", 0.9702), "s2-simple-to-build": ("hf-b2b2b2b2b2b2", 0.5),
           "s3-mhd-stable": ("hf-c3c3c3c3c3c3", 120.5)}
PULLS = {"s1-geometrical": ("S-aaaa1111aaaa", "alice", 4242), "s2-simple-to-build": ("S-bbbb2222bbbb", "bob", 5151),
         "s3-mhd-stable": ("S-cccc3333cccc", "carol", 6161)}


def records(tmp: Path) -> Path:
    # land() asks for a second run of every verdict through the environment, which the engine reads when it is
    # first imported; earlier tests may have imported it already, and a random audit would make pages differ.
    engine.AUDIT_RATE = 1.0
    repo = RecordsRepo(tmp / "records")
    for i, (board, (sid, score)) in enumerate(IMPORTS.items()):
        b = BOARDS[board]
        payload = [_boundary(0.001, 10 + i), _boundary(0.0015, 20 + i)] if b.multi else [_boundary(0.001, 10 + i)]
        objectives = [[-3.0 - i, 6.0 + i, 0.0, 0], [-5.0 - i, 8.0 + i, 0.002, 1]] if b.multi else None
        repo.write_submission({"id": sid, "handle": f"hf:importer{i}", "source": "hf", "created": 1751400000.0 + i,
                               "finished": 1751400000.0 + i, "status": "accepted", "score": score, "visibility": "public",
                               "reason": "Imported (scored there with constellaration 0.2.6).",
                               "versions": {"constellaration": "0.2.6 (HF Space)"}, "payload": payload,
                               "payload_hash": f"hf:{i}", "n_boundaries": len(payload)}, b, [], objectives=objectives)
    for n, (board, (sid, handle, gid)) in enumerate(PULLS.items(), start=3):
        pull_request(repo, tmp, sid, handle, n, gid, board=board, scale=0.002 + 0.0005 * n)
    return repo.path


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("clarity")
    rec = records(tmp)
    gh, gh_url = serve(GitHub)
    out = tmp / "site"
    env = {**os.environ, "ARENA_AVATAR_UPSTREAM": gh_url + "/u/", "ARENA_GITHUB_API": gh_url, "GITHUB_TOKEN": "",
           "GH_TOKEN": ""}
    p = subprocess.run([sys.executable, "scripts/build_static.py", "--records", str(rec), "--out", str(out),
                        "--base", "http://127.0.0.1"], cwd=ROOT, env=env, capture_output=True, text=True)
    gh.shutdown()
    assert p.returncode == 0, p.stderr[-2000:]
    rep = clarity.run(out, workers=min(4, (os.cpu_count() or 2) + 1), clock=CLOCK)
    if os.environ.get("CLARITY_REPORT"):
        Path(os.environ["CLARITY_REPORT"]).write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    rep["now"] = clarity.baseline_of(rep)
    rep["base"] = json.loads((DATA / "baseline.json").read_text()) if (DATA / "baseline.json").exists() else {}
    rep["budget"] = json.loads((DATA / "budget.json").read_text()) if (DATA / "budget.json").exists() else {}
    mode = os.environ.get("CLARITY_BASELINE")
    if mode in ("record", "ratchet"):
        base = rep["now"] if mode == "record" else clarity.ratchet(rep["now"], rep["base"])
        words = {r: c["shown"] for r, c in rep["words"].items()}
        if mode == "ratchet":
            words = {r: min(b, words.get(r, b)) for r, b in rep["budget"].items() if r in words}
        DATA.mkdir(exist_ok=True)
        (DATA / "baseline.json").write_text(json.dumps(base, indent=1, ensure_ascii=False) + "\n")
        (DATA / "budget.json").write_text(json.dumps(words, indent=1, sort_keys=True) + "\n")
        rep["base"], rep["budget"] = base, words
    return rep


def _judge(rep: dict, check: str, describe) -> None:
    """Fail on what is new, ask for the baseline to shrink on what is fixed, warn about what is known."""
    new, fixed = clarity.compare(rep["now"], rep["base"])
    if new[check]:
        pytest.fail(f"{len(new[check])} new {check} violations:\n" + "\n".join("  " + describe(k) for k in new[check][:40]))
    if fixed[check]:
        pytest.fail(f"{len(fixed[check])} {check} violations are fixed; shrink the baseline with "
                    "CLARITY_BASELINE=ratchet python -m pytest tests/test_clarity.py:\n"
                    + "\n".join("  " + str(k) for k in fixed[check][:20]))
    known = rep["now"][check]
    if known:
        n = f"{known} words of its own (limit {clarity.FOOTER_WORDS})" if isinstance(known, int) else f"{len(known)} entries"
        warnings.warn(f"clarity, {check}: {n} known in tests/clarity/baseline.json", stacklevel=2)


def test_copy_reads_like_a_person_who_knows_the_field(report):
    by_key = {clarity.copy_key(f): f for f in report["copy"]}

    def describe(k):
        f = by_key[k]
        return f"{f['route']} [{f['rule']}, {f['layer']}] \"{f['sentence']}\": {f['message']}; instead: {f['instead']}"

    _judge(report, "copy", describe)


def test_each_sentence_has_one_home(report):
    by_key = {d["key"]: d for d in report["duplicates"]}

    def describe(k):
        d = by_key[k]
        return f"\"{d['sentence']}\" is on {d['routes']} routes ({', '.join(d['example_routes'])}); give it one home and link"

    _judge(report, "duplicates", describe)


def test_footer_holds_navigation_licence_and_contact(report):
    f = report["footer"]
    _judge(report, "footer_words", lambda k: f"the footer has {k} words of its own, limit {f['limit']}: {f['text']}")


def test_no_route_grows_beyond_its_word_budget(report):
    over, under = clarity.budget_check(report["words"], report["budget"])
    if over:
        pytest.fail("routes over their word budget (tests/clarity/budget.json):\n" + "\n".join("  " + x for x in over))
    if under:
        pytest.fail("routes under their word budget; lower it with CLARITY_BASELINE=ratchet:\n"
                    + "\n".join("  " + x for x in under))


def test_layout_aligns_to_one_grid_and_one_scale(report):
    _judge(report, "layout", lambda k: k)


def test_every_submission_gets_the_same_view_whatever_its_source(report):
    assert set(report["pairs"]) == set(BOARDS), report["pairs"]
    _judge(report, "parity", lambda k: k)


def test_the_checks_see_what_they_claim_to_see(report):
    """Guards against a lint that silently reads nothing: the fixture has words, a footer and every view."""
    assert len(report["routes"]) >= 30 and all(len(p["layout"]) == 4 for p in report["pages"].values())
    assert report["footer"]["words"] > 0 and report["words"]["/how/"]["shown"] > 100
    hits = {(f["route"], f["rule"]) for f in report["copy"]}
    assert any(rule == "explains-ui" for _, rule in hits)
    assert clarity.lint_sentence("Each dot is another accepted result.")[0][0] == "explains-ui"
    assert clarity.lint_sentence("A robust design sits on the optimization landscape's floor.") == []
    assert clarity.norm("Set 3 days ago in November, score 0.69") == clarity.norm("Set just now in May, score 0.7")


def test_the_baseline_only_shrinks():
    base = {"copy": ["/ | qualifier | rendered | a"], "duplicates": [], "parity": [], "footer_words": 40,
            "layout": {"/ 1280-light": {"touching": 2}}}
    now = {"copy": ["/ | qualifier | rendered | b"], "duplicates": [], "parity": [], "footer_words": 41,
           "layout": {"/ 1280-light": {"touching": 1}, "/how/ 390-dark": {"small-target": 1}}}
    new, fixed = clarity.compare(now, base)
    assert new["copy"] == ["/ | qualifier | rendered | b"] and fixed["copy"] == ["/ | qualifier | rendered | a"]
    assert new["footer_words"] == [41] and new["layout"] == ["/how/ 390-dark: small-target 0 -> 1"]
    shrunk = clarity.ratchet(now, base)
    assert shrunk["copy"] == [] and shrunk["footer_words"] == 40 and shrunk["layout"] == {"/ 1280-light": {"touching": 1}}


FAULTS = """<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><style>
body{margin:0;font:16px/1.5 sans-serif}#app{width:300px;padding:16px}.box{border:1px solid #888;padding:8px}
.a{margin:0 0 10px}.b{margin:0;padding-left:3px}.clip{width:60px;overflow:hidden;white-space:nowrap}
.out{width:340px;height:10px;background:#ccc}.wide{width:1400px;height:4px}
nav a{display:inline-block;width:12px;height:12px;font-size:9px}</style></head><body><div id="announcer">ready</div>
<main id="app"><p class="a">First paragraph.</p><p class="b">Ten px below the first and three px in.</p>
<div class="box">A box</div><div class="box">touching the box above</div><div class="clip">Text far too long for its box</div>
<div class="out"></div><nav><a href="/x">x</a><a href="/y">y</a></nav><div style="color:red">styled</div></main>
<div class="wide"></div></body></html>"""


def test_the_layout_lint_sees_each_fault(tmp_path):
    (tmp_path / "index.html").write_text(FAULTS)
    srv, url = clarity.serve(tmp_path)
    try:
        pages = clarity.collect(url, ["/"], views=[(1280, "light")], workers=1)
    finally:
        srv.shutdown()
    found = [(f["kind"], f["el"]) for f in clarity.layout_faults(pages)]
    for kind, el in [("outside-parent", "div.out"), ("clipped-text", "div.clip"), ("off-scale-gap", "p.b"),
                     ("near-miss-edge", "p.b"), ("touching", "div.box"), ("small-target", "nav > a"),
                     ("inline-style", ""), ("page-overflow", "div.wide")]:
        assert any(k == kind and e.endswith(el) for k, e in found), (kind, el, found)
