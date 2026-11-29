"""Draw the knot mark: a trefoil, the knot a closed field line makes on a torus when it goes twice round the
machine and three times round the plasma (rotational transform 3/2).

Three drawings of the same knot are kept for the cold tests:

    k1  the knot table's drawing (KnotPlot's 3_1 in the Knot Atlas), turned so no lobe points down
    k2  the same knot seen in space, tilted so the three lobes differ
    k3  the field line itself, on a circular torus (minor radius 0.45 of the major), seen along the torus's axis

Each has a large drawing (64 px and up) and a small one (16 to 32 px) with a wider ribbon and wider breaks.
The ribbon has one width everywhere; where it passes under itself it stops short by a gap.

    python scripts/brand_knot.py                     # scripts/brand_knot.json for the site, from SITE_VARIANT
    python scripts/brand_knot.py --cold DIR          # the cold-test PNGs, k1-32-white.png ...
    python scripts/brand_knot.py --sheet PNG --compare PROXIMA_SVG TRIQUETRA_SVG BIOHAZARD_SVG

Design time only, like scripts/brand_concepts.py: it needs shapely. scripts/make_brand.py reads the JSON and
needs nothing beyond the standard library.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import brand_concepts as bc  # noqa: E402
from brand_check import NEUTRAL, SPECTRUM  # noqa: E402

OUT_JSON = ROOT / "scripts" / "brand_knot.json"
CONCEPTS = ROOT / "web" / "brand" / "concepts"
SITE_VARIANT = "k1"
BOX = 64.0
SAMPLES = 1800

VARIANTS = {
    "k1": {"curve": "diagram", "elev": 90, "spin": 0.0, "roll": 0.0, "turn": 90},
    "k2": {"curve": "diagram", "elev": 72, "spin": 0.35, "roll": -0.25, "turn": 30},
    "k3": {"curve": "torus", "minor": 0.45, "elev": 90, "spin": 0.0, "roll": 0.0, "turn": 0},
}
# Round 8's sizes, kept for the k variants.
LARGE = {"width": 7.4, "gap": 2.4, "margin": 3.0}
SMALL = {"width": 9.2, "gap": 3.6, "margin": 2.0}
# Round 9: one drawing per size, each made for its pixel size. Width, gap and margin are in units of the 64 box;
# shift is in device pixels at the drawing's own size, found with --hint so the breaks land on clear pixels.
# s16 sits on the icon's tile, so its margin is the tile's padding.
DRAWINGS = {
    "large": {"px": 64, "width": 7.4, "gap": 3.2, "margin": 2.5, "shift": (-0.25, -0.5)},
    "s32": {"px": 32, "width": 8.0, "gap": 4.8, "margin": 2.5, "shift": (-0.25, 0.0)},
    "s24": {"px": 24, "width": 8.6, "gap": 5.4, "margin": 2.5, "shift": (-0.5, 0.0)},
    "s16": {"px": 16, "width": 8.0, "gap": 4.0, "margin": 3.5, "shift": (0.25, 0.0)},
}
# Colour schemes for the round-9 cold test: the knot and its bead on light and on dark grounds. The bead is the
# colour that stands out most against the knot it sits on.
SCHEMES = {
    "j1": {"knot": {"light": NEUTRAL["light"]["ink"], "dark": NEUTRAL["dark"]["ink"]},
           "bead": {"light": SPECTRUM["d-alpha"]["dark"], "dark": SPECTRUM["d-alpha"]["light"]}},
    "j2": {"knot": {"light": SPECTRUM["d-alpha"]["light"], "dark": SPECTRUM["d-alpha"]["dark"]},
           "bead": {"light": NEUTRAL["light"]["panel"], "dark": NEUTRAL["dark"]["paper"]}},
    "j3": {"knot": {"light": SPECTRUM["h-beta"]["light"], "dark": SPECTRUM["h-beta"]["dark"]},
           "bead": {"light": NEUTRAL["light"]["panel"], "dark": NEUTRAL["dark"]["paper"]}},
}
SITE_SCHEME = "j1"
TILE = NEUTRAL["light"]["ink"]
BEAD = 0.56  # the bead's diameter, as a fraction of the ribbon's width
CLOSE = 1.4  # inner corners of the ribbon sharper than this radius are rounded
SOFTEN = 0.6  # and the corners where the ribbon is cut, to this radius


def curve(v: dict, n: int = 6000) -> tuple[np.ndarray, np.ndarray]:
    """The knot's centreline in 3D, turned to the view: screen points (y down) and depth (larger is nearer)."""
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    if v["curve"] == "diagram":
        x, y, z = np.sin(t) + 2 * np.sin(2 * t), np.cos(t) - 2 * np.cos(2 * t), -1.2 * np.sin(3 * t)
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
    shape, overs, crossings = ribbon, [], []
    for i, j, at in bc.crossings(p):
        top, low = (i, j) if d[i] > d[j] else (j, i)
        ti, tl = p[(top + 1) % n] - p[top - 1], p[(low + 1) % n] - p[low - 1]
        sine = abs(ti[0] * tl[1] - ti[1] * tl[0]) / (np.hypot(*ti) * np.hypot(*tl))
        reach = int(math.ceil(((w / 2 + gap) / max(sine, 0.35) + w / 2) / ds))
        piece = LineString(p[np.arange(top - reach, top + reach + 1) % n])
        over = ribbon.intersection(piece.buffer(w / 2 + 0.01, cap_style="flat", quad_segs=32))
        shape = shape.difference(piece.buffer(w / 2 + gap, cap_style="flat", quad_segs=32)).union(over)
        overs.append(over)
        span_u = int(math.ceil(((w / 2 + gap) / max(sine, 0.35) + w) / ds))
        cut = LineString(p[np.arange(low - span_u, low + span_u + 1) % n]).intersection(
            piece.buffer(w / 2 + gap - 0.05, cap_style="flat").difference(piece.buffer(w / 2 + 0.05, cap_style="flat")))
        gaps = [list(map(float, np.ravel(g.coords))) for g in getattr(cut, "geoms", [cut]) if g.length > 0]
        under = ((w / 2 + gap) / max(sine, 0.35) + w * (0.5 + BEAD)) / ds
        crossings.append({"over": top / n, "under": low / n, "at": [round(float(at[0]), 2), round(float(at[1]), 2)],
                          "angle": round(math.degrees(math.asin(min(1.0, sine))), 1),
                          "window": [((low - under) / n) % 1, ((low + under) / n) % 1], "gaps": gaps})
    shape = shape.buffer(0.1, quad_segs=16).buffer(-0.1, quad_segs=16)  # heal hairline seams at the pieces' ends
    shape = shape.buffer(-SOFTEN, quad_segs=16).buffer(SOFTEN, quad_segs=16)  # soften the cut corners
    under_view = shape.difference(unary_union(overs).buffer(0.05)).buffer(0)
    # The bead rests on the upper strand of the topmost crossing: on a lobe's tip it read as an eye, and here it
    # also marks which strand is on top.
    top_crossing = min(crossings, key=lambda c: c["at"][1])
    tip = int(round(top_crossing["over"] * n)) % n
    return {"shape": shape, "under_view": under_view, "centre": p, "depth": d, "length": length,
            "crossings": crossings, "width": w, "gap": gap, "bead": round(BEAD * w, 2),
            "rest": [round(float(p[tip, 0]), 2), round(float(p[tip, 1]), 2)], "rest_frac": tip / n}


def clear_pixels(dr: dict, px: int, threshold: float = 0.25) -> list[int]:
    """For each break (two per crossing): how many device pixels along the lower strand's centreline, between the
    upper strand and the cut end, are at most `threshold` covered when the drawing is rendered at px pixels."""
    import io
    import subprocess

    from PIL import Image

    svg_text = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><path fill="#000" fill-rule="evenodd" '
                f'd="{bc.path_d(dr["shape"])}"/></svg>')
    png = subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px)], input=svg_text.encode(),
                         capture_output=True, check=True).stdout
    alpha = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))[:, :, 3] / 255
    out = []
    for c in dr["crossings"]:
        for x0, y0, x1, y1 in (g[:2] + g[-2:] for g in c["gaps"]):
            seen = set()
            for t in np.linspace(0, 1, 200):
                x, y = (x0 + t * (x1 - x0)) * px / BOX, (y0 + t * (y1 - y0)) * px / BOX
                i, j = min(px - 1, int(y)), min(px - 1, int(x))
                if alpha[i, j] <= threshold:
                    seen.add((i, j))
            out.append(len(seen))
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


def svg(dr: dict, theme: str, title: str = "Ignition", scheme: str | None = None) -> str:
    """The knot alone (round 8: Dalpha), or in a round-9 scheme with its bead resting on the right-hand lobe."""
    if scheme is None:
        return bc.svg([(dr["shape"], "accent")], theme, title)
    c = SCHEMES[scheme]
    (x, y), r = dr["rest"], dr["bead"] / 2
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64" role="img">'
            f'<title>{title}</title><path fill="{c["knot"][theme]}" d="{bc.path_d(dr["shape"])}"/>'
            f'<circle cx="{x}" cy="{y}" r="{r:.2f}" fill="{c["bead"][theme]}"/></svg>\n')


def icon(scheme: str) -> str:
    """The 16 to 32 px icon: the s16 drawing on an ink tile, in the scheme's dark-ground colours."""
    dr, c = drawing(VARIANTS["k1"], DRAWINGS["s16"]), SCHEMES[scheme]
    (x, y), r = dr["rest"], dr["bead"] / 2
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="13" '
            f'fill="{TILE}"/><path fill="{c["knot"]["dark"]}" d="{bc.path_d(dr["shape"])}"/>'
            f'<circle cx="{x}" cy="{y}" r="{r:.2f}" fill="{c["bead"]["dark"] if scheme == "j1" else TILE}"/></svg>')


def hint(name: str) -> list:
    """Try margins and sub-pixel shifts for one drawing; the best first: the most clear pixels in the worst break
    at 1x, then at 2x, then in all breaks at 1x."""
    import itertools

    size, out = DRAWINGS[name], []
    for margin in (size["margin"] - 0.5, size["margin"], size["margin"] + 0.5):
        for sx, sy in itertools.product((-0.5, -0.25, 0.0, 0.25, 0.5), repeat=2):
            dr = drawing(VARIANTS["k1"], {**size, "margin": margin, "shift": (sx, sy)})
            one, two = clear_pixels(dr, size["px"]), clear_pixels(dr, 2 * size["px"])
            out.append((min(one), min(two), sum(one), margin, sx, sy, one, two))
    return sorted(out, key=lambda r: (-r[0], -r[1], -r[2]))


def site_json(v: str) -> dict:
    """What the site draws: the large knot (64 px and up), the 32 px one (nav, footer) and the 16 px one (the icon),
    each with its breaks and the bead's resting point; the bead's path for the two that move."""
    out = {"variant": v, "about": "trefoil; a field line closing after 2 turns round the machine and 3 round the plasma",
           "box": BOX, "lap_s": 8}
    for name in ("large", "s32", "s16"):
        dr = drawing(VARIANTS[v], DRAWINGS[name])
        k = {"d": path_d(dr["shape"], *PRECISION[name]), "width": dr["width"], "gap": dr["gap"], "bead": dr["bead"],
             "rest": dr["rest"], "length": round(dr["length"], 2), "lobes": lobes(dr),
             "crossings": [{key: c[key] for key in ("over", "under", "at", "angle")} for c in dr["crossings"]],
             "breaks": [[round(v, 2) for v in g[:2] + g[-2:]] for c in dr["crossings"] for g in c["gaps"]],
             "clear_px": {"1x": clear_pixels(dr, DRAWINGS[name]["px"]), "2x": clear_pixels(dr, 2 * DRAWINGS[name]["px"])}}
        if name in STEPS:
            n = STEPS[name]
            start = round(dr["rest_frac"] * len(dr["centre"]))  # the lap starts where the bead rests
            idx = (start + np.arange(n) * len(dr["centre"]) // n) % len(dr["centre"])
            k["path"] = [[round(float(x), 2), round(float(y), 2)] for x, y in dr["centre"][idx]]
            k["under_view"] = path_d(dr["under_view"], *PRECISION[name])
            shift = start / len(dr["centre"])
            k["under"] = [[round((c["window"][0] - shift) % 1, 4), round((c["window"][1] - shift) % 1, 4)]
                          for c in dr["crossings"]]
            for c in k["crossings"]:
                c["over"], c["under"] = round((c["over"] - shift) % 1, 4), round((c["under"] - shift) % 1, 4)
        out[name] = k
    return out


def raster(svg_text, px, ground):
    return bc.raster(svg_text, px, ground)


def write_concept_svgs() -> None:
    for v in VARIANTS:
        for size_name, size in (("", LARGE), ("-small", SMALL)):
            dr = drawing(VARIANTS[v], size)
            for theme in ("light", "dark"):
                (CONCEPTS / f"{v}{size_name}{'-dark' if theme == 'dark' else ''}.svg").write_text(svg(dr, theme, "Concept"))
    for j in SCHEMES:
        for name in DRAWINGS:
            dr = drawing(VARIANTS["k1"], DRAWINGS[name])
            for theme in ("light", "dark"):
                suffix = "" if name == "large" else f"-{name}"
                (CONCEPTS / f"{j}{suffix}{'-dark' if theme == 'dark' else ''}.svg").write_text(svg(dr, theme, "Concept", j))
        (CONCEPTS / f"{j}-icon.svg").write_text(icon(j))


def write_cold(folder: Path) -> None:
    """The round-9 cold set: each scheme at 32 px (the s32 drawing) and 64 px (the large one), on white and dark."""
    folder.mkdir(parents=True, exist_ok=True)
    for j in SCHEMES:
        for px, name in ((32, "s32"), (64, "large")):
            dr = drawing(VARIANTS["k1"], DRAWINGS[name])
            for theme, ground, label in (("light", "#FFFFFF", "white"), ("dark", bc.DARK_GROUND, "dark")):
                raster(svg(dr, theme, "Concept", j), px, ground).save(folder / f"{j}-{px}-{label}.png")


def tab_strip(scale: int):
    """Chrome-like tab strips, light and dark, one tab per scheme with its icon, rendered by Chrome at 1x or 2x."""
    import base64
    import subprocess
    import tempfile

    from PIL import Image

    bars = (("#DEE1E6", "#FFFFFF", "#3C4043"), ("#202124", "#35363A", "#E8EAED"))
    rows = []
    for bar, tab, text in bars:
        tabs = "".join(
            f'<div class="t" style="background:{tab if i == 0 else "transparent"}"><img width="16" height="16" '
            f'src="data:image/svg+xml;base64,{base64.b64encode(icon(j).encode()).decode()}"><span>{j} · Ignition: '
            f'point your agent at a star</span></div>' for i, j in enumerate(SCHEMES))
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
    """Each scheme at 16 (the icon), 24, 32, 64 and 512 px, light and dark, each size with its own drawing; round
    8's knot for comparison; and the icons in Chrome-like tab strips at 1x and 2x."""
    from PIL import Image, ImageDraw, ImageFont

    cols = []
    for j in SCHEMES:
        files = {}
        for t in ("light", "dark"):
            files[t] = {px: svg(drawing(VARIANTS["k1"], DRAWINGS[name]), t, "Concept", j)
                        for px, name in ((24, "s24"), (32, "s32"), (64, "large"), (512, "large"))}
            files[t][16] = icon(j)
        cols.append((j, files))
    old_small, old_large = drawing(VARIANTS["k1"], SMALL), drawing(VARIANTS["k1"], LARGE)
    cols.append(("round 8 (k1)", {t: {px: svg(old_small if px <= 32 else old_large, t) for px in (16, 24, 32, 64, 512)}
                                  for t in ("light", "dark")}))
    cw, top, small_h, big_h = 560, 64, 90, 528
    h_block = top + small_h + big_h
    tabs = [tab_strip(1), tab_strip(2)]
    tabs_h = sum(t.height for t in tabs) + 80
    sheet = Image.new("RGB", (len(cols) * cw, 2 * h_block + tabs_h), "#FFFFFF")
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
    ap.add_argument("--variant", default=SITE_VARIANT, choices=sorted(VARIANTS))
    ap.add_argument("--cold", help="folder for the cold-test PNGs")
    ap.add_argument("--sheet", help="contact sheet PNG")
    ap.add_argument("--hint", choices=sorted(DRAWINGS), help="print the best margins and shifts for one drawing")
    a = ap.parse_args()
    if a.hint:
        for row in hint(a.hint)[:5]:
            print(row)
        return
    OUT_JSON.write_text(json.dumps(site_json(a.variant), separators=(",", ":")) + "\n")
    write_concept_svgs()
    if a.cold:
        write_cold(Path(a.cold))
    if a.sheet:
        contact_sheet(a.sheet)


if __name__ == "__main__":
    main()
