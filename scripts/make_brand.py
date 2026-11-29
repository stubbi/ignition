"""Generate the Ignition brand assets from one palette (scripts/brand_check.py).

The mark is a trefoil knot: the knot that a magnetic field line traces on a torus when it closes after two turns
round the machine and three round the plasma (rotational transform 3/2). It is drawn in ink as a ribbon of one
width that stops short where it passes under itself, with one drawing per size (large, 32 px, 16 px) whose breaks
land on clear pixels. scripts/brand_knot.py draws them and the bead's path into scripts/brand_knot.json; this
script reads that file and needs only the standard library. The bead, a particle following the field line, is
the mark's one colour, Dalpha. In motion it runs once round the knot every LAP_S seconds and passes under the
ribbon at the crossings; when still, it rests on the upper strand of the top crossing. The signature element is
the emission spectrum of a D-T plasma and its helium ash: four lines at their true positions between 400 and
700 nm. The four accent colours are named after those lines; their hues are chosen for contrast on our grounds,
not measured from the lines.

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
from brand_check import MARK, NEUTRAL, PLASMA, SPECTRUM  # noqa: E402

L, D = NEUTRAL["light"], NEUTRAL["dark"]
INK, PAPER = L["ink"], L["paper"]

# ------------------------------------------------------------------ the mark, on a 64-unit grid
KNOT = json.loads((ROOT / "scripts" / "brand_knot.json").read_text())
KNOT_FILL, BEAD_FILL = MARK["knot"], MARK["bead"]
LAP_S = KNOT["lap_s"]
MOTION_FILE = "/brand/mark-motion.svg"


def _f(v: float, nd: int = 2) -> str:
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def drawing_for(size: int) -> str:
    """The drawing made for a pixel size: s16 for the icon, s32 up to 32 px, the large one above."""
    return "s16" if size <= 16 else "s32" if size <= 32 else "large"


def knot_body(name: str, knot: str, bead: str) -> str:
    """The still mark for files, on any ground: the ribbon with the bead's casing cut out, and the bead."""
    k = KNOT[name]
    (x, y), r = k["rest"], _f(k["bead"] / 2)
    return (f'<path fill="{knot}" fill-rule="evenodd" d="{k["d_still"]}"/>'
            f'<circle fill="{bead}" cx="{_f(x)}" cy="{_f(y)}" r="{r}"/>')


def page_body(name: str) -> str:
    """The still mark for web/index.html: the whole ribbon, and the bead with a casing painted in the ground
    colour, so the moving bead can take over from it; coloured by the page's CSS."""
    k = KNOT[name]
    (x, y) = k["rest"]
    return (f'<path class="ign-k" d="{k["d"]}"/><circle class="ign-still-c" cx="{_f(x)}" cy="{_f(y)}" '
            f'r="{_f(k["bead"] / 2 + k["casing"])}"/><circle class="ign-still" cx="{_f(x)}" cy="{_f(y)}" '
            f'r="{_f(k["bead"] / 2)}"/>')


def mark(size: int = 64, mode: str = "light") -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'<title>Ignition</title>{knot_body(drawing_for(size), KNOT_FILL[mode], BEAD_FILL[mode])}</svg>')


def mark_small(mode: str = "light") -> str:
    """The small mark (16 to 32 px) without the icon's tile, for grounds you control."""
    return mark(32, mode)


def favicon() -> str:
    """16 to 32 px: the 16 px knot, light on an ink tile, so it reads on light and dark tab bars alike."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="13" '
            f'fill="{INK}"/>{knot_body("s16", KNOT_FILL["dark"], BEAD_FILL["dark"])}</svg>')


def _path_frames(size: str, unit: str) -> str:
    """Keyframes that move the bead along the knot's centreline, held one step each (step-end), so the page
    redraws the bead only when it moves on; it shrinks to nothing where it passes under the ribbon. In the page
    (unit %) the bead is an HTML box whose translate is a percentage of its own width; in the standalone file
    (unit px) it is an SVG circle."""
    k = KNOT[size]
    box = k["bead"] + 2 * k["casing"]  # the box is the bead with its casing
    pts, scale = k["path"] + k["path"][:1], k["scale"] + k["scale"][:1]
    n = len(pts) - 1
    out = []
    for i, ((x, y), sc) in enumerate(zip(pts, scale)):
        move = (f"translate({_f((x - box / 2) / box * 100, 1)}%,{_f((y - box / 2) / box * 100, 1)}%)" if unit == "%"
                else f"translate({_f(x)}px,{_f(y)}px)")
        out.append(f"{_f(100 * i / n, 3)}%{{transform:{move}{f' scale({_f(sc)})' if sc < 1 else ''}}}")
    return "".join(out)


def motion_file() -> str:
    """What the page needs to move the bead, fetched once motion is on: per drawing, keyframes for its path, in
    which it shrinks to nothing where it passes under the ribbon. Played on the compositor: transform only, no
    clips."""
    css = []
    for size, c in (("large", "l"), ("s32", "s")):
        k = KNOT[size]
        box = k["bead"] + 2 * k["casing"]
        bead, inset = _f(100 * box / 64, 3), _f(100 * k["casing"] / box, 2)
        css.append(f"@keyframes ign-p{c}{{{_path_frames(size, '%')}}}"
                   f".ign-win.{c} i{{width:{bead}%;height:{bead}%;animation-name:ign-p{c}}}"
                   f".ign-win.{c} i::before{{inset:{inset}%}}")
    css.append(f".ign-win i{{animation-duration:{LAP_S}s;animation-timing-function:step-end;"
               "animation-iteration-count:infinite;animation-delay:var(--ign-t0,0s)}")
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0"><style>{"".join(css)}</style></svg>'


def mark_animated(mode: str = "light") -> str:
    """The moving mark as a standalone file: the bead runs round the knot once every LAP_S seconds and shrinks to
    nothing where it passes under the ribbon; its casing is a moving mask on the ribbon, so the file works on any
    ground. Anyone who asks for less motion sees the bead at rest."""
    k = KNOT["large"]
    r, rc, bead = _f(k["bead"] / 2), _f(k["bead"] / 2 + k["casing"]), BEAD_FILL[mode]
    css = (f"@keyframes p{{{_path_frames('large', 'px')}}}"
           f".b{{animation:{LAP_S}s step-end infinite p}}.r{{display:none}}"
           f"@media (prefers-reduced-motion:reduce){{.b,.k{{display:none}}.r{{display:inline}}}}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
            f'<title>Ignition</title><style>{css}</style><defs>'
            f'<mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="64" height="64">'
            f'<path d="M0 0H64V64H0Z" fill="#fff"/><circle class="b" r="{rc}"/></mask></defs>'
            f'<g class="r">{knot_body("large", KNOT_FILL[mode], bead)}</g>'
            f'<path class="k" fill="{KNOT_FILL[mode]}" mask="url(#m)" d="{k["d"]}"/>'
            f'<circle class="b" r="{r}" fill="{bead}"/></svg>')


def inline_data() -> dict:
    """What the interface needs to move the mark: where the bead's file is, and the time for a lap."""
    return {"motion": MOTION_FILE, "lap": LAP_S}


def inline_defs() -> str:
    """The shapes and data web/index.html draws the nav, footer and Brand page marks from: the 32 px drawing
    (#ign-s) and the large one (#ign-l), each with its bead at rest, coloured by the page's CSS."""
    marks = f'<g id="ign-s">{page_body("s32")}</g><g id="ign-l">{page_body("large")}</g>'
    data = json.dumps(inline_data(), separators=(",", ":"))
    return f'<defs>{marks}</defs><script type="application/json" id="ign-knot">{data}</script>'


def write_inline(index: Path) -> None:
    html = index.read_text()
    new, n = re.subn(r'<defs><(?:path|g) id="ign-s".*?</script>', lambda _: inline_defs(), html, count=1, flags=re.S)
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
            f'<title>ignition.cafe</title>{knot_body("large", KNOT_FILL[mode], BEAD_FILL[mode])}'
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
        {"spectrum": SPECTRUM, "neutral": NEUTRAL, "plasma": PLASMA, "mark": {"knot": KNOT_FILL, "bead": BEAD_FILL}}, indent=1,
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
    """The mark for the social cards."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'{knot_body("large", KNOT_FILL["dark"], BEAD_FILL["dark"])}</svg>')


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
    a = ap.parse_args()
    web = ROOT / "web"
    (web / "favicon.svg").write_text(favicon())
    (web / "mark.svg").write_text(mark(64))
    (web / "mark-dark.svg").write_text(mark(64, "dark"))
    (web / "mark-small.svg").write_text(mark_small())
    (web / "mark-small-dark.svg").write_text(mark_small("dark"))
    (web / "brand").mkdir(exist_ok=True)
    (web / "brand" / "mark-motion.svg").write_text(motion_file())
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
