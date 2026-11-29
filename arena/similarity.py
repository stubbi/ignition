"""How far apart two plasma boundaries are as surfaces, independent of how they are written down.

Two submissions can describe the same surface with different coefficients: extra modes at round-off size, a
reversed poloidal angle, a rotation by half a field period, a mirror image, or a uniform scale. Each of these is
the same physical surface, so none of them is a new design, even where the computed score moves (the verifier sets
its resolution from the largest mode, so padding can change it). The distance here compares the surfaces
themselves: both are scaled to R00 = 1, cut at the same toroidal angles over one field period, and each pair of
cross-sections is compared by Hausdorff distance (point to polyline, in both directions). The result is the
largest of those plane distances, divided by the first surface's minor radius, minimised over the half-period
rotation and the mirror image. Boundaries with different numbers of field periods are never close.
"""

from __future__ import annotations

import numpy as np

PLANES = 16  # cross-sections per field period; even, so half a period is a shift of PLANES // 2
POINTS = 256  # samples per cross-section
SUBSAMPLE = 16  # every SUBSAMPLE-th point gives a cheap lower bound in distance(limit=...)


def sections(b: dict, planes: int = PLANES, points: int = POINTS) -> np.ndarray:
    """Cross-sections (planes, points, 2) of a stellarator-symmetric boundary, in units of its R00."""
    rc = np.asarray(b["r_cos"], dtype=float)
    zs = np.asarray(b["z_sin"], dtype=float)
    mm, kk = rc.shape
    ntor = (kk - 1) // 2
    nfp = int(b["n_field_periods"])
    r00 = rc[0, ntor]
    if not np.isfinite(r00) or r00 <= 0:
        raise ValueError("the boundary has no positive R00")
    th = 2 * np.pi * np.arange(points) / points
    ph = (2 * np.pi / nfp) * np.arange(planes) / planes
    m = np.arange(mm)
    n = np.arange(-ntor, ntor + 1)
    ct, st = np.cos(np.outer(th, m)), np.sin(np.outer(th, m))  # (points, mm)
    cp, sp = np.cos(np.outer(n * nfp, ph)), np.sin(np.outer(n * nfp, ph))  # (kk, planes)
    # cos(m th - n N ph) = cos(m th) cos(n N ph) + sin(m th) sin(n N ph); sin(...) = sin cos - cos sin
    r = (ct @ (rc @ cp) + st @ (rc @ sp)).T
    z = (st @ (zs @ cp) - ct @ (zs @ sp)).T
    return np.stack([r, z], axis=-1) / r00


def minor_radius(sec: np.ndarray) -> float:
    """sqrt(mean cross-section area / pi), from the shoelace formula on each plane."""
    x, y = sec[..., 0], sec[..., 1]
    area = 0.5 * np.abs(np.sum(x * np.roll(y, -1, axis=-1) - np.roll(x, -1, axis=-1) * y, axis=-1))
    return float(np.sqrt(area.mean() / np.pi))


def _to_polyline(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    """For each plane, the largest distance from a point of p (planes, n, 2) to the closed polyline q (planes, m, 2)."""
    # nearest vertex by matrix product, then exact distances from differences, so a copy stays at zero
    d2 = (p * p).sum(-1)[:, :, None] + (q * q).sum(-1)[:, None, :] - 2 * (p @ q.transpose(0, 2, 1))
    j = d2.argmin(-1)
    mq = q.shape[1]
    planes = np.arange(p.shape[0])[:, None]
    best = np.sqrt(((p - q[planes, j]) ** 2).sum(-1))
    for k in (j - 1, j + 1):
        a, c = q[planes, j], q[planes, k % mq]
        seg = c - a
        t = np.clip(((p - a) * seg).sum(-1) / np.maximum((seg * seg).sum(-1), 1e-300), 0.0, 1.0)
        best = np.minimum(best, np.sqrt(((p - (a + t[..., None] * seg)) ** 2).sum(-1)))
    return best.max(-1)


def _paired(p: np.ndarray, q: np.ndarray) -> float:
    """Largest distance between the points of p and q paired by index, in the best of the four poloidal angle
    conventions (either direction, origin on either side). An upper bound on both directed distances."""
    n = q.shape[1]
    back = q[:, (-np.arange(n)) % n]
    return float(min(np.sqrt(((p - np.roll(c, s, axis=1)) ** 2).sum(-1)).max() for c in (q, back) for s in (0, n // 2)))


def distance(a: dict, b: dict, sa: np.ndarray | None = None, sb: np.ndarray | None = None,
             limit: float | None = None) -> float:
    """Surface distance between boundaries a and b in units of a's minor radius (see the module docstring).
    With limit, returns early: inf as soon as no orientation can come within limit, or, as soon as one does, a value
    within limit that may be an upper bound on the distance rather than the distance itself."""
    if int(a["n_field_periods"]) != int(b["n_field_periods"]):
        return float("inf")
    sa = sections(a) if sa is None else sa
    sb = sections(b) if sb is None else sb
    scale = minor_radius(sa)
    best = float("inf")
    for shift in (0, sb.shape[0] // 2):
        rolled = np.roll(sb, -shift, axis=0)
        for flip in (1.0, -1.0):
            q = rolled * np.array([1.0, flip])
            if limit is not None:
                # A maximum over fewer points or planes bounds the distance from below at a fraction of the cost:
                # every sixteenth point of one plane here, of every plane below. Nearly every design stops at one.
                if _to_polyline(sa[:1, ::SUBSAMPLE], q[:1]).max() > limit * scale:
                    continue
                # A copy keeps the angle convention up to its direction and origin, so pairing points by index gives
                # an upper bound that settles it without the full comparison.
                high = _paired(sa, q)
                if high <= limit * scale:
                    return high / scale
                low = max(_to_polyline(sa[:, ::SUBSAMPLE], q).max(), _to_polyline(q[:, ::SUBSAMPLE], sa).max())
                if low > limit * scale:
                    continue
            d = max(_to_polyline(sa, q).max(), _to_polyline(q, sa).max()) / scale
            best = min(best, float(d))
            if limit is not None and best <= limit:
                return best
    return best


# A design closer than this to one already in the records is the same design: it cannot set a record. In units of
# the minor radius. Rewriting a boundary (round-off modes, angle conventions, rotation, mirror image, scale) moves it
# by less than 1e-13, and re-serialised copies in the history by at most 4.9e-7. The smallest real design step in
# the history is 1.5e-5 (S3 refinements); every S1 and S2 record is at least 1.19e-3 from every earlier design.
# Measurements: analysis/near_copies.py.
NEAR = 1e-6


def _features(sec: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Area of each cross-section, the longest cross-section perimeter, and the minor radius."""
    x, y = sec[..., 0], sec[..., 1]
    area = 0.5 * np.abs((x * np.roll(y, -1, axis=-1) - np.roll(x, -1, axis=-1) * y).sum(-1))
    perimeter = np.sqrt((np.diff(sec, axis=1, append=sec[:, :1]) ** 2).sum(-1)).sum(-1)
    return area, float(perimeter.max()), float(np.sqrt(area.mean() / np.pi))


class Index:
    """Boundaries already in the records, for finding one that a new boundary is a near-copy of."""

    def __init__(self):
        self.keys: list[str] = []
        self.boundaries: list[dict] = []
        self.secs: list[np.ndarray] = []
        self._rows: list[tuple[int, float, np.ndarray]] = []  # field periods, longest perimeter, plane areas
        self._arrays: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None

    def __len__(self) -> int:
        return len(self.keys)

    def add(self, key: str, b: dict) -> None:
        try:
            sec = sections(b)
            area, perimeter, _ = _features(sec)
            nfp = int(b["n_field_periods"])
        except (ValueError, KeyError, TypeError):
            return
        self.keys.append(key)
        self.boundaries.append(b)
        self.secs.append(sec)
        self._rows.append((nfp, perimeter, area))
        self._arrays = None

    def nearest(self, b: dict, limit: float = NEAR) -> tuple[str, float] | None:
        """(key, distance) of the earliest indexed boundary within limit, or None. The distance may be an upper
        bound when that settles it (see distance)."""
        if not self.keys:
            return None
        try:
            sec = sections(b)
            area, perimeter, a = _features(sec)
            nfp = int(b["n_field_periods"])
        except (ValueError, KeyError, TypeError):
            return None
        if self._arrays is None:
            self._arrays = (np.array([r[0] for r in self._rows]), np.array([r[1] for r in self._rows]),
                            np.stack([r[2] for r in self._rows]))
        nfps, perims, areas = self._arrays
        # A cross-section within d of another lies in a band of width 2d around it, so their areas differ by at
        # most 2 d P + pi d^2 for the longer perimeter P. Twice that keeps every candidate; it is checked plane by
        # plane for both alignments that distance() tries (the mirror image keeps each plane's area).
        d = limit * a
        tol = 2 * (2 * d * np.maximum(perims, perimeter) + np.pi * d * d)
        ok = np.zeros(len(self.keys), dtype=bool)
        for shift in (0, PLANES // 2):
            ok |= (np.abs(np.roll(areas, -shift, axis=1) - area) <= tol[:, None]).all(axis=1)
        ok &= nfps == nfp
        for k in np.flatnonzero(ok):
            dist = distance(b, self.boundaries[k], sec, self.secs[k], limit=limit)
            if dist <= limit:
                return self.keys[k], dist
        return None
