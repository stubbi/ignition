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
from brand_check import NEUTRAL  # noqa: E402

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
LARGE = {"width": 7.4, "gap": 2.4, "margin": 3.0}
SMALL = {"width": 9.2, "gap": 3.6, "margin": 2.0}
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
    p = (p - (p.min(0) + p.max(0)) / 2) * k + BOX / 2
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
        under = ((w / 2 + gap) / max(sine, 0.35) + w * (0.5 + BEAD)) / ds
        crossings.append({"over": top / n, "under": low / n, "at": [round(float(at[0]), 2), round(float(at[1]), 2)],
                          "angle": round(math.degrees(math.asin(min(1.0, sine))), 1),
                          "window": [((low - under) / n) % 1, ((low + under) / n) % 1]})
    shape = shape.buffer(0.1, quad_segs=16).buffer(-0.1, quad_segs=16)  # heal hairline seams at the pieces' ends
    shape = shape.buffer(-SOFTEN, quad_segs=16).buffer(SOFTEN, quad_segs=16)  # soften the cut corners
    under_view = shape.difference(unary_union(overs).buffer(0.05)).buffer(0)
    return {"shape": shape, "under_view": under_view, "centre": p, "depth": d, "length": length,
            "crossings": crossings, "width": w, "gap": gap, "bead": round(BEAD * w, 2)}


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


PRECISION = {"large": (0.03, 2), "small": (0.1, 1)}
# The bead's positions per lap. It holds each one, so the page changes 12 (small) or 24 (large) times a second:
# a step of about 1 px at 32 px and 3 px on the Brand page's large tiles.
STEPS = {"large": 192, "small": 96}


def svg(dr: dict, theme: str, title: str = "Ignition") -> str:
    return bc.svg([(dr["shape"], "accent")], theme, title)


def site_json(v: str) -> dict:
    out = {"variant": v, "about": "trefoil; a field line closing after 2 turns round the machine and 3 round the plasma",
           "box": BOX, "lap_s": 8}
    for name, size in (("large", LARGE), ("small", SMALL)):
        dr = drawing(VARIANTS[v], size)
        n = STEPS[name]
        idx = (np.arange(n) * len(dr["centre"]) // n)
        out[name] = {"d": path_d(dr["shape"], *PRECISION[name]), "under_view": path_d(dr["under_view"], *PRECISION[name]),
                     "width": dr["width"], "gap": dr["gap"], "bead": dr["bead"], "length": round(dr["length"], 2),
                     "path": [[round(float(x), 2), round(float(y), 2)] for x, y in dr["centre"][idx]],
                     "under": [[round(c["window"][0], 4), round(c["window"][1], 4)] for c in dr["crossings"]],
                     "crossings": [{k: c[k] for k in ("over", "under", "at", "angle")} for c in dr["crossings"]],
                     "lobes": lobes(dr)}
    return out


def raster(svg_text, px, ground):
    return bc.raster(svg_text, px, ground)


def write_cold(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for v in VARIANTS:
        for px, size in ((32, SMALL), (64, LARGE)):
            dr = drawing(VARIANTS[v], size)
            for theme, ground, label in (("light", "#FFFFFF", "white"), ("dark", bc.DARK_GROUND, "dark")):
                raster(svg(dr, theme, "Concept"), px, ground).save(folder / f"{v}-{px}-{label}.png")


def write_concept_svgs() -> None:
    for v in VARIANTS:
        for size_name, size in (("", LARGE), ("-small", SMALL)):
            dr = drawing(VARIANTS[v], size)
            for theme in ("light", "dark"):
                (CONCEPTS / f"{v}{size_name}{'-dark' if theme == 'dark' else ''}.svg").write_text(svg(dr, theme, "Concept"))


def contact_sheet(target: str, proxima: str, triquetra: str, biohazard: str) -> None:
    """The knots at 16, 32, 64 and 512 px beside the shapes they must not be read as, and the marks they follow.
    The knots use the small drawing up to 32 px, as the site will."""
    from PIL import Image, ImageDraw, ImageFont

    web = ROOT / "web"
    cols = []
    for v in VARIANTS:
        small, large = drawing(VARIANTS[v], SMALL), drawing(VARIANTS[v], LARGE)
        cols.append((f"{v}", {t: {px: svg(small if px <= 32 else large, t) for px in (16, 32, 64, 512)}
                              for t in ("light", "dark")}))

    def ink(path: str, fill_light: str, fill_dark: str) -> dict:
        s = Path(path).read_text()
        return {"light": s.replace("#000000", fill_light).replace('fill="#000"', f'fill="{fill_light}"'),
                "dark": s.replace("#000000", fill_dark).replace('fill="#000"', f'fill="{fill_dark}"')}

    for label, path in (("Triquetra", triquetra), ("Biohazard", biohazard)):
        s = ink(path, NEUTRAL["light"]["ink"], NEUTRAL["dark"]["ink"])
        cols.append((label, {t: {px: s[t] for px in (16, 32, 64, 512)} for t in ("light", "dark")}))
    r6 = {t: {px: (web / f"mark{'-small' if px <= 32 else ''}{'-dark' if t == 'dark' else ''}.svg").read_text()
              for px in (16, 32, 64, 512)} for t in ("light", "dark")}
    cols.append(("Round 6", r6))
    p = Path(proxima).read_text()
    cols.append(("Proxima Fusion", {t: {px: p for px in (16, 32, 64, 512)} for t in ("light", "dark")}))
    cw, top, small_h, big_h = 540, 64, 84, 528
    h_block = top + small_h + big_h
    sheet = Image.new("RGB", (len(cols) * cw, 2 * h_block), "#FFFFFF")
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
            for px in (16, 32, 64):
                sheet.paste(raster(files[theme][px], px, ground), (x, y0 + top + (64 - px)))
                dr.text((x, y0 + top + 66), f"{px}", fill=txt, font=tiny)
                x += px + 28
            sheet.paste(raster(files[theme][512], 512, ground), (x0, y0 + top + small_h))
    sheet.save(target)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default=SITE_VARIANT, choices=sorted(VARIANTS))
    ap.add_argument("--cold", help="folder for the cold-test PNGs")
    ap.add_argument("--sheet", help="contact sheet PNG, with --compare")
    ap.add_argument("--compare", nargs=3, metavar=("PROXIMA", "TRIQUETRA", "BIOHAZARD"))
    a = ap.parse_args()
    OUT_JSON.write_text(json.dumps(site_json(a.variant), separators=(",", ":")) + "\n")
    write_concept_svgs()
    if a.cold:
        write_cold(Path(a.cold))
    if a.sheet:
        contact_sheet(a.sheet, *a.compare)


if __name__ == "__main__":
    main()
