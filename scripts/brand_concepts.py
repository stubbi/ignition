"""Draw the round-7 logo concepts and the images for their cold tests.

Each concept is one silhouette in one or two colours of the brand palette (scripts/brand_check.py), drawn
on a 64-unit square. Nothing here changes the live mark.

    python scripts/brand_concepts.py                       # web/brand/concepts/c*.svg (light and dark)
    python scripts/brand_concepts.py --cold DIR            # also the cold-test PNGs: c1-32-white.png ...
    python scripts/brand_concepts.py --sheet PNG --compare PROXIMA_SVG   # beside round 6 and Proxima
    python scripts/brand_concepts.py --preview PNG         # a working sheet at 16, 32, 64 and 160 px

The geometry needs shapely (design time only; the site does not import this file). Concept c5 needs
IBM Plex Sans SemiBold, given with --plex (web/fonts/IBMPlexSans-SemiBold-Latin1.woff2 works; WOFF2
needs brotli); without it c5 is drawn from the outlines cached in web/brand/concepts/glyphs.json.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from brand_check import NEUTRAL, SPECTRUM  # noqa: E402

OUT = ROOT / "web" / "brand" / "concepts"
BOX = 64.0
DARK_GROUND = NEUTRAL["dark"]["paper"]  # #0E1726, the ground of the round-6 cold tests

COLOURS = {
    "light": {"ink": NEUTRAL["light"]["ink"], "accent": SPECTRUM["d-alpha"]["light"],
              "accent_on_ink": SPECTRUM["d-alpha"]["dark"]},
    "dark": {"ink": NEUTRAL["dark"]["ink"], "accent": SPECTRUM["d-alpha"]["dark"],
             "accent_on_ink": SPECTRUM["d-alpha"]["light"]},
}


# ---------------------------------------------------------------- geometry helpers


def fit(layers, margin=3.0, box=BOX):
    """Scale and centre the layers so that their union fills the box less the margin."""
    u = unary_union([g for g, _ in layers])
    x0, y0, x1, y1 = u.bounds
    k = (box - 2 * margin) / max(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return [(affinity.translate(affinity.scale(g, k, k, origin=(cx, cy)), box / 2 - cx, box / 2 - cy), r)
            for g, r in layers]


def path_d(g, tol=0.015):
    g = g.simplify(tol, preserve_topology=True)
    polys = [g] if isinstance(g, Polygon) else [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]
    out = []
    for p in polys:
        for ring in (p.exterior, *p.interiors):
            c = np.asarray(ring.coords)[:-1]
            out.append("M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in c) + "Z")
    return "".join(out)


def svg(layers, theme, title):
    pal = COLOURS[theme]
    body = "".join(f'<path fill="{pal[r]}" fill-rule="evenodd" d="{path_d(g)}"/>' for g, r in layers)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64" role="img">'
            f"<title>{title}</title>{body}</svg>\n")


def band(points, width, closed=False):
    pts = np.vstack([points, points[:1]]) if closed else points
    return LineString(pts).buffer(width / 2, cap_style="round", join_style="round", quad_segs=24)


# ---------------------------------------------------------------- the record stellarator


def load_boundary(path):
    d = json.loads(Path(path).read_text())
    return np.array(d["r_cos"], float), np.array(d["z_sin"], float), int(d["n_field_periods"])


def rz(b, theta, phi):
    rc, zs, nfp = b
    big_n = (rc.shape[1] - 1) // 2
    r = np.zeros_like(theta)
    z = np.zeros_like(theta)
    for m in range(rc.shape[0]):
        for j in range(rc.shape[1]):
            if rc[m, j] == 0 and zs[m, j] == 0:
                continue
            a = m * theta - (j - big_n) * nfp * phi
            r += rc[m, j] * np.cos(a)
            z += zs[m, j] * np.sin(a)
    return r, z


def cross_section(b, period_fraction, n=720):
    """The boundary's cut at a toroidal angle, as a fraction of a field period, centred on its area."""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r, z = rz(b, th, np.full_like(th, period_fraction * 2 * np.pi / b[2]))
    p = Polygon(np.c_[r, -z]).buffer(0)
    c = p.centroid
    return affinity.translate(p, -c.x, -c.y)


S1_RECORD = ROOT / "scripts" / "brand_s1_record.json"  # the S1 record boundary, with its source


# ---------------------------------------------------------------- c1: a closed field line


def knot_points(n=2400, a=2.0):
    """The trefoil, the simplest knot, in its usual three-lobed drawing, with height z for over and under.
    A field line on a torus that closes after two turns round the machine and three round the plasma is
    this knot; the drawing is the knot's diagram, not a traced field line (the records hold none)."""
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.c_[np.sin(t) + a * np.sin(2 * t), np.cos(t) - a * np.cos(2 * t)], -np.sin(3 * t)


def crossings(p):
    """Self-intersections of the closed polyline p: (i, j, point)."""
    n = len(p)
    a, b = p, np.roll(p, -1, axis=0)
    out = []
    for i in range(n):
        p1, p2 = a[i], b[i]
        # vectorised segment test against all later, non-adjacent segments
        j = np.arange(i + 2, n if i else n - 1)
        if len(j) == 0:
            continue
        q1, q2 = a[j], b[j]
        d1 = p2 - p1
        d2 = q2 - q1
        den = d1[0] * d2[:, 1] - d1[1] * d2[:, 0]
        ok = np.abs(den) > 1e-12
        s = ((q1[:, 0] - p1[0]) * d2[:, 1] - (q1[:, 1] - p1[1]) * d2[:, 0]) / np.where(ok, den, 1)
        u = ((q1[:, 0] - p1[0]) * d1[1] - (q1[:, 1] - p1[1]) * d1[0]) / np.where(ok, den, 1)
        hit = ok & (s >= 0) & (s < 1) & (u >= 0) & (u < 1)
        for k in np.where(hit)[0]:
            out.append((i, int(j[k]), p1 + s[k] * d1))
    return out


def interlace(p, z, width, gap, reach):
    """A band along the closed line p whose lower strand breaks where the upper one crosses it."""
    n = len(p)
    shape = band(p, width, closed=True)
    for i, j, _ in crossings(p):
        top = i if z[i] > z[j] else j
        idx = np.arange(top - reach, top + reach + 1) % n
        piece = LineString(p[idx])
        over = piece.buffer(width / 2, cap_style="flat", join_style="round", quad_segs=24)
        halo = piece.buffer(width / 2 + gap, cap_style="flat", join_style="round", quad_segs=24)
        shape = shape.difference(halo).union(over)
    return shape


def c1():
    p, z = knot_points()
    return [(interlace(p, z, width=0.9, gap=0.22, reach=100), "accent")]  # about 7.9 and 1.9 units at 64


# ---------------------------------------------------------------- c2: the i of ignition


def c2(pose=0.1):
    stem_w = 12.0
    stem = LineString([(0, 0), (0, 31.0 - stem_w)]).buffer(stem_w / 2, cap_style="round", quad_segs=24)
    cut = cross_section(load_boundary(S1_RECORD), pose)
    x0, y0, x1, y1 = cut.bounds
    k = 21.0 / max(x1 - x0, y1 - y0)
    cut = affinity.scale(cut, k, k, origin=(0, 0))
    cut = cut.buffer(1.2, quad_segs=24).buffer(-1.2, quad_segs=24)  # close dents under 2.4 units wide
    gap = 4.6
    cut = affinity.translate(cut, 0, -stem_w / 2 - gap - (cut.bounds[3]))
    return [(stem, "ink"), (cut, "accent")]


# ---------------------------------------------------------------- c3: the helium nucleus


def c3(yaw=-0.22, pitch=0.2, roll=0.25, radius=1.25, gap=0.12):  # gap is about 1.4 units at 64
    """Two protons and two neutrons at the corners of a tetrahedron (edge 2 sqrt 2), turned in 3D and
    drawn back to front. The discs are smaller than touching spheres (radius sqrt 2), so all four show."""
    v = np.array([[1, 1, 1], [-1, -1, 1], [-1, 1, -1], [1, -1, -1]], float)
    roles = ["accent", "accent", "ink", "ink"]
    w = v @ rotation(yaw, pitch, roll).T
    drawn = []
    for i in np.argsort(w[:, 2]):  # far first
        disc = Point(w[i, 0], -w[i, 1]).buffer(radius, quad_segs=64)
        drawn = [(g.difference(disc.buffer(gap)), r) for g, r in drawn]
        drawn.append((disc, roles[i]))
    return drawn


# ---------------------------------------------------------------- c4: twelve faces


def dodecahedron_faces():
    phi = (1 + 5 ** 0.5) / 2
    v = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    for a in (-1, 1):
        for b in (-1, 1):
            v += [(0, a / phi, b * phi), (a / phi, b * phi, 0), (a * phi, 0, b / phi)]
    v = np.array(v, float)
    from scipy.spatial import ConvexHull

    n = np.unique(np.round(ConvexHull(v).equations[:, :3], 6), axis=0)
    faces = []
    for nv in n:
        d = v @ nv
        idx = np.where(d > d.max() - 1e-6)[0]
        assert len(idx) == 5
        c = v[idx].mean(0)
        e1 = v[idx[0]] - c
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(nv, e1)
        ang = np.arctan2((v[idx] - c) @ e2, (v[idx] - c) @ e1)
        faces.append((nv, v[idx[np.argsort(ang)]]))
    return faces


def rotation(yaw, pitch, roll):
    cy, sy, cp, sp, cr, sr = (math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch),
                              math.cos(roll), math.sin(roll))
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    rz_ = np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]])
    return rz_ @ rx @ ry


def align(a, b):
    """The rotation that turns unit vector a onto unit vector b."""
    v, c = np.cross(a, b), float(a @ b)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx / (1 + c)


def c4(tilt=(0.16, -0.13, 0.0), gap=2.0):
    """A regular dodecahedron, one face towards the viewer, then tilted a little: six faces show and
    none at a grazing angle. The face up and to the left is lit."""
    faces = dodecahedron_faces()
    front = faces[0][0] / np.linalg.norm(faces[0][0])
    rot = rotation(*tilt) @ align(front, np.array([0.0, 0.0, 1.0]))
    shown = []
    for nv, pts in faces:
        n2 = rot @ nv
        if n2[2] <= 0:
            continue
        q = pts @ rot.T
        shown.append((n2, Polygon(np.c_[q[:, 0], -q[:, 1]])))
    assert len(shown) == 6 and min(n[2] for n, _ in shown) > 0.2
    light = np.array([-0.5, 0.35, 0.8])
    lit = max(range(len(shown)), key=lambda i: shown[i][0] @ light)
    # cut the edges between faces out of the whole silhouette, so the outline stays clean
    solid = unary_union([f for _, f in shown])
    edges = []
    for i in range(len(shown)):
        for j in range(i + 1, len(shown)):
            e = shown[i][1].boundary.intersection(shown[j][1].boundary.buffer(1e-6))
            if e.length > 1e-3:
                edges.append(e)
    x0, y0, x1, y1 = solid.bounds
    k = (BOX - 2 * 3.0) / max(x1 - x0, y1 - y0)  # the scale fit() will apply, so gap is in final units
    seams = unary_union([e.buffer(gap / 2 / k, cap_style="round") for e in edges])
    out = []
    for i, (_, f) in enumerate(shown):
        out.append((f.buffer(1e-6).intersection(solid).difference(seams), "accent" if i == lit else "ink"))
    return out


# ---------------------------------------------------------------- c5: an element tile


GLYPHS = OUT / "glyphs.json"


def outline_text(font_path, text):
    """Outlines of text in a static font (TTF or WOFF2), 1/1000 em, baseline at y = 0, y down."""
    from fontTools.pens.recordingPen import RecordingPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont

    font = TTFont(font_path)
    k = 1000 / font["head"].unitsPerEm
    cmap, glyphs, hmtx = font.getBestCmap(), font.getGlyphSet(), font["hmtx"]
    rings, x = [], 0.0
    for ch in text:
        name = cmap[ord(ch)]
        pen = RecordingPen()
        glyphs[name].draw(TransformPen(pen, (k, 0, 0, -k, x, 0)))
        rings += flatten(pen.value)
        x += hmtx[name][0] * k
    return {"text": text, "font": font["name"].getDebugName(4), "advance": round(x, 1), "rings": rings}


def flatten(ops, steps=16):
    rings, cur = [], []
    for op, args in ops:
        if op == "moveTo":
            cur = [args[0]]
        elif op == "lineTo":
            cur.append(args[0])
        elif op == "qCurveTo":
            pts = [cur[-1], *args]
            # TrueType implied on-curve points between consecutive off-curve points
            offs, end = pts[1:-1], pts[-1]
            p0 = pts[0]
            for i, c in enumerate(offs):
                p2 = end if i == len(offs) - 1 else ((c[0] + offs[i + 1][0]) / 2, (c[1] + offs[i + 1][1]) / 2)
                for s in range(1, steps + 1):
                    t = s / steps
                    cur.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p2[0],
                                (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p2[1]))
                p0 = p2
        elif op == "curveTo":
            p0, (c1_, c2_, p3) = cur[-1], args
            for s in range(1, steps + 1):
                t = s / steps
                cur.append(tuple((1 - t) ** 3 * p0[i] + 3 * (1 - t) ** 2 * t * c1_[i] + 3 * (1 - t) * t * t * c2_[i]
                                 + t ** 3 * p3[i] for i in (0, 1)))
        elif op in ("closePath", "endPath"):
            if len(cur) > 2:
                rings.append([[round(a, 2), round(b, 2)] for a, b in cur])
            cur = []
    return rings


def text_shape(run):
    shape = Polygon()
    for ring in run["rings"]:
        p = Polygon(ring).buffer(0)
        shape = shape.symmetric_difference(p)
    return shape


def c5(font=None):
    """A periodic-table tile for a made-up element, Ig, number 1: P1, and hydrogen, the fuel. Set in
    IBM Plex Sans SemiBold, the site's text face, whose capital I has serifs, so it does not read as lg."""
    if font:
        GLYPHS.write_text(json.dumps({"symbol": outline_text(font, "Ig"), "number": outline_text(font, "1")}) + "\n")
    cache = json.loads(GLYPHS.read_text())
    side, corner = 58.0, 10.0
    tile = Polygon([(0, 0), (side, 0), (side, side), (0, side)])
    tile = tile.buffer(-corner, join_style="mitre").buffer(corner, quad_segs=32)
    sym = text_shape(cache["symbol"])
    i_top = min(y for ring in cache["symbol"]["rings"][:1] for _, y in ring)  # the I's cap height
    k = 21.5 / -i_top
    sym = affinity.scale(sym, k, k, origin=(0, 0))
    sym = affinity.translate(sym, side / 2 + 1.0 - (sym.bounds[0] + sym.bounds[2]) / 2, 43.0)
    num = text_shape(cache["number"])
    nk = 9.0 / (num.bounds[3] - num.bounds[1])
    num = affinity.scale(num, nk, nk, origin=(0, 0))
    num = affinity.translate(num, 8.5 - num.bounds[0], 7.5 - num.bounds[1])
    return [(tile.difference(sym).difference(num), "ink"), (num, "accent_on_ink")]


# ---------------------------------------------------------------- output


# The titles stay neutral: the cold-test viewers must not learn what a concept is meant to be.
CONCEPTS = {
    "c1": (c1, "Concept 1", "Knot: a closed field line"),
    "c2": (c2, "Concept 2", "Tittle: the i, dotted with the S1 record's cut"),
    "c3": (c3, "Concept 3", "Helium: two protons, two neutrons"),
    "c4": (c4, "Concept 4", "Twelve: a dodecahedron, one face per problem"),
    "c5": (c5, "Concept 5", "Element: Ig, number 1"),
}


def layers_for(name):
    return fit(CONCEPTS[name][0](), margin=3.0)


def write_svgs():
    out = {}
    OUT.mkdir(parents=True, exist_ok=True)
    for name in CONCEPTS:
        lay = layers_for(name)
        for theme in ("light", "dark"):
            s = svg(lay, theme, CONCEPTS[name][1])
            f = OUT / (f"{name}.svg" if theme == "light" else f"{name}-dark.svg")
            f.write_text(s)
            out[(name, theme)] = s
    return out


def raster(svg_text, px, ground):
    from PIL import Image

    png = subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px)], input=svg_text.encode(),
                         capture_output=True, check=True).stdout
    im = Image.open(io.BytesIO(png)).convert("RGBA")
    base = Image.new("RGBA", im.size, ground)
    base.alpha_composite(im)
    return base.convert("RGB")


def write_cold(svgs, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for (name, theme), s in svgs.items():
        ground = "#FFFFFF" if theme == "light" else DARK_GROUND
        for px in (32, 64):
            raster(s, px, ground).save(folder / f"{name}-{px}-{'white' if theme == 'light' else 'dark'}.png")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plex", help="IBM Plex Sans SemiBold (TTF or WOFF2), to re-outline the glyphs of c5")
    ap.add_argument("--cold", help="folder for the cold-test PNGs")
    ap.add_argument("--preview", help="working sheet PNG")
    ap.add_argument("--sheet", help="contact sheet PNG at 16, 32, 64 and 512 px, with --compare")
    ap.add_argument("--compare", help="Proxima Fusion's mark (SVG), shown beside the concepts and round 6")
    a = ap.parse_args()
    if a.plex:
        c5(a.plex)
    svgs = write_svgs()
    if a.cold:
        write_cold(svgs, a.cold)
    if a.preview:
        preview(svgs, a.preview)
    if a.sheet:
        contact_sheet(svgs, a.sheet, a.compare)


def preview(svgs, target):
    from PIL import Image

    names = sorted({n for n, _ in svgs})
    col = 16 + 32 + 64 + 160 + 50
    sheet = Image.new("RGB", (len(names) * col, 2 * 172), "#FFFFFF")
    for i, n in enumerate(names):
        for j, theme in enumerate(("light", "dark")):
            ground = "#FFFFFF" if theme == "light" else DARK_GROUND
            sheet.paste(Image.new("RGB", (col, 172), ground), (i * col, j * 172))
            x = i * col + 10
            for s in (16, 32, 64, 160):
                sheet.paste(raster(svgs[(n, theme)], s, ground), (x, j * 172 + 6))
                x += s + 10
    sheet.save(target)


def contact_sheet(svgs, target, proxima):
    """Every concept, round 6's mark and Proxima Fusion's mark at 16, 32, 64 and 512 px, light and dark.
    Round 6 is shown as the site draws it: the small drawing up to 32 px, the full one above."""
    from PIL import Image, ImageDraw, ImageFont

    web = ROOT / "web"
    cols = [(n, CONCEPTS[n][2], {t: {px: svgs[(n, t)] for px in (16, 32, 64, 512)} for t in ("light", "dark")})
            for n in CONCEPTS]
    r6 = {t: {px: (web / f"mark{'-small' if px <= 32 else ''}{'-dark' if t == 'dark' else ''}.svg").read_text()
              for px in (16, 32, 64, 512)} for t in ("light", "dark")}
    cols.append(("round 6", "Round 6: band over a cup (failed cold test)", r6))
    if proxima:
        px_svg = Path(proxima).read_text()
        cols.append(("Proxima", "Proxima Fusion", {t: {px: px_svg for px in (16, 32, 64, 512)}
                                                   for t in ("light", "dark")}))
    cw, top, small_h, big_h = 540, 64, 84, 528
    h_block = top + small_h + big_h
    sheet = Image.new("RGB", (len(cols) * cw, 2 * h_block), "#FFFFFF")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=22)
    small = ImageFont.load_default(size=15)
    for b, theme in enumerate(("light", "dark")):
        ground = "#FFFFFF" if theme == "light" else DARK_GROUND
        ink = NEUTRAL[theme]["ink"]
        y0 = b * h_block
        sheet.paste(Image.new("RGB", (len(cols) * cw, h_block), ground), (0, y0))
        for i, (name, label, files) in enumerate(cols):
            x0 = i * cw + 14
            draw.text((x0, y0 + 14), f"{name}  {label}" if name.startswith("c") else label, fill=ink, font=font)
            x = x0
            for px in (16, 32, 64):
                sheet.paste(raster(files[theme][px], px, ground), (x, y0 + top + (64 - px)))
                draw.text((x, y0 + top + 66), f"{px}", fill=ink, font=small)
                x += px + 28
            sheet.paste(raster(files[theme][512], 512, ground), (x0, y0 + top + small_h))
    sheet.save(target)


if __name__ == "__main__":
    main()
