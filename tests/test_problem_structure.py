"""The problem collection is one structure: every status is explained, every track and board belongs to
exactly one problem, and the derived lists (plant chain, tracks) come from the problems themselves."""

import re

from arena import problems
from arena.boards import BOARDS, CATALOG


def test_every_problem_has_an_explained_status():
    d = problems.all_public()
    stage_ids = [st["id"] for st in d["stages"]]
    assert stage_ids == ["draft", "released", "live"]
    listed = [pid for st in d["stages"] for pid in st["problems"]]
    assert sorted(listed) == sorted(p["id"] for p in problems.PROBLEMS), "each problem in exactly one stage"
    for p in d["problems"]:
        assert p["status_label"] and p["status_text"] and p["you_can"], p["id"]
        if p["status"] != "live":
            assert p["why_not"] and p["to_open"], f"{p['id']} must say why it is not open and what it takes"


def test_status_follows_the_statement_version_and_the_checker_state():
    prefix = {"pinned": "Pinned", "chosen": "Chosen, not pinned", "building": "Being built", "none": "None chosen"}
    for p in map(problems.public, problems.PROBLEMS):
        st, ck = p["status"], p["checker_state"]
        assert p["checker"].startswith("<p>" + prefix[ck]), f"{p['id']}: checker text says otherwise than {ck}"
        if st == "live":
            assert p["statement_released"] and ck == "pinned" and any(b in BOARDS for b in p["boards"]), p["id"]
        elif st == "released":
            assert p["statement_released"] and ck in ("chosen", "building"), p["id"]
        else:
            assert not p["statement_released"], p["id"]
            assert p["statement_label"].startswith(("Draft", "Not stated")), p["id"]
        assert ("draft" in (p["version"] or "")) == p["statement_label"].startswith("Draft"), p["id"]
    d = problems.all_public()
    c = d["counts"]
    assert c["released"] + c["drafts"] == c["problems"] == len(problems.PROBLEMS)
    assert c["live"] == len(next(st for st in d["stages"] if st["id"] == "live")["problems"])


def test_every_track_belongs_to_exactly_one_problem_and_says_which():
    for bid in [*BOARDS, *(c["id"] for c in CATALOG)]:
        owners = [p["id"] for p in problems.PROBLEMS if bid in p["boards"]]
        assert len(owners) == 1, f"{bid} belongs to {owners}"
    for c in CATALOG:
        assert bid_owner(c["id"]) == c["problem"]
    for e in [*map(problems.live_entry, BOARDS.values()), *problems.catalog()]:
        assert e["problem"] in e["label"] and e["problem_title"], e["id"]
        assert e["status"] in ("draft", "released", "live") and e["status_label"], e["id"]


def bid_owner(bid):
    return next(p["id"] for p in problems.PROBLEMS if bid in p["boards"])


def test_track_names_are_the_board_titles_everywhere():
    p1 = problems.by_id("P1")
    assert [t["label"] for t in p1["tracks"]] == ["S1", "S2", "S3", "S4"]
    for t in p1["tracks"]:
        assert f"Track {t['label']}: {t['name']}" in p1["statement"]
        if t["id"] in BOARDS:
            assert t["url"] == f"/board/{t['id']}" and t["status"] == "live"
            assert BOARDS[t["id"]].title == f"{t['label']} {t['name']}"
        else:
            assert t["url"] is None and t["status"] == "draft"


def test_decisive_problems_have_parts_not_tracks():
    for p in map(problems.public, problems.PROBLEMS):
        if p["kind"] == "decisive":
            assert p["tracks"] == []
    p11 = problems.by_id("P11")
    assert [x["id"] for x in p11["parts"]] == ["a", "b"]
    assert all([c["n"] for c in x["cases"]] == [2, 3, 4, 5] for x in p11["parts"])
    for x in p11["parts"]:
        assert f'id="part-{x["id"]}"' in p11["statement"]


def test_plant_chain_takes_only_from_earlier_stages():
    stage = {link["id"]: link["stage"] for link in problems.PLANT_CHAIN}
    assert len(stage) == len(problems.PLANT_CHAIN)
    assert set(stage) <= {p["id"] for p in problems.PROBLEMS}
    for link in problems.PLANT_CHAIN:
        for src in link["takes"]:
            assert stage[src] < link["stage"], f"{link['id']} takes {src} from a later stage"
    assert [link["stage"] for link in problems.PLANT_CHAIN] == sorted(stage.values())
    pl = problems.plant_links()
    assert pl["total"] == len(stage) and pl["live"] == 1


def test_known_errors_stay_out():
    text = " ".join(str(v) for p in map(problems.public, problems.PROBLEMS) for v in p.values())
    text += " ".join(str(c) for c in CATALOG)
    assert not re.search(r"between 2 and 5|range real stellarators use", text)
    assert "(M, N) ≠ (0, 0)" in problems.by_id("P12")["statement"]
    assert "in plant order" not in text


def test_status_words_are_not_overloaded():
    for p in map(problems.public, problems.PROBLEMS):
        text = " ".join(str(p[k] or "") for k in ("resolution", "checker", "why_not", "to_open", "you_can"))
        assert not re.search(r">\s*Open\.\s*<", text), f"{p['id']}: 'Open' means unsolved, not a status"


def test_navigation_links_the_whole_collection():
    ps = [problems.public(p) for p in problems.PROBLEMS]
    assert ps[0]["prev"] is None and ps[-1]["next"] is None
    for a, b in zip(ps, ps[1:]):
        assert a["next"] == b["id"] and b["prev"] == a["id"]
