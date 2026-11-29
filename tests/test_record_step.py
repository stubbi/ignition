"""A record is any official score above the standing record; the official score is the stated objective.

analysis/record_threshold.py measures why there is no minimum step: official scores reproduce bit for bit, and
the size of an official step does not predict how much the shape improved on a finer grid.
"""

from arena import pareto, problems, repo
from arena.boards import BOARDS

S1, S3 = BOARDS["s1-geometrical"], BOARDS["s3-mhd-stable"]


def _single(scores):
    entries = [{"meta": {"board": S1.id}, "receipt": {"status": "accepted", "score": s}, "objectives": None}
               for s in scores]
    repo.replay(entries)
    return [e["derived"] for e in entries]


def test_any_higher_official_score_is_a_record_and_the_record_is_the_best_score():
    scores = [0.97, 0.9700019, 0.9699, 0.9711, 0.9711, 0.9711 + 1e-13, 0.98]
    der = _single(scores)
    assert [d["record"] for d in der] == [1, 1, 0, 1, 0, 0, 1]
    standing = 0.0
    for i, (s, d) in enumerate(zip(scores, der)):
        if d["record"]:
            standing = s
        assert max(scores[: i + 1]) - standing <= 1e-12, "no score beats the standing record"
    assert abs(sum(d["credit"] for d in der) - scores[-1]) < 1e-12


def test_a_tie_keeps_the_earlier_record():
    der = _single([0.95, 0.95 + 5e-13])
    assert der[0]["record"] == 1 and der[1]["record"] == 0


def test_s3_records_add_hypervolume_and_credits_add_up_to_the_front():
    sets = [[(-5.0, 10.0)], [(-6.0, 12.0)], [(-5.0, 10.0)], [(-4.0, 8.0), (-6.5, 14.0)], [(-6.5, 14.0)]]
    entries = [{"meta": {"board": S3.id}, "receipt": {"status": "accepted"},
                "objectives": [[x, y, 0.0, i] for i, (x, y) in enumerate(pts)]} for pts in sets]
    repo.replay(entries)
    der = [e["derived"] for e in entries]
    assert [d.get("record", 0) for d in der] == [1, 1, 0, 1, 0]
    front = pareto.front([p for pts in sets for p in pts])
    assert abs(sum(d.get("credit", 0.0) for d in der) - pareto.hypervolume(front)) < 1e-9


def test_statement_defines_the_grid_and_ties_and_states_no_step():
    st = problems.by_id("P1")["statement"]
    assert "Ties:" in st and "Record step" not in st
    assert "2<var>M</var><sub>eq</sub> + 6" in st and "2<var>N</var><sub>eq</sub> + 4" in st
    for b in BOARDS.values():
        assert "record_min_gain" not in b.spec()


def test_the_stated_grid_is_the_verifier_grid():
    from constellaration.geometry import surface_utils

    for mpol, ntor in ((5, 4), (8, 8), (12, 10)):
        assert surface_utils.n_poloidal_toroidal_points_to_satisfy_nyquist_criterion(
            n_poloidal_modes=mpol, max_toroidal_mode=ntor) == (2 * mpol + 6, 2 * ntor + 4)
