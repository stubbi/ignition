"""The brand assets in web/ are exactly what scripts/make_brand.py draws, and the mark keeps the properties its
design depends on: a trefoil whose breaks and lobes stay open at 32 px, no lobe pointing down and no mirror
symmetry (so it is not read as a triquetra or a biohazard sign), a bead that stays on the knot and passes under
it at the crossings, motion that runs on the compositor with one timing everywhere, a pause control, a still
mark under reduced motion, a small inline footprint, true wording, and an icon that reads on light and dark
tab bars."""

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
SIZES = ("large", "small")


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
    assert f".b{{animation:{mb.LAP_S}s step-end infinite p," in mb.mark_animated()
    assert "IGN ? IGN.lap" in HTML, "the Brand page must read the timing from the mark's data"


def test_motion_is_shipped_not_computed_in_the_page():
    assert "fetch(IGN.motion)" in HTML and "(window.requestIdleCallback || setTimeout)(load)" in HTML
    for name in ("Math.atan2", "Math.sin", "crossings", "requestAnimationFrame(", "setInterval("):
        assert name not in HTML[HTML.index("/* ---------- the mark"):HTML.index("/* ---------- search")], name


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


def test_the_breaks_and_the_ribbon_read_at_32_px():
    # At 32 px one unit is half a pixel. Along the lower strand, the break on each side of the upper one must be
    # at least 3 units (1.5 px) in the small drawing and 2 units in the large one.
    for size, least in (("small", 3.0), ("large", 2.0)):
        k = mb.KNOT[size]
        assert k["width"] >= (8 if size == "small" else 6) and k["bead"] < k["width"]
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
    m = _mask("small")
    for lobe in mb.KNOT["small"]["lobes"]:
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
    for size in SIZES:
        lobes = mb.KNOT[size]["lobes"]
        assert len(lobes) == 3
        assert all(abs((a - 270 + 180) % 360 - 180) > 30 for a in lobes), f"{size}: a lobe points down ({lobes})"
        m = sm.normalise(_mask(size, 256))
        assert sm.iou(m, m[:, ::-1]) < 0.9, f"{size}: the knot is nearly symmetric about a vertical axis"


def test_the_bead_stays_on_the_knot_and_goes_under_at_the_crossings():
    for size in SIZES:
        k = mb.KNOT[size]
        windows = mb._windows(k["under"])

        def within(f: float) -> bool:
            return any(a <= f % 1 <= b for a, b in windows)
        m = _mask(size)
        n = len(k["path"])
        off = [i for i, (x, y) in enumerate(k["path"]) if not _at(m, x, y) and not within(i / n)]
        assert not off, f"{size}: the bead leaves the ribbon away from the crossings at steps {off}"
        assert all(a < b for a, b in windows) and all(b1 <= a2 for (_, b1), (a2, _) in zip(windows, windows[1:]))
        for c in k["crossings"]:
            assert within(c["under"]) and not within(c["over"]), f"{size}: the windows miss a crossing"


def test_motion_runs_on_the_compositor():
    motion = mb.motion_file()
    for frames in re.findall(r"@keyframes [\w-]+\{((?:[\d.]+%\{[^}]*\})+)\}", motion):
        props = set(re.findall(r"\{(\w+):", frames))
        assert props <= {"transform", "opacity"}, f"only transform and opacity are animated, not {props}"
    for clip in set(re.findall(r"clip-path:url\(#([\w-]+)\)", motion)):
        assert f'<clipPath id="{clip}"' in motion, clip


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
    assert "@media (prefers-reduced-motion:reduce){.b{display:none}}" in mb.mark_animated()
    assert "if (loading || !IGN || !motionOn()) return;" in HTML, "nothing is fetched while motion is off"


def test_icon_reads_on_its_tile():
    from brand_check import contrast  # scripts/ is on the path via make_brand

    fav = (WEB / "favicon.svg").read_text()
    tile = re.search(r'<rect[^>]*fill="(#[0-9A-Fa-f]{6})"', fav).group(1)
    assert contrast(mb.RIBBON["dark"], tile) >= 4.5 and f'fill="{mb.RIBBON["dark"]}"' in fav
    for mode, ground in (("light", "#FFFFFF"), ("light", mb.L["paper"]), ("dark", mb.D["paper"])):
        assert contrast(mb.RIBBON[mode], ground) >= 3, f"the knot on {ground}"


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
                  "Its speed is drawing"):
        assert claim in brand, claim
    for wrong in ("cappuccino", "steam", "twisted band", "Celtic", "triquetra"):
        assert wrong not in brand and wrong not in source, wrong
    assert "rotational transform 3/2" in source and "two turns" in source
