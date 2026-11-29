"""Generate the Ignition brand assets from one palette (scripts/brand_check.py).

The mark is a cup of coffee in side view, and its steam is plasma. Each of the three wisps is a
cross-section of a stellarator plasma, the median boundary of the S3 entries with three field
periods in the records (scripts/brand_plasma.json). A stellarator's cross-section changes shape as
you go round the machine; a tokamak's does not. The wisps are cuts at three toroidal angles, and
because a stellarator is symmetric under phi -> -phi with z -> -z, the outer two are mirror images:
the steam opens upward. In the interface the cutting planes move a little way round the machine and
back, so the wisps lean, bend and straighten like steam in a draught. They never turn a full circle.
The signature element is the emission spectrum of a D-T plasma and its helium ash: four lines at
their true positions between 400 and 700 nm. The four accent colours are named after those lines;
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
STEAM = {"light": SPECTRUM["d-alpha"]["light"], "dark": SPECTRUM["d-alpha"]["dark"]}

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


def section(frac: float, n: int = 32, ref: dict | None = None) -> list[tuple[float, float]]:
    """Boundary cross-section at toroidal angle frac * one field period, relative to the magnetic
    axis (the m = 0 terms), with z up."""
    ref = ref or REF
    rc, zs, nfp = ref["r_cos"], ref["z_sin"], ref["n_field_periods"]
    nn = (len(rc[0]) - 1) // 2
    ph = 2 * math.pi * frac / nfp
    r0 = sum(rc[0][j] * math.cos((j - nn) * nfp * ph) for j in range(len(rc[0])))
    z0 = -sum(zs[0][j] * math.sin((j - nn) * nfp * ph) for j in range(len(zs[0])))
    out = []
    for i in range(n):
        th = 2 * math.pi * i / n
        r = z = 0.0
        for m in range(len(rc)):
            for j in range(len(rc[0])):
                a = m * th - (j - nn) * nfp * ph
                r += rc[m][j] * math.cos(a)
                z += zs[m][j] * math.sin(a)
        out.append((r - r0, z - z0))
    return out


# ------------------------------------------------------------------ the mark, on a 64-unit grid
# Cup: a body with a rounded base and a ring handle joined to it by tangent fillets.
MUG = {"x0": 9, "x1": 43, "top": 32, "bottom": 58, "rb": 7, "hx": 44, "hy": 42, "ro": 7.2, "ri": 3.6, "rf": 1.6}
MUG_SMALL = {"x0": 7, "x1": 42, "top": 30, "bottom": 58, "rb": 6, "hx": 43.5, "hy": 41, "ro": 8.2, "ri": 4.6, "rf": 1.6}
# Steam: three wisps over the cup. At rest the outer two sit SPREAD of a field period either side
# of the middle one; in motion all three move SWAY either way, once every PERIOD_S seconds.
WISP_X, WISP_Y = (15, 26, 37), (18, 16, 18)
WISP_SIZE, SPREAD, SWAY, PERIOD_S = 12.0, 0.12, 0.18, 7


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
    """Largest distance of the boundary from the magnetic axis over a field period, so every wisp
    has the same scale."""
    return max(math.hypot(x, z) for k in range(60) for x, z in section(k / 60, 32))


EXTENT = _extent() if REF else 1.0


def wisp_fracs(t: float) -> tuple[float, float, float]:
    """Toroidal angles of the three cuts, in field periods, at time t in cycles (0 is the rest pose).
    The left and right cuts are -phi and +phi of each other at rest; the steam opens upward."""
    s = SWAY * math.sin(2 * math.pi * t)
    return SPREAD + s, s, -SPREAD + s


def wisp_path(frac: float, i: int, n: int = 32) -> str:
    k = WISP_SIZE / EXTENT
    return _spline([(WISP_X[i] + k * x, WISP_Y[i] - k * z) for x, z in section(frac, n)])


def mug_path(g: dict = MUG) -> str:
    """Body and handle as one outline, the handle's hole as a second subpath (even-odd)."""
    x0, x1, top, bottom, rb = g["x0"], g["x1"], g["top"], g["bottom"], g["rb"]
    hx, hy, ro, ri, rf = g["hx"], g["hy"], g["ro"], g["ri"], g["rf"]
    dx = x1 + rf - hx
    dy = math.sqrt((ro + rf) ** 2 - dx * dx)
    if not (hy - dy >= top + 0.5 and hy + dy <= bottom - rb):
        raise ValueError("the handle's fillets must meet the straight part of the cup's side")
    k = ro / (ro + rf)
    u1 = (hx + dx * k, hy - dy * k)
    u2 = (hx + dx * k, hy + dy * k)
    body = (f"M{_f(x0)} {_f(top)}H{_f(x1)}V{_f(hy - dy)}"
            f"A{_f(rf)} {_f(rf)} 0 0 0 {_f(u1[0])} {_f(u1[1])}"
            f"A{_f(ro)} {_f(ro)} 0 1 1 {_f(u2[0])} {_f(u2[1])}"
            f"A{_f(rf)} {_f(rf)} 0 0 0 {_f(x1)} {_f(hy + dy)}"
            f"V{_f(bottom - rb)}A{_f(rb)} {_f(rb)} 0 0 1 {_f(x1 - rb)} {_f(bottom)}H{_f(x0 + rb)}"
            f"A{_f(rb)} {_f(rb)} 0 0 1 {_f(x0)} {_f(bottom - rb)}Z")
    hh = math.sqrt(ri * ri - (x1 - hx) ** 2)  # where the hole's circle crosses the cup's side
    hole = f"M{_f(x1)} {_f(hy - hh)}A{_f(ri)} {_f(ri)} 0 {1 if hx > x1 else 0} 1 {_f(x1)} {_f(hy + hh)}Z"
    return body + hole


def mark_body(mode: str = "light", t: float = 0.0) -> str:
    wisps = "".join(f'<path d="{wisp_path(f, i)}" fill="{STEAM[mode]}"/>' for i, f in enumerate(wisp_fracs(t)))
    return f'<path d="{mug_path()}" fill="{CUP[mode]}" fill-rule="evenodd"/>{wisps}'


def mark(size: int = 64, mode: str = "light") -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'<title>Ignition</title>{mark_body(mode)}</svg>')


def mark_animated(mode: str = "light", frames: int = 12, points: int = 24) -> str:
    """The moving mark as a standalone file. Browsers that animate the d property (Chrome, Firefox)
    play it; others, and anyone who asks for less motion, see the rest pose."""
    keys, wisps = [], []
    for i in range(3):
        steps = "".join(f'{100 * k / frames:.4g}%{{d:path("{wisp_path(wisp_fracs(k / frames)[i], i, points)}")}}'
                        for k in range(frames + 1))
        keys.append(f"@keyframes w{i}{{{steps}}}")
        wisps.append(f'<path class="w{i}" d="{wisp_path(wisp_fracs(0)[i], i, points)}" fill="{STEAM[mode]}"/>')
    css = ("".join(keys) + "".join(f".w{i}{{animation:w{i} {PERIOD_S}s linear infinite}}" for i in range(3))
           + "@media (prefers-reduced-motion:reduce){.w0,.w1,.w2{animation:none}}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
            f'<title>Ignition</title><style>{css}</style>'
            f'<path d="{mug_path()}" fill="{CUP[mode]}" fill-rule="evenodd"/>{"".join(wisps)}</svg>')


def favicon() -> str:
    """16 to 32 px: the mark on an ink tile, so it reads on light and dark tab bars alike, with a
    bigger handle and hole."""
    wisps = "".join(f'<path d="{wisp_path(f, i)}" fill="{STEAM["dark"]}"/>' for i, f in enumerate(wisp_fracs(0)))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="13" '
            f'fill="{INK}"/><g transform="translate(4 1) scale(.9)"><path d="{mug_path(MUG_SMALL)}" '
            f'fill="{D["ink"]}" fill-rule="evenodd"/>{wisps}</g></svg>')


def inline_data() -> dict:
    """What the interface needs to draw the moving wisps: the same plasma, layout and timing."""
    return {"src": REF["source"], "rc": REF["r_cos"], "zs": REF["z_sin"], "nfp": REF["n_field_periods"],
            "k": round(WISP_SIZE / EXTENT, 6),
            "x": WISP_X, "y": WISP_Y, "spread": SPREAD, "sway": SWAY, "period": PERIOD_S}


def inline_defs() -> str:
    """The shapes and data web/index.html draws the nav, footer and Brand page marks from."""
    wisps = "".join(f'<path id="ign-w{i}" d="{wisp_path(f, i)}"/>' for i, f in enumerate(wisp_fracs(0)))
    data = json.dumps(inline_data(), separators=(",", ":"))
    return (f'<defs><path id="ign-cup" d="{mug_path()}" fill-rule="evenodd"/>{wisps}</defs>'
            f'<script type="application/json" id="ign-plasma">{data}</script>')


def write_inline(index: Path) -> None:
    html = index.read_text()
    new, n = re.subn(r'<defs><path id="ign-cup".*?</script>', lambda _: inline_defs(), html, count=1, flags=re.S)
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
        {"spectrum": SPECTRUM, "neutral": NEUTRAL, "plasma": PLASMA, "mark": {"cup": CUP, "steam": STEAM}}, indent=1,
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
    wisps = "".join(f'<path d="{wisp_path(f, i, 48)}" fill="{STEAM["dark"]}"/>' for i, f in enumerate(wisp_fracs(0)))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'<path d="{mug_path()}" fill="{D["rule"]}" fill-rule="evenodd"/>{wisps}</svg>')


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
