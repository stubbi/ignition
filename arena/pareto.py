"""2-D Pareto front and hypervolume utilities for the MHD-stable board.

Convention (matches constellaration.problems.MHDStableQIStellarator):
    each point is (x, y) = (-L_gradB, aspect_ratio), both MINIMISED,
    reference point (1.0, 20.0).

The board credits a submission with the hypervolume it ADDS to the community
front (marginal hypervolume), not with its own hypervolume. Re-submitting
points that are already on the front therefore earns nothing.
"""

from __future__ import annotations

from typing import Iterable, Sequence

REFERENCE_POINT = (1.0, 20.0)

Point = tuple[float, float]


def in_box(p: Point, ref: Point = REFERENCE_POINT) -> bool:
    """Whether a point lies inside the region the hypervolume is measured over; points outside add nothing."""
    return p[0] < ref[0] and p[1] < ref[1]



def front(points: Iterable[Point], ref: Point = REFERENCE_POINT) -> list[Point]:
    """Non-dominated subset (both coordinates minimised), sorted by x ascending."""
    pts = sorted({(float(x), float(y)) for x, y in points if in_box((x, y), ref)})
    out: list[Point] = []
    best_y = float("inf")
    for x, y in pts:
        if y < best_y:
            out.append((x, y))
            best_y = y
    return out


def hypervolume(points: Iterable[Point], ref: Point = REFERENCE_POINT) -> float:
    """Exact 2-D hypervolume dominated by `points` w.r.t. `ref` (minimisation)."""
    f = front(points, ref)
    hv = 0.0
    prev_y = ref[1]
    for x, y in f:  # x ascending, y descending
        hv += (ref[0] - x) * (prev_y - y)
        prev_y = y
    return hv


def marginal_hypervolume(
    base: Sequence[Point], new: Sequence[Point], ref: Point = REFERENCE_POINT
) -> float:
    """Hypervolume that `new` adds on top of `base`."""
    return hypervolume(list(base) + list(new), ref) - hypervolume(base, ref)


def contributors(points_with_ids: Sequence[tuple[Point, str]], ref: Point = REFERENCE_POINT):
    """Return [(point, id, exclusive_contribution)] for points on the front."""
    pts = [p for p, _ in points_with_ids]
    total = hypervolume(pts, ref)
    on_front = set(front(pts, ref))
    out = []
    for i, (p, pid) in enumerate(points_with_ids):
        if (float(p[0]), float(p[1])) not in on_front:
            continue
        rest = pts[:i] + pts[i + 1 :]
        out.append((p, pid, total - hypervolume(rest, ref)))
    return out


def gaps(base: Sequence[Point], ref: Point = REFERENCE_POINT, top: int = 10):
    """Largest rectangular 'notches' in the front: where a new point could add
    the most area if it sat at the notch corner. Returned as
    [(aspect_ratio_lo, aspect_ratio_hi, L_needed_to_fill, area)] sorted by area.
    Helps agents decide WHERE on the front to aim.
    """
    f = front(base, ref)
    if not f:
        return []
    notches = []
    # notch between consecutive front points i (x_i, y_i) and i+1 (x_{i+1}, y_{i+1})
    for (x0, y0), (x1, y1) in zip(f, f[1:]):
        area = (x1 - x0) * (y0 - y1)  # full corner rectangle, an upper bound
        notches.append((y1, y0, -x0, area))
    # extension below the lowest aspect ratio on the front
    x_last, y_last = f[-1]
    notches.append((0.0, y_last, None, None))
    notches.sort(key=lambda t: -(t[3] or 0.0))
    return notches[:top]
