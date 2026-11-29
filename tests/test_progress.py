"""The progress series behind the record charts."""

import pytest

from arena import pareto
from arena.boards import BOARDS
from arena.engine import Engine
from arena.store import Store


def _add(store, sid, board, t, score, *, record=0, prev=0.0, credit=None, handle="alice", source="hf",
         visibility="public"):
    store.insert_submission(id=sid, board=board, handle=handle, source=source, status="accepted", created=t,
                            finished=t, score=score, record=record, prev_record=prev,
                            credit=score - prev if credit is None else credit, visibility=visibility)


def test_single_objective_series_is_a_running_record(tmp_path):
    store = Store(tmp_path / "p.db")
    eng = Engine(store, workers=1)
    b = BOARDS["s2-simple-to-build"]
    _add(store, "a", b.id, 1, 0.40, record=1, prev=0.0)
    _add(store, "b", b.id, 2, 0.38)
    _add(store, "c", b.id, 3, 0.50, record=1, prev=0.40, handle="bob")
    _add(store, "d", b.id, 4, 0.55, record=1, prev=0.50, handle="arena-x", source="arena", visibility="private")
    _add(store, "e", b.id, 5, 0.60, record=1, prev=0.55, handle="carol")

    p = eng.progress(b, "all")
    v = [s["v"] for s in p["records"]]
    assert v == sorted(v) and len(set(v)) == len(v)
    assert v[-1] == pytest.approx(eng.community_value(b))
    assert sum(g["gain"] for g in p["contributors"]) == pytest.approx(v[-1] - v[0])
    assert [g["handle"] for g in p["contributors"]] == ["bob", "arena-x", "carol"]
    assert len(p["points"]) == 5

    assert [s["gain"] for s in p["records"]] == pytest.approx([0.0, 0.10, 0.05, 0.05])

    pub = eng.progress(b, "public")
    assert "d" not in {s["id"] for s in pub["records"]} | {x["id"] for x in pub["points"]}
    assert all(g["handle"] != "arena-x" for g in pub["contributors"])
    assert sum(g["gain"] for g in pub["contributors"]) == pytest.approx(sum(s["gain"] for s in pub["records"]))


def test_records_follow_the_engine_flag(tmp_path):
    store = Store(tmp_path / "f.db")
    eng = Engine(store, workers=1)
    b = BOARDS["s1-geometrical"]
    _add(store, "a", b.id, 1, 0.90, record=1, prev=0.0)
    _add(store, "b", b.id, 2, 0.9000001)
    _add(store, "c", b.id, 3, 0.95, record=1, prev=0.90)
    assert [s["id"] for s in eng.progress(b)["records"]] == ["a", "c"]


def test_multi_objective_fronts_grow_with_the_records(tmp_path):
    store = Store(tmp_path / "m.db")
    eng = Engine(store, workers=1)
    b = BOARDS["s3-mhd-stable"]
    first = [(-10.0, 8.0), (-14.0, 12.0)]
    later = [(-12.0, 8.0), (-20.0, 16.0)]
    hv1 = pareto.hypervolume(first)
    hv2 = pareto.hypervolume(first + later)
    _add(store, "s1", b.id, 1, hv1, record=1, prev=0.0, credit=hv1)
    store.add_front_points(b.id, "s1", [(i, x, y, {}) for i, (x, y) in enumerate(first)])
    _add(store, "s2", b.id, 2, pareto.hypervolume(later), record=1, prev=hv1, credit=hv2 - hv1, handle="bob")
    store.add_front_points(b.id, "s2", [(i, x, y, {}) for i, (x, y) in enumerate(later)])

    p = eng.progress(b, "all")
    assert [s["v"] for s in p["records"]] == pytest.approx([hv1, hv2])
    assert p["records"][-1]["v"] == pytest.approx(eng.community_value(b))
    assert p["contributors"] == [{"handle": "bob", "source": "hf", "gain": pytest.approx(hv2 - hv1), "records": 1}]

    h = eng.front_history(b)
    assert h["axes"] == ["aspect_ratio", "L_gradB"] and h["reference_point"] == list(pareto.REFERENCE_POINT)
    assert [f["submission"] for f in h["fronts"]] == ["s1", "s2"]
    assert [f["hypervolume"] for f in h["fronts"]] == pytest.approx([hv1, hv2])
    assert h["fronts"][0]["points"] == [[8.0, 10.0], [12.0, 14.0]]
    assert h["fronts"][1]["points"] == [[8.0, 12.0], [12.0, 14.0], [16.0, 20.0]]


def test_chart_track_colours_match_the_checked_palette():
    import re
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    from brand_check import TRACKS

    css = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text()
    light = dict(re.findall(r"--(t[123]):(#[0-9A-F]{6});", css.split(":root[data-theme=dark]")[0]))
    dark = dict(re.findall(r"--(t[123]):(#[0-9A-F]{6});", css.split(":root[data-theme=dark]")[1].split("}")[0]))
    for i, (track, v) in enumerate(TRACKS.items(), 1):
        assert light[f"t{i}"] == v["light"], track
        assert dark[f"t{i}"] == v["dark"], track
