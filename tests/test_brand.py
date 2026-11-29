"""The brand assets in web/ are exactly what scripts/make_brand.py draws, and the mark keeps the properties
its design depends on: a cup that is not a stock coffee icon, a plume whose slices are true cross-sections of
the plasma and always show the whole sequence from bean to teardrop, colours far from Java's, motion that is
continuous and seamless, one timing everywhere, a pause control, a still mark under reduced motion, a small
inline footprint, and an icon that reads on light and dark tab bars."""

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
FIX = Path(__file__).parent / "fixtures" / "coffee_icons"
sys.path.insert(0, str(Path(__file__).parent))
import svg_mask as sm  # noqa: E402

spec = importlib.util.spec_from_file_location("make_brand", ROOT / "scripts" / "make_brand.py")
mb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mb)
HTML = (WEB / "index.html").read_text()


def test_assets_match_the_generator():
    expected = {"favicon.svg": mb.favicon(), "mark.svg": mb.mark(64), "mark-dark.svg": mb.mark(64, "dark"),
                "mark-animated.svg": mb.mark_animated(), "mark-animated-dark.svg": mb.mark_animated("dark"),
                "logo.svg": mb.lockup(), "logo-dark.svg": mb.lockup("dark")}
    stale = [name for name, svg in expected.items() if (WEB / name).read_text() != svg]
    assert not stale, f"run python scripts/make_brand.py: {stale} are out of date"


def test_nav_draws_the_same_shapes_and_timing():
    assert mb.inline_defs() in HTML, "run python scripts/make_brand.py: the nav mark differs from the assets"
    data = json.loads(re.search(r'<script type="application/json" id="ign-plasma">(.*?)</script>', HTML).group(1))
    assert data["twist"] == mb.TWIST_S and data["rest"] == mb.REST and data["nphi"] == mb.N_PHI
    assert f"{mb.TWIST_S}s linear infinite" in mb.mark_animated()
    assert "IGN ? IGN.twist" in HTML, "the Brand page must read the timing from the mark's data"


# ------------------------------------------------------------------ the cup is ours
def _ref(name: str, keep=lambda d: d) -> np.ndarray:
    d = keep(re.search(r' d="([^"]+)"', (FIX / name).read_text()).group(1))
    polys = sm.polygons(d)
    x0, y0, x1, y1 = sm.bounds(polys)
    s = 512 / max(x1 - x0, y1 - y0)
    return sm.fill(polys, (x0, y0, x1, y1), (round((x1 - x0) * s), round((y1 - y0) * s)))


FA_MUG = "fontawesome-mug-hot.svg"
MATERIAL = "material-symbols-coffee-fill.svg"
fa_cup = lambda d: "M96 192" + d.split("M96 192", 1)[1].split("M288 8")[0]  # noqa: E731  the cup without steam
material_cup = lambda d: d.split("M160-120")[0]  # noqa: E731  the cup without its saucer bar
BOX, SIZE = (0, 0, 64, 64), (512, 512)
ROWS = (np.arange(512) + 0.5) * 64 / 512
LAYOUTS = (("large", mb.PLUME_L, mb.CUP_L), ("small", mb.PLUME_S, mb.CUP_S))


def _fill(d: str, size=SIZE) -> np.ndarray:
    return sm.fill(sm.polygons(d), BOX, size)


def _cup(g: dict, size=SIZE) -> np.ndarray:
    p = mb.cup_paths(g)
    bowl = _fill(p["bowl"], size)
    return bowl | (_fill(p["handle"], size) & ~bowl) | _fill(p["saucer"], size)


def _plume(phase: float, p: dict, g: dict, size=SIZE) -> np.ndarray:
    rows = mb.plume_rows(phase, p)
    poly = [r[0] for r in rows] + [r[2] for r in rows][::-1]
    above = ((np.arange(size[1]) + 0.5) * 64 / size[1])[:, None] < g["top"]
    return sm.fill([poly], BOX, size) & above


def test_the_rasteriser_is_calibrated():
    a, b = _ref(FA_MUG, fa_cup), _ref(MATERIAL, material_cup)
    assert sm.iou(sm.normalise(a), sm.normalise(a)) == 1.0
    assert 0.5 < sm.iou(sm.normalise(a), sm.normalise(b)) < 0.75, "two different stock cups should differ"


def test_the_check_catches_a_stock_cup():
    old, ref = _ref("previous-ignition-cup.svg"), _ref(FA_MUG, fa_cup)
    assert sm.iou(sm.normalise(old), sm.normalise(ref)) > 0.85, "the previous cup was a near copy of mug-hot"


def test_cup_is_not_a_stock_icon():
    # A solid silhouette, no hairlines: a bowl on a saucer. Two independent stock cups score about 0.64 stretched
    # and 0.51 with the aspect kept; the round-2 cup scored 0.92.
    for name, _, g in LAYOUTS:
        ours = _cup(g)
        for ref_name, keep in ((FA_MUG, fa_cup), (MATERIAL, material_cup), (MATERIAL, lambda d: d)):
            ref = _ref(ref_name, keep)
            stretched = sm.iou(sm.normalise(ours), sm.normalise(ref))
            fitted = sm.iou(sm.normalise(ours, keep_aspect=True), sm.normalise(ref, keep_aspect=True))
            assert stretched <= 0.70 and fitted <= 0.55, f"{name} cup vs {ref_name}: {stretched:.2f}, {fitted:.2f}"


def test_mark_is_not_the_mug_hot_icon():
    ref = _ref(FA_MUG)
    for name, p, g in LAYOUTS:
        ours = _cup(g) | _plume(mb.REST, p, g)
        for keep_aspect in (False, True):
            score = sm.iou(sm.normalise(ours, keep_aspect=keep_aspect), sm.normalise(ref, keep_aspect=keep_aspect))
            assert score <= 0.60, f"{name} mark vs mug-hot: {score:.2f}"


def test_plume_colours_are_far_from_javas_steam():
    from brand_check import _lin, delta_e, rgb

    lin = lambda h: tuple(_lin(c) for c in rgb(h))  # noqa: E731
    java = re.findall(r'fill="(#[0-9A-Fa-f]{6})"', (FIX / "devicon-java-original.svg").read_text())
    steam = [c for c in java if c.upper() != "#0074BD"] + ["#E76F00", "#F8981D"]  # its red, and the wordmark-era oranges
    for mode, (a, b) in mb.PLUME.items():
        assert min(delta_e(lin(a), lin(j)) for j in steam) >= 35, f"{mode} {a} is close to Java's steam"
        assert min(delta_e(lin(b), lin(j)) for j in steam) >= 100, f"{mode} {b} must have no counterpart in Java"


# ------------------------------------------------------------------ the plume is the stellarator
def test_every_slice_shows_both_halves():
    # The drawing is two shapes with a fixed structure: left edge, the line between the halves, right edge.
    assert all(lo < mid < hi for lo, hi, mid in mb.TABLE)


def test_each_slice_is_the_true_cross_section_seen_side_on():
    for phase in (0.0, 0.3, 0.71):
        for p in (mb.PLUME_L, mb.PLUME_S):
            rows, k, n = mb.plume_rows(phase, p), p["size"] / mb.EXTENT, p["rows"]
            for r in range(0, n, 5):
                s = r / n
                zs = [z for _, z in mb.section((p["periods"] * s - phase) % 1, 256)]
                width = math.dist(rows[r][0], rows[r][2])
                assert abs(width - k * mb._profile(s, p) * (max(zs) - min(zs))) < 0.03 * k * 0.36, (phase, r)


def test_the_cross_sections_travel_up():
    # The widest slice (the bean) rises as the clock runs: steam moves away from the cup.
    for p in (mb.PLUME_L, mb.PLUME_S):
        n, k = p["rows"], p["size"] / mb.EXTENT

        def bean(phase: float) -> float:
            rows = mb.plume_rows(phase, p)
            w = [math.dist(r[0], r[2]) / (k * mb._profile(i / n, p)) for i, r in enumerate(rows[: n // 2])]
            i = max(range(1, len(w) - 1), key=w.__getitem__)
            return i / n

        lows = [bean(q / 20) for q in range(4)]
        assert all(b > a for a, b in zip(lows, lows[1:])), f"the bean moves {lows}"


def test_the_plume_always_shows_bean_and_teardrop():
    # At least one whole field period lies above the rim at every moment, so the tall bean (widest slice here)
    # and the flat teardrop half a period on (narrowest) are both on show, whole and opaque.
    for name, p, g in LAYOUTS:
        n = p["rows"]
        y0 = mb.plume_rows(0.0, p)
        first = next(r for r in range(n + 1) if y0[r][1][1] < g["top"] - 0.5)
        visible = (n - first) / n * p["periods"]
        tip = next(r for r in range(n, 0, -1) if mb._profile(r / n, p) > 0.5) / n * p["periods"]
        assert tip - first / n * p["periods"] >= 1.0, f"{name}: {visible:.2f} periods visible, {tip:.2f} before the tip"


def test_motion_is_continuous_and_seamless():
    for p in (mb.PLUME_L, mb.PLUME_S):
        assert mb.plume_paths(mb.REST, p) == mb.plume_paths(mb.REST + 1, p), "the loop has a seam"
        step = 1 / (30 * mb.TWIST_S)
        for q in range(0, 30 * mb.TWIST_S, 7):
            a, b = mb.plume_rows(q * step, p), mb.plume_rows((q + 1) * step, p)
            jump = max(math.dist(u, v) for ra, rb in zip(a, b) for u, v in zip(ra, rb))
            assert jump < 0.6, f"a point jumps {jump:.2f} units between frames at step {q}"


def test_plume_stays_clear_of_the_cup_and_the_box():
    for name, p, g in LAYOUTS:
        size = (256, 256)
        p_ = mb.cup_paths(g)
        bowl = _fill(p_["bowl"], size)
        solid = (_fill(p_["handle"], size) & ~bowl) | _fill(p_["saucer"], size)
        for q in range(36):
            m = _plume(q / 36, p, g, size)
            assert not (m & solid).any(), f"{name} plume touches the handle or saucer at step {q}"
            assert not m[:4].any() and not m[:, :4].any() and not m[:, -4:].any(), f"{name} plume nears the edge at step {q}"


def test_inline_mark_is_small():
    assert len(gzip.compress(mb.inline_defs().encode(), 9)) <= 2300, "the mark's inline shapes and data grew"


# ------------------------------------------------------------------ motion and the icon
def test_motion_can_be_paused_and_follows_reduced_motion():
    assert ":root[data-motion=off] *" in HTML and "animation:none!important" in HTML
    toggles = re.findall(r'<button type="button" class="motion[^"]*" data-motion-toggle', HTML)
    assert len(toggles) >= 3, "the pause control belongs next to the logo, in the footer and on the Brand page"
    assert HTML.index('id="brand"') < HTML.index('class="motion markmotion"') < HTML.index('<nav class="main"'), "next to the logo"
    assert 'b.classList.contains("markmotion") && !on && !chosen' in HTML, "no play button by the logo on a reduced-motion first visit"
    assert ".markmotion[hidden]{display:none}" in HTML, "display:inline-flex on .motion would otherwise show the hidden button"
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in HTML
    assert '"Animations paused."' in HTML and '(on ? "Pause" : "Play") + " animations"' in HTML
    assert "@media (prefers-reduced-motion:reduce){.p0,.p1{animation:none}}" in mb.mark_animated()
    assert "draw(true); start();" in HTML, "the large mark is drawn even when motion is off"


def test_icon_reads_on_its_tile():
    from brand_check import contrast  # scripts/ is on the path via make_brand

    fav = (WEB / "favicon.svg").read_text()
    tile = re.search(r'<rect[^>]*fill="(#[0-9A-Fa-f]{6})"', fav).group(1)
    assert contrast(mb.D["ink"], tile) >= 7 and min(contrast(c, tile) for c in mb.PLUME["dark"]) >= 3


def test_colour_wording_does_not_claim_true_line_colours():
    assert "Every interface colour is an emission line" not in HTML
    assert "not measured from the lines" in HTML and "not measured from the lines" in (WEB / "brand" / "tokens.css").read_text()


def test_brand_files_exist():
    from arena.site import BRAND_FILES

    missing = [f for f in BRAND_FILES if not (WEB / f).is_file()]
    assert not missing, f"run python scripts/make_brand.py --og: {missing} are missing"


def test_small_mark_has_no_sub_pixel_detail():
    # At 32 px one unit is half a pixel: the narrowest slice of the small plume stays at least 2 px wide.
    p, g, n = mb.PLUME_S, mb.CUP_S, mb.PLUME_S["rows"]
    narrowest = min(
        math.dist(r[0], r[2])
        for q in range(24)
        for i, r in enumerate(mb.plume_rows(q / 24, p))
        if r[1][1] < g["top"] and mb._profile(i / n, p) > 0.5
    )
    assert narrowest >= 4, f"the small plume narrows to {narrowest:.1f} units"
    assert g["sh"] >= 4 and g["ro"] - g["ri"] >= 2.5, "saucer and handle stay at least a pixel and a half at 32 px"
