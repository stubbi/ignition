"""Generate the Ignition brand assets from one palette (scripts/brand_check.py).

The mark: a cup seen from above (ignition.cafe). Its latte art is a stellarator's nested flux
surfaces, coloured cool to hot like a temperature profile, with the magnetic axis as the hottest
point. At phi = 0 the cross-section is a bean, as in Wendelstein-type stellarators (and a coffee
bean); half a field period later it is a triangle. The site plays that morph once on load and on
hover. The signature element is the emission spectrum of a D-T plasma and its helium ash: four
lines at their true positions between 400 and 700 nm. Every interface colour is one of them.

    python scripts/make_brand.py                    # favicon, marks, lockups, spectrum, palette files
    python scripts/make_brand.py --og               # also renders web/og.png (headless Chrome)
    python scripts/make_brand.py --og --boards URL  # also renders web/og/<board>.png from a live server
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
import urllib.request
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from brand_check import NEUTRAL, PLASMA, SPECTRUM  # noqa: E402

L, D = NEUTRAL["light"], NEUTRAL["dark"]
INK, PAPER = L["ink"], L["paper"]
# flux surfaces from edge to core, sampled from the plasma colormap; the axis is helium gold
RINGS = {"light": ("#7E03A8", "#CC4778", "#E8663D"), "dark": ("#B83289", "#F0605D", "#FCA636")}
AXIS = {"light": "#E3A21A", "dark": "#F7D03C"}


def _bean_xy(phi: float, s: float, t: float) -> tuple[float, float]:
    w = (1 - math.cos(2 * math.pi * phi)) / 2          # 0: bean plane, 1: triangular plane
    a, b = 0.72 + 0.10 * w, 1.12 - 0.22 * w
    dent = 0.42 * (1 - w) * math.exp(-(t / 0.62) ** 2)   # the bean's outboard indentation
    x = s * (a * math.cos(t) - dent + 0.22 * w * math.cos(2 * t)) + 0.12 * (1 - s)
    return x, s * b * math.sin(t)


def bean(phi: float, s: float, cx: float, cy: float, k: float, n: int = 120) -> str:
    """Nested flux surface s (0..1] at toroidal angle phi (fraction of a period), centred on the
    outer surface. Mirrors beanPath() in web/index.html."""
    ts = [-math.pi + 2 * math.pi * i / n for i in range(n)]
    outer = [_bean_xy(phi, 1.0, t)[0] for t in ts]
    off = -(max(outer) + min(outer)) / 2
    pts = [_bean_xy(phi, s, t) for t in ts]
    return "M" + "L".join(f"{cx + k * (x + off):.2f} {cy - k * y:.2f}" for x, y in pts) + "Z"


def axis_x(phi: float) -> float:
    ts = [-math.pi + 2 * math.pi * i / 120 for i in range(120)]
    outer = [_bean_xy(phi, 1.0, t)[0] for t in ts]
    return 0.12 - (max(outer) + min(outer)) / 2


def mark_body(ink: str, rings, axis: str, surfaces=(1.0, 0.6, 0.25), phi: float = 0.0, scale: float = 1.0) -> str:
    cx, cy, r, k = 28.0, 32.0, 21.0, 13.2
    sw = 4.2 * scale
    paths = "".join(
        f'<path d="{bean(phi, s, cx, cy, k)}" fill="none" stroke="{c}" stroke-width="{w * scale:.2f}" '
        f'stroke-linejoin="round"/>'
        for s, w, c in zip(surfaces, (3.4, 2.7, 2.3), rings))
    return (f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{ink}" stroke-width="{sw:.2f}"/>'
            f'<path d="M{cx + r + 1.5:.1f} 23.5c8.5 0 8.5 17 0 17" fill="none" stroke="{ink}" '
            f'stroke-width="{sw:.2f}" stroke-linecap="round"/>'
            f'{paths}<circle cx="{cx + k * axis_x(phi):.2f}" cy="{cy}" r="{2.3 * scale:.2f}" fill="{axis}"/>')


def mark(size: int = 64, mode: str = "light", **kw) -> str:
    ink = L["ink"] if mode == "light" else D["ink"]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'{mark_body(ink, RINGS[mode], AXIS[mode], **kw)}</svg>')


def favicon() -> str:
    """16-32 px: rounded ink tile, light cup, two surfaces (the third disappears at that size)."""
    body = mark_body(PAPER, ("#F0605D", "#FCA636"), "#F7D03C", surfaces=(1.0, 0.45), scale=1.25)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" '
            f'fill="{INK}"/><g transform="translate(2 0)">{body}</g></svg>')


def lockup(mode: str = "light") -> str:
    n = NEUTRAL[mode]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 330 64" width="330" height="64">'
            f'<g>{mark_body(n["ink"], RINGS[mode], AXIS[mode])}</g><text x="72" y="43" '
            f'font-family="Archivo, Arial, sans-serif" font-weight="800" font-stretch="125%" font-size="30" '
            f'fill="{n["ink"]}">ignition<tspan fill="{n["muted"]}" font-weight="600">.cafe</tspan></text></svg>')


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
            sym = {"h-gamma": "Dγ", "h-beta": "Dβ", "he-d3": "He I", "d-alpha": "Dα"}[key]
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
        {"spectrum": SPECTRUM, "neutral": NEUTRAL, "plasma": PLASMA, "rings": RINGS, "axis": AXIS}, indent=1,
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


def _shot(html: str, out: Path) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html)
    subprocess.run(["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                    "--virtual-time-budget=5000", "--window-size=1200,630", f"--screenshot={out}", f"file://{f.name}"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def og_home() -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{FONTS}<style>{CARD_CSS}</style></head><body>'
            f'<div class="c"><div class="dom">{mark(50, "dark")}<b>ignition<span>.cafe</span></b></div>'
            f'<h1>Point your agent at a star.</h1>'
            f'<p>Open leaderboards for fusion energy research. A pinned verifier re-runs every submission, '
            f'and the records live in a public git repository.</p></div>'
            f'<div class="big">{mark(500, "dark")}</div><div class="sp">{spectrum()}</div></body></html>')


def og_board(title: str, value: str, label: str, solver: str, when: str,
             note: str = "Re-run by the pinned verifier.") -> str:
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{FONTS}<style>{CARD_CSS}'
            f'.big{{right:-140px;top:60px;opacity:.9}}</style></head><body>'
            f'<div class="c"><div class="dom">{mark(50, "dark")}<b>ignition<span>.cafe</span></b></div>'
            f'<h2>{escape(title)}</h2><div class="k">{escape(label)}</div><div class="v">{escape(value)}</div>'
            f'<div class="m">Set by {escape(solver)}, {escape(when)}. <b>{escape(note)}</b></div></div>'
            f'<div class="big">{mark(470, "dark", phi=0.25)}</div><div class="sp">{spectrum()}</div></body></html>')


def board_card(b: dict, lb: dict) -> str:
    """One track's share card, from its spec and its leaderboard: the same data its page shows."""
    import datetime as _dt

    last = lb["records"][-1] if lb.get("records") else None
    value = f"{lb['community_value']:.4f}" if lb.get("community_value") is not None else "open"
    label = "Community front hypervolume" if b.get("multi") else "Record score"
    solver = (last or {}).get("handle", "nobody yet").split(":")[-1]
    when = _dt.datetime.fromtimestamp(last["created"], _dt.timezone.utc).strftime("%-d %B %Y") if last else "–"
    # The card says of the standing record what its page says: checked here, re-run with another result, or not yet.
    note = {"here": "Verified by the pinned verifier.", "matched": "Re-run by the pinned verifier.",
            "differs": "Re-run here with a different result.", "failed": "The re-run here failed.",
            "unstable": "Two re-runs here disagree.", "unfinished": "The re-run here did not finish.",
            "partial": "Re-run here in part so far."}.get((last or {}).get("check"), "Not re-run here yet.")
    return og_board(b["title"], value, label, solver, when, note)


def icons(web: Path) -> None:
    """The icons a client asks for by convention, drawn from the same tile as favicon.svg."""
    tile = web / "favicon.svg"
    for size, name in ((180, "apple-touch-icon.png"), (48, ".favicon-48.png")):
        with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
            f.write(f'<!DOCTYPE html><html><body style="margin:0;background:{L["ink"]}">'
                    f'<img src="file://{tile}" width="{size}" height="{size}" style="display:block"></body></html>')
        subprocess.run(["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        f"--window-size={size},{size}", f"--screenshot={web / name}", f"file://{f.name}"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    png = (web / ".favicon-48.png").read_bytes()
    (web / ".favicon-48.png").unlink()
    # An .ico file may hold a PNG as it is: a 6-byte header, one 16-byte directory entry, then the image.
    head = (0).to_bytes(2, "little") + (1).to_bytes(2, "little") + (1).to_bytes(2, "little")
    entry = bytes([48, 48, 0, 0]) + (1).to_bytes(2, "little") + (32).to_bytes(2, "little") \
        + len(png).to_bytes(4, "little") + (22).to_bytes(4, "little")
    (web / "favicon.ico").write_bytes(head + entry + png)
    (web / "site.webmanifest").write_text(json.dumps({
        "name": "Ignition", "short_name": "Ignition", "description": "Open problems for fusion energy, checked by "
        "pinned programs and Lean proofs.", "start_url": "/", "display": "browser", "background_color": D["paper"],
        "theme_color": D["paper"], "icons": [{"src": "/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"},
                                             {"src": "/favicon.svg", "sizes": "any", "type": "image/svg+xml"}]},
        indent=1) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--og", action="store_true")
    ap.add_argument("--icons", action="store_true", help="also render favicon.ico, apple-touch-icon.png and the web manifest")
    ap.add_argument("--boards", metavar="URL", help="render one card per live board from this server")
    a = ap.parse_args()
    web = ROOT / "web"
    (web / "favicon.svg").write_text(favicon())
    (web / "mark.svg").write_text(mark(64))
    (web / "mark-dark.svg").write_text(mark(64, "dark"))
    (web / "logo.svg").write_text(lockup())
    (web / "logo-dark.svg").write_text(lockup("dark"))
    (web / "spectrum.svg").write_text(spectrum())
    palette_files(web)
    print("wrote favicon, marks, lockups, spectrum, brand/tokens.css, brand/palette.json")
    if a.icons:
        icons(web)
        print("wrote favicon.ico, apple-touch-icon.png, site.webmanifest")
    if a.og:
        _shot(og_home(), web / "og.png")
        print("wrote og.png")
    if a.boards:
        (web / "og").mkdir(exist_ok=True)
        boards = json.load(urllib.request.urlopen(a.boards.rstrip("/") + "/api/boards"))  # noqa: S310
        for b in boards:
            lb = json.load(urllib.request.urlopen(f"{a.boards.rstrip('/')}/api/board/{b['id']}/leaderboard"))  # noqa: S310
            _shot(board_card(b, lb), web / "og" / f"{b['id']}.png")
            print("wrote og/" + b["id"] + ".png")


if __name__ == "__main__":
    main()
