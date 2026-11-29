"""Generate the Ignition brand assets from one palette (scripts/brand_check.py).

The mark is a cappuccino cup on its saucer, and its steam is a twisted band drawn from a stellarator plasma:
the boundary whose every Fourier coefficient is the median of the S3 entries with three field periods
(scripts/brand_plasma.json). The median is taken coefficient by coefficient; it is a shape, not a computed
equilibrium. Its cross-section is elongated and makes half a turn in each field period, which a tokamak's does
not do; the band follows that turn. The signature element is the emission spectrum of a D-T plasma and its
helium ash: four lines at their true positions between 400 and 700 nm. The four accent colours are named after
those lines; their hues are chosen for contrast on our grounds, not measured from the lines. The band uses two
of them, Dalpha and Hgamma.

    python scripts/make_brand.py                    # favicon, marks, lockups, spectrum, palette files
    python scripts/make_brand.py --og               # also renders web/og.png and the touch icon
    python scripts/make_brand.py --og --boards URL  # also renders web/og/<board>.png from a live server
    python scripts/make_brand.py --plasma RECORDS   # re-derives scripts/brand_plasma.json from the records
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import re
import statistics
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from brand_check import NEUTRAL, PLASMA, SPECTRUM  # noqa: E402

L, D = NEUTRAL["light"], NEUTRAL["dark"]
INK, PAPER = L["ink"], L["paper"]

# ------------------------------------------------------------------ the plasma
PLASMA_FILE = ROOT / "scripts" / "brand_plasma.json"
PLASMA_BOARD, PLASMA_NFP, KEEP_M, KEEP_N = "s3-mhd-stable", 3, 4, 3


def derive_plasma(records: Path) -> dict:
    """Median Fourier coefficients of the accepted entries on PLASMA_BOARD with PLASMA_NFP field
    periods, truncated to m <= KEEP_M and |n| <= KEEP_N. A median of many entries is nobody's design."""
    groups: dict[tuple[int, int], list[tuple[list, list]]] = {}
    entries: dict[tuple[int, int], set[str]] = {}
    for sub in sorted((records / "submissions" / PLASMA_BOARD).glob("*/*/*/submission.json")):
        receipt = sub.with_name("receipt.json")
        if not receipt.exists() or json.loads(receipt.read_text()).get("status") != "accepted":
            continue
        data = json.loads(sub.read_text())
        for b in data if isinstance(data, list) else [data]:
            if b.get("n_field_periods") == PLASMA_NFP:
                key = (len(b["r_cos"]), len(b["r_cos"][0]))
                groups.setdefault(key, []).append((b["r_cos"], b["z_sin"]))
                entries.setdefault(key, set()).add(sub.parent.name)
    (m_count, j_count), group = max(groups.items(), key=lambda kv: len(kv[1]))
    n_max = (j_count - 1) // 2

    def med(k: int, m: int, n: int) -> float:
        if m >= m_count or abs(n) > n_max:
            return 0.0
        return round(statistics.median(g[k][m][n + n_max] for g in group), 6)

    n_entries = len(entries[(m_count, j_count)])
    words = {3: "three", 4: "four", 5: "five"}
    return {"source": f"median of {len(group):,} boundaries with {words.get(PLASMA_NFP, PLASMA_NFP)} field periods "
                      f"from {n_entries} accepted entries on track S3",
            "n_field_periods": PLASMA_NFP,
            "r_cos": [[med(0, m, n) for n in range(-KEEP_N, KEEP_N + 1)] for m in range(KEEP_M + 1)],
            "z_sin": [[med(1, m, n) for n in range(-KEEP_N, KEEP_N + 1)] for m in range(KEEP_M + 1)]}


REF = json.loads(PLASMA_FILE.read_text()) if PLASMA_FILE.exists() else None


# ------------------------------------------------------------------ the mark, on a 64-unit grid
# A cappuccino cup seen from a little above, so its rim is an open ellipse, on an elliptical saucer; above it a
# twisted band of steam. The band follows the long axis of the plasma's cross-section (REF, every mode): that
# axis makes half a turn in each field period, one and a half turns round the machine, so the band has three
# half-twists and shows three crossovers. Its path is drawn as a circle and its width is chosen, not measured.
# A band with three half-twists has one side only, so its two colours, Dalpha and Hgamma, mark which way it
# faces you, and at one crossover (put at the back) the colour stays the same. In motion the band turns about
# its axis once every TURN_S seconds and the crossovers travel round it. That motion is drawing.
CUP = {"light": L["ink"], "dark": D["ink"]}
STEAM = {"light": (SPECTRUM["d-alpha"]["light"], SPECTRUM["h-gamma"]["light"]),
         "dark": (SPECTRUM["d-alpha"]["dark"], SPECTRUM["h-gamma"]["dark"])}
# Large (64 px and up) and small (32 px and under: the nav, the footer, the icon). The small cup has a thicker
# lip, a wider gap and a heavier handle, so each of them is at least 1.5 px wide at 32 px.
CUP_L = {"cx": 29, "top": 41, "rx": 14.5, "k": 0.4, "lip": 2.6, "foot": 53.5, "frx": 6.5,
         "hx": 45, "hy": 45.5, "ro": 5.4, "ri": 3.0, "sx": 30, "sy": 57, "srx": 25, "sry": 3.6, "gap": 1.1}
CUP_S = {**CUP_L, "rx": 15.5, "lip": 3.4, "foot": 53.5, "frx": 7.5, "hx": 46.5, "ro": 6.2, "ri": 3.1,
         "srx": 27, "sry": 4.8, "gap": 1.5}
RING = {"elev": 54, "yaw": 1.0, "cx": 29, "cy": 20.5, "scale": 11.8, "w": 0.25, "rows": 240}
FINE, COARSE = {"rows": 480, "tol": 0.03, "nd": 2}, {"rows": 240, "tol": 0.1, "nd": 1}
TURN_S, FRAMES = 12, 96
TAU = 2 * math.pi


def section(phi: float, n: int = 128, ref: dict | None = None) -> list[tuple[float, float]]:
    """The plasma's cross-section (R, Z) at toroidal angle phi, from every mode."""
    ref = ref or REF
    rc, zs, nfp, nn = ref["r_cos"], ref["z_sin"], ref["n_field_periods"], (len(ref["r_cos"][0]) - 1) // 2
    out = []
    for k in range(n):
        t = TAU * k / n
        r = sum(rc[m][j] * math.cos(m * t - (j - nn) * nfp * phi) for m in range(len(rc)) for j in range(len(rc[0])))
        z = sum(zs[m][j] * math.sin(m * t - (j - nn) * nfp * phi) for m in range(len(zs)) for j in range(len(zs[0])))
        out.append((r, z))
    return out


def long_axis(pts: list[tuple[float, float]]) -> tuple[float, float]:
    """Direction (radians from the R axis, mod pi) of a closed curve's long axis, from its second moments of
    area, and the ratio of its long to its short axis."""
    a = sxx = szz = sxz = cx = cz = 0.0
    edges = list(zip(pts, pts[1:] + pts[:1]))
    for (x0, z0), (x1, z1) in edges:
        c = x0 * z1 - x1 * z0
        a, cx, cz = a + c, cx + (x0 + x1) * c, cz + (z0 + z1) * c
    cx, cz, a = cx / (3 * a), cz / (3 * a), a / 2
    for (x0, z0), (x1, z1) in edges:
        x0, x1, z0, z1 = x0 - cx, x1 - cx, z0 - cz, z1 - cz
        c = x0 * z1 - x1 * z0
        sxx += (x0 * x0 + x0 * x1 + x1 * x1) * c
        szz += (z0 * z0 + z0 * z1 + z1 * z1) * c
        sxz += (x0 * z1 + 2 * x0 * z0 + 2 * x1 * z1 + x1 * z0) * c / 2
    sxx, szz, sxz = sxx / a, szz / a, sxz / a  # the sums carry the curve's orientation; area moments do not
    d = math.hypot((sxx - szz) / 2, sxz)
    return 0.5 * math.atan2(2 * sxz, sxx - szz), math.sqrt(((sxx + szz) / 2 + d) / ((sxx + szz) / 2 - d))


@functools.lru_cache(maxsize=4)
def axis_angles(rows: int) -> tuple[float, ...]:
    """The long axis round the ring, unwrapped so it changes smoothly: it gains 3 pi on the way round."""
    out: list[float] = []
    for i in range(rows):
        a = long_axis(section(TAU * i / rows))[0]
        if out:
            a += math.pi * round((out[-1] - a) / math.pi)
        out.append(a)
    return tuple(out)


def _band(turn: float, rows: int) -> tuple[list, list[float]]:
    """Screen points of the band's two edges and centre on each row, and whether the band faces you there (the
    sign of the screen cross product of the ring's direction and the band's width, which changes at a
    crossover). The band turns about its axis by `turn` of a full turn."""
    e = math.radians(RING["elev"])
    ce, se, yaw = math.cos(e), math.sin(e), RING["yaw"] + TAU * turn
    pts = []
    for i, a in enumerate(axis_angles(rows)):
        phi = TAU * i / rows
        row = []
        for s in (-1, 1, 0):
            r, z = 1 + s * RING["w"] * math.cos(a), s * RING["w"] * math.sin(a)
            x, y = r * math.cos(phi + yaw), r * math.sin(phi + yaw)
            row.append((RING["cx"] + RING["scale"] * x, RING["cy"] - RING["scale"] * (y * se + z * ce), -y * ce + z * se))
        pts.append(row)
    facing = []
    for i in range(rows):
        a, b, (m, p, _) = pts[i - 1][2], pts[(i + 1) % rows][2], pts[i]
        facing.append((b[0] - a[0]) * (p[1] - m[1]) - (b[1] - a[1]) * (p[0] - m[0]))
    return pts, facing


def _edge(pts: list, rows: int, k: float, side: int) -> tuple[float, float, float]:
    """Edge `side` at fractional row k of the band followed twice round: past one lap its edges have swapped."""
    i = math.floor(k)
    def at(j: int) -> tuple[float, float, float]:
        return pts[j % rows][side if (j // rows) % 2 == 0 else 1 - side]
    p, q, t = at(i), at(i + 1), k - i
    return tuple(p[c] + t * (q[c] - p[c]) for c in range(3))


def _crossing(pts: list, rows: int, z: int) -> tuple[float, float]:
    """Where the two edges cross on screen near the crossover between rows z and z + 1: the row along each edge."""
    best = None
    for a in range(z - 10, z + 11):
        for b in range(z - 10, z + 11):
            p, q, r, s = _edge(pts, rows, a, 0), _edge(pts, rows, a + 1, 0), _edge(pts, rows, b, 1), _edge(pts, rows, b + 1, 1)
            den = (q[0] - p[0]) * (s[1] - r[1]) - (q[1] - p[1]) * (s[0] - r[0])
            if abs(den) < 1e-12:
                continue
            t = ((r[0] - p[0]) * (s[1] - r[1]) - (r[1] - p[1]) * (s[0] - r[0])) / den
            u = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / den
            if 0 <= t <= 1 and 0 <= u <= 1:
                cost = abs(a + t - z - 0.5) + abs(b + u - z - 0.5)
                if best is None or cost < best[0]:
                    best = (cost, a + t, b + u)
    return (best[1], best[2]) if best else (z + 0.5, z + 0.5)


def band_pieces(turn: float, rows: int, seam: float | None = None) -> tuple[list[tuple[int, list]], float]:
    """The band between crossovers, far pieces first: (0 for Dalpha or 1 for Hgamma, screen polygon). `seam`
    is the toroidal angle of the crossover where the colour stays the same; without it, the crossover furthest
    from you. Returns the pieces and the seam used, so a sequence of frames can follow the same crossover."""
    pts, facing = _band(turn, rows)
    sign = lambda k: facing[k % rows] * (1 if (k // rows) % 2 == 0 else -1)  # noqa: E731
    zeros = [k for k in range(rows) if (sign(k) > 0) != (sign(k + 1) > 0)]
    if seam is None:
        k0 = min(zeros, key=lambda k: pts[k][2][2])
    else:
        k0 = min(zeros, key=lambda k: abs((TAU * (k + 0.5) / rows - seam + math.pi) % TAU - math.pi))
    cuts = [k for k in range(k0, k0 + rows) if (sign(k) > 0) != (sign(k + 1) > 0)] + [k0 + rows]
    ends = {z: _crossing(pts, rows, z) for z in cuts}
    first = sign(k0 + 1) > 0
    pieces = []
    for za, zb in zip(cuts, cuts[1:]):
        (a0, b0), (a1, b1) = ends[za], ends[zb]
        left = [_edge(pts, rows, a0, 0)] + [_edge(pts, rows, k, 0) for k in range(math.floor(a0) + 1, math.ceil(a1))] + [_edge(pts, rows, a1, 0)]
        right = [_edge(pts, rows, b0, 1)] + [_edge(pts, rows, k, 1) for k in range(math.floor(b0) + 1, math.ceil(b1))] + [_edge(pts, rows, b1, 1)]
        poly = left + right[::-1]
        colour = 0 if (sign((za + zb) // 2) > 0) == first else 1
        pieces.append((sum(p[2] for p in poly) / len(poly), colour, [p[:2] for p in poly]))
    pieces.sort(key=lambda p: p[0])
    return [(c, poly) for _, c, poly in pieces], TAU * (k0 + 0.5) / rows


def _simplify(pts: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Douglas-Peucker on a closed polygon."""
    def dp(seg: list[tuple[float, float]]) -> list[tuple[float, float]]:
        (x0, y0), (x1, y1) = seg[0], seg[-1]
        if len(seg) < 3:
            return seg
        length = math.hypot(x1 - x0, y1 - y0) or 1e-12
        d = [abs((y1 - y0) * (x - x0) - (x1 - x0) * (y - y0)) / length for x, y in seg[1:-1]]
        k = max(range(len(d)), key=d.__getitem__)
        return [seg[0], seg[-1]] if d[k] <= tol else dp(seg[: k + 2])[:-1] + dp(seg[k + 1:])
    if len(pts) < 4:
        return pts
    far = max(range(len(pts)), key=lambda k: math.dist(pts[0], pts[k]))
    return dp(pts[: far + 1])[:-1] + dp(pts[far:] + [pts[0]])[:-1]


def _f(v: float, nd: int = 2) -> str:
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def _d(poly: list[tuple[float, float]], q: dict) -> str:
    return "M" + "L".join(f"{_f(x, q['nd'])} {_f(y, q['nd'])}" for x, y in _simplify(poly, q["tol"])) + "Z"


@functools.lru_cache(maxsize=4)
def ring_frames(frames: int = FRAMES, rows: int = COARSE["rows"]) -> tuple[tuple[tuple[int, list], ...], ...]:
    """Pieces for `frames` evenly spaced poses over one turn, following one seam crossover all the way round."""
    out, seam = [], None
    for q in range(frames):
        pieces, seam = band_pieces(q / frames, rows, seam)
        out.append(tuple(pieces))
    return tuple(out)


def steam(fills=None, q: dict = COARSE, frame: int = 0, frames: int = FRAMES) -> str:
    """One pose of the band. Without fills its paths take the theme's colours from CSS classes."""
    pieces = ring_frames(frames, q["rows"])[frame]
    if fills is not None:
        return "".join(f'<path d="{_d(p, q)}" fill="{fills[c]}"/>' for c, p in pieces)
    return "".join(f'<path class="ign-p{"ab"[c]}" d="{_d(p, q)}"/>' for c, p in pieces)


def _ellipse(cx: float, cy: float, rx: float, ry: float, sweep: int = 1) -> str:
    return (f"M{_f(cx - rx)} {_f(cy)}a{_f(rx)} {_f(ry)} 0 1 {sweep} {_f(2 * rx)} 0"
            f"a{_f(rx)} {_f(ry)} 0 1 {sweep} {_f(-2 * rx)} 0Z")


def cup_paths(g: dict = CUP_L) -> dict:
    """The cup's outline (the top half of its rim, its sides and its foot), the opening inside the rim, the
    handle (a ring) and the saucer."""
    cx, top, rx, ry, lip = g["cx"], g["top"], g["rx"], g["rx"] * g["k"], g["lip"]
    fy, frx, mid = g["foot"], g["frx"], top + (g["foot"] - top) * 0.62
    outline = (f"M{_f(cx - rx)} {_f(top)}A{_f(rx)} {_f(ry)} 0 0 1 {_f(cx + rx)} {_f(top)}"
               f"C{_f(cx + rx)} {_f(mid)} {_f(cx + frx + 3)} {_f(fy)} {_f(cx + frx)} {_f(fy)}"
               f"H{_f(cx - frx)}C{_f(cx - frx - 3)} {_f(fy)} {_f(cx - rx)} {_f(mid)} {_f(cx - rx)} {_f(top)}Z")
    return {"outline": outline, "opening": _ellipse(cx, top - lip * 0.25, rx - lip, ry - lip * 0.7, 0),
            "handle": _ellipse(g["hx"], g["hy"], g["ro"], g["ro"]) + _ellipse(g["hx"], g["hy"], g["ri"], g["ri"], 0),
            "saucer": _ellipse(g["sx"], g["sy"], g["srx"], g["sry"])}


def cup(fill: str, g: dict = CUP_L, prefix: str = "ign") -> str:
    """The cup in one fill: the handle under the body, and the saucer stopping `gap` short of the body, so the
    cup stands on it. Mask ids are prefixed so several cups can share a page."""
    p = cup_paths(g)
    return (f'<mask id="{prefix}-s" maskUnits="userSpaceOnUse" x="0" y="0" width="64" height="64">'
            f'<path d="M0 0H64V64H0Z" fill="#fff"/><path d="{p["outline"]}" stroke="#000" stroke-width="{_f(2 * g["gap"])}"/></mask>'
            f'<g fill="{fill}"><path d="{p["handle"]}" fill-rule="evenodd"/>'
            f'<path d="{p["outline"]}{p["opening"]}" fill-rule="evenodd"/><path d="{p["saucer"]}" mask="url(#{prefix}-s)"/></g>')


def mark_body(mode: str = "light", prefix: str = "ign", small: bool = False) -> str:
    return steam(STEAM[mode], COARSE if small else FINE) + cup(CUP[mode], CUP_S if small else CUP_L, prefix)


def mark(size: int = 64, mode: str = "light") -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'<title>Ignition</title>{mark_body(mode, small=size <= 32)}</svg>')


def mark_small(mode: str = "light") -> str:
    """The small mark (16 to 32 px) without the icon's tile, for grounds you control."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="32" height="32">'
            f'<title>Ignition</title>{mark_body(mode, small=True)}</svg>')


def _strip(frames: int, fills=None, ids: bool = False) -> str:
    return "".join(f'<g transform="translate({64 * q} 0)"><g{f" id={chr(34)}ign-f{q}{chr(34)}" if ids else ""}>'
                   f'{steam(fills, COARSE, q, frames)}</g></g>' for q in range(frames))


def mark_animated(mode: str = "light", frames: int = FRAMES // 2) -> str:
    """The moving mark as a standalone file: `frames` poses side by side in one strip, which a CSS animation
    steps through in TURN_S seconds. Anyone who asks for less motion sees the first pose."""
    css = (f"@keyframes turn{{to{{transform:translateX({-64 * frames}px)}}}}"
           f".turn{{animation:turn {TURN_S}s steps({frames}) infinite}}"
           "@media (prefers-reduced-motion:reduce){.turn{animation:none}}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
            f'<title>Ignition</title><style>{css}</style><g class="turn">{_strip(frames, STEAM[mode])}</g>'
            f'{cup(CUP[mode])}</svg>')


def strip_file() -> str:
    """Every pose of the moving band, for web/index.html: the nav and footer marks show the whole strip and CSS
    steps it along; the Brand page shows one pose (#ign-f<n>) at a time. Colours come from the page's CSS."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0"><defs><g id="ign-strip">'
            f'{_strip(FRAMES, ids=True)}</g></defs></svg>')


def favicon() -> str:
    """16 to 32 px: the small mark on an ink tile, so it reads on light and dark tab bars alike."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="13" '
            f'fill="{INK}"/>{steam(STEAM["dark"])}{cup(D["ink"], CUP_S, "i")}</svg>')


def inline_data() -> dict:
    """What the interface needs to move the mark: where the poses are, how many, and the time for a turn."""
    return {"src": REF["source"], "strip": "/brand/mark-strip.svg", "frames": FRAMES, "turn": TURN_S}


def inline_defs() -> str:
    """The shapes and data web/index.html draws the nav, footer and Brand page marks from: the band's first
    pose (#ign-r0), a small mark with it (32 px and under), and a large one whose band the Brand page's script
    can switch to other poses (#ign-lr)."""
    marks = (f'<g id="ign-r0" class="ign-ring">{steam()}</g>'
             f'<g id="ign-s"><use href="#ign-r0"/>{cup("currentColor", CUP_S, "igns")}</g>'
             f'<g id="ign-l"><use id="ign-lr" href="#ign-r0"/>{cup("currentColor", CUP_L, "ignl")}</g>')
    data = json.dumps(inline_data(), separators=(",", ":"))
    return f'<defs>{marks}</defs><script type="application/json" id="ign-plasma">{data}</script>'


def write_inline(index: Path) -> None:
    html = index.read_text()
    new, n = re.subn(r'<defs><(?:path|g) id="ign-(?:cup|s|r0)".*?</script>', lambda _: inline_defs(), html, count=1, flags=re.S)
    if n != 1:
        raise SystemExit(f"{index}: the nav mark's <defs> block is missing")
    index.write_text(new)


def lockup(mode: str = "light") -> str:
    """Mark and wordmark, with the wordmark outlined from Archivo (scripts/wordmark.json), so the file
    looks the same without the font."""
    n = NEUTRAL[mode]
    wm = json.loads((ROOT / "scripts" / "wordmark.json").read_text())
    size, x0, base = 30, 70, 43
    k = size / 1000
    width = math.ceil(x0 + wm["advance"] * k + 6)
    runs = "".join(f'<path d="{r["d"]}" fill="{n["ink"] if i == 0 else n["muted"]}"/>' for i, r in enumerate(wm["runs"]))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 64" width="{width}" height="64">'
            f'<title>ignition.cafe</title><g>{mark_body(mode)}</g>'
            f'<g transform="translate({x0} {base}) scale({k})">{runs}</g></svg>')


def spectrum(width: int = 1200, height: int = 56, labels: bool = True, ground: str = "#070B14") -> str:
    """The D-T emission spectrum, 400-700 nm, lines at their true positions."""
    def x(nm: float) -> float:
        return (nm - 400) / 300 * width
    lines = []
    for key in ("h-gamma", "h-beta", "he-d3", "d-alpha"):
        v = SPECTRUM[key]
        col = v["dark"]
        lines.append(f'<rect x="{x(v["nm"]) - 1.5:.1f}" y="0" width="3" height="{height}" fill="{col}"/>'
                     f'<rect x="{x(v["nm"]) - 7:.1f}" y="0" width="14" height="{height}" fill="{col}" opacity=".18"/>')
        if labels:
            sym = {"h-gamma": "Hγ", "h-beta": "Hβ", "he-d3": "He I", "d-alpha": "Dα"}[key]
            lines.append(f'<text x="{x(v["nm"]) + 12:.1f}" y="{height / 2 + 5:.1f}" font-family="IBM Plex Sans, sans-serif" '
                         f'font-size="14" fill="{col}">{sym} {v["nm"]:.1f} nm</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">'
            f'<rect width="{width}" height="{height}" fill="{ground}"/>{"".join(lines)}</svg>')


def palette_files(web: Path) -> None:
    """tokens.css and palette.json for anyone building on the brand (press kit, plots, slides)."""
    css = ["/* Ignition brand tokens, generated by scripts/make_brand.py. The four accents are named after",
           "   emission lines of a D-T plasma and its helium ash; their hues are chosen for contrast on",
           "   these grounds, not measured from the lines (Balmer-alpha itself is a deep red). */", ":root{"]
    for k, v in SPECTRUM.items():
        css.append(f"  --{k}:{v['light']};")
    css.append(f"  --he-d3-mark:{SPECTRUM['he-d3']['mark_light']}; --he-d3-text:{SPECTRUM['he-d3']['text_light']};")
    for k, v in L.items():
        css.append(f"  --{k}:{v};")
    css.append("  " + " ".join(f"--plasma-{i}:{c};" for i, c in enumerate(PLASMA)))
    css.append("}\n@media (prefers-color-scheme:dark){:root{")
    for k, v in SPECTRUM.items():
        css.append(f"  --{k}:{v['dark']};")
    for k, v in D.items():
        css.append(f"  --{k}:{v};")
    css.append("}}")
    (web / "brand").mkdir(exist_ok=True)
    (web / "brand" / "tokens.css").write_text("\n".join(css) + "\n")
    (web / "brand" / "palette.json").write_text(json.dumps(
        {"spectrum": SPECTRUM, "neutral": NEUTRAL, "plasma": PLASMA, "mark": {"cup": CUP, "ring": STEAM}}, indent=1,
        ensure_ascii=False))


# ------------------------------------------------------------------ social cards
FONTS = ('<link href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@112..125,500..800'
         '&family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">')
CARD_CSS = f"""html,body{{margin:0;width:1200px;height:630px;overflow:hidden;background:{D['paper']};color:{D['ink']};
font-family:"IBM Plex Sans",sans-serif}}
.c{{position:absolute;inset:0 0 56px 0;padding:58px 0 0 72px}}
.dom{{display:flex;align-items:center;gap:14px;font:800 30px Archivo,sans-serif;font-stretch:125%}}
.dom b{{font-weight:800}} .dom span{{color:{D['muted']};font-weight:600}}
h1{{font:800 92px/.94 Archivo,sans-serif;font-stretch:112%;letter-spacing:-.028em;margin:64px 0 26px;max-width:7.6em;text-wrap:balance}}
p{{font-size:28px;line-height:1.38;margin:0;color:{D['body-ink']};max-width:21em}}
.big{{position:absolute;right:40px;top:40px}}
.sp{{position:absolute;left:0;right:0;bottom:0;height:56px}}
.k{{font:600 22px "IBM Plex Sans";color:{SPECTRUM['d-alpha']['dark']};margin:56px 0 0}}
.v{{font:800 104px/1 Archivo,sans-serif;font-stretch:112%;letter-spacing:-.02em;margin:10px 0 14px}}
.m{{font-size:24px;color:{D['body-ink']}}} .m b{{color:{SPECTRUM['h-beta']['dark']};font-weight:600}}
h2{{font:800 60px/1 Archivo,sans-serif;font-stretch:112%;letter-spacing:-.02em;margin:58px 0 0;max-width:12em}}"""


def touch_icon() -> str:
    """180 px PNG for iOS home screens, which do not take SVG. Full bleed: iOS rounds the corners."""
    tile = favicon().replace('<rect width="64" height="64" rx="13"', '<rect width="64" height="64"')
    tile = tile.replace("<svg ", '<svg width="180" height="180" ', 1)
    return (f'<!DOCTYPE html><html><head><style>html,body{{margin:0;width:180px;height:180px}}svg{{display:block}}'
            f'</style></head><body>{tile}</body></html>')


def _shot(html: str, out: Path, width: int = 1200, height: int = 630) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html)
    subprocess.run(["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                    "--virtual-time-budget=5000", f"--window-size={width},{height}", f"--screenshot={out}", f"file://{f.name}"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def big_mark(size: int = 470) -> str:
    """The mark for the social cards, whole, saucer included: the cup in a quiet tone, so the band and the
    headline lead."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'{steam(STEAM["dark"], FINE)}{cup(D["rule"], prefix="og")}</svg>')


def og_home() -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{FONTS}<style>{CARD_CSS}</style></head><body>'
            f'<div class="c"><div class="dom">{mark(50, "dark")}<b>ignition<span>.cafe</span></b></div>'
            f'<h1>Point your agent at a star.</h1>'
            f'<p>Open leaderboards for fusion energy research. A pinned verifier re-runs every submission, '
            f'and the records live in a public git repository.</p></div>'
            f'<div class="big">{big_mark()}</div><div class="sp">{spectrum()}</div></body></html>')


def og_board(title: str, value: str, label: str, solver: str, when: str) -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{FONTS}<style>{CARD_CSS}'
            f'.big{{right:40px;top:30px}}</style></head><body>'
            f'<div class="c"><div class="dom">{mark(50, "dark")}<b>ignition<span>.cafe</span></b></div>'
            f'<h2>{escape(title)}</h2><div class="k">{escape(label)}</div><div class="v">{escape(value)}</div>'
            f'<div class="m">Set by {escape(solver)}, {escape(when)}. <b>Re-run by the pinned verifier.</b></div></div>'
            f'<div class="big">{big_mark(400)}</div><div class="sp">{spectrum()}</div></body></html>')


def _api(base: str, path: str):
    """Read from a running server, or from the static site, which serves the API as path + ".json"."""
    url = base.rstrip("/") + path
    try:
        return json.load(urllib.request.urlopen(url))  # noqa: S310
    except urllib.error.HTTPError:
        return json.load(urllib.request.urlopen(url + ".json"))  # noqa: S310


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--og", action="store_true")
    ap.add_argument("--boards", metavar="URL", help="render one card per live board from this server")
    ap.add_argument("--plasma", metavar="RECORDS", help="re-derive scripts/brand_plasma.json from a records checkout")
    a = ap.parse_args()
    web = ROOT / "web"
    if a.plasma:
        PLASMA_FILE.write_text(json.dumps(derive_plasma(Path(a.plasma)), indent=1) + "\n")
        print(f"wrote {PLASMA_FILE}; run again without --plasma to redraw the assets")
        return
    (web / "favicon.svg").write_text(favicon())
    (web / "mark.svg").write_text(mark(64))
    (web / "mark-dark.svg").write_text(mark(64, "dark"))
    (web / "mark-small.svg").write_text(mark_small())
    (web / "mark-small-dark.svg").write_text(mark_small("dark"))
    (web / "brand").mkdir(exist_ok=True)
    (web / "brand" / "mark-strip.svg").write_text(strip_file())
    (web / "mark-animated.svg").write_text(mark_animated())
    (web / "mark-animated-dark.svg").write_text(mark_animated("dark"))
    (web / "logo.svg").write_text(lockup())
    (web / "logo-dark.svg").write_text(lockup("dark"))
    (web / "spectrum.svg").write_text(spectrum())
    palette_files(web)
    write_inline(web / "index.html")
    print("wrote favicon, marks, lockups, spectrum, brand/tokens.css, brand/palette.json")
    if a.og:
        _shot(og_home(), web / "og.png")
        _shot(touch_icon(), web / "apple-touch-icon.png", 180, 180)
        print("wrote og.png, apple-touch-icon.png")
    if a.boards:
        (web / "og").mkdir(exist_ok=True)
        boards = _api(a.boards, "/api/boards")
        for b in boards:
            lb = _api(a.boards, f"/api/board/{b['id']}/leaderboard")
            last = lb["records"][-1] if lb["records"] else None
            value = f"{lb['community_value']:.4f}" if lb.get("community_value") is not None else "open"
            label = "Community front hypervolume" if b.get("multi") else "Record score"
            solver = (last or {}).get("handle", "nobody yet").split(":")[-1]
            import datetime as _dt
            when = _dt.datetime.fromtimestamp(last["created"], _dt.timezone.utc).strftime("%-d %B %Y") if last else "–"
            _shot(og_board(b["title"], value, label, solver, when), web / "og" / f"{b['id']}.png")
            print("wrote og/" + b["id"] + ".png")


if __name__ == "__main__":
    main()
