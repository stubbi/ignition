"""The problem collection is one structure: every status is explained, every track and board belongs to
exactly one problem, and the derived lists (plant chain, tracks) come from the problems themselves."""

import re

from arena import problems
from arena.boards import BOARDS, CATALOG


def test_every_problem_has_an_explained_status():
    d = problems.all_public()
    stage_ids = [st["id"] for st in d["stages"]]
    assert stage_ids == ["draft", "designed", "checker", "live"]
    listed = [pid for st in d["stages"] for pid in st["problems"]]
    assert sorted(listed) == sorted(p["id"] for p in problems.PROBLEMS), "each problem in exactly one stage"
    for p in d["problems"]:
        assert p["status_label"] and p["status_text"] and p["you_can"], p["id"]
        if p["status"] != "live":
            assert p["why_not"] and p["to_open"], f"{p['id']} must say why it is not open and what it takes"


def test_every_board_belongs_to_exactly_one_problem():
    for bid in [*BOARDS, *(c["id"] for c in CATALOG)]:
        owners = [p["id"] for p in problems.PROBLEMS if bid in p["boards"]]
        assert len(owners) == 1, f"{bid} belongs to {owners}"


def test_track_names_are_the_board_titles_everywhere():
    p1 = problems.by_id("P1")
    assert [t["label"] for t in p1["tracks"]] == ["S1", "S2", "S3"]
    for t in p1["tracks"]:
        assert t["url"] == f"/board/{t['id']}"
        assert f"Track {t['label']}: {t['name']}" in p1["statement"]
        assert BOARDS[t["id"]].title == f"{t['label']} {t['name']}"


def test_decisive_problems_have_parts_not_tracks():
    for p in map(problems.public, problems.PROBLEMS):
        if p["kind"] == "decisive":
            assert p["tracks"] == []
    p11 = problems.by_id("P11")
    assert [x["id"] for x in p11["parts"]] == ["a", "b"]
    assert all([c["n"] for c in x["cases"]] == [2, 3, 4, 5] for x in p11["parts"])
    for x in p11["parts"]:
        assert f'id="part-{x["id"]}"' in p11["statement"]


def test_plant_chain_is_made_of_problems():
    ids = [pid for pid, _ in problems.PLANT_CHAIN]
    assert len(ids) == len(set(ids))
    assert set(ids) <= {p["id"] for p in problems.PROBLEMS}
    pl = problems.plant_links()
    assert pl["total"] == len(ids) and pl["live"] == 1


def test_status_words_are_not_overloaded():
    for p in map(problems.public, problems.PROBLEMS):
        text = " ".join(str(p[k] or "") for k in ("resolution", "checker", "why_not", "to_open", "you_can"))
        assert not re.search(r">\s*Open\.\s*<", text), f"{p['id']}: 'Open' means unsolved, not a status"


def test_navigation_links_the_whole_collection():
    ps = [problems.public(p) for p in problems.PROBLEMS]
    assert ps[0]["prev"] is None and ps[-1]["next"] is None
    for a, b in zip(ps, ps[1:]):
        assert a["next"] == b["id"] and b["prev"] == a["id"]
