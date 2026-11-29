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
    assert [g["solver"] for g in p["contributors"]] == ["bob", "arena-x", "carol"]
    assert [s["check"] for s in p["records"]] == ["pending", "pending", "pending", "pending"]
    assert len(p["points"]) == 5

    assert [s["gain"] for s in p["records"]] == pytest.approx([0.0, 0.10, 0.05, 0.05])

    pub = eng.progress(b, "public")
    assert "d" not in {s["id"] for s in pub["records"]} | {x["id"] for x in pub["points"]}
    assert all(g["solver"] != "arena-x" for g in pub["contributors"])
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
    assert [(g["solver"], g["records"]) for g in p["contributors"]] == [("bob", 1)]
    assert p["contributors"][0]["gain"] == pytest.approx(hv2 - hv1)

    h = eng.front_history(b)
    assert h["axes"] == ["aspect_ratio", "L_gradB"] and h["reference_point"] == list(pareto.REFERENCE_POINT)
    assert [f["submission"] for f in h["fronts"]] == ["s1", "s2"]
    assert [f["hypervolume"] for f in h["fronts"]] == pytest.approx([hv1, hv2])
    assert h["fronts"][0]["points"] == [[8.0, 10.0], [12.0, 14.0]]
    assert h["fronts"][1]["points"] == [[8.0, 12.0], [12.0, 14.0], [16.0, 20.0]]
    assert [f["size"] for f in h["fronts"]] == [2, 3]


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


def test_related_handles_count_as_one_solver(tmp_path):
    store = Store(tmp_path / "a.db")
    eng = Engine(store, workers=1)
    b = BOARDS["s1-geometrical"]
    _add(store, "a", b.id, 1, 0.90, record=1, prev=0.0, handle="hf:zed")
    _add(store, "b", b.id, 2, 0.91, record=1, prev=0.90, handle="hf:DIL(T01)")
    _add(store, "c", b.id, 3, 0.93, record=1, prev=0.91, handle="hf:DIL (T04)")
    _add(store, "d", b.id, 4, 0.94, record=1, prev=0.93, handle="hf:zed")
    p = eng.progress(b)
    assert p["solvers"] == 2
    dil = next(g for g in p["contributors"] if g["solver"] == "hf:DIL")
    assert dil["label"] == "DIL" and dil["records"] == 2 and dil["gain"] == pytest.approx(0.03)
    assert dil["handles"] == ["hf:DIL(T01)", "hf:DIL (T04)"] and dil["group_size"] == 12


def test_alias_list_is_reviewed_and_unambiguous():
    from arena import aliases

    seen = set()
    for g in aliases.GROUPS:
        assert g["key"] in g["handles"], "the key is a real handle, so its solver page exists"
        assert g["why"] and g["reviewed"] and g["label"]
        assert not seen.intersection(g["handles"]), "a handle is in two groups"
        seen.update(g["handles"])


def test_checks_follow_receipts_and_reruns(tmp_path):
    from arena.engine import _check

    assert _check({"source": "hf", "receipt": None})[0] == "pending"
    assert _check({"source": "arena", "receipt": 1})[0] == "here"
    rv = {"status": "matched", "receipt": "abc", "run_url": "u", "delta": 0.0}
    assert _check({"source": "hf", "reverify": rv}) == ("matched", rv)
    assert _check({"source": "hf", "reverify": '{"status": "differs", "delta": 0.01}'})[0] == "differs"


def test_drawn_front_keeps_the_area():
    import random

    from arena.engine import _draw_front

    rnd = random.Random(1)
    pts = [(-(a * 1.6 + rnd.random()), a) for a in sorted(rnd.uniform(5, 19) for _ in range(400))]
    front = pareto.front(pts)
    drawn = _draw_front(front, keep=100)
    assert len(drawn) == 100 and drawn == sorted(drawn)

    def area(th):
        return sum(((th[i + 1][0] if i + 1 < len(th) else 20.0) - a) * (1 + lg) for i, (a, lg) in enumerate(th))

    assert area(drawn) <= pareto.hypervolume(front) + 1e-9
    assert area(drawn) > 0.99 * pareto.hypervolume(front)


def test_front_history_ends_at_the_front_now(tmp_path):
    """A result below the record step still raises the front; the history ends with it."""
    store = Store(tmp_path / "n.db")
    eng = Engine(store, workers=1)
    b = BOARDS["s3-mhd-stable"]
    first, small = [(-10.0, 8.0)], [(-10.5, 9.0)]
    hv1, hv2 = pareto.hypervolume(first), pareto.hypervolume(first + small)
    _add(store, "r1", b.id, 1, hv1, record=1, prev=0.0, credit=hv1)
    store.add_front_points(b.id, "r1", [(0, *first[0], {})])
    _add(store, "s2", b.id, 2, pareto.hypervolume(small), record=0, prev=hv1, credit=hv2 - hv1, handle="bob")
    store.add_front_points(b.id, "s2", [(0, *small[0], {})])
    f = eng.front_history(b)["fronts"]
    assert [x["submission"] for x in f] == ["r1", "s2"]
    assert f[-1]["record"] is False and f[-1]["handle"] == "bob"
    assert f[-1]["hypervolume"] == pytest.approx(eng.community_value(b)) == pytest.approx(hv2)


def test_every_rerun_status_maps_and_unknown_ones_count_as_not_rerun():
    from arena.engine import RERUN_STATUSES, _check

    for st in RERUN_STATUSES:
        assert _check({"source": "hf", "reverify": {"status": st}})[0] == st
    assert _check({"source": "hf", "reverify": {"status": "looks-fine"}})[0] == "pending"
    assert _check({"source": "hf", "reverify": None})[0] == "pending"


def test_a_stored_rerun_summary_sets_the_check_of_an_imported_record():
    import json

    from arena.engine import _check

    match = {"state": "match", "done": 1, "total": 1, "max_diff": 0.0}
    assert _check({"source": "hf", "rerun": match})[0] == "matched"
    assert _check({"source": "hf", "rerun": json.dumps(match)})[0] == "matched"
    issues = {"state": "issues", "done": 1, "total": 1, "differs": 1, "fails": 0, "unstable": 0, "max_diff": 2.0}
    assert _check({"source": "hf", "rerun": issues})[0] == "differs"
    assert _check({"source": "hf", "rerun": {"state": "partial", "done": 3, "total": 9}})[0] == "partial"


def test_a_partial_rerun_reads_as_in_progress_on_the_pill_and_the_line():
    """131 of 138 boundaries re-run: the pill and the status line both say the re-run is under way; a finished
    re-run keeps main's mapping (matched is Ignition's own receipt)."""
    import json
    import re
    import shutil
    import subprocess
    from pathlib import Path

    from arena import verdicts

    part = {"state": "partial", "done": 131, "total": 138, "match": 131, "exact": 131, "differs": 0, "fails": 0,
            "unstable": 0, "unfinished": 0, "max_diff": 0.0}
    row = {"status": "accepted", "source": "hf", "board": "s3-mhd-stable", "rerun": json.dumps(part)}
    assert verdicts.kind(row) == "hf-partial" and verdicts.counts([row])["hf"] == 1
    assert verdicts.kind({**row, "rerun": {**part, "state": "match", "done": 138}}) == "verified"
    assert verdicts.kind({**row, "rerun": {**part, "state": "pending", "done": 0}}) == "hf"
    if not shutil.which("node"):
        return
    src = (Path(__file__).parents[1] / "web" / "index.html").read_text()
    grab = lambda n: re.search(rf"\n(?:const {n} = |function {n}\().*?(?=\n(?:const |function |async function |/\*|let ))", src, re.S).group(0)  # noqa: E731
    js = "\n".join(grab(n) for n in ("esc", "nf", "fmt", "deltaS", "sig3", "KIND", "kindOf", "pill", "rerunText")) + """
const s = {status: "accepted", source: "hf", kind: "hf-partial"}, r = %s;
console.log(JSON.stringify([pill("accepted", s), rerunText(r)]));""" % json.dumps(part)
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert ">Re-run in progress<" in out[0]
    assert "131 of 138" in out[1] and "has not re-run" not in out[1]
