"""Generate the Ignition brand assets from one palette (scripts/brand_check.py).

The mark is a cup of coffee, cut through its middle, and its steam is plasma. Each wisp is a cross-section
of a stellarator: the median boundary of the S3 entries with three field periods (scripts/brand_plasma.json),
drawn as nested flux surfaces from a cool edge to a hot core in the plasma colormap. A stellarator's
cross-section changes shape as you go round the machine; a tokamak's does not. So each wisp is born in the
coffee as the bean-shaped cut, bends through the banana as it rises, and flattens into the teardrop of the
half-period plane as it fades. The three wisps are a third of a life apart, so the mark always shows the
whole sequence. The signature element is the emission spectrum of a D-T plasma and its helium ash: four
lines at their true positions between 400 and 700 nm. The four accent colours are named after those lines;
their hues are chosen for contrast on our grounds, not measured from the lines.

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
CUP = {"light": L["ink"], "dark": D["ink"]}
# The steam's flux-surface bands from edge to core, from the plasma colormap: cooler on the light ground,
# hotter on the dark one, so the edge band holds contrast on both.
STEAM_BANDS = {"light": (PLASMA[2], PLASMA[4], PLASMA[5]), "dark": (PLASMA[3], PLASMA[5], PLASMA[6])}
ICON_BANDS = (PLASMA[4], PLASMA[5], PLASMA[6])  # one step hotter, so the edge holds 3:1 on the icon's ink tile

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
# Cup: a cappuccino bowl drawn as a cutaway, so its wall, a thin gap and the coffee show, with a ring handle.
BOWL = {"x0": 9, "x1": 47, "top": 39, "bottom": 59, "foot": 0.5, "k": 0.55, "wall": 2.6, "gap": 1.1, "level": 42,
        "hx": 49.5, "hy": 47.5, "ro": 6, "ri": 3}
# Steam: three wisps in columns over the cup. Each lives LIFE_S seconds: it is born under the coffee's
# surface as the bean-shaped cut (phi = 0), rises from RISE[0] to RISE[1] while drifting DRIFT sideways,
# bends through the banana into the half-period teardrop, and fades over the last 1 - FADE of its life.
# The columns are a third of a life apart, so every moment shows the whole sequence. REST is the moment
# the still mark shows.
COLS, OFFSETS = (16, 27.5, 39), (0.33, 0.65, 0.0)
RISE, DRIFT, SIZE, FADE, LIFE_S, REST = (48.0, 10.5), -3.0, 11.0, 0.82, 7, 0.15
RHOS = (1.0, 0.62, 0.3)
# The 16 to 32 px icon: a solid bowl and bigger steam, still at REST, so the wisps survive the pixel grid.
ICON_BOWL = {"x0": 5, "x1": 51, "top": 36, "bottom": 60, "foot": 0.5, "k": 0.55, "hx": 52, "hy": 46, "ro": 6.5, "ri": 3.4}
ICON_COLS, ICON_OFFSETS, ICON_RISE, ICON_SIZE = (18, 31, 44), (0.42, 0.72, 0.18), (42.0, 8.0), 10.5


def _f(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _spline(pts: list[tuple[float, float]]) -> str:
    """Closed Catmull-Rom spline through the points, as cubic Beziers."""
    n, d = len(pts), [f"M{_f(pts[0][0])} {_f(pts[0][1])}"]
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        d.append(f"C{_f(p1[0] + (p2[0] - p0[0]) / 6)} {_f(p1[1] + (p2[1] - p0[1]) / 6)} "
                 f"{_f(p2[0] - (p3[0] - p1[0]) / 6)} {_f(p2[1] - (p3[1] - p1[1]) / 6)} {_f(p2[0])} {_f(p2[1])}")
    return "".join(d) + "Z"


def _extent() -> float:
    """Largest distance of the boundary from the section's centre over a field period, so every wisp at
    every age has the same scale."""
    return max(math.hypot(x, z) for k in range(60) for x, z in section(k / 60, 32))


EXTENT = _extent() if REF else 1.0


def wisp_state(i: int, phase: float, cols=COLS, offsets=OFFSETS, rise=RISE) -> tuple[float, float, float, float]:
    """Toroidal angle (in field periods), position and opacity of wisp i when the clock reads `phase` lives."""
    a = (phase + offsets[i]) % 1.0
    opacity = 1.0 if a < FADE else max(0.0, (1 - a) / (1 - FADE))
    return 0.5 * a, cols[i] + DRIFT * a, rise[0] + (rise[1] - rise[0]) * a, opacity


def band_path(frac: float, rho: float, size: float = SIZE, n: int = 32) -> str:
    """One flux surface of a wisp, centred on (0, 0)."""
    k = size / EXTENT
    return _spline([(k * x, -k * z) for x, z in section(frac, n, rho)])


def wisp(i: int, phase: float, fills=None, n: int = 32, ids: bool = False, **layout) -> str:
    """A wisp as a group of nested bands; with ids, the bands carry classes for CSS colours."""
    size = layout.pop("size", SIZE)
    frac, x, y, op = wisp_state(i, phase, **layout)
    bands = "".join(f'<path class="ign-b{j}" d="{band_path(frac, rho, size, n)}"/>' if fills is None else
                    f'<path d="{band_path(frac, rho, size, n)}" fill="{fills[j]}"/>' for j, rho in enumerate(RHOS))
    gid = f' id="ign-w{i}"' if ids else ""
    return f'<g{gid} transform="translate({_f(x)} {_f(y)})" opacity="{_f(op)}">{bands}</g>'


def _bowl(x0: float, x1: float, top: float, bottom: float, foot: float, k: float) -> str:
    """Profile of a bowl open at the top: vertical at the rim, curving in to a flat foot."""
    w, h = x1 - x0, bottom - top
    fx0, fx1 = x0 + w * (1 - foot) / 2, x1 - w * (1 - foot) / 2
    return (f"M{_f(x0)} {_f(top)}C{_f(x0)} {_f(top + k * h)} {_f(fx0 - (fx0 - x0) * .35)} {_f(bottom)} {_f(fx0)} {_f(bottom)}"
            f"H{_f(fx1)}C{_f(fx1 + (x1 - fx1) * .35)} {_f(bottom)} {_f(x1)} {_f(top + k * h)} {_f(x1)} {_f(top)}Z")


def _ring(cx: float, cy: float, ro: float, ri: float) -> str:
    return (f"M{_f(cx - ro)} {_f(cy)}a{_f(ro)} {_f(ro)} 0 1 0 {_f(2 * ro)} 0a{_f(ro)} {_f(ro)} 0 1 0 {_f(-2 * ro)} 0Z"
            f"M{_f(cx - ri)} {_f(cy)}a{_f(ri)} {_f(ri)} 0 1 1 {_f(2 * ri)} 0a{_f(ri)} {_f(ri)} 0 1 1 {_f(-2 * ri)} 0Z")


def cup_paths(g: dict = BOWL) -> dict:
    """The cup's parts: outer profile, wall (outer minus inner, even-odd), coffee (drawn below `level`),
    and handle (a ring, drawn only outside the outer profile)."""
    x0, x1, top, bottom, foot, k = g["x0"], g["x1"], g["top"], g["bottom"], g["foot"], g["k"]
    out = {"outer": _bowl(x0, x1, top, bottom, foot, k), "handle": _ring(g["hx"], g["hy"], g["ro"], g["ri"])}
    if "wall" in g:
        w, gap = g["wall"], g["gap"]
        out["wall"] = out["outer"] + _bowl(x0 + w, x1 - w, top, bottom - w, foot * 0.9, k)
        out["coffee"] = _bowl(x0 + w + gap, x1 - w - gap, top, bottom - w - gap, foot * 0.82, k)
    return out


def cup(fill: str, g: dict = BOWL, prefix: str = "ign") -> str:
    """The cup in one fill. Clip ids are prefixed so several cups can share a page."""
    p = cup_paths(g)
    clips = (f'<clipPath id="{prefix}-out"><path d="M0 0H64V64H0Z{p["outer"]}" clip-rule="evenodd"/></clipPath>')
    handle = f'<path d="{p["handle"]}" fill-rule="evenodd" clip-path="url(#{prefix}-out)"/>'
    if "wall" not in g:
        return f'<g fill="{fill}">{clips}{handle}<path d="{p["outer"]}"/></g>'
    lv = g["level"]
    clips += f'<clipPath id="{prefix}-level"><path d="M0 {_f(lv)}H64V64H0Z"/></clipPath>'
    return (f'<g fill="{fill}">{clips}{handle}<path d="{p["wall"]}" fill-rule="evenodd"/>'
            f'<path d="{p["coffee"]}" clip-path="url(#{prefix}-level)"/></g>')


def steam(phase: float, fills=None, prefix: str = "ign", clip_y: float = BOWL["level"], n: int = 32, **layout) -> str:
    """The three wisps, cut off below the coffee's surface (or below the rim, for a solid cup)."""
    clip = f'<clipPath id="{prefix}-steam"><path d="M0 0H64V{_f(clip_y)}H0Z"/></clipPath>'
    wisps = "".join(wisp(i, phase, fills, n, **layout) for i in range(3))
    return f'{clip}<g clip-path="url(#{prefix}-steam)">{wisps}</g>'


def mark_body(mode: str = "light", phase: float = REST, prefix: str = "ign") -> str:
    return steam(phase, STEAM_BANDS[mode], prefix) + cup(CUP[mode], prefix=prefix)


def mark(size: int = 64, mode: str = "light") -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'<title>Ignition</title>{mark_body(mode)}</svg>')


def mark_animated(mode: str = "light", frames: int = 12, points: int = 24) -> str:
    """The moving mark as a standalone file. All three wisps share one set of keyframes, a third of a life
    apart. Browsers that animate the d property (Chrome, Firefox) play it; others, and anyone who asks
    for less motion, see the rest pose."""
    keys = []
    for j, rho in enumerate(RHOS):
        steps = "".join(f'{100 * q / frames:.4g}%{{d:path("{band_path(0.5 * q / frames, rho, SIZE, points)}")}}'
                        for q in range(frames + 1))
        keys.append(f"@keyframes b{j}{{{steps}}}")
    life = "".join(f'{100 * q / frames:.4g}%{{transform:translate({_f(DRIFT * q / frames)}px,'
                   f'{_f(RISE[0] + (RISE[1] - RISE[0]) * q / frames)}px);'
                   f'opacity:{_f(1.0 if q / frames < FADE else (1 - q / frames) / (1 - FADE))}}}' for q in range(frames + 1))
    keys.append(f"@keyframes life{{{life}}}")
    run = f"{LIFE_S}s linear infinite"
    css = ("".join(keys) + f".w{{animation:life {run}}}"
           + "".join(f".b{j}{{animation:b{j} {run}}}" for j in range(3))
           + "".join(f".c{i} .w,.c{i} .w path{{animation-delay:{_f(-((OFFSETS[i] + REST) % 1) * LIFE_S)}s}}" for i in range(3))
           + "@media (prefers-reduced-motion:reduce){.w,.w path{animation:none}}")
    wisps = ""
    for i in range(3):
        frac, x, y, op = wisp_state(i, REST)
        bands = "".join(f'<path class="b{j}" d="{band_path(frac, rho, SIZE, points)}" fill="{STEAM_BANDS[mode][j]}"/>'
                        for j, rho in enumerate(RHOS))
        wisps += (f'<g class="c{i}" transform="translate({_f(COLS[i])} 0)"><g class="w" '
                  f'style="transform:translate({_f(x - COLS[i])}px,{_f(y)}px);opacity:{_f(op)}">{bands}</g></g>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
            f'<title>Ignition</title><style>{css}</style>'
            f'<clipPath id="s"><path d="M0 0H64V{_f(BOWL["level"])}H0Z"/></clipPath>'
            f'<g clip-path="url(#s)">{wisps}</g>{cup(CUP[mode])}</svg>')


def favicon() -> str:
    """16 to 32 px: the mark on an ink tile, so it reads on light and dark tab bars alike."""
    layout = {"cols": ICON_COLS, "offsets": ICON_OFFSETS, "rise": ICON_RISE, "size": ICON_SIZE}
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="13" '
            f'fill="{INK}"/>{steam(0.0, ICON_BANDS, "i", ICON_BOWL["top"], **layout)}'
            f'{cup(D["ink"], ICON_BOWL, "i")}</svg>')


def inline_data() -> dict:
    """What the interface needs to draw the moving steam: the same plasma, layout and timing."""
    return {"src": REF["source"], "rc": REF["r_cos"], "zs": REF["z_sin"],
            "nfp": REF["n_field_periods"], "k": round(SIZE / EXTENT, 6), "rhos": RHOS, "cols": COLS,
            "offs": OFFSETS, "rise": RISE, "drift": DRIFT, "fade": FADE, "life": LIFE_S, "rest": REST}


def inline_defs() -> str:
    """The shapes and data web/index.html draws the nav, footer and Brand page marks from."""
    wisps = "".join(wisp(i, REST, None, ids=True) for i in range(3))
    data = json.dumps(inline_data(), separators=(",", ":"))
    return (f'<defs><g id="ign-cup">{cup("currentColor", prefix="ign")}</g>'
            f'<g id="ign-steam"><clipPath id="ign-steamclip"><path d="M0 0H64V{_f(BOWL["level"])}H0Z"/></clipPath>'
            f'<g clip-path="url(#ign-steamclip)">{wisps}</g></g></defs>'
            f'<script type="application/json" id="ign-plasma">{data}</script>')


def write_inline(index: Path) -> None:
    html = index.read_text()
    new, n = re.subn(r'<defs><(?:path|g) id="ign-cup".*?</script>', lambda _: inline_defs(), html, count=1, flags=re.S)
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
        {"spectrum": SPECTRUM, "neutral": NEUTRAL, "plasma": PLASMA, "mark": {"cup": CUP, "steam_bands": STEAM_BANDS}}, indent=1,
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
    """The mark for the social cards: the cup in a quiet tone, so the steam and the headline lead."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'{steam(REST, STEAM_BANDS["dark"], "og", n=48)}{cup(D["rule"], prefix="og")}</svg>')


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
