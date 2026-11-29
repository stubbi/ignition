"""The brand assets in web/ are exactly what scripts/make_brand.py draws, and the mark keeps the properties
its design depends on: a cup that is not a stock coffee icon, steam that shows a stellarator's whole
sequence of cross-sections and never collides with itself or the cup, one timing everywhere, a pause control
and a still mark under reduced motion, and an icon that reads on light and dark tab bars."""

import importlib.util
import json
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
    assert data["life"] == mb.LIFE_S and data["rest"] == mb.REST
    assert f"animation:life {mb.LIFE_S}s" in mb.mark_animated()
    assert "IGN ? IGN.life" in HTML, "the Brand page must read the timing from the mark's data"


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


def _ours(with_steam: bool) -> np.ndarray:
    size, box = (512, 512), (0, 0, 64, 64)
    p = mb.cup_paths()
    level = mb.BOWL["level"]
    rows = (np.arange(512) + 0.5) * 64 / 512
    outer = sm.fill(sm.polygons(p["outer"]), box, size)
    cup = (sm.fill(sm.polygons(p["wall"]), box, size)
           | (sm.fill(sm.polygons(p["coffee"]), box, size) & (rows[:, None] >= level))
           | (sm.fill(sm.polygons(p["handle"]), box, size) & ~outer))
    if with_steam:
        cup |= _steam_mask(mb.REST, size) & (rows[:, None] < level)
    return cup


def _steam_mask(phase: float, size=(512, 512)) -> np.ndarray:
    out = np.zeros(size[::-1], bool)
    k = mb.SIZE / mb.EXTENT
    for i in range(3):
        frac, x, y, op = mb.wisp_state(i, phase)
        if op > 0.05:
            pts = [(x + k * a, y - k * b) for a, b in mb.section(frac, 48)]
            out |= sm.fill([pts], (0, 0, 64, 64), size)
    return out


def test_the_rasteriser_is_calibrated():
    a, b = _ref(FA_MUG, fa_cup), _ref(MATERIAL, material_cup)
    assert sm.iou(sm.normalise(a), sm.normalise(a)) == 1.0
    assert 0.5 < sm.iou(sm.normalise(a), sm.normalise(b)) < 0.75, "two different stock cups should differ"


def test_the_check_catches_a_stock_cup():
    old, ref = _ref("previous-ignition-cup.svg"), _ref(FA_MUG, fa_cup)
    assert sm.iou(sm.normalise(old), sm.normalise(ref)) > 0.85, "the previous cup was a near copy of mug-hot"


def test_cup_is_not_a_stock_icon():
    # Two independent stock cups score about 0.64 stretched and 0.51 with the aspect kept; the old cup was 0.92.
    ours = _ours(False)
    for name, keep in ((FA_MUG, fa_cup), (MATERIAL, material_cup)):
        ref = _ref(name, keep)
        stretched = sm.iou(sm.normalise(ours), sm.normalise(ref))
        fitted = sm.iou(sm.normalise(ours, keep_aspect=True), sm.normalise(ref, keep_aspect=True))
        assert stretched <= 0.70 and fitted <= 0.55, f"cup vs {name}: {stretched:.2f} stretched, {fitted:.2f} fitted"


def test_mark_is_not_the_mug_hot_icon():
    ours, ref = _ours(True), _ref(FA_MUG)
    for keep_aspect in (False, True):
        score = sm.iou(sm.normalise(ours, keep_aspect=keep_aspect), sm.normalise(ref, keep_aspect=keep_aspect))
        assert score <= 0.60, f"mark vs mug-hot: {score:.2f}"


# ------------------------------------------------------------------ the steam is the stellarator's sequence
def test_each_wisp_runs_from_the_bean_to_the_half_period_teardrop():
    fracs = [mb.wisp_state(0, t / 200)[0] for t in range(200)]
    assert min(fracs) == 0.0 and max(fracs) >= 0.495
    rest = sorted(mb.wisp_state(i, mb.REST)[0] for i in range(3))
    assert rest[0] < 0.1 and 0.2 < rest[1] < 0.3 and rest[2] > 0.35, "the still mark shows bean, banana and teardrop"
    assert all(mb.wisp_state(i, mb.REST)[3] == 1.0 for i in range(3)), "the still mark is fully opaque"


def test_inner_flux_surfaces_nest_inside_the_boundary():
    for frac in (0.0, 0.12, 0.25, 0.4, 0.5):
        outer = sm.fill([mb.section(frac, 96)], (-0.3, -0.3, 0.3, 0.3), (160, 160))
        for rho in mb.RHOS[1:]:
            inner = sm.fill([mb.section(frac, 96, rho)], (-0.3, -0.3, 0.3, 0.3), (160, 160))
            assert not (inner & ~outer).any(), f"surface rho = {rho} leaves the boundary at phi = {frac}"


def test_steam_never_collides_with_itself_or_the_cup():
    size, box = (320, 320), (0, 0, 64, 64)
    p = mb.cup_paths()
    outer = sm.fill(sm.polygons(p["outer"]), box, size)
    solid = sm.fill(sm.polygons(p["wall"]), box, size) | (sm.fill(sm.polygons(p["handle"]), box, size) & ~outer)
    rows = (np.arange(320) + 0.5) * 64 / 320
    visible = rows[:, None] < mb.BOWL["level"]
    k = mb.SIZE / mb.EXTENT
    for step in range(48):
        masks = []
        for i in range(3):
            frac, x, y, op = mb.wisp_state(i, step / 48)
            pts = [(x + k * a, y - k * b) for a, b in mb.section(frac, 48)]
            m = sm.fill([pts], box, size) & visible
            masks.append(m)
            assert not (m & solid).any(), f"wisp {i} touches the cup at step {step}"
            assert not m[0].any() and not m[:, 0].any() and not m[:, -1].any(), f"wisp {i} leaves the box at step {step}"
        for a, b in ((0, 1), (1, 2), (0, 2)):
            assert not (masks[a] & masks[b]).any(), f"wisps {a} and {b} overlap at step {step}"


# ------------------------------------------------------------------ motion and the icon
def test_motion_can_be_paused_and_follows_reduced_motion():
    assert ":root[data-motion=off] *" in HTML and "animation:none!important" in HTML
    toggles = re.findall(r'<button type="button" class="motion[^"]*" data-motion-toggle', HTML)
    assert len(toggles) >= 3, "the pause control belongs in the main menu, the footer and on the Brand page"
    assert HTML.index('class="motion navmotion"') < HTML.index('id="searchbtn"'), "in the menu, before search"
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in HTML
    assert '"Animations paused."' in HTML and '(on ? "Pause" : "Play") + " animations"' in HTML
    assert "@media (prefers-reduced-motion:reduce){.w,.w path{animation:none}}" in mb.mark_animated()


def test_icon_reads_on_its_tile():
    from brand_check import contrast  # scripts/ is on the path via make_brand

    fav = (WEB / "favicon.svg").read_text()
    tile = re.search(r'<rect[^>]*fill="(#[0-9A-Fa-f]{6})"', fav).group(1)
    assert contrast(mb.D["ink"], tile) >= 7 and contrast(mb.ICON_BANDS[0], tile) >= 3


def test_colour_wording_does_not_claim_true_line_colours():
    assert "Every interface colour is an emission line" not in HTML
    assert "not measured from the lines" in HTML and "not measured from the lines" in (WEB / "brand" / "tokens.css").read_text()


def test_brand_files_exist():
    from arena.site import BRAND_FILES

    missing = [f for f in BRAND_FILES if not (WEB / f).is_file()]
    assert not missing, f"run python scripts/make_brand.py --og: {missing} are missing"
