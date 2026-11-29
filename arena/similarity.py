"""How far apart two plasma boundaries are as surfaces, whatever coefficients describe them.

The distance is the largest Hausdorff distance between the two boundaries' cross-sections in the same plane
phi = const (the cylindrical toroidal angle, which the boundary format fixes), over every plane of the torus, in
units of the mean minor radius. It depends only on the two surfaces in space:

- Each cross-section is a curve; the distance from a point to it is found by Newton's method on the curve itself,
  so there is no chord error and any poloidal angle theta gives the same curves.
- Each boundary is first scaled to unit major radius, with VMEC's definitions computed exactly from the
  coefficients (minor radius sqrt(mean area / pi), major radius volume / (2 pi mean area)). R00 is not used: it
  depends on theta.
- Toroidal mode numbers are read as wavenumbers on the whole torus (n times the number of field periods), so a
  boundary written with fewer periods and n multiplied matches the original.
- The other boundary is also tried rotated by half a field period and mirrored (Z -> -Z).

The comparison is sampled: planes over half the common period and points around each cross-section. To first
order the normal displacement between the curves, times the speed |dC/dtheta|, is T = dR dZ_a/dtheta -
dZ dR_a/dtheta, a trigonometric polynomial of degree at most 2 max(M_a, M_b) in theta and 2 max(K_a, K_b) in phi
(M the largest poloidal mode, K the largest toroidal wavenumber). The grid takes Q points per unit of degree in
both directions, so no difference can vanish on it (aliasing needs fewer than 2 per unit), and Bernstein's
inequality at the maximum of |T| gives: the largest |T| on the grid is at least 1 - 2 pi^2 / Q^2 of its maximum
(0.69 at Q = 8). The bound is for T; the distance is T over the speed, which varies around a cross-section (from
0.04 to 1 of its largest value on the S1 record, 0.09 on the S2 record), so the bound does not carry over to it.
Measured on both records and their rewrites, the grid finds at least 0.992 of the distance a grid four times finer
finds. Every value the grid returns is an exact distance at a real point, so a sampled distance never exceeds
the true one: a copy, at distance 0, is always found.
"""

from __future__ import annotations

import hashlib
import math
from bisect import bisect_left, bisect_right, insort
from functools import reduce

import numpy as np

Q = 8  # grid points per unit of polynomial degree
Q_COARSE = 2  # the cheap first pass, a lower bound only
CAPTURE = 1 - 2 * math.pi ** 2 / Q ** 2  # the grid catches at least this share of the largest |T| (docstring)
TINY = 1e-12  # modes below this (in units of the major radius) do not set the grid; together they move the
# surface by at most their sum, which the pairing bound includes


def _pow2(n: int) -> int:
    return 1 << max(0, int(n - 1).bit_length())


def _arrays(b: dict) -> tuple[np.ndarray, np.ndarray, int]:
    rc = np.array(b["r_cos"], dtype=float)
    zs = np.array(b["z_sin"], dtype=float)
    if rc.ndim != 2 or rc.shape != zs.shape or rc.shape[1] % 2 != 1:
        raise ValueError("r_cos and z_sin must be matrices of one shape with an odd number of columns")
    if not (np.isfinite(rc).all() and np.isfinite(zs).all()):
        raise ValueError("the coefficients must be finite")
    N = int(b["n_field_periods"])
    if N < 1:
        raise ValueError("n_field_periods must be positive")
    return rc, zs, N


def _measures(rc: np.ndarray, zs: np.ndarray):
    """For boundaries of one shape, rc and zs (B, M+1, 2 ntor+1), folded in place: the signed mean cross-section
    area and the major radius. (B,), (B,)."""
    mm, kk = rc.shape[1:]
    ntor = (kk - 1) // 2
    # m = 0: cos(-x) = cos(x) and sin(-x) = -sin(x), so the n < 0 columns fold onto n > 0; sin(0) = 0
    rc[:, 0, ntor + 1:] += rc[:, 0, :ntor][:, ::-1]
    zs[:, 0, ntor + 1:] -= zs[:, 0, :ntor][:, ::-1]
    rc[:, 0, :ntor] = 0.0
    zs[:, 0, :ntor + 1] = 0.0
    mdx = np.arange(mm)
    # mean over phi of the signed cross-section area: pi sum m r_mn z_mn, by orthogonality
    area = math.pi * np.einsum("m,bmk,bmk->b", mdx, rc, zs)
    # volume (1/2) int int R^2 dZ/dtheta: degree 3M and 3 ntor, so this trapezoid rule is exact
    nth, nph = 3 * (mm - 1) + 1, 3 * ntor + 1
    et = np.exp(1j * np.outer(2 * np.pi * np.arange(nth) / nth, mdx))
    ep = np.exp(-1j * np.outer(np.arange(-ntor, ntor + 1), 2 * np.pi * np.arange(nph) / nph))
    R = (et @ rc @ ep).real
    dZ = (et @ (zs * mdx[:, None]) @ ep).real
    volume = 2 * math.pi ** 2 * (R * R * dZ).mean(axis=(1, 2))
    with np.errstate(divide="ignore", invalid="ignore"):
        major = volume / (2 * math.pi * area)
    return area, major


def _key(rc: np.ndarray, zs: np.ndarray, N: int) -> str:
    return hashlib.sha256(rc.tobytes() + zs.tobytes() + f"{rc.shape} {N}".encode()).hexdigest()


def summaries(boundaries: list) -> list[tuple[float, float, str] | None]:
    """(minor radius, perimeter bound, key) of each boundary as a Shape would give them, computed for all boundaries
    of one size at once; None for one that is not a boundary."""
    out: list = [None] * len(boundaries)
    groups: dict = {}
    for j, b in enumerate(boundaries):
        try:
            rc, zs, N = _arrays(b)
        except (ValueError, KeyError, TypeError):
            continue
        groups.setdefault((rc.shape, N), []).append((j, rc, zs))
    for (shape_, N), items in groups.items():
        rc = np.stack([x[1] for x in items])
        zs = np.stack([x[2] for x in items])
        area, major = _measures(rc, zs)
        mdx = np.arange(shape_[0])[None, :, None]
        perim = 2 * math.pi * (mdx * (np.abs(rc) + np.abs(zs))).sum(axis=(1, 2))
        for t, (j, _, _) in enumerate(items):
            if area[t] and major[t] > 0:
                out[j] = (float(math.sqrt(abs(area[t]) / math.pi) / major[t]), float(perim[t] / major[t]),
                          _key(rc[t], zs[t], N))
    return out


class Shape:
    """One boundary, scaled to unit major radius, with what the distance and the index need."""

    __slots__ = ("N", "m", "k", "r", "z", "minor", "M", "K", "halves", "perimeter", "key", "_planes")

    def __init__(self, b: dict):
        rc, zs, N = _arrays(b)
        mm, kk = rc.shape
        ntor = (kk - 1) // 2
        area, major = (float(x[0]) for x in _measures(rc[None], zs[None]))
        if not area:
            raise ValueError("the boundary encloses no area")
        if not major > 0:
            raise ValueError("the boundary does not enclose the axis as a torus")
        m = np.repeat(np.arange(mm), kk)
        k = np.tile(np.arange(-ntor, ntor + 1) * N, mm)
        r, z = rc.ravel() / major, zs.ravel() / major
        keep = (r != 0) | (z != 0)
        self.m, self.k, self.r, self.z = m[keep], k[keep], r[keep], z[keep]
        self.N = N
        self.minor = math.sqrt(abs(area) / math.pi) / major
        big = (np.abs(self.r) > TINY) | (np.abs(self.z) > TINY)
        self.M = int(self.m[big].max()) if big.any() else 0
        self.K = int(np.abs(self.k[big]).max()) if big.any() else 0
        ks = np.abs(self.k[big & (self.k != 0)]).tolist()
        # rotations by half a period that keep the surface stellarator-symmetric: the written period and the one
        # the coefficients have (a surface with only n = 3, 6, ... repeats three times as often as written)
        self.halves = tuple(sorted({N, reduce(math.gcd, ks, 0)} - {0}))
        # every cross-section is shorter than 2 pi max |dC/dtheta| <= 2 pi sum m (|r| + |z|)
        self.perimeter = 2 * math.pi * float(np.sum(self.m * (np.abs(self.r) + np.abs(self.z))))
        self.key = _key(rc, zs, N)
        self._planes: dict = {}

    def coefficients(self, flip: bool = False, half: int = 0, mirror: bool = False):
        """(r, z, m, k) of the same surface with theta measured from the other side (flip), rotated by pi / half
        (only where every k is a multiple of half, so the rotation is a change of sign), or of its mirror image
        Z -> -Z (written with theta -> -theta, so (m, k) -> (m, -k)). None when the rotation is not one."""
        r, z, m, k = self.r, self.z, self.m, self.k
        if flip:
            s = 1.0 - 2.0 * (m % 2)
            r, z = r * s, z * s
        if half:
            if np.any(k % half):
                return None
            s = 1.0 - 2.0 * ((k // half) % 2)
            r, z = r * s, z * s
        if mirror:
            k = -k
            neg = (m == 0) & (k < 0)
            k = np.where(neg, -k, k)
            z = np.where(neg, -z, z)
        return r, z, m, k

    def sections(self, phis: np.ndarray, shift: float = 0.0, mirror: bool = False) -> np.ndarray:
        """The cross-sections at phis + shift, mirrored (Z -> -Z) if asked, each as R = Re sum_m c_m w^m and
        Z = Re sum_m d_m w^m with w = exp(i theta): (P, M+1, 2)."""
        key = (len(phis), float(phis[0]), float(phis[-1]), shift, mirror)
        hit = self._planes.get(key)
        if hit is not None:
            return hit
        ph = np.asarray(phis) + shift
        ck, sk = np.cos(np.outer(ph, self.k)), np.sin(np.outer(ph, self.k))
        out = np.zeros((len(ph), int(self.m.max()) + 1, 2), dtype=complex)
        # cos(m th - k ph) = Re(e^{-i k ph} w^m); sin(m th - k ph) = Re(-i e^{-i k ph} w^m)
        np.add.at(out[:, :, 0].T, self.m, (self.r * (ck - 1j * sk)).T)
        np.add.at(out[:, :, 1].T, self.m, (self.z * (-sk - 1j * ck)).T)
        if mirror:
            out[:, :, 1] *= -1
        if len(self._planes) >= 8:
            self._planes.clear()
        self._planes[key] = out
        return out


def shape(b) -> Shape:
    return b if isinstance(b, Shape) else Shape(b)


def _powers(theta: np.ndarray, M: int) -> np.ndarray:
    out = np.empty(theta.shape + (M + 1,), dtype=complex)
    out[..., 0] = 1.0
    if M:
        out[..., 1:] = np.exp(1j * theta)[..., None]
        np.cumprod(out[..., 1:], axis=-1, out=out[..., 1:])
    return out


def _points(C: np.ndarray, n: int) -> np.ndarray:
    W = _powers(2 * np.pi * np.arange(n) / n, C.shape[-2] - 1)
    return np.einsum("nm,...mc->...nc", W, C).real


def _project(x: np.ndarray, C: np.ndarray, n_q: int = 0) -> np.ndarray:
    """Distance from points x (B, n, 2) to the curves C (B, M+1, 2): the nearest of n_q samples of each curve,
    then Newton's method on |C(theta) - x|^2 within one sample spacing. (B, n)."""
    M = C.shape[1] - 1
    n_q = n_q or _pow2(max(32, 4 * (M + 1)))
    y = _points(C, n_q)
    th = 2 * np.pi * np.arange(n_q) / n_q
    B, n = x.shape[:2]
    j = np.empty((B, n), dtype=int)
    best = np.empty((B, n))
    step = max(1, int(2e6 // max(1, n * n_q)))
    for s in range(0, B, step):
        d2 = ((x[s:s + step, :, None, :] - y[s:s + step, None, :, :]) ** 2).sum(-1)
        j[s:s + step] = d2.argmin(-1)
        best[s:s + step] = np.take_along_axis(d2, j[s:s + step, :, None], -1)[..., 0]
    t = th[j]
    lo, hi = t - 2 * np.pi / n_q, t + 2 * np.pi / n_q
    mm = np.arange(M + 1)
    stack = np.concatenate([C, C * (1j * mm)[None, :, None], C * (-(mm * mm))[None, :, None]], axis=-1)
    for _ in range(16):
        v = np.matmul(_powers(t, M), stack).real
        dx, dy = v[..., 0] - x[..., 0], v[..., 1] - x[..., 1]
        g = dx * v[..., 2] + dy * v[..., 3]
        H = v[..., 2] ** 2 + v[..., 3] ** 2 + dx * v[..., 4] + dy * v[..., 5]
        step_t = np.where(H > 0, g / np.where(H > 0, H, 1.0), 0.0)
        t = np.clip(t - step_t, lo, hi)
        if np.abs(step_t).max() < 1e-13:
            break
    v = np.matmul(_powers(t, M), C).real
    return np.sqrt(np.minimum(((v - x) ** 2).sum(-1), best))


def _hausdorff(Ca: np.ndarray, Cb: np.ndarray, n: int, stop: float = math.inf) -> float:
    """Largest distance between the cross-sections Ca and Cb (P, M+1, 2), both ways, from n points on each."""
    d = float(_project(_points(Ca, n), Cb).max())
    if d > stop:
        return d
    return max(d, float(_project(_points(Cb, n), Ca).max()))


def _grid(sa: Shape, sb: Shape, q: int) -> tuple[np.ndarray, int]:
    g = math.gcd(sa.N, sb.N)  # both repeat every 2 pi / g; stellarator symmetry halves that
    n_theta = _pow2(max(32, q * 2 * max(sa.M, sb.M, 1)))
    per_period = _pow2(max(8, q * 2 * max(sa.K, sb.K, 1) // g))
    return np.linspace(0.0, math.pi / g, per_period // 2 + 1), n_theta


def _halves(sa: Shape, sb: Shape) -> list[int]:
    return sorted({0, *sa.halves, *sb.halves})


def _orientations(sa: Shape, sb: Shape) -> list[tuple[float, bool]]:
    """b rotated by half a period (of a's or of b's symmetry) and mirrored: (shift, mirror)."""
    return [(math.pi / h if h else 0.0, mirror) for h in _halves(sa, sb) for mirror in (False, True)]


def pairing(sa: Shape, sb: Shape) -> float:
    """An upper bound on the distance from matching points with the same (theta, phi): the sum of the coefficient
    changes bounds |X_a - X_b| everywhere. It settles copies written with the same angle, in any of the
    conventions (theta from either side, either direction, half a period on, mirrored)."""
    best = math.inf
    ka = sa.m * 100003 + sa.k
    for half in _halves(sa, sb):
        for mirror in (False, True):
            for flip in (False, True):
                c = sb.coefficients(flip, half, mirror)
                if c is None:
                    continue
                r, z, m, k = c
                keys, inv = np.unique(np.concatenate([ka, m * 100003 + k]), return_inverse=True)
                dr, dz = np.zeros(len(keys)), np.zeros(len(keys))
                np.add.at(dr, inv, np.concatenate([sa.r, -r]))
                np.add.at(dz, inv, np.concatenate([sa.z, -z]))
                best = min(best, math.hypot(np.abs(dr).sum(), np.abs(dz).sum()))
    return best / (0.5 * (sa.minor + sb.minor))


def distance(a, b, limit: float | None = None) -> float:
    """Distance between boundaries a and b in mean minor radii (see the module docstring). With limit, it stops as
    soon as the answer to "within limit?" is known: a value above limit is then a lower bound, and a value within
    limit may be an upper bound (from pairing)."""
    return _measure(shape(a), shape(b), limit)[0]


def _measure(sa: Shape, sb: Shape, limit: float | None) -> tuple[float, str]:
    """(value, kind): kind "upper" when the value bounds the distance from above, "lower" when from below (only
    above limit), "sampled" for the grid value."""
    if sa.key == sb.key:
        return 0.0, "upper"
    if limit is not None and lower_bound(sa, sb) > limit:
        return lower_bound(sa, sb), "lower"
    up = pairing(sa, sb)
    if up <= (TINY if limit is None else limit):
        return up, "upper"
    scale = 0.5 * (sa.minor + sb.minor)
    planes, n = _grid(sa, sb, Q_COARSE)
    coarse = sorted((_hausdorff(sa.sections(planes), sb.sections(planes, *o), n), o) for o in _orientations(sa, sb))
    if limit is not None and coarse[0][0] > limit * scale:
        return coarse[0][0] / scale, "lower"
    planes, n = _grid(sa, sb, Q)
    best = math.inf
    for low, o in coarse:
        if low >= best:
            break
        best = min(best, _hausdorff(sa.sections(planes), sb.sections(planes, *o), n, stop=best))
    return (best / scale, "sampled") if best / scale < up else (up, "upper")


def lower_bound(sa: Shape, sb: Shape) -> float:
    """A lower bound on the distance from the minor radii alone. Cross-sections within delta of each other differ in
    area by at most 2 delta P + pi delta^2 (P the longer perimeter), so the mean areas pi a^2 do too."""
    return _bound(sa.minor, sa.perimeter, sb.minor, sb.perimeter)


def _bound(minor_a: float, perimeter_a: float, minor_b: float, perimeter_b: float) -> float:
    P = max(perimeter_a, perimeter_b)
    gap = abs(minor_a ** 2 - minor_b ** 2)
    return (math.sqrt(P * P + math.pi ** 2 * gap) - P) / math.pi / (0.5 * (minor_a + minor_b))


def section_bounds(sb: Shape, cands: list[Shape], n: int = 16) -> np.ndarray:
    """Lower bounds on the distance from sb to each candidate at once, from one plane: the largest exact distance
    from n points of sb's cross-section at a half period (or at 0) to the candidate's cross-section at 0. The
    section at 0 is a symmetry plane, so mirroring changes nothing there."""
    if not cands:
        return np.zeros(0)
    halves = sorted({0, *sb.halves, *(h for a in cands for h in a.halves)})
    xs = np.concatenate([_points(sb.sections(np.array([0.0]), math.pi / h if h else 0.0), n) for h in halves])
    V = len(halves)
    M = max(int(a.m.max()) for a in cands)
    C = np.zeros((len(cands), M + 1, 2), dtype=complex)
    for j, a in enumerate(cands):
        c = a.sections(np.array([0.0]))[0]
        C[j, :c.shape[0]] = c
    x = np.broadcast_to(xs[None], (len(cands), V, n, 2)).reshape(-1, n, 2)
    d = _project(x, np.repeat(C, V, axis=0)).max(-1).reshape(len(cands), V).min(-1)
    return d / (0.5 * (np.array([a.minor for a in cands]) + sb.minor))


class Index:
    """Designs already in the records, for finding the nearest one to a new boundary. A design's full Shape is made
    only when it is a candidate."""

    def __init__(self):
        self.keys: list[str] = []
        self._items: list = []  # the boundary or its Shape
        self._minor: list[float] = []
        self._perimeter: list[float] = []
        self._exact: dict[str, int] = {}
        self._sorted: list[tuple[float, int]] = []  # (minor radius squared, position)
        self._widest = (0.0, 0.0)  # the largest minor radius and perimeter bound indexed

    def __len__(self) -> int:
        return len(self.keys)

    def add(self, key: str, b) -> Shape | None:
        """Index one design; returns its Shape when it is one or when b was."""
        if isinstance(b, Shape):
            self._put(key, b, (b.minor, b.perimeter, b.key))
            return b
        info = summaries([b])[0]
        if info is not None:
            self._put(key, b, info)
        return None if info is None else self.shape(len(self.keys) - 1)

    def add_many(self, items: list[tuple[str, dict]]) -> None:
        """Index many designs at once, without making their Shapes."""
        for (key, b), info in zip(items, summaries([b for _, b in items])):
            if info is not None:
                self._put(key, b, info)

    def _put(self, key: str, b, info: tuple[float, float, str]) -> None:
        minor, perimeter, digest = info
        j = len(self.keys)
        self._exact.setdefault(digest, j)
        insort(self._sorted, (minor ** 2, j))
        self._widest = (max(self._widest[0], minor), max(self._widest[1], perimeter))
        self.keys.append(key)
        self._items.append(b)
        self._minor.append(minor)
        self._perimeter.append(perimeter)

    def shape(self, j: int) -> Shape:
        if not isinstance(self._items[j], Shape):
            self._items[j] = Shape(self._items[j])
        return self._items[j]

    def nearest(self, b, limit: float, settle: float = 0.0) -> tuple[str, float] | None:
        """(key, distance) of the closest indexed design within limit, the earliest of equals, or None. A distance
        at or below settle may be an upper bound (from pairing); above it, it is the sampled distance."""
        try:
            s = shape(b)
        except (ValueError, KeyError, TypeError):
            return None
        if s.key in self._exact:
            return self.keys[self._exact[s.key]], 0.0
        if not self.keys:
            return None
        # every candidate within limit has its minor radius squared within w of s's (lower_bound solved for it)
        abar = 0.5 * (self._widest[0] + s.minor)
        P = max(self._widest[1], s.perimeter)
        w = 2 * P * limit * abar / math.pi + (limit * abar) ** 2
        a2 = s.minor ** 2
        lo = bisect_left(self._sorted, (a2 - w, -1))
        hi = bisect_right(self._sorted, (a2 + w, len(self.keys)))
        cand = sorted(j for _, j in self._sorted[lo:hi]
                      if _bound(self._minor[j], self._perimeter[j], s.minor, s.perimeter) <= limit)
        if not cand:
            return None
        best: tuple[float, int] | None = None
        for low, j in sorted(zip(section_bounds(s, [self.shape(j) for j in cand]).tolist(), cand)):
            if low > limit or (best is not None and low > best[0] + TINY):
                break
            d, kind = _measure(self.shape(j), s, limit)
            if d > limit:
                continue
            if kind == "upper" and d > settle:
                d = _measure(self.shape(j), s, None)[0]
            # distances within TINY of each other are equal: the earlier design is named
            if best is None or d < best[0] - TINY or (d <= best[0] + TINY and j < best[1]):
                best = (d, j)
        return (self.keys[best[1]], best[0]) if best else None
