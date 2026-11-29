"""Generate the Ignition brand assets from one palette (scripts/brand_check.py).

The mark is a cup of coffee seen from above. Its latte art is a stellarator seen from above: a
torus with five field periods, whose elliptical cross-section turns half a turn per period, so the
ring is thick where the ellipse lies flat and thin where it stands up. The outline keeps the first
harmonic of that five-fold shape, which keeps the curves smooth at every size. Five periods give it the
outline of a soft five-pointed star, which is the name: Spitzer called it a stellarator, a star
machine. The ring is Balmer-alpha pink, the colour a deuterium plasma glows. In the interface it
turns slowly, as if stirred; one turn of a fifth is the same shape again, so the loop has no seam.
The signature element is the emission spectrum of a D-T plasma and its helium ash: four lines at
their true positions between 400 and 700 nm. Every interface colour is one of them.

    python scripts/make_brand.py                    # favicon, marks, lockups, spectrum, palette files
    python scripts/make_brand.py --og               # also renders web/og.png and the touch icon
    python scripts/make_brand.py --og --boards URL  # also renders web/og/<board>.png from a live server
"""

from __future__ import annotations

import argparse
import json
import math
import re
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
# The cup takes the ink of its ground; the plasma takes the Balmer-alpha shade that reads on the cup.
CUP = {"light": L["ink"], "dark": D["ink"]}
PLASMA_RING = {"light": SPECTRUM["d-alpha"]["dark"], "dark": SPECTRUM["d-alpha"]["light"]}

# 64-unit grid. Cup disc centred left of the box so that cup and handle together sit on the centre.
CX, CY, R_CUP = 28.0, 32.0, 21.0
HANDLE = (48.0, 32.0, 8.75, 4.25)          # centre x, centre y, outer and inner radius
NFP = 5
# First harmonic of the n = NFP mode: mean half-width W0 of the ring, excursion E of the magnetic
# axis, and W1, how much wider the ring is where the cross-section lies flat (at the tips).
SHAPE = {"w0": 0.175, "e": 0.13, "w1": 0.045}
SHAPE_SMALL = {"w0": 0.26, "e": 0.11, "w1": 0.06}  # heavier, for 16 to 32 px
R_RING = 15.5                                       # outer radius of the ring at its five tips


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


def plasma_path(cx: float = CX, cy: float = CY, radius: float = R_RING, w0: float = SHAPE["w0"],
                e: float = SHAPE["e"], w1: float = SHAPE["w1"], samples: int = 10) -> str:
    """Top view of the five-period torus: outer and inner edge (even-odd), one tip pointing up.
    At toroidal angle phi the magnetic axis sits at 1 + e cos(5 phi) and the turned cross-section
    reaches w0 + w1 cos(5 phi) either side of it."""
    n, out, inn = NFP * samples, [], []
    for i in range(n):
        ph = 2 * math.pi * i / n
        c = math.cos(NFP * ph)
        out.append((1 + w0 + (e + w1) * c, ph))
        inn.append((1 - w0 + (e - w1) * c, ph))
    k = radius / (1 + w0 + e + w1)
    pt = lambda r, ph: (cx + k * r * math.cos(ph + math.pi / 2), cy - k * r * math.sin(ph + math.pi / 2))
    return _spline([pt(*q) for q in out]) + _spline([pt(*q) for q in inn[::-1]])


def cup_body(fill: str, handle=HANDLE, r_cup: float = R_CUP) -> str:
    hx, hy, ro, ri = handle
    return (f'<circle cx="{_f(CX)}" cy="{_f(CY)}" r="{_f(r_cup)}" fill="{fill}"/>'
            f'<path d="M{_f(hx - ro)} {_f(hy)}a{_f(ro)} {_f(ro)} 0 1 0 {_f(2 * ro)} 0a{_f(ro)} {_f(ro)} 0 1 0 '
            f'{_f(-2 * ro)} 0zM{_f(hx - ri)} {_f(hy)}a{_f(ri)} {_f(ri)} 0 1 1 {_f(2 * ri)} 0a{_f(ri)} {_f(ri)} '
            f'0 1 1 {_f(-2 * ri)} 0z" fill="{fill}" fill-rule="evenodd"/>')


def inline_defs() -> str:
    """The shapes web/index.html draws the nav and footer marks from; colours come from CSS."""
    return (f'<defs><g id="ign-cup">{cup_body("currentColor")}</g>'
            f'<path id="ign-p" d="{plasma_path()}" fill-rule="evenodd"/></defs>')


def write_inline(index: Path) -> None:
    html = index.read_text()
    new, n = re.subn(r'<defs><g id="ign-cup">.*?</defs>', lambda _: inline_defs(), html, count=1, flags=re.S)
    if n != 1:
        raise SystemExit(f"{index}: the nav mark's <defs> block is missing")
    index.write_text(new)


def mark_body(mode: str = "light", ring_class: str = "") -> str:
    cls = f' class="{ring_class}"' if ring_class else ""
    return f'{cup_body(CUP[mode])}<path{cls} d="{plasma_path()}" fill="{PLASMA_RING[mode]}" fill-rule="evenodd"/>'


def mark(size: int = 64, mode: str = "light") -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'<title>Ignition</title>{mark_body(mode)}</svg>')


SPIN = ("@keyframes ign-stir{to{transform:rotate(360deg)}}"
        ".ign-plasma{transform-box:view-box;transform-origin:43.75% 50%;animation:ign-stir 30s linear infinite}"
        "@media (prefers-reduced-motion:reduce){.ign-plasma{animation:none}}")


def mark_animated(mode: str = "light") -> str:
    """For the brand page and anyone embedding the moving mark as an image."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
            f'<title>Ignition</title><style>{SPIN}</style>{mark_body(mode, "ign-plasma")}</svg>')


def favicon() -> str:
    """16 to 32 px: a fuller cup and a thicker ring so both survive the pixel grid; follows the
    browser's colour scheme so it reads on light and dark tab bars."""
    ring = plasma_path(radius=16, samples=8, **SHAPE_SMALL)
    hx, hy = HANDLE[0] + 0.5, HANDLE[1]
    cup = cup_body("var(--c)", handle=(hx, hy, 9.5, 4.5), r_cup=22.5)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><style>svg{{--c:{L["ink"]};--p:{PLASMA_RING["light"]}}}'
            f'@media (prefers-color-scheme:dark){{svg{{--c:{D["ink"]};--p:{PLASMA_RING["dark"]}}}}}</style>'
            f'{cup}<path d="{ring}" fill="var(--p)" fill-rule="evenodd"/></svg>')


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
    css = [":root{"]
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
        {"spectrum": SPECTRUM, "neutral": NEUTRAL, "plasma": PLASMA, "mark": {"cup": CUP, "plasma": PLASMA_RING}}, indent=1,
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
.big{{position:absolute;right:-92px;top:36px}}
.sp{{position:absolute;left:0;right:0;bottom:0;height:56px}}
.k{{font:600 22px "IBM Plex Sans";color:{SPECTRUM['d-alpha']['dark']};margin:56px 0 0}}
.v{{font:800 104px/1 Archivo,sans-serif;font-stretch:112%;letter-spacing:-.02em;margin:10px 0 14px}}
.m{{font-size:24px;color:{D['body-ink']}}} .m b{{color:{SPECTRUM['h-beta']['dark']};font-weight:600}}
h2{{font:800 60px/1 Archivo,sans-serif;font-stretch:112%;letter-spacing:-.02em;margin:58px 0 0;max-width:12em}}"""


def touch_icon() -> str:
    """180 px PNG for iOS home screens, which do not take SVG: the mark on a paper tile."""
    return (f'<!DOCTYPE html><html><head><style>html,body{{margin:0;width:180px;height:180px;background:{PAPER};'
            f'display:grid;place-items:center}}</style></head><body>{mark(128)}</body></html>')


def _shot(html: str, out: Path, width: int = 1200, height: int = 630) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html)
    subprocess.run(["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                    "--virtual-time-budget=5000", f"--window-size={width},{height}", f"--screenshot={out}", f"file://{f.name}"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def big_ring(opacity: float = 1.0) -> str:
    """The plasma ring alone, for the right edge of the social cards: both edges drawn as thin lines
    over a faint fill, so the headline keeps the attention."""
    c = PLASMA_RING["light"]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="560" height="560">'
            f'<g opacity="{opacity}"><path d="{plasma_path(32, 32, 30)}" fill="{c}" fill-opacity=".13" '
            f'fill-rule="evenodd" stroke="{c}" stroke-width=".55"/></g></svg>')


def og_home() -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{FONTS}<style>{CARD_CSS}</style></head><body>'
            f'<div class="c"><div class="dom">{mark(50, "dark")}<b>ignition<span>.cafe</span></b></div>'
            f'<h1>Point your agent at a star.</h1>'
            f'<p>Open leaderboards for fusion energy research. A pinned verifier re-runs every submission, '
            f'and the records live in a public git repository.</p></div>'
            f'<div class="big">{big_ring()}</div><div class="sp">{spectrum()}</div></body></html>')


def og_board(title: str, value: str, label: str, solver: str, when: str) -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{FONTS}<style>{CARD_CSS}'
            f'.big{{right:-250px;top:70px}}</style></head><body>'
            f'<div class="c"><div class="dom">{mark(50, "dark")}<b>ignition<span>.cafe</span></b></div>'
            f'<h2>{escape(title)}</h2><div class="k">{escape(label)}</div><div class="v">{escape(value)}</div>'
            f'<div class="m">Set by {escape(solver)}, {escape(when)}. <b>Re-run by the pinned verifier.</b></div></div>'
            f'<div class="big">{big_ring(0.8)}</div><div class="sp">{spectrum()}</div></body></html>')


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
    a = ap.parse_args()
    web = ROOT / "web"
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
