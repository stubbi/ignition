"""The brand assets in web/ are exactly what scripts/make_brand.py draws, and the mark keeps the properties its
design depends on: an ink trefoil whose crossings survive thresholding at 32 px (the upper strand unbroken, the
lower one broken by at least 2 device pixels on each side) and whose lobes stay open, no lobe pointing down and
no mirror symmetry (so it is not read as a triquetra or a biohazard sign), one colour in the bead, which sits on
the ribbon with ink on both sides of it and rests away from every crossing when still, moving dots that lie whole
on the ribbon, keep three particles in view and go dark under the crossings,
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
    period = mb._f(mb.LAP_S / mb.KNOT["s32"]["beads"], 4)
    for c in ("l", "s"):
        assert f".ign-run.{c} circle{{animation-name:ign-f{c};animation-duration:{period}s}}" in mb.motion_file()
    assert f".b circle{{animation-name:f;animation-duration:{period}s}}" in mb.mark_animated()


def test_motion_is_shipped_not_computed_in_the_page():
    assert "fetch(IGN.motion)" in HTML and "(window.requestIdleCallback || setTimeout)(load)" in HTML
    script = HTML[HTML.index("/* ---------- the mark"):HTML.index("/* ---------- search")]
    for name in ("Math.atan2", "Math.sin", "crossings", "setInterval(", "setTimeout("):
        assert name not in script, name
    # One deferred start per mark (two frames, so the compositor takes the animations), and no frame loop.
    assert script.count("requestAnimationFrame(") == 2 and "requestAnimationFrame(() => requestAnimationFrame(() =>" in script
    # Any live IntersectionObserver made Chrome run every animation on the page on the main thread, every frame.
    assert "IntersectionObserver(" not in script
    # The footer's mark is far below the viewport, where Chrome does not paint it: it stays still.
    assert 'if (!box.closest("footer")) start(box)' in script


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
    k = mb.KNOT["s32"]
    unit = k["length"] / len(k["path"])
    for px, least in ((32, 2.5), (64, 5.0)):
        ink = _coverage("s32", px) >= 0.5
        for c in k["crossings"]:
            # The upper strand is checked across the whole crossing, as far as the farthest end of its own two
            # breaks (round 11 checked only 3.8 units each side, against 21.6 units of breaks).
            reach = sorted(math.dist(c["at"], e) for b in k["breaks"] for e in (b[:2], b[2:]))[3] / unit
            for t in np.linspace(-reach, reach, 241):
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


def _disc_on_ribbon(m: np.ndarray, x: float, y: float, r: float) -> bool:
    """Every mask pixel whose centre is inside the disc is ink (512 px mask, a quarter-unit allowance)."""
    n = m.shape[0]
    s = n / 64
    rr = max(0.0, r - 0.25)
    i0, i1 = int((y - rr) * s), int((y + rr) * s) + 1
    j0, j1 = int((x - rr) * s), int((x + rr) * s) + 1
    ii, jj = np.mgrid[max(0, i0):min(n, i1), max(0, j0):min(n, j1)]
    inside = ((jj + 0.5) / s - x) ** 2 + ((ii + 0.5) / s - y) ** 2 <= rr * rr
    return bool(m[ii[inside], jj[inside]].all())


def test_every_dot_lies_whole_on_the_ribbon_and_none_under_a_crossing():
    # The critic found round 11's bead hanging off a cut end for two or three steps after each crossing; its test
    # checked only the bead's centre. Every dot, at its drawn size, must lie on the ribbon with its rim of ink.
    for size in SIZES:
        k = mb.KNOT[size]
        m, n, r = _mask(size), len(k["path"]), k["bead"] / 2
        scale = k["scale"]
        assert len(scale) == n and all(v == 0 or 0.4 <= v <= 1 for v in scale)
        off = [i for i, ((x, y), v) in enumerate(zip(k["path"], scale)) if v and not _disc_on_ribbon(m, x, y, r * v)]
        assert not off, f"{size}: dots {off} are not wholly on the ribbon"
        for c in k["crossings"]:
            assert scale[round(c["under"] * n) % n] == 0, f"{size}: a dot shows where the line passes under at {c['at']}"
            assert scale[round(c["over"] * n) % n] == 1, f"{size}: the dot is smaller where the line passes over at {c['at']}"


def test_particles_are_always_in_view():
    # The owner asked for a mark that moves all the time. Six particles, a sixth of a lap apart, each lighting the
    # dot it is on and fading to the next; at every moment at least three are on a dot at 0.4 of full size or more.
    for size in SIZES:
        k = mb.KNOT[size]
        n, beads = len(k["path"]), k["beads"]
        for t in np.linspace(0, 1, 721):
            seen = 0
            for b in range(beads):
                q = (t + b / beads) * n
                lo, w = int(q) % n, q - int(q)
                lit = max(k["scale"][lo] * (1 - w), k["scale"][(lo + 1) % n] * w)
                seen += lit >= 0.4
            assert seen >= 3, f"{size}: only {seen} particles show at {t:.3f} of the lap"


def test_the_bead_rides_the_ribbon_away_from_every_crossing():
    # On a lobe's tip, or beside a break, viewers read the bead as an eye or as a strand's end.
    for size in (*SIZES, "s16"):
        k = mb.KNOT[size]
        ends = [b[:2] for b in k["breaks"]] + [b[2:] for b in k["breaks"]] + [c["at"] for c in k["crossings"]]
        assert min(math.dist(k["rest"], e) for e in ends) >= 1.2 * k["width"], f"{size}: the bead is near a crossing"
        assert _at(_mask(size), *k["rest"]), f"{size}: the bead is not on the ribbon"
        rows = np.flatnonzero(_mask(size).any(axis=1)) * 64 / 512
        assert k["rest"][1] >= rows.max() - 0.25 * (rows.max() - rows.min()), f"{size}: the bead is not near the bottom"
        assert (0.55 if size == "s32" else 0.65) * k["width"] <= k["bead"] <= 0.75 * k["width"] or size == "s16", size
        assert "casing" not in k
        if "path" in k:
            assert math.dist(k["path"][0], k["rest"]) < 0.5, f"{size}: the lap does not start where the bead rests"
    for name in ("mark.svg", "mark-small.svg", "logo.svg"):
        assert f'fill="{mb.BEAD_FILL["light"]}" cx=' in (WEB / name).read_text(), name
    # At 16 px a bead is a stray red pixel (critic, round 11), so the icon has none.
    assert mb.KNOT["s16"]["bead"] == 0 and "<circle" not in (WEB / "favicon.svg").read_text()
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
    # Transform animations of the beads fell back to the main thread on the home page in most loads (round 12);
    # opacity stayed on the compositor in every load. Only opacity is animated, linearly, with no clip.
    for motion in (mb.motion_file(), mb.mark_animated()):
        frames = re.findall(r"@keyframes [\w-]+\{((?:[\d.,%]+\{[^}]*\})+)\}", motion)
        assert frames
        for f in frames:
            props = set(re.findall(r"\{(\w[\w-]*):", f))
            assert props == {"opacity"}, f"only opacity is animated, not {props}"
        assert "clip-path" not in motion and "transform" not in motion and "step" not in motion
        assert "animation-timing-function:linear" in motion


def test_inline_mark_is_small():
    assert len(gzip.compress(mb.inline_defs().encode(), 9)) <= 1900, "the mark's inline shapes and data grew"


# ------------------------------------------------------------------ motion and the icon
def test_motion_can_be_paused_and_follows_reduced_motion():
    assert ":root[data-motion=off] *" in HTML and "animation:none!important" in HTML
    assert ":root[data-motion=off] .ign-run{display:none}" in HTML, "the dots hide when motion is off"
    toggles = re.findall(r'<button type="button" class="motion[^"]*" data-motion-toggle', HTML)
    assert len(toggles) >= 3, "the pause control belongs next to the logo, in the footer and on the Brand page"
    assert HTML.index('id="brand"') < HTML.index('class="motion markmotion"') < HTML.index('<nav class="main"'), "next to the logo"
    # The buttons are in the HTML from the first paint, so the header does not shift when the script runs (critic,
    # round 11: 52 px at 2.8 s). A first visit that asks for less motion gets no play button by the logo, by CSS.
    assert 'data-motion-toggle title="Pause animations" hidden' not in HTML
    assert "@media (prefers-reduced-motion:reduce){.markmotion{display:none}:root.motion-chosen .markmotion{display:inline-flex}}" in HTML
    head = HTML[:HTML.index("</head>")]
    assert 'localStorage.getItem("ign-motion")) document.documentElement.classList.add("motion-chosen")' in head
    assert '<p style="margin:10px 0 0"><button' not in HTML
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
    for claim in ("The mark is a trefoil, the simplest non-trivial knot",
                  "goes twice round a fusion machine and three times round its plasma before it closes traces this knot",
                  "The dots are particles that follow the line and pass under it at the crossings"):
        assert claim in brand, claim
    for wrong in ("cappuccino", "steam", "twisted band", "Celtic", "triquetra", "Its speed is drawing", "crimson",
                  "the colour of this text", "The button next to the logo"):
        assert wrong not in brand and wrong not in source, wrong
    assert "rotational transform 3/2" in source and "two turns" in source
