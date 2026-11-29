"""Generate the Ignition brand assets from one palette (scripts/brand_check.py).

The mark is a cappuccino cup on its saucer, and its steam is a stellarator plasma. The plume is a flux
surface of the median boundary of the S3 entries with three field periods (scripts/brand_plasma.json),
straightened out: each slice across it is the plasma's cross-section at one angle round the machine, seen
side-on. A stellarator's cross-section turns as you go round the machine and a tokamak's does not, so the
plume narrows and widens as it rises, and the line between the surface's two halves winds across it. The
signature element is the emission spectrum of a D-T plasma and its helium ash: four lines at their true
positions between 400 and 700 nm. The four accent colours are named after those lines; their hues are chosen
for contrast on our grounds, not measured from the lines. The plume uses two of them, Dalpha and Hgamma.

    python scripts/make_brand.py                    # favicon, marks, lockups, spectrum, palette files
    python scripts/make_brand.py --og               # also renders web/og.png and the touch icon
    python scripts/make_brand.py --og --boards URL  # also renders web/og/<board>.png from a live server
    python scripts/make_brand.py --plasma RECORDS   # re-derives scripts/brand_plasma.json from the records
"""

from __future__ import annotations

import argparse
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


def _modes(frac: float, ref: dict) -> tuple[list[float], list[float], list[float], list[float]]:
    """The toroidal sums at angle frac * one field period, one per poloidal mode m, so that
    R = sum_m cos(m t) A_m + sin(m t) B_m and Z = sum_m sin(m t) C_m - cos(m t) D_m."""
    rc, zs, nfp = ref["r_cos"], ref["z_sin"], ref["n_field_periods"]
    nn = (len(rc[0]) - 1) // 2
    ph = 2 * math.pi * frac / nfp
    cs = [math.cos((j - nn) * nfp * ph) for j in range(len(rc[0]))]
    sn = [math.sin((j - nn) * nfp * ph) for j in range(len(rc[0]))]
    dot = lambda row, w: sum(v * c for v, c in zip(row, w))  # noqa: E731
    return [dot(r, cs) for r in rc], [dot(r, sn) for r in rc], [dot(z, cs) for z in zs], [dot(z, sn) for z in zs]


def section(frac: float, n: int = 32, rho: float = 1.0, ref: dict | None = None) -> list[tuple[float, float]]:
    """Cross-section at toroidal angle frac * one field period, with z up, relative to the section's centre
    from its m = 0 terms (near the magnetic axis, not on it). rho < 1 draws an inner flux surface by scaling
    each m mode by rho**m, the usual near-axis approximation. The interface draws it the same way."""
    a, b, c, d = _modes(frac, ref or REF)
    out = []
    for i in range(n):
        th = 2 * math.pi * i / n
        r = z = 0.0
        for m in range(len(a)):
            s, cm, sm = rho ** m, math.cos(m * th), math.sin(m * th)
            r += s * (cm * a[m] + sm * b[m])
            z += s * (sm * c[m] - cm * d[m])
        out.append((r - a[0], z + d[0]))
    return out


# ------------------------------------------------------------------ the mark, on a 64-unit grid
# A cappuccino bowl on its saucer, with a ring handle, and one plume of steam rising from it. The plume is a
# flux surface of the plasma above, straightened out: each slice across it is the plasma's cross-section at one
# angle round the machine, seen side-on, so it narrows from the tall bean to the flat teardrop half a field
# period on and widens again. Its two colours are the surface's two poloidal halves (0 to pi and pi to 2 pi);
# the line where they meet sways across the plume as the cross-section turns. The cross-sections travel up the
# plume, one field period every TWIST_S seconds, and the plume sways once in that time. Its bend and taper are
# drawing, not physics: they make it rise and drift like steam.
CUP = {"light": L["ink"], "dark": D["ink"]}
PLUME = {"light": (SPECTRUM["d-alpha"]["light"], SPECTRUM["h-gamma"]["light"]),
         "dark": (SPECTRUM["d-alpha"]["dark"], SPECTRUM["h-gamma"]["dark"])}
# Large (64 px and up) and small (32 px and under: the nav, the footer, the icon). The small one has a thicker
# plume with fewer twists and a heavier saucer, so every part is at least a pixel or two at 16 px.
CUP_L = {"x0": 11, "x1": 45, "top": 43, "bottom": 56, "foot": 0.42, "k": 0.85,
         "hx": 47, "hy": 47.5, "ro": 5, "ri": 2.6, "sx0": 3, "sx1": 61, "sy": 58.6, "sh": 2.8}
CUP_S = {"x0": 8, "x1": 46, "top": 42, "bottom": 55, "foot": 0.46, "k": 0.8,
         "hx": 48.5, "hy": 46.5, "ro": 6, "ri": 3.2, "sx0": 2, "sx1": 62, "sy": 58.5, "sh": 4}
PLUME_L = {"x": 26.5, "y": 46, "height": 43, "size": 8.6, "periods": 2.0, "curl": 64, "bend": 0.36,
           "base": 0.55, "peak": 0.3, "sway": 6, "rows": 44}
PLUME_S = {"x": 27, "y": 45, "height": 39, "size": 11.5, "periods": 1.3, "curl": 46, "bend": 0.42,
           "base": 0.62, "peak": 0.34, "sway": 5, "rows": 28, "nd": 1}
TWIST_S, REST, N_PHI = 6, 0.0, 256


def _silhouette(frac: float, n: int = 64) -> tuple[float, float, float]:
    """The cross-section at frac of a field period, seen side-on with its height across the plume: its two
    edges, and where its two poloidal halves meet on the visible side."""
    pts = section(frac, n)
    uv = [(z, -x) for x, z in pts]
    us = [u for u, _ in uv]
    il, ir = us.index(min(us)), us.index(max(us))

    def walk(step: int) -> list[int]:
        out, i = [il], il
        while i != ir:
            i = (i + step) % n
            out.append(i)
        return out

    front = max((walk(1), walk(-1)), key=lambda idx: sum(uv[i][1] for i in idx) / len(idx))
    half = [i * 2 // n for i in front]
    cut = next((k for k in range(1, len(front)) if half[k] != half[k - 1]), None)
    if cut is None:
        raise SystemExit("make_brand: the plume needs both halves visible in every slice; this plasma does not give that")
    return min(us), max(us), uv[front[cut]][0]




def _lookup(frac: float) -> tuple[float, float, float]:
    f = (frac % 1.0) * N_PHI
    i = int(f)
    w = f - i
    a, b = TABLE[i % N_PHI], TABLE[(i + 1) % N_PHI]
    return tuple(a[j] + w * (b[j] - a[j]) for j in range(3))


def _profile(s: float, p: dict) -> float:
    """Width along the plume: it leaves the cup narrow, swells, and ends in a round tip."""
    if s < p["peak"]:
        return p["base"] + (1 - p["base"]) * s / p["peak"]
    u = (s - p["peak"]) / (1 - p["peak"])
    return math.sqrt(max(0.0, 1 - u * u))


def plume_rows(phase: float, p: dict = PLUME_L) -> list[tuple[tuple[float, float], ...]]:
    """Left edge, the line between the halves, and right edge of each slice, from the cup to the tip, when the
    clock reads `phase` (in twist periods)."""
    k, n = p["size"] / EXTENT, p["rows"]
    x, y, ds, rows = p["x"], p["y"], p["height"] / n, []
    for r in range(n + 1):
        s = r / n
        lo, hi, mid = _lookup(p["periods"] * s - phase)
        bend = max(0.0, (s - p["bend"]) / (1 - p["bend"])) ** 1.4
        a = math.radians(90 - p["curl"] * bend + p["sway"] * s * math.sin(2 * math.pi * (phase - 0.6 * s)))
        nx, ny, w = math.sin(a), math.cos(a), k * _profile(s, p)
        rows.append(tuple((x + nx * w * v, y + ny * w * v) for v in (lo, mid, hi)))
        x, y = x + ds * math.cos(a), y - ds * math.sin(a)
    return rows


def plume_paths(phase: float, p: dict = PLUME_L) -> tuple[str, str]:
    """The whole plume, and the half drawn over it. Both always have the same commands, so they morph. The small
    plume is written to one decimal place (a twentieth of a pixel at 32 px)."""
    rows, nd = plume_rows(phase, p), p.get("nd", 2)
    left, mid, right = ([r[j] for r in rows] for j in range(3))
    return _spline(left + right[::-1], nd), _spline(mid + right[::-1], nd)


def _f(v: float, nd: int = 2) -> str:
    return f"{v:.{nd}f}".rstrip("0").rstrip(".")


def _spline(pts: list[tuple[float, float]], nd: int = 2) -> str:
    """Closed Catmull-Rom spline through the points, as cubic Beziers."""
    f = lambda v: _f(v, nd)  # noqa: E731
    n, d = len(pts), [f"M{f(pts[0][0])} {f(pts[0][1])}"]
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        d.append(f"C{f(p1[0] + (p2[0] - p0[0]) / 6)} {f(p1[1] + (p2[1] - p0[1]) / 6)} "
                 f"{f(p2[0] - (p3[0] - p1[0]) / 6)} {f(p2[1] - (p3[1] - p1[1]) / 6)} {f(p2[0])} {f(p2[1])}")
    return "".join(d) + "Z"


def _extent() -> float:
    """Largest distance of the boundary from the section's centre over a field period, so every slice has the
    same scale."""
    return max(math.hypot(x, z) for k in range(60) for x, z in section(k / 60, 32))


EXTENT = _extent() if REF else 1.0
TABLE = [_silhouette(q / N_PHI) for q in range(N_PHI)] if REF else []


def _bowl(x0: float, x1: float, top: float, bottom: float, foot: float, k: float) -> str:
    """Profile of a bowl open at the top: vertical at the rim, curving in to a flat foot."""
    w, h = x1 - x0, bottom - top
    fx0, fx1 = x0 + w * (1 - foot) / 2, x1 - w * (1 - foot) / 2
    return (f"M{_f(x0)} {_f(top)}C{_f(x0)} {_f(top + k * h)} {_f(fx0 - (fx0 - x0) * .35)} {_f(bottom)} {_f(fx0)} {_f(bottom)}"
            f"H{_f(fx1)}C{_f(fx1 + (x1 - fx1) * .35)} {_f(bottom)} {_f(x1)} {_f(top + k * h)} {_f(x1)} {_f(top)}Z")


def _ring(cx: float, cy: float, ro: float, ri: float) -> str:
    return (f"M{_f(cx - ro)} {_f(cy)}a{_f(ro)} {_f(ro)} 0 1 0 {_f(2 * ro)} 0a{_f(ro)} {_f(ro)} 0 1 0 {_f(-2 * ro)} 0Z"
            f"M{_f(cx - ri)} {_f(cy)}a{_f(ri)} {_f(ri)} 0 1 1 {_f(2 * ri)} 0a{_f(ri)} {_f(ri)} 0 1 1 {_f(-2 * ri)} 0Z")


def _pill(x0: float, x1: float, y: float, h: float) -> str:
    r = h / 2
    return f"M{_f(x0 + r)} {_f(y - r)}H{_f(x1 - r)}a{_f(r)} {_f(r)} 0 0 1 0 {_f(h)}H{_f(x0 + r)}a{_f(r)} {_f(r)} 0 0 1 0 {_f(-h)}Z"


def cup_paths(g: dict = CUP_L) -> dict:
    """The bowl, its handle (a ring, drawn only outside the bowl) and the saucer."""
    return {"bowl": _bowl(g["x0"], g["x1"], g["top"], g["bottom"], g["foot"], g["k"]),
            "handle": _ring(g["hx"], g["hy"], g["ro"], g["ri"]), "saucer": _pill(g["sx0"], g["sx1"], g["sy"], g["sh"])}


def cup(fill: str, g: dict = CUP_L, prefix: str = "ign") -> str:
    """The cup in one fill. Clip ids are prefixed so several cups can share a page."""
    p = cup_paths(g)
    return (f'<g fill="{fill}"><clipPath id="{prefix}-out"><path d="M0 0H64V64H0Z{p["bowl"]}" clip-rule="evenodd"/>'
            f'</clipPath><path d="{p["handle"]}" fill-rule="evenodd" clip-path="url(#{prefix}-out)"/>'
            f'<path d="{p["bowl"]}"/><path d="{p["saucer"]}"/></g>')


def plume(phase: float = REST, fills=None, prefix: str = "ign", p: dict = PLUME_L, g: dict = CUP_L,
          ids: str = "", empty: bool = False) -> str:
    """The plume, cut off at the rim; with ids, its paths carry ids (for the script) and CSS colour classes.
    `empty` leaves the paths for the script to draw."""
    a, b = ("", "") if empty else plume_paths(phase, p)
    if fills is None:
        pa, pb = f'id="{ids}a" class="ign-pa"', f'id="{ids}b" class="ign-pb"'
    else:
        pa, pb = f'fill="{fills[0]}"', f'fill="{fills[1]}"'
    return (f'<clipPath id="{prefix}-rim"><path d="M0 0H64V{_f(g["top"])}H0Z"/></clipPath>'
            f'<g clip-path="url(#{prefix}-rim)"><path {pa} d="{a}"/><path {pb} d="{b}"/></g>')


def mark_body(mode: str = "light", phase: float = REST, prefix: str = "ign", small: bool = False) -> str:
    p, g = (PLUME_S, CUP_S) if small else (PLUME_L, CUP_L)
    return plume(phase, PLUME[mode], prefix, p, g) + cup(CUP[mode], g, prefix)


def mark(size: int = 64, mode: str = "light") -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'<title>Ignition</title>{mark_body(mode, small=size <= 32)}</svg>')


def mark_animated(mode: str = "light", frames: int = 16) -> str:
    """The moving mark as a standalone file: the two paths morph through `frames` keyframes over one twist
    period. Browsers that animate the d property (Chrome, Firefox) play it; others, and anyone who asks for
    less motion, see the still mark."""
    p = dict(PLUME_L, rows=22, nd=1)
    keys = [[], []]
    for q in range(frames + 1):
        for j, d in enumerate(plume_paths(REST + q / frames, p)):
            keys[j].append(f'{100 * q / frames:.4g}%{{d:path("{d}")}}')
    css = ("".join(f"@keyframes p{j}{{{''.join(keys[j])}}}" for j in range(2))
           + "".join(f".p{j}{{animation:p{j} {TWIST_S}s linear infinite}}" for j in range(2))
           + "@media (prefers-reduced-motion:reduce){.p0,.p1{animation:none}}")
    a, b = plume_paths(REST, p)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
            f'<title>Ignition</title><style>{css}</style>'
            f'<clipPath id="s"><path d="M0 0H64V{_f(CUP_L["top"])}H0Z"/></clipPath><g clip-path="url(#s)">'
            f'<path class="p0" d="{a}" fill="{PLUME[mode][0]}"/><path class="p1" d="{b}" fill="{PLUME[mode][1]}"/></g>'
            f'{cup(CUP[mode])}</svg>')


def favicon() -> str:
    """16 to 32 px: the small mark on an ink tile, so it reads on light and dark tab bars alike."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="13" '
            f'fill="{INK}"/>{plume(REST, PLUME["dark"], "i", PLUME_S, CUP_S)}{cup(D["ink"], CUP_S, "i")}</svg>')


def inline_data() -> dict:
    """What the interface needs to draw the moving plume: the same plasma, both layouts and the timing."""
    lay = lambda p: {**{k: v for k, v in p.items() if k != "size"}, "k": round(p["size"] / EXTENT, 6)}  # noqa: E731
    return {"src": REF["source"], "rc": REF["r_cos"], "zs": REF["z_sin"], "nfp": REF["n_field_periods"],
            "nphi": N_PHI, "twist": TWIST_S, "rest": REST, "l": lay(PLUME_L), "s": lay(PLUME_S)}


def inline_defs() -> str:
    """The shapes and data web/index.html draws the nav, footer and Brand page marks from: a small mark
    (32 px and under) drawn still in the page, and a large one, used only on the Brand page, that the script
    draws when it appears."""
    marks = "".join(f'<g id="ign-{v}">{plume(REST, None, "ign" + v, p, g, ids="ign-" + v, empty=v == "l")}'
                    f'{cup("currentColor", g, "ign" + v)}</g>' for v, p, g in (("s", PLUME_S, CUP_S), ("l", PLUME_L, CUP_L)))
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
        {"spectrum": SPECTRUM, "neutral": NEUTRAL, "plasma": PLASMA, "mark": {"cup": CUP, "plume": PLUME}}, indent=1,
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
.big{{position:absolute;right:-30px;top:6px}}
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


def big_mark(size: int = 520) -> str:
    """The mark for the social cards: the cup in a quiet tone, so the plume and the headline lead."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'{plume(REST, PLUME["dark"], "og")}{cup(D["rule"], prefix="og")}</svg>')


def og_home() -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{FONTS}<style>{CARD_CSS}</style></head><body>'
            f'<div class="c"><div class="dom">{mark(50, "dark")}<b>ignition<span>.cafe</span></b></div>'
            f'<h1>Point your agent at a star.</h1>'
            f'<p>Open leaderboards for fusion energy research. A pinned verifier re-runs every submission, '
            f'and the records live in a public git repository.</p></div>'
            f'<div class="big">{big_mark()}</div><div class="sp">{spectrum()}</div></body></html>')


def og_board(title: str, value: str, label: str, solver: str, when: str) -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{FONTS}<style>{CARD_CSS}'
            f'.big{{right:-40px;top:40px}}</style></head><body>'
            f'<div class="c"><div class="dom">{mark(50, "dark")}<b>ignition<span>.cafe</span></b></div>'
            f'<h2>{escape(title)}</h2><div class="k">{escape(label)}</div><div class="v">{escape(value)}</div>'
            f'<div class="m">Set by {escape(solver)}, {escape(when)}. <b>Re-run by the pinned verifier.</b></div></div>'
            f'<div class="big">{big_mark(470)}</div><div class="sp">{spectrum()}</div></body></html>')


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
