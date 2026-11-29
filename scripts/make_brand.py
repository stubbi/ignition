"""Generate the Ignition brand assets from one palette (scripts/brand_check.py).

The mark is a cappuccino cup on its saucer, and its steam is a stellarator plasma: a smoke ring drawn from the
boundary whose every Fourier coefficient is the median of the S3 entries with three field periods
(scripts/brand_plasma.json). The median is taken coefficient by coefficient; it is a shape, not a computed
equilibrium. The ring keeps the low modes of that boundary and a thicker tube, so its bean-shaped cross-section
can be seen turning three times on the way round, which is what a tokamak's does not do. The signature element
is the emission spectrum of a D-T plasma and its helium ash: four lines at their true positions between 400
and 700 nm. The four accent colours are named after those lines; their hues are chosen for contrast on our
grounds, not measured from the lines. The ring uses two of them, Dalpha and Hgamma.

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
# A cappuccino bowl on its saucer, with a ring handle, and a smoke ring of steam above it. The smoke ring is the
# plasma's boundary (REF) drawn whole, round the machine, and tilted towards the viewer. It keeps the modes
# m <= 2 and |n| <= 1 of the median, which carry what reads at small sizes: a bean-shaped cross-section that
# turns three times on the way round. Its tube is drawn `thick` times as wide as the plasma's, so that it shows at
# 32 px. Its two colours are the two halves of the Fourier angle theta, 0 to pi and pi to 2 pi, rolled on by
# `phase` turns; the lines between them sway round the tube as the cross-section turns. In motion the colours
# turn round the tube once every ROLL_S seconds, down on the outside and up through the middle, the way a rising
# smoke ring turns. That motion is drawing, not a flow in the plasma.
CUP = {"light": L["ink"], "dark": D["ink"]}
STEAM = {"light": (SPECTRUM["d-alpha"]["light"], SPECTRUM["h-gamma"]["light"]),
         "dark": (SPECTRUM["d-alpha"]["dark"], SPECTRUM["h-gamma"]["dark"])}
# Large (64 px and up) and small (32 px and under: the nav, the footer, the icon). The small one has a heavier
# cup and a thicker tube seen a little more from the side, so no part is under 1.5 px wide at 32 px.
CUP_L = {"x0": 11, "x1": 45, "top": 43, "bottom": 56, "foot": 0.42, "k": 0.85,
         "hx": 47, "hy": 47.5, "ro": 5, "ri": 2.6, "sx0": 3, "sx1": 61, "sy": 58.6, "sh": 2.8}
CUP_S = {"x0": 8, "x1": 46, "top": 42, "bottom": 55, "foot": 0.46, "k": 0.8,
         "hx": 48.5, "hy": 46.5, "ro": 6, "ri": 3.2, "sx0": 2, "sx1": 62, "sy": 58.5, "sh": 4}
RING_L = {"elev": 34, "roll": -14, "yaw": 0.87, "thick": 1.25, "m": 2, "n": 1,
          "cx": 28.5, "cy": 25, "scale": 17, "rows": 192, "tol": 0.04, "nd": 2}
RING_S = {**RING_L, "elev": 30, "thick": 1.6, "cx": 28, "cy": 24.5, "scale": 19, "rows": 96, "tol": 0.12, "nd": 1}
ROLL_S, REST, FRAMES = 8, 5 / 6, 48
TAU = 2 * math.pi


def ring_modes(lay: dict, ref: dict | None = None) -> list[tuple[int, int, float, float]]:
    """(m, n, rc, zs) of every mode the ring keeps."""
    ref = ref or REF
    rc, zs, nn = ref["r_cos"], ref["z_sin"], (len(ref["r_cos"][0]) - 1) // 2
    return [(m, j - nn, rc[m][j], zs[m][j]) for m in range(min(len(rc), lay["m"] + 1)) for j in range(len(rc[0]))
            if abs(j - nn) <= lay["n"] and (rc[m][j] or zs[m][j])]


def ring_rz(phi: float, lay: dict, ref: dict | None = None) -> tuple[list[list[float]], list[list[float]]]:
    """R and Z of the drawn tube along its cross-section at toroidal angle phi, as Fourier series in theta:
    R = sum_m R[m][0] cos(m t) + R[m][1] sin(m t), and Z the same way. Every m >= 1 term is `thick` times the
    plasma's."""
    ref = ref or REF
    R, Z = [[0.0, 0.0] for _ in range(lay["m"] + 1)], [[0.0, 0.0] for _ in range(lay["m"] + 1)]
    for m, n, a, b in ring_modes(lay, ref):
        c, s, k = math.cos(n * ref["n_field_periods"] * phi), math.sin(n * ref["n_field_periods"] * phi), 1 if m == 0 else lay["thick"]
        R[m][0] += k * a * c
        R[m][1] += k * a * s
        Z[m][1] += k * b * c
        Z[m][0] -= k * b * s
    return R, Z


def _row(phi: float, lay: dict) -> list[list[list[float]]]:
    """The cross-section at phi on screen: Fourier series in theta for u (right), v (up) and depth (towards the
    viewer), after turning the ring by yaw, tilting it by elev and rolling it by roll."""
    R, Z = ring_rz(phi, lay)
    e, r = math.radians(lay["elev"]), math.radians(lay["roll"])
    cp, sp = math.cos(phi + lay["yaw"]), math.sin(phi + lay["yaw"])
    ce, se, cr, sr = math.cos(e), math.sin(e), math.cos(r), math.sin(r)
    axes = ((cr * cp - sr * se * sp, -sr * ce), (sr * cp + cr * se * sp, cr * ce), (-sp * ce, se))
    return [[[ku * R[m][i] + kz * Z[m][i] for i in (0, 1)] for m in range(len(R))] for ku, kz in axes]


def _ev(c: list[list[float]], t: float) -> float:
    return sum(a * math.cos(m * t) + b * math.sin(m * t) for m, (a, b) in enumerate(c))


def _dev(c: list[list[float]], t: float) -> float:
    return sum(m * (b * math.cos(m * t) - a * math.sin(m * t)) for m, (a, b) in enumerate(c))


def ring_geometry(lay: dict) -> list[dict]:
    """`rows` cross-sections round the ring: each with its series, its depth, and the theta intervals where the
    tube's outside faces the viewer (the rest is hidden behind the tube itself)."""
    out, h, n = [], 1e-4, 96
    for i in range(lay["rows"]):
        phi = TAU * i / lay["rows"]
        row, ahead, back = _row(phi, lay), _row(phi + h, lay), _row(phi - h, lay)

        def facing(t: float) -> float:
            du, dv = (_ev(ahead[0], t) - _ev(back[0], t)) / (2 * h), (_ev(ahead[1], t) - _ev(back[1], t)) / (2 * h)
            return dv * _dev(row[0], t) - du * _dev(row[1], t)

        g = [facing(TAU * k / n) for k in range(n)]

        def root(k: int) -> float:
            a, b = TAU * k / n, TAU * (k + 1) / n
            for _ in range(12):
                c = (a + b) / 2
                a, b = (c, b) if (facing(c) > 0) == (g[k] > 0) else (a, c)
            return (a + b) / 2

        ups = [root(k) for k in range(n) if g[k] <= 0 < g[(k + 1) % n]]
        downs = [root(k) for k in range(n) if g[k] > 0 >= g[(k + 1) % n]]
        iv = [(a, a + min((d - a) % TAU for d in downs)) for a in ups] if ups else ([(0.0, TAU)] if g[0] > 0 else [])
        out.append({"c": row, "depth": row[2][0][0], "iv": iv})
    return out


def _clip(iv: list[tuple[float, float]], lo: float) -> list[tuple[float, float]]:
    """The parts of the intervals iv inside the half turn from lo (mod 2 pi)."""
    out = []
    for a, b in iv:
        for k in (-1, 0, 1, 2):
            s, e = max(a, lo + k * TAU), min(b, lo + k * TAU + math.pi)
            if e - s > 1e-9:
                out.append((s, e))
    return sorted(out)


def halves(phase: float) -> float:
    """Where the Dalpha half of theta starts at `phase`; the Hgamma half starts pi later."""
    return (TAU * phase) % TAU


def ring_regions(geo: list[dict], phase: float) -> list[list[list[tuple[float, float]]]]:
    """Polygons in (u, v) for the far half of the ring in each colour, then the near half in each colour, drawn
    in that order. Each polygon follows the edges of one band of facing tube from row to row. The halves overlap
    by a row so no seam shows where they meet."""
    n = len(geo)
    far = set(sorted(range(n), key=lambda i: geo[i]["depth"])[: n // 2])
    layers = []
    for f in (True, False):
        s = next(i for i in range(n) if (i in far) == f and ((i - 1) % n in far) != f)
        size = len(far) if f else n - len(far)
        layers.append([(s + j) % n for j in range(-1, size + 1)])
    out = []
    for idx in layers:
        for c in (0, 1):
            lo = (halves(phase) + c * math.pi) % TAU
            done, runs = [], []
            for i in idx:
                pieces, used, nxt = _clip(geo[i]["iv"], lo), set(), []
                for run in runs:
                    la, lb = run[-1][1], run[-1][2]
                    hits = []
                    for j, (a, b) in enumerate(pieces):
                        k = round((la + lb - a - b) / 2 / TAU)
                        if min(lb, b + k * TAU) - max(la, a + k * TAU) > -0.05:
                            hits.append((j, k))
                    if len(hits) == 1 and hits[0][0] not in used:
                        j, k = hits[0]
                        used.add(j)
                        run.append((i, pieces[j][0] + k * TAU, pieces[j][1] + k * TAU))
                        nxt.append(run)
                    else:
                        done.append(run)
                nxt += [[(i, a, b)] for j, (a, b) in enumerate(pieces) if j not in used]
                runs = nxt
            polys = []
            for run in done + runs:
                # A band that opens, closes, splits or merges between two rows tapers to a point on the next row.
                if run[0][0] != idx[0]:
                    run.insert(0, ((run[0][0] - 1) % n, (run[0][1] + run[0][2]) / 2, (run[0][1] + run[0][2]) / 2))
                if run[-1][0] != idx[-1]:
                    run.append(((run[-1][0] + 1) % n, (run[-1][1] + run[-1][2]) / 2, (run[-1][1] + run[-1][2]) / 2))
                polys.append(_band(geo, run))
            out.append(polys)
    return out


def _pt(geo: list[dict], i: int, t: float) -> tuple[float, float]:
    return _ev(geo[i]["c"][0], t), _ev(geo[i]["c"][1], t)


def _band(geo: list[dict], run: list[tuple[int, float, float]]) -> list[tuple[float, float]]:
    """One edge of the band up the rows, across the last row, the other edge back, and across the first row."""
    def across(i: int, a: float, b: float) -> list[tuple[float, float]]:
        k = max(1, math.ceil(abs(b - a) / (TAU / 48)))
        return [_pt(geo, i, a + (b - a) * q / k) for q in range(1, k)]
    (i0, a0, b0), (i1, a1, b1) = run[0], run[-1]
    return ([_pt(geo, i, a) for i, a, _ in run] + across(i1, a1, b1)
            + [_pt(geo, i, b) for i, _, b in run[::-1]] + across(i0, b0, a0))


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


@functools.lru_cache(maxsize=8)
def _geometry(key: tuple) -> list[dict]:
    return ring_geometry(dict(key))


def ring_paths(phase: float = REST, lay: dict = RING_L) -> list[str]:
    """Four paths: the far half in Dalpha and Hgamma, then the near half in Dalpha and Hgamma."""
    geo = _geometry(tuple(sorted(lay.items())))
    out = []
    for polys in ring_regions(geo, phase):
        d = ""
        for poly in polys:
            pts = _simplify([(lay["cx"] + lay["scale"] * u, lay["cy"] - lay["scale"] * v) for u, v in poly], lay["tol"])
            if len(pts) >= 3:
                d += "M" + "L".join(f"{_f(x, lay['nd'])} {_f(y, lay['nd'])}" for x, y in pts) + "Z"
        out.append(d)
    return out


def _f(v: float, nd: int = 2) -> str:
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def _bowl(x0: float, x1: float, top: float, bottom: float, foot: float, k: float) -> str:
    """Profile of a bowl open at the top: vertical at the rim, curving in to a flat foot."""
    w, h = x1 - x0, bottom - top
    fx0, fx1 = x0 + w * (1 - foot) / 2, x1 - w * (1 - foot) / 2
    return (f"M{_f(x0)} {_f(top)}C{_f(x0)} {_f(top + k * h)} {_f(fx0 - (fx0 - x0) * .35)} {_f(bottom)} {_f(fx0)} {_f(bottom)}"
            f"H{_f(fx1)}C{_f(fx1 + (x1 - fx1) * .35)} {_f(bottom)} {_f(x1)} {_f(top + k * h)} {_f(x1)} {_f(top)}Z")


def _annulus(cx: float, cy: float, ro: float, ri: float) -> str:
    return (f"M{_f(cx - ro)} {_f(cy)}a{_f(ro)} {_f(ro)} 0 1 0 {_f(2 * ro)} 0a{_f(ro)} {_f(ro)} 0 1 0 {_f(-2 * ro)} 0Z"
            f"M{_f(cx - ri)} {_f(cy)}a{_f(ri)} {_f(ri)} 0 1 1 {_f(2 * ri)} 0a{_f(ri)} {_f(ri)} 0 1 1 {_f(-2 * ri)} 0Z")


def _pill(x0: float, x1: float, y: float, h: float) -> str:
    r = h / 2
    return f"M{_f(x0 + r)} {_f(y - r)}H{_f(x1 - r)}a{_f(r)} {_f(r)} 0 0 1 0 {_f(h)}H{_f(x0 + r)}a{_f(r)} {_f(r)} 0 0 1 0 {_f(-h)}Z"


def cup_paths(g: dict = CUP_L) -> dict:
    """The bowl, its handle (a ring, drawn only outside the bowl) and the saucer."""
    return {"bowl": _bowl(g["x0"], g["x1"], g["top"], g["bottom"], g["foot"], g["k"]),
            "handle": _annulus(g["hx"], g["hy"], g["ro"], g["ri"]), "saucer": _pill(g["sx0"], g["sx1"], g["sy"], g["sh"])}


def cup(fill: str, g: dict = CUP_L, prefix: str = "ign") -> str:
    """The cup in one fill. Clip ids are prefixed so several cups can share a page."""
    p = cup_paths(g)
    return (f'<g fill="{fill}"><clipPath id="{prefix}-out"><path d="M0 0H64V64H0Z{p["bowl"]}" clip-rule="evenodd"/>'
            f'</clipPath><path d="{p["handle"]}" fill-rule="evenodd" clip-path="url(#{prefix}-out)"/>'
            f'<path d="{p["bowl"]}"/><path d="{p["saucer"]}"/></g>')


def steam(phase: float = REST, fills=None, lay: dict = RING_L) -> str:
    """The smoke ring. Without fills its paths take the theme's colours from CSS classes, in a group the page can
    hide while a moving copy is shown."""
    paths = ring_paths(phase, lay)
    if fills is not None:
        return "".join(f'<path d="{d}" fill="{fills[k % 2]}"/>' for k, d in enumerate(paths))
    return '<g class="ign-ring">' + "".join(f'<path class="ign-p{"ab"[k % 2]}" d="{d}"/>' for k, d in enumerate(paths)) + "</g>"


def mark_body(mode: str = "light", phase: float = REST, prefix: str = "ign", small: bool = False) -> str:
    lay, g = (RING_S, CUP_S) if small else (RING_L, CUP_L)
    return steam(phase, STEAM[mode], lay) + cup(CUP[mode], g, prefix)


def mark(size: int = 64, mode: str = "light") -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'<title>Ignition</title>{mark_body(mode, small=size <= 32)}</svg>')


def mark_animated(mode: str = "light", frames: int = FRAMES // 2) -> str:
    """The moving mark as a standalone file: `frames` poses side by side in one strip, which a CSS animation steps
    through in ROLL_S seconds. Anyone who asks for less motion sees the first pose."""
    lay = {**RING_L, "rows": 128, "tol": 0.08, "nd": 1}
    strip = "".join(f'<g transform="translate({64 * q} 0)">{steam(REST + q / frames, STEAM[mode], lay)}</g>'
                    for q in range(frames))
    css = (f"@keyframes roll{{to{{transform:translateX({-64 * frames}px)}}}}"
           f".roll{{animation:roll {ROLL_S}s steps({frames}) infinite}}"
           "@media (prefers-reduced-motion:reduce){.roll{animation:none}}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
            f'<title>Ignition</title><style>{css}</style><g class="roll">{strip}</g>{cup(CUP[mode])}</svg>')


def mark_small(mode: str = "light") -> str:
    """The small mark (16 to 32 px) without the icon's tile, for grounds you control."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="32" height="32">'
            f'<title>Ignition</title>{mark_body(mode, small=True)}</svg>')


def favicon() -> str:
    """16 to 32 px: the small mark on an ink tile, so it reads on light and dark tab bars alike."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="13" '
            f'fill="{INK}"/>{steam(REST, STEAM["dark"], RING_S)}{cup(D["ink"], CUP_S, "i")}</svg>')


def inline_data() -> dict:
    """What the interface needs to draw the moving ring: the kept modes, both layouts and the timing."""
    keys = ("elev", "roll", "yaw", "thick", "cx", "cy", "scale", "rows", "nd")
    return {"src": REF["source"], "nfp": REF["n_field_periods"], "modes": [list(m) for m in ring_modes(RING_L)],
            "roll": ROLL_S, "rest": REST, "frames": FRAMES,
            "l": {k: RING_L[k] for k in keys}, "s": {k: RING_S[k] for k in keys}}


def inline_defs() -> str:
    """The shapes and data web/index.html draws the nav, footer and Brand page marks from: a small mark
    (32 px and under) drawn still in the page, and a large one, used only on the Brand page, that the script
    draws when it appears."""
    empty = '<g class="ign-ring">' + "".join(f'<path id="ign-l{k}" class="ign-p{"ab"[k % 2]}" d=""/>' for k in range(4)) + "</g>"
    marks = (f'<g id="ign-s">{steam(REST, None, RING_S)}{cup("currentColor", CUP_S, "igns")}</g>'
             f'<g id="ign-l">{empty}{cup("currentColor", CUP_L, "ignl")}</g>')
    data = json.dumps(inline_data(), separators=(",", ":"))
    return f'<defs>{marks}</defs><script type="application/json" id="ign-plasma">{data}</script>'


def write_inline(index: Path) -> None:
    html = index.read_text()
    new, n = re.subn(r'<defs><(?:path|g) id="ign-(?:cup|s)".*?</script>', lambda _: inline_defs(), html, count=1, flags=re.S)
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
h1{{font:800 92px/.94 Archivo,sans-serif;font-stretch:112%;letter-spacing:-.028em;margin:64px 0 26px;max-width:7.6em}}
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
    """The mark for the social cards, whole, saucer included: the cup in a quiet tone, so the ring and the
    headline lead."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'{steam(REST, STEAM["dark"])}{cup(D["rule"], prefix="og")}</svg>')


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
