"""The live problem statement, the board definitions and the pinned reference code must agree."""

import pytest

from arena import problems
from arena.boards import BOARDS

cp = pytest.importorskip("constellaration.problems")

PRIVATE = {
    "s1-geometrical": (cp.GeometricalProblem, {
        "aspect_ratio": "_aspect_ratio_upper_bound", "average_triangularity": "_average_triangularity_upper_bound",
        "edge_rotational_transform_over_n_field_periods": "_edge_rotational_transform_over_n_field_periods_lower_bound"}),
    "s2-simple-to-build": (cp.SimpleToBuildQIStellarator, {
        "aspect_ratio": "_aspect_ratio_upper_bound",
        "edge_rotational_transform_over_n_field_periods": "_edge_rotational_transform_over_n_field_periods_lower_bound",
        "log10_qi": "_log10_qi_upper_bound", "edge_magnetic_mirror_ratio": "_edge_magnetic_mirror_ratio_upper_bound",
        "max_elongation": "_max_elongation_upper_bound"}),
    "s3-mhd-stable": (cp.MHDStableQIStellarator, {
        "edge_rotational_transform_over_n_field_periods": "_edge_rotational_transform_over_n_field_periods_lower_bound",
        "log10_qi": "_log10_qi_upper_bound", "edge_magnetic_mirror_ratio": "_edge_magnetic_mirror_ratio_upper_bound",
        "flux_compression_in_regions_of_bad_curvature": "_flux_compression_in_regions_of_bad_curvature_upper_bound",
        "vacuum_well": "_vacuum_well_lower_bound"}),
}


@pytest.mark.parametrize("bid", list(PRIVATE))
def test_board_constraints_match_reference(bid):
    cls, attrs = PRIVATE[bid]
    ref = cls()
    ours = {c.metric: c.target for c in BOARDS[bid].constraints}
    assert set(ours) == set(attrs), f"{bid}: constraint set differs from constellaration"
    for metric, attr in attrs.items():
        assert ours[metric] == getattr(ref, attr), f"{bid}: {metric} {ours[metric]} != {getattr(ref, attr)}"
    assert BOARDS[bid].tolerance == cp._DEFAULT_RELATIVE_TOLERANCE


def test_statement_shows_every_bound():
    html = problems.by_id("P1")["statement"]
    for b in ("s1-geometrical", "s2-simple-to-build", "s3-mhd-stable"):
        for c in BOARDS[b].constraints:
            assert f"{c.target:g}" in html


def test_problem_list_is_complete_and_ordered():
    ids = [p["id"] for p in problems.PROBLEMS]
    assert ids == [f"P{i}" for i in range(1, len(ids) + 1)]
    assert {p["area"] for p in problems.PROBLEMS} <= {a for a, _, _ in problems.AREAS}
    assert problems.by_id("P1")["status"] == "live"
    assert problems.for_board("s3-mhd-stable")["id"] == "P1"
