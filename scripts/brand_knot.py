"""Draw the knot mark: a trefoil, the knot a closed field line makes on a torus when it goes twice round the
machine and three times round the plasma (rotational transform 3/2), and the bead, a particle riding it.

Round 8 kept three drawings of the knot (k1 to k3); round 9 three colour schemes (j1 to j3, drawn by commit
f700617). Round 10 refines j1, an ink knot with a Dalpha bead, as m1 (a dot on the ribbon) and m2 (a ring):
    - the trefoil's lobes are drawn a little smaller (VARIANTS["m"], lobe 2.4 instead of 2), which moves the three
      crossings apart, so the small drawings can take a thicker ribbon with wider breaks;
    - each size has its own drawing (DRAWINGS), with a sub-pixel shift found by --hint so that, rendered at its
      size and thresholded at half coverage, the upper strand is unbroken and the lower one shows a break of at
      least 2 device pixels on each side;
    - the bead sits centred on the ribbon, as wide as the ribbon or a little wider, inside a casing of the ground
      colour, at the point farthest from every crossing, break and lobe tip.

    python scripts/brand_knot.py                     # scripts/brand_knot.json for the site (m1)
    python scripts/brand_knot.py --cold DIR          # the cold-test PNGs, m1-32-white.png ...
    python scripts/brand_knot.py --sheet PNG         # the contact sheet with tab strips at 1x and 2x
    python scripts/brand_knot.py --hint s32          # search margins and shifts for one drawing

Design time only, like scripts/brand_concepts.py: it needs shapely, and rsvg-convert and Chrome for the checks
and the tab strips. scripts/make_brand.py reads the JSON and needs nothing beyond the standard library.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point, Polygon

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import brand_concepts as bc  # noqa: E402
from brand_check import MARK, NEUTRAL  # noqa: E402

OUT_JSON = ROOT / "scripts" / "brand_knot.json"
CONCEPTS = ROOT / "web" / "brand" / "concepts"
BOX = 64.0
SAMPLES = 1800

VARIANTS = {
    "k1": {"curve": "diagram", "elev": 90, "spin": 0.0, "roll": 0.0, "turn": 90},
    "k2": {"curve": "diagram", "elev": 72, "spin": 0.35, "roll": -0.25, "turn": 30},
    "k3": {"curve": "torus", "minor": 0.45, "elev": 90, "spin": 0.0, "roll": 0.0, "turn": 0},
    "m": {"curve": "diagram", "elev": 90, "spin": 0.0, "roll": 0.0, "turn": 90, "lobe": 2.4},
}
SITE_VARIANT = "m"
# Round 8's sizes, kept for the k variants.
LARGE = {"width": 7.4, "gap": 2.4, "margin": 3.0}
SMALL = {"width": 9.2, "gap": 3.6, "margin": 2.0}
# One drawing per size. Width, gap and margin are in units of the 64 box; shift is in device pixels at the
# drawing's own size. s16 sits on the icon's tile, so its margin is the tile's padding.
DRAWINGS = {
    "large": {"px": 64, "width": 8.0, "gap": 3.6, "margin": 2.0, "shift": (0.0, -0.5)},
    "s32": {"px": 32, "width": 9.6, "gap": 6.0, "margin": 2.0, "shift": (-0.25, 0.0)},
    "s24": {"px": 24, "width": 10.0, "gap": 6.4, "margin": 2.0, "shift": (0.0, -0.25)},
    "s16": {"px": 16, "width": 8.4, "gap": 5.6, "margin": 3.0, "shift": (0.0, -0.5)},
}
# The bead, in fractions of the ribbon's width: a dot (m1) or a ring the ribbon runs through (m2), each inside a
# thin casing of the ground colour. A casing of 0.2 cut the ribbon so deeply on each side that the ribbon seemed
# to end at the bead.
BEADS = {"m1": {"form": "dot", "size": 1.2, "casing": 0.1},
         "m2": {"form": "ring", "size": 1.35, "hole": 0.5, "casing": 0.1}}
SITE_BEAD = "m1"
TILE = NEUTRAL["light"]["ink"]
CLOSE = 1.4  # inner corners of the ribbon sharper than this radius are rounded
SOFTEN = 0.6  # and the corners where the ribbon is cut, to this radius


def curve(v: dict, n: int = 6000) -> tuple[np.ndarray, np.ndarray]:
    """The knot's centreline in 3D, turned to the view: screen points (y down) and depth (larger is nearer)."""
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    if v["curve"] == "diagram":
        a = v.get("lobe", 2.0)  # 2 is the usual trefoil; larger moves the crossings apart
        x, y, z = np.sin(t) + a * np.sin(2 * t), np.cos(t) - a * np.cos(2 * t), -1.2 * np.sin(3 * t)
    else:
        r = 1 + v["minor"] * np.cos(3 * t)  # twice round the axis, three times round the tube
        x, y, z = r * np.cos(2 * t), r * np.sin(2 * t), v["minor"] * np.sin(3 * t)
    c, s = math.cos(v["spin"]), math.sin(v["spin"])
    x, y = c * x - s * y, s * x + c * y
    e = math.radians(v["elev"])
    y, depth = y * math.sin(e) - z * math.cos(e), y * math.cos(e) + z * math.sin(e)
    a = v["roll"] + math.radians(v["turn"])
    c, s = math.cos(a), math.sin(a)
    x, y = c * x - s * y, s * x + c * y
    return np.c_[x, -y], depth


def resample(p: np.ndarray, d: np.ndarray, n: int = SAMPLES) -> tuple[np.ndarray, np.ndarray, float]:
    q = np.vstack([p, p[:1]])
    dd = np.r_[d, d[:1]]
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]
    u = np.linspace(0, s[-1], n, endpoint=False)
    return np.c_[np.interp(u, s, q[:, 0]), np.interp(u, s, q[:, 1])], np.interp(u, s, dd), s[-1]


def drawing(v: dict, size: dict) -> dict:
    """The ribbon, scaled so that it fills the box less the margin, with its breaks and the bead's path."""
    p, d = curve(v)
    span = np.ptp(p, axis=0)
    k = (BOX - 2 * size["margin"] - size["width"]) / span.max()
    shift = np.array(size.get("shift", (0.0, 0.0))) * BOX / size.get("px", BOX)  # device px at its own size
    p = (p - (p.min(0) + p.max(0)) / 2) * k + BOX / 2 + shift
    p, d, length = resample(p, d)
    n, ds, w, gap = len(p), length / SAMPLES, size["width"], size["gap"]
    ribbon = LineString(np.vstack([p, p[:1]])).buffer(w / 2, quad_segs=32)
    ribbon = ribbon.buffer(CLOSE, quad_segs=16).buffer(-CLOSE, quad_segs=16)  # round off tight inner bends
    shape, crossings = ribbon, []
    for i, j, at in bc.crossings(p):
        top, low = (i, j) if d[i] > d[j] else (j, i)
        ti, tl = p[(top + 1) % n] - p[top - 1], p[(low + 1) % n] - p[low - 1]
        sine = abs(ti[0] * tl[1] - ti[1] * tl[0]) / (np.hypot(*ti) * np.hypot(*tl))
        reach = int(math.ceil(((w / 2 + gap) / max(sine, 0.35) + w / 2) / ds))
        piece = LineString(p[np.arange(top - reach, top + reach + 1) % n])
        over = ribbon.intersection(piece.buffer(w / 2 + 0.01, cap_style="flat", quad_segs=32))
        shape = shape.difference(piece.buffer(w / 2 + gap, cap_style="flat", quad_segs=32)).union(over)
        span_u = int(math.ceil(((w / 2 + gap) / max(sine, 0.35) + w) / ds))
        cut = LineString(p[np.arange(low - span_u, low + span_u + 1) % n]).intersection(
            piece.buffer(w / 2 + gap - 0.05, cap_style="flat").difference(piece.buffer(w / 2 + 0.05, cap_style="flat")))
        gaps = [list(map(float, np.ravel(g.coords))) for g in getattr(cut, "geoms", [cut]) if g.length > 0]
        crossings.append({"over": top / n, "under": low / n, "at": [round(float(at[0]), 2), round(float(at[1]), 2)],
                          "angle": round(math.degrees(math.asin(min(1.0, sine))), 1),
                          "gaps": gaps})
    shape = shape.buffer(0.1, quad_segs=16).buffer(-0.1, quad_segs=16)  # heal hairline seams at the pieces' ends
    shape = shape.buffer(-SOFTEN, quad_segs=16).buffer(SOFTEN, quad_segs=16)  # soften the cut corners
    # The bead rests where it is farthest from every crossing, break end and lobe tip, so it reads as a particle
    # riding the line and not as an eye beside a break or a strand's end. Inside the figure the strands between
    # crossings are too short for that at 32 px, so this is on a lobe's outer arc, between its tip and a crossing.
    centre = np.array([BOX / 2, BOX / 2])
    rr = np.hypot(*(p - centre).T)
    tips = [p[i] for i in range(n) if rr[i] >= rr[i - 1] and rr[i] >= rr[(i + 1) % n] and rr[i] > 0.6 * rr.max()]
    marks = np.array([c["at"] for c in crossings] + [g[k:k + 2] for c in crossings for g in c["gaps"]
                                                       for k in (0, len(g) - 2)] + [list(t) for t in tips])
    clearance = np.array([np.hypot(*(marks - q).T).min() for q in p])
    best = clearance.max()
    rest = int(np.argmax(clearance))
    return {"shape": shape, "centre": p, "depth": d, "length": length,
            "crossings": crossings, "width": w, "gap": gap,
            "rest": [round(float(p[rest, 0]), 2), round(float(p[rest, 1]), 2)], "rest_frac": rest / n,
            "rest_clearance": round(float(best), 2)}


def bead(dr: dict, kind: str = SITE_BEAD) -> dict:
    """The bead at rest: the casing to cut from the ribbon, the Dalpha shape, and their sizes."""
    b, w = BEADS[kind], dr["width"]
    r, c = b["size"] * w / 2, b["casing"] * w
    centre = Point(dr["rest"])
    if b["form"] == "dot":
        cut, shape = centre.buffer(r + c, quad_segs=32), centre.buffer(r, quad_segs=32)
    else:
        hole = b["hole"] * r
        cut = centre.buffer(r + c, quad_segs=32).difference(centre.buffer(hole, quad_segs=32))
        shape = centre.buffer(r, quad_segs=32).difference(centre.buffer(hole, quad_segs=32))
    return {"cut": cut, "shape": shape, "diameter": round(2 * r, 2), "casing": round(c, 2)}


def still(dr: dict, kind: str = SITE_BEAD) -> tuple:
    """The knot with the bead's casing cut out, and the bead: the still mark on any ground."""
    b = bead(dr, kind)
    return dr["shape"].difference(b["cut"]).buffer(0), b["shape"]


def gap_lengths(dr: dict, px: int) -> list[tuple[bool, list[float]]]:
    """The crossing check: render at px pixels and threshold at half coverage. For each crossing, whether the upper
    strand's centreline stays on ink through it, and how long (device px) the lower strand's centreline runs on
    ground on each side of it."""
    import io
    import subprocess

    from PIL import Image

    svg_text = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><path fill="#000" '
                f'd="{bc.path_d(dr["shape"])}"/></svg>')
    png = subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px)], input=svg_text.encode(),
                         capture_output=True, check=True).stdout
    ink = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))[:, :, 3] >= 128
    p, n, s = dr["centre"], len(dr["centre"]), px / BOX
    ds = dr["length"] / n
    reach = int((dr["width"] / 2 + dr["gap"] + 3) / ds) + 1

    def walk(frac: float) -> list[bool]:
        i = int(round(frac * n))
        return [bool(ink[min(px - 1, int(p[(i + k) % n][1] * s)), min(px - 1, int(p[(i + k) % n][0] * s))])
                for k in range(-reach, reach + 1)]
    out = []
    for c in dr["crossings"]:
        over, under, lens = walk(c["over"]), walk(c["under"]), []
        for step in (-1, 1):
            k, run = reach, 0
            while 0 <= k < len(under) and under[k]:
                k += step
            while 0 <= k < len(under) and not under[k]:
                run, k = run + 1, k + step
            lens.append(round(run * ds * s, 2))
        out.append((all(over), lens))
    return out


def lobes(dr: dict) -> list[float]:
    """Screen directions (degrees, 0 = right, 90 = up) of the lobes' tips: the farthest points from the centre."""
    c = dr["centre"] - BOX / 2
    r = np.hypot(*c.T)
    tips = [i for i in range(len(r)) if r[i] >= r[i - 1] and r[i] >= r[(i + 1) % len(r)] and r[i] > 0.6 * r.max()]
    return sorted(round(math.degrees(math.atan2(-c[i, 1], c[i, 0])) % 360, 1) for i in tips)


def path_d(g, tol: float, nd: int) -> str:
    """Compact path data: simplified to tol, rounded to nd decimals, relative after each ring's first point.
    Rounding is done on the absolute points, so errors do not add up along a ring."""
    g = g.simplify(tol, preserve_topology=True)
    q = 10 ** nd
    out = []
    for poly in [g] if isinstance(g, Polygon) else list(g.geoms):
        for ring in (poly.exterior, *poly.interiors):
            c = np.round(np.asarray(ring.coords)[:-1] * q).astype(int)
            steps = " ".join(f"{dx / q:g} {dy / q:g}" for dx, dy in np.diff(c, axis=0)).replace(" -", "-")
            out.append(f"M{c[0, 0] / q:g} {c[0, 1] / q:g}l{steps}z")
    return "".join(out)


PRECISION = {"large": (0.03, 2), "s32": (0.1, 1), "s16": (0.1, 1)}
# The bead's positions per lap. It holds each one, so the page changes 12 (small) or 24 (large) times a second:
# a step of about 1 px at 32 px and 3 px on the Brand page's large tiles.
STEPS = {"large": 192, "s32": 96}


def svg(dr: dict, theme: str, title: str = "Ignition", kind: str | None = None) -> str:
    """The knot alone (round 8: Dalpha), or in ink with its bead at rest (kind m1 or m2)."""
    if kind is None:
        return bc.svg([(dr["shape"], "accent")], theme, title)
    knot, b = still(dr, kind)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64" role="img">'
            f'<title>{title}</title><path fill="{MARK["knot"][theme]}" fill-rule="evenodd" d="{bc.path_d(knot)}"/>'
            f'<path fill="{MARK["bead"][theme]}" fill-rule="evenodd" d="{bc.path_d(b)}"/></svg>\n')


def icon(kind: str) -> str:
    """The 16 to 32 px icon: the s16 drawing, light on an ink tile, with its bead."""
    dr = drawing(VARIANTS[SITE_VARIANT], DRAWINGS["s16"])
    knot, b = still(dr, kind)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="13" '
            f'fill="{TILE}"/><path fill="{MARK["knot"]["dark"]}" fill-rule="evenodd" d="{bc.path_d(knot)}"/>'
            f'<path fill="{MARK["bead"]["dark"]}" fill-rule="evenodd" d="{bc.path_d(b)}"/></svg>')


def hint(name: str) -> list:
    """Try margins and sub-pixel shifts for one drawing; the best first: the upper strands unbroken, then the
    longest worst break after thresholding at 1x, then at 2x."""
    import itertools

    size, out = DRAWINGS[name], []
    for margin in (size["margin"] - 0.5, size["margin"], size["margin"] + 0.5):
        for sx, sy in itertools.product((-0.5, -0.25, 0.0, 0.25), repeat=2):
            dr = drawing(VARIANTS[SITE_VARIANT], {**size, "margin": margin, "shift": (sx, sy)})
            one, two = gap_lengths(dr, size["px"]), gap_lengths(dr, 2 * size["px"])
            ok = all(o for o, _ in one) and all(o for o, _ in two)
            out.append((ok, min(min(g) for _, g in one), min(min(g) for _, g in two), margin, sx, sy))
    return sorted(out, key=lambda r: (not r[0], -r[1], -r[2]))


PRECISION = {"large": (0.03, 2), "s32": (0.1, 1), "s16": (0.1, 1)}
# The bead's positions per lap. It holds each one, so the page changes 12 (small) or 24 (large) times a second.
STEPS = {"large": 192, "s32": 96}


def site_json(v: str = SITE_VARIANT, kind: str = SITE_BEAD) -> dict:
    """What the site draws: the large knot (64 px and up), the 32 px one (nav, footer) and the 16 px one (the icon).
    Each has the knot whole (d, for the page, which paints the bead's casing) and with the casing cut out (d_still,
    for files on any ground), the bead at rest and the checks; the two that move also have the bead's path and
    the clips that show it riding over or passing under."""
    out = {"variant": v, "bead_form": BEADS[kind]["form"],
           "about": "trefoil; a field line closing after 2 turns round the machine and 3 round the plasma",
           "box": BOX, "lap_s": 8}
    for name in ("large", "s32", "s16"):
        dr = drawing(VARIANTS[v], DRAWINGS[name])
        b = bead(dr, kind)
        knot_still, _ = still(dr, kind)
        k = {"d": path_d(dr["shape"], *PRECISION[name]), "d_still": path_d(knot_still, *PRECISION[name]),
             "width": dr["width"], "gap": dr["gap"], "bead": b["diameter"], "casing": b["casing"],
             "rest": dr["rest"], "rest_clearance": dr["rest_clearance"], "length": round(dr["length"], 2),
             "lobes": lobes(dr),
             "crossings": [{key: c[key] for key in ("over", "under", "at", "angle")} for c in dr["crossings"]],
             "breaks": [[round(x, 2) for x in g[:2] + g[-2:]] for c in dr["crossings"] for g in c["gaps"]],
             "check_1x": gap_lengths(dr, DRAWINGS[name]["px"]), "check_2x": gap_lengths(dr, 2 * DRAWINGS[name]["px"])}
        if name in STEPS:
            n = STEPS[name]
            start = round(dr["rest_frac"] * len(dr["centre"]))  # the lap starts where the bead rests
            idx = (start + np.arange(n) * len(dr["centre"]) // n) % len(dr["centre"])
            k["path"] = [[round(float(x), 2), round(float(y), 2)] for x, y in dr["centre"][idx]]
            # Near a crossing it passes under, the bead shrinks so that it never overlaps the break or the upper
            # strand, and vanishes between them: it dives under the ribbon and comes out on the other side.
            frac = (start + np.arange(n) * len(dr["centre"]) // n) / len(dr["centre"])
            radius = b["diameter"] / 2 + b["casing"]
            scale = np.ones(n)
            for c in dr["crossings"]:
                cut = (dr["width"] / 2 + dr["gap"]) / max(math.sin(math.radians(c["angle"])), 0.35)
                along = np.minimum((frac - c["under"]) % 1, (c["under"] - frac) % 1) * dr["length"]
                scale = np.minimum(scale, np.clip((along - cut) / radius, 0, 1))
            k["scale"] = [round(float(v), 2) for v in scale]
            shift = start / len(dr["centre"])
            for c in k["crossings"]:
                c["over"], c["under"] = round((c["over"] - shift) % 1, 4), round((c["under"] - shift) % 1, 4)
        out[name] = k
    return out


def raster(svg_text, px, ground):
    return bc.raster(svg_text, px, ground)


def write_concept_svgs() -> None:
    for v in ("k1", "k2", "k3"):
        for size_name, size in (("", LARGE), ("-small", SMALL)):
            dr = drawing(VARIANTS[v], size)
            for theme in ("light", "dark"):
                (CONCEPTS / f"{v}{size_name}{'-dark' if theme == 'dark' else ''}.svg").write_text(svg(dr, theme, "Concept"))
    for kind in BEADS:
        for name in DRAWINGS:
            dr = drawing(VARIANTS[SITE_VARIANT], DRAWINGS[name])
            for theme in ("light", "dark"):
                suffix = "" if name == "large" else f"-{name}"
                (CONCEPTS / f"{kind}{suffix}{'-dark' if theme == 'dark' else ''}.svg").write_text(
                    svg(dr, theme, "Concept", kind))
        (CONCEPTS / f"{kind}-icon.svg").write_text(icon(kind))


def write_cold(folder: Path) -> None:
    """The cold set: each bead at 32 px (the s32 drawing) and 64 px (the large one), on white and dark."""
    folder.mkdir(parents=True, exist_ok=True)
    for kind in BEADS:
        for px, name in ((32, "s32"), (64, "large")):
            dr = drawing(VARIANTS[SITE_VARIANT], DRAWINGS[name])
            for theme, ground, label in (("light", "#FFFFFF", "white"), ("dark", bc.DARK_GROUND, "dark")):
                raster(svg(dr, theme, "Concept", kind), px, ground).save(folder / f"{kind}-{px}-{label}.png")


def round9(size: str, theme: str = "light") -> str:
    """Round 9's j1, as committed in f700617."""
    name = {"large": "j1", "s32": "j1-s32", "s24": "j1-s24", "icon": "j1-icon"}[size]
    return (CONCEPTS / f"{name}{'-dark' if theme == 'dark' and size != 'icon' else ''}.svg").read_text()


def tab_strip(scale: int):
    """Chrome-like tab strips, light and dark, one tab per bead and one for round 9, rendered by Chrome."""
    import base64
    import subprocess
    import tempfile

    from PIL import Image

    icons = [(k, icon(k)) for k in BEADS] + [("round 9 j1", round9("icon"))]
    rows = []
    for bar, tab, text in (("#DEE1E6", "#FFFFFF", "#3C4043"), ("#202124", "#35363A", "#E8EAED")):
        tabs = "".join(
            f'<div class="t" style="background:{tab if i == 0 else "transparent"}"><img width="16" height="16" '
            f'src="data:image/svg+xml;base64,{base64.b64encode(svg_text.encode()).decode()}"><span>{label} · Ignition: '
            f'point your agent at a star</span></div>' for i, (label, svg_text) in enumerate(icons))
        rows.append(f'<div class="bar" style="background:{bar};color:{text}">{tabs}</div>')
    html = ('<!DOCTYPE html><html><head><style>body{margin:0;font:12px system-ui,sans-serif}'
            '.bar{display:flex;gap:2px;padding:8px 8px 0;height:34px}.t{display:flex;align-items:center;gap:8px;'
            'width:210px;padding:0 12px;border-radius:8px 8px 0 0;white-space:nowrap;overflow:hidden}'
            f'</style></head><body>{"".join(rows)}</body></html>')
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html)
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as out:
        pass
    subprocess.run(["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                    f"--force-device-scale-factor={scale}", "--window-size=700,84", f"--screenshot={out.name}",
                    f"file://{f.name}"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return Image.open(out.name).convert("RGB")


def contact_sheet(target: str) -> None:
    """Each bead at 16 (the icon), 24, 32, 64 and 512 px, light and dark, each size with its own drawing; round 9's
    j1 for comparison; and the icons in Chrome-like tab strips at 1x and 2x."""
    from PIL import Image, ImageDraw, ImageFont

    cols = []
    for kind in BEADS:
        files = {}
        for t in ("light", "dark"):
            files[t] = {px: svg(drawing(VARIANTS[SITE_VARIANT], DRAWINGS[name]), t, "Concept", kind)
                        for px, name in ((24, "s24"), (32, "s32"), (64, "large"), (512, "large"))}
            files[t][16] = icon(kind)
        cols.append((kind, files))
    cols.append(("round 9 (j1)", {t: {16: round9("icon"), 24: round9("s24", t), 32: round9("s32", t),
                                      64: round9("large", t), 512: round9("large", t)} for t in ("light", "dark")}))
    cw, top, small_h, big_h = 560, 64, 90, 528
    h_block = top + small_h + big_h
    tabs = [tab_strip(1), tab_strip(2)]
    sheet = Image.new("RGB", (len(cols) * cw, 2 * h_block + sum(t.height for t in tabs) + 80), "#FFFFFF")
    dr = ImageDraw.Draw(sheet)
    font, tiny = ImageFont.load_default(size=22), ImageFont.load_default(size=15)
    for b, theme in enumerate(("light", "dark")):
        ground = "#FFFFFF" if theme == "light" else bc.DARK_GROUND
        txt = NEUTRAL[theme]["ink"]
        y0 = b * h_block
        sheet.paste(Image.new("RGB", (len(cols) * cw, h_block), ground), (0, y0))
        for i, (label, files) in enumerate(cols):
            x0 = i * cw + 14
            dr.text((x0, y0 + 14), label, fill=txt, font=font)
            x = x0
            for px in (16, 24, 32, 64):
                sheet.paste(raster(files[theme][px], px, ground), (x, y0 + top + (64 - px)))
                dr.text((x, y0 + top + 68), f"{px}", fill=txt, font=tiny)
                x += px + 28
            sheet.paste(raster(files[theme][512], 512, ground), (x0, y0 + top + small_h))
    y = 2 * h_block + 20
    dr.text((14, y), "The icons in Chrome-like tab strips, rendered by Chrome at 1x and at 2x", fill="#13203A", font=font)
    y += 40
    for t in tabs:
        sheet.paste(t, (14, y))
        y += t.height + 10
    sheet.save(target)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cold", help="folder for the cold-test PNGs")
    ap.add_argument("--sheet", help="contact sheet PNG")
    ap.add_argument("--hint", choices=sorted(DRAWINGS), help="print the best margins and shifts for one drawing")
    a = ap.parse_args()
    if a.hint:
        for row in hint(a.hint)[:5]:
            print(row)
        return
    OUT_JSON.write_text(json.dumps(site_json(), separators=(",", ":")) + "\n")
    write_concept_svgs()
    if a.cold:
        write_cold(Path(a.cold))
    if a.sheet:
        contact_sheet(a.sheet)


if __name__ == "__main__":
    main()
