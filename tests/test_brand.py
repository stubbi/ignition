"""The brand assets in web/ are exactly what scripts/make_brand.py draws, and the mark keeps the properties its
design depends on: an ink trefoil whose crossings survive thresholding at 32 px (the upper strand unbroken, the
lower one broken by at least 2 device pixels on each side) and whose lobes stay open, no lobe pointing down and
no mirror symmetry (so it is not read as a triquetra or a biohazard sign), one colour in the bead, which rides
the ribbon with ink on both sides of it, passes under it at the crossings and rests away from every crossing when still,
motion that runs on the compositor with one timing everywhere, a pause control, a still mark under reduced
motion, a small inline footprint, true wording, and an icon that reads on light and dark tab bars."""

import gzip
import importlib.util
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
sys.path.insert(0, str(Path(__file__).parent))
import svg_mask as sm  # noqa: E402

spec = importlib.util.spec_from_file_location("make_brand", ROOT / "scripts" / "make_brand.py")
mb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mb)
HTML = (WEB / "index.html").read_text()
BOX = (0, 0, 64, 64)
SIZES = ("large", "s32")


def test_assets_match_the_generator():
    expected = {"favicon.svg": mb.favicon(), "mark.svg": mb.mark(64), "mark-dark.svg": mb.mark(64, "dark"),
                "mark-small.svg": mb.mark_small(), "mark-small-dark.svg": mb.mark_small("dark"),
                "brand/mark-motion.svg": mb.motion_file(),
                "mark-animated.svg": mb.mark_animated(), "mark-animated-dark.svg": mb.mark_animated("dark"),
                "logo.svg": mb.lockup(), "logo-dark.svg": mb.lockup("dark")}
    stale = [name for name, svg in expected.items() if (WEB / name).read_text() != svg]
    assert not stale, f"run python scripts/make_brand.py: {stale} are out of date"


def test_nav_draws_the_same_shapes_and_timing():
    assert mb.inline_defs() in HTML, "run python scripts/make_brand.py: the nav mark differs from the assets"
    data = json.loads(re.search(r'<script type="application/json" id="ign-knot">(.*?)</script>', HTML).group(1))
    assert data == {"motion": "/brand/mark-motion.svg", "lap": mb.LAP_S}
    assert f".ign-win i{{animation-duration:{mb.LAP_S}s;" in mb.motion_file()
    assert f".b{{animation:{mb.LAP_S}s step-end infinite p}}" in mb.mark_animated()
    assert "IGN ? IGN.lap" in HTML, "the Brand page must read the timing from the mark's data"


def test_motion_is_shipped_not_computed_in_the_page():
    assert "fetch(IGN.motion)" in HTML and "(window.requestIdleCallback || setTimeout)(load)" in HTML
    script = HTML[HTML.index("/* ---------- the mark"):HTML.index("/* ---------- search")]
    for name in ("Math.atan2", "Math.sin", "crossings", "setInterval(", "setTimeout("):
        assert name not in script, name
    # One deferred start per mark (two frames, so the compositor takes the animations), and no frame loop.
    assert script.count("requestAnimationFrame(") == 2 and "requestAnimationFrame(() => requestAnimationFrame(() =>" in script


# ------------------------------------------------------------------ the knot
def _mask(size: str, px: int = 512) -> np.ndarray:
    return sm.fill(sm.polygons(mb.KNOT[size]["d"]), BOX, (px, px))


def _at(m: np.ndarray, x: float, y: float) -> bool:
    n = m.shape[0]
    return bool(m[min(n - 1, max(0, int(y * n / 64))), min(n - 1, max(0, int(x * n / 64)))])


def _direction(size: str, frac: float) -> tuple[float, float]:
    path = mb.KNOT[size]["path"]
    n = len(path)
    a, b = path[round(frac * n - 2) % n], path[round(frac * n + 2) % n]
    d = math.dist(a, b)
    return (b[0] - a[0]) / d, (b[1] - a[1]) / d


def test_the_knot_is_a_trefoil():
    # Three crossings met over, under, over, under... along the line: the only alternating knot with three.
    for size in SIZES:
        cr = mb.KNOT[size]["crossings"]
        assert len(cr) == 3, size
        events = sorted([(c["over"], "o") for c in cr] + [(c["under"], "u") for c in cr])
        kinds = "".join(k for _, k in events)
        assert kinds in ("ououou", "uououo"), f"{size}: the crossings do not alternate ({kinds})"


def _coverage(size: str, px: int, ss: int = 8) -> np.ndarray:
    """How much of each device pixel the drawing covers at px pixels, by supersampling."""
    m = sm.fill(sm.polygons(mb.KNOT[size]["d"]), BOX, (px * ss, px * ss))
    return m.reshape(px, ss, px, ss).mean(axis=(1, 3))


def test_the_breaks_land_on_clear_pixels():
    # Along the lower strand, between the upper strand and the cut end, count the device pixels at most a quarter
    # covered. The round-8 drawing had one such pixel in its worst break at 32 px, and viewers saw the crossings
    # merge into a blob.
    for size, px, least in (("s32", 32, 3), ("s32", 64, 5), ("s16", 16, 1), ("s16", 32, 2), ("large", 64, 3)):
        cov = _coverage(size, px)
        for x0, y0, x1, y1 in mb.KNOT[size]["breaks"]:
            hit = {(int(min(px - 1, (y0 + t * (y1 - y0)) * px / 64)), int(min(px - 1, (x0 + t * (x1 - x0)) * px / 64)))
                   for t in np.linspace(0, 1, 200)}
            clear = sum(cov[i, j] <= 0.25 for i, j in hit)
            assert clear >= least, f"{size} at {px} px: a break has {clear} clear pixels, needs {least}"


def _along(size: str, frac: float, t: float) -> tuple[float, float]:
    """A point on the bead's path at lap fraction frac + t (t in path steps), interpolated."""
    path = mb.KNOT[size]["path"]
    n = len(path)
    f = frac * n + t
    i, u = math.floor(f), f - math.floor(f)
    a, b = path[i % n], path[(i + 1) % n]
    return a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])


def test_the_crossings_survive_thresholding():
    # Render the 32 px drawing at 1x (and at 2x), threshold at half coverage, then at each crossing: the upper
    # strand is ink all the way through, and the lower one runs on ground for at least 2 device pixels on each
    # side of it. Round 9's drawing kept 2.2 px at the worst break; viewers still saw the crossings fill in.
    for px, least in ((32, 2.5), (64, 5.0)):
        ink = _coverage("s32", px) >= 0.5
        k = mb.KNOT["s32"]
        for c in k["crossings"]:
            for t in np.linspace(-1.5, 1.5, 61):
                x, y = _along("s32", c["over"], t)
                assert ink[int(y * px / 64), int(x * px / 64)], f"the upper strand breaks at {c['at']} at {px} px"
            for step in (-1, 1):
                t = 0.0
                while ink[int(_along("s32", c["under"], t)[1] * px / 64), int(_along("s32", c["under"], t)[0] * px / 64)]:
                    t += step * 0.02
                start = t
                while not ink[int(_along("s32", c["under"], t)[1] * px / 64), int(_along("s32", c["under"], t)[0] * px / 64)]:
                    t += step * 0.02
                length = math.dist(_along("s32", c["under"], start), _along("s32", c["under"], t)) * px / 64
                assert length >= least, f"the lower strand's break at {c['at']} is {length:.1f} px at {px} px"


def test_the_breaks_and_the_ribbon_read_at_32_px():
    # At 32 px one unit is half a pixel. Along the lower strand, the break on each side of the upper one must be
    # at least 5 units (2.5 px) in the 32 px drawing and 3 units in the large one.
    for size, least in (("s32", 5.0), ("large", 3.0)):
        k = mb.KNOT[size]
        assert k["width"] >= (9 if size == "s32" else 7)
        m = _mask(size)
        for c in k["crossings"]:
            dx, dy = _direction(size, c["under"])
            for sign in (-1, 1):
                runs, inside, t = [], True, 0.0
                while t < 20:
                    x, y = c["at"][0] + sign * t * dx, c["at"][1] + sign * t * dy
                    now = _at(m, x, y)
                    if now != inside:
                        runs.append(t)
                        inside = now
                    t += 0.05
                assert len(runs) >= 2, f"{size}: no break at {c['at']}"
                assert runs[1] - runs[0] >= least, f"{size}: the break at {c['at']} is {runs[1] - runs[0]:.2f} units"


def test_the_lobes_stay_open_at_32_px():
    m = _mask("s32")
    for lobe in mb.KNOT["s32"]["lobes"]:
        dx, dy = math.cos(math.radians(lobe)), -math.sin(math.radians(lobe))
        cells = [_at(m, 32 + t * dx, 32 + t * dy) for t in np.arange(0, 32, 0.05)]
        last = max(i for i, v in enumerate(cells) if v)
        outer = last
        while outer > 0 and cells[outer]:
            outer -= 1
        hole = outer
        while hole > 0 and not cells[hole]:
            hole -= 1
        assert (outer - hole) * 0.05 >= 6, f"the lobe at {lobe} degrees closes to {(outer - hole) * 0.05:.1f} units"


def test_no_lobe_points_down_and_no_mirror_symmetry():
    # The triquetra and the biohazard sign stand on a vertical axis of symmetry, with a lobe straight up or down.
    for size in (*SIZES, "s16"):
        lobes = mb.KNOT[size]["lobes"]
        assert len(lobes) == 3
        assert all(abs((a - 270 + 180) % 360 - 180) > 30 for a in lobes), f"{size}: a lobe points down ({lobes})"
        m = sm.normalise(_mask(size, 256))
        assert sm.iou(m, m[:, ::-1]) < 0.9, f"{size}: the knot is nearly symmetric about a vertical axis"


def test_the_bead_stays_on_the_knot_and_dives_under_at_the_crossings():
    for size in SIZES:
        k = mb.KNOT[size]
        m, n = _mask(size), len(k["path"])
        scale = k["scale"]
        assert len(scale) == n and all(0 <= v <= 1 for v in scale)
        # Where it is drawn at full size, the bead's centre is on the ribbon.
        off = [i for i, (x, y) in enumerate(k["path"]) if scale[i] == 1 and not _at(m, x, y)]
        assert not off, f"{size}: the bead leaves the ribbon at steps {off}"
        for c in k["crossings"]:
            at = round(c["under"] * n) % n
            assert scale[at] == 0, f"{size}: the bead shows where it passes under at {c['at']}"
            assert scale[round(c["over"] * n) % n] == 1, f"{size}: the bead shrinks where it passes over at {c['at']}"
        hidden = sum(v == 0 for v in scale) / n
        assert hidden <= 0.35, f"{size}: the bead is hidden for {hidden:.0%} of the lap"


def test_the_bead_rides_the_ribbon_away_from_every_crossing():
    # On a lobe's tip, or beside a break, viewers read the bead as an eye or as a strand's end.
    for size in (*SIZES, "s16"):
        k = mb.KNOT[size]
        ends = [b[:2] for b in k["breaks"]] + [b[2:] for b in k["breaks"]] + [c["at"] for c in k["crossings"]]
        assert min(math.dist(k["rest"], e) for e in ends) >= 1.2 * k["width"], f"{size}: the bead is near a crossing"
        assert _at(_mask(size), *k["rest"]), f"{size}: the bead is not on the ribbon"
        rows = np.flatnonzero(_mask(size).any(axis=1)) * 64 / 512
        assert k["rest"][1] >= rows.max() - 0.25 * (rows.max() - rows.min()), f"{size}: the bead is not near the bottom"
        assert 0.7 * k["width"] <= k["bead"] <= 0.9 * k["width"] and "casing" not in k, size
        if "path" in k:
            assert math.dist(k["path"][0], k["rest"]) < 0.5, f"{size}: the lap does not start where the bead rests"
    for name in ("mark.svg", "mark-small.svg", "favicon.svg", "logo.svg"):
        assert f'fill="{mb.BEAD_FILL["light" if name != "favicon.svg" else "dark"]}" cx=' in (WEB / name).read_text(), name
    defs = mb.inline_defs()
    assert defs.count('class="ign-still"') == 2 and "ign-still-c" not in defs + HTML
    assert defs.count('class="ign-k"') == 2
    assert ".ign-on{--ign-still:hidden}:root[data-motion=off] .ign-on{--ign-still:visible}" in HTML


def test_the_ribbon_runs_on_through_the_bead_at_32_px():
    # Round 10's bead sat in a casing of the ground colour that cut the ribbon on both sides, and viewers saw the
    # strand end in the dot. Render the 32 px mark, classify each device pixel as ground, ink or bead, and walk
    # the strand through the bead: no ground pixel. At 2x, across the strand, ink shows on both sides of the bead.
    k = mb.KNOT["s32"]
    (bx, by), r = k["rest"], k["bead"] / 2
    circle = f"M{bx - r} {by}a{r} {r} 0 1 0 {2 * r} 0a{r} {r} 0 1 0 {-2 * r} 0z"
    dx, dy = _direction("s32", 0.0)
    for px in (32, 64):
        ss = 8
        knot = sm.fill(sm.polygons(k["d"]), BOX, (px * ss, px * ss)).reshape(px, ss, px, ss).mean(axis=(1, 3))
        dot = sm.fill(sm.polygons(circle), BOX, (px * ss, px * ss)).reshape(px, ss, px, ss).mean(axis=(1, 3))

        def cls(x: float, y: float) -> str:
            i, j = min(px - 1, max(0, int(y * px / 64))), min(px - 1, max(0, int(x * px / 64)))
            return "bead" if dot[i, j] >= 0.5 else "ink" if knot[i, j] >= 0.5 else "ground"
        along = [cls(*_along("s32", 0.0, t)) for t in np.linspace(-4, 4, 161)]
        assert "ground" not in along and along.count("bead") > 0, f"the ribbon breaks at the bead at {px} px"
        if px == 64:
            across = [cls(bx - dy * t, by + dx * t) for t in np.linspace(-k["width"], k["width"], 161)]
            runs = [c for i, c in enumerate(across) if i == 0 or c != across[i - 1]]
            assert runs == ["ground", "ink", "bead", "ink", "ground"], f"across the bead at 2x: {runs}"


def test_the_mark_passes_the_brand_check():
    from brand_check import MARK, report

    r = report()
    assert not r["failures"], r["failures"]
    assert mb.KNOT_FILL is MARK["knot"] and mb.BEAD_FILL is MARK["bead"]
    rows = [x for x in r["contrast"] if x["colour"].startswith("mark ")]
    assert len(rows) == 6 and all(x["ratio"] >= 3 for x in rows)
    assert len([x for x in r["cvd"] if x["a"] == "mark knot"]) == 8


def test_motion_runs_on_the_compositor():
    motion = mb.motion_file()
    frames = re.findall(r"@keyframes [\w-]+\{((?:[\d.]+%\{[^}]*\})+)\}", motion)
    assert len(frames) == 2
    for f in frames:
        props = set(re.findall(r"\{(\w+):", f))
        assert props <= {"transform", "opacity"}, f"only transform and opacity are animated, not {props}"
    assert "clip-path" not in motion, "a clip on the bead's box can keep the animation off the compositor"


def test_inline_mark_is_small():
    assert len(gzip.compress(mb.inline_defs().encode(), 9)) <= 1900, "the mark's inline shapes and data grew"


# ------------------------------------------------------------------ motion and the icon
def test_motion_can_be_paused_and_follows_reduced_motion():
    assert ":root[data-motion=off] *" in HTML and "animation:none!important" in HTML
    assert ":root[data-motion=off] .ign-win{display:none}" in HTML, "the bead hides when motion is off"
    toggles = re.findall(r'<button type="button" class="motion[^"]*" data-motion-toggle', HTML)
    assert len(toggles) >= 3, "the pause control belongs next to the logo, in the footer and on the Brand page"
    assert HTML.index('id="brand"') < HTML.index('class="motion markmotion"') < HTML.index('<nav class="main"'), "next to the logo"
    assert 'b.classList.contains("markmotion") && !on && !chosen' in HTML, "no play button by the logo on a reduced-motion first visit"
    assert ".markmotion[hidden]{display:none}" in HTML, "display:inline-flex on .motion would otherwise show the hidden button"
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in HTML
    assert '"Animations paused."' in HTML and '(on ? "Pause" : "Play") + " animations"' in HTML
    assert "@media (prefers-reduced-motion:reduce){.b{display:none}.r{display:inline}}" in mb.mark_animated()
    assert "if (loading || !IGN || !motionOn()) return;" in HTML, "nothing is fetched while motion is off"


def test_icon_reads_on_its_tile():
    from brand_check import contrast  # scripts/ is on the path via make_brand

    fav = (WEB / "favicon.svg").read_text()
    tile = re.search(r'<rect[^>]*fill="(#[0-9A-Fa-f]{6})"', fav).group(1)
    assert contrast(mb.KNOT_FILL["dark"], tile) >= 7 and f'fill="{mb.KNOT_FILL["dark"]}"' in fav
    for bar in ("#FFFFFF", "#DEE1E6"):
        assert contrast(tile, bar) >= 3, f"the tile on a {bar} tab bar"
    for bar in ("#35363A", "#202124"):
        assert contrast(mb.KNOT_FILL["dark"], bar) >= 7, f"the knot on a {bar} tab bar"


def test_colour_wording_does_not_claim_true_line_colours():
    assert "Every interface colour is an emission line" not in HTML
    assert "not measured from the lines" in HTML and "not measured from the lines" in (WEB / "brand" / "tokens.css").read_text()


def test_brand_files_exist():
    from arena.site import BRAND_FILES

    missing = [f for f in BRAND_FILES if not (WEB / f).is_file()]
    assert not missing, f"run python scripts/make_brand.py --og: {missing} are missing"


def test_small_mark_file_has_no_tile():
    for name in ("mark-small.svg", "mark-small-dark.svg"):
        svg = (WEB / name).read_text()
        assert "<rect" not in svg and 'width="32"' in svg, name


def test_physics_wording_is_true():
    brand = HTML[HTML.index("async function pBrand()"):HTML.index("/* ---------- router ---------- */")]
    source = Path(mb.__file__).read_text()
    for claim in ("The mark is a trefoil, the simplest knot",
                  "after two turns round the machine and three turns round the plasma traces this knot",
                  "not a field line from one of our records", "like a particle that follows the field line",
                  "The knot is drawn in ink", "The one colour in the mark is the bead",
                  "It passes under the ribbon at each crossing"):
        assert claim in brand, claim
    for wrong in ("cappuccino", "steam", "twisted band", "Celtic", "triquetra", "Its speed is drawing"):
        assert wrong not in brand and wrong not in source, wrong
    assert "rotational transform 3/2" in source and "two turns" in source
