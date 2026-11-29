"""The brand assets in web/ are exactly what scripts/make_brand.py draws, and the mark keeps the properties
its design depends on: a cup that is not a stock coffee icon, a smoke ring that is the plasma's boundary seen
whole with its hidden side left out, colours that are the halves of theta and far from Java's, motion that is
continuous, seamless and turns the right way, one timing everywhere, a page script that draws what the
generator draws, a pause control, a still mark under reduced motion, a small inline footprint, and an icon
that reads on light and dark tab bars."""

import gzip
import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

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
                "mark-small.svg": mb.mark_small(), "mark-small-dark.svg": mb.mark_small("dark"),
                "mark-animated.svg": mb.mark_animated(), "mark-animated-dark.svg": mb.mark_animated("dark"),
                "logo.svg": mb.lockup(), "logo-dark.svg": mb.lockup("dark")}
    stale = [name for name, svg in expected.items() if (WEB / name).read_text() != svg]
    assert not stale, f"run python scripts/make_brand.py: {stale} are out of date"


def test_nav_draws_the_same_shapes_and_timing():
    assert mb.inline_defs() in HTML, "run python scripts/make_brand.py: the nav mark differs from the assets"
    data = json.loads(re.search(r'<script type="application/json" id="ign-plasma">(.*?)</script>', HTML).group(1))
    assert data["roll"] == mb.ROLL_S and data["rest"] == mb.REST and data["frames"] == mb.FRAMES
    assert f"animation:ign-roll {mb.ROLL_S}s steps({mb.FRAMES}) infinite" in HTML, "the nav strip's CSS timing"
    assert f"roll {mb.ROLL_S}s steps(" in mb.mark_animated()
    assert "IGN ? IGN.roll" in HTML, "the Brand page must read the timing from the mark's data"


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
LAYOUTS = (("large", mb.RING_L, mb.CUP_L), ("small", mb.RING_S, mb.CUP_S))


def _fill(d: str, size=SIZE) -> np.ndarray:
    return sm.fill(sm.polygons(d), BOX, size)


def _cup(g: dict, size=SIZE) -> np.ndarray:
    p = mb.cup_paths(g)
    bowl = _fill(p["bowl"], size)
    return bowl | (_fill(p["handle"], size) & ~bowl) | _fill(p["saucer"], size)


def _paths(paths: list[str], size=SIZE) -> list[np.ndarray]:
    return [sm.fill(sm.polygons(d), BOX, size, nonzero=True) for d in paths]


def _steam(phase: float, lay: dict, size=SIZE) -> np.ndarray:
    return np.logical_or.reduce(_paths(mb.ring_paths(phase, lay), size))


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
        ours = _cup(g) | _steam(mb.REST, p)
        for keep_aspect in (False, True):
            score = sm.iou(sm.normalise(ours, keep_aspect=keep_aspect), sm.normalise(ref, keep_aspect=keep_aspect))
            assert score <= 0.60, f"{name} mark vs mug-hot: {score:.2f}"


def test_ring_colours_are_far_from_javas_steam():
    from brand_check import _lin, delta_e, rgb

    lin = lambda h: tuple(_lin(c) for c in rgb(h))  # noqa: E731
    java = re.findall(r'fill="(#[0-9A-Fa-f]{6})"', (FIX / "devicon-java-original.svg").read_text())
    steam = [c for c in java if c.upper() != "#0074BD"] + ["#E76F00", "#F8981D"]  # its red, and the wordmark-era oranges
    for mode, (a, b) in mb.STEAM.items():
        assert min(delta_e(lin(a), lin(j)) for j in steam) >= 35, f"{mode} {a} is close to Java's steam"
        assert min(delta_e(lin(b), lin(j)) for j in steam) >= 100, f"{mode} {b} must have no counterpart in Java"


# ------------------------------------------------------------------ the ring is the stellarator
def _vmec(phi: float, t: float, modes) -> tuple[float, float]:
    nfp = mb.REF["n_field_periods"]
    r = sum(a * math.cos(m * t - n * nfp * phi) for m, n, a, _ in modes)
    z = sum(b * math.sin(m * t - n * nfp * phi) for m, n, _, b in modes)
    return r, z


def test_the_ring_is_the_plasma_boundary():
    rc, zs, nn = mb.REF["r_cos"], mb.REF["z_sin"], (len(mb.REF["r_cos"][0]) - 1) // 2
    every = [(m, j - nn, rc[m][j], zs[m][j]) for m in range(len(rc)) for j in range(len(rc[0]))]
    whole = {**mb.RING_L, "m": 99, "n": 99, "thick": 1.0}
    assert mb.ring_modes(whole) == [x for x in every if x[2] or x[3]]
    for lay in (whole, mb.RING_L, mb.RING_S):
        kept = mb.ring_modes(lay)
        assert all(m <= lay["m"] and abs(n) <= lay["n"] for m, n, *_ in kept)
        for phi in (0.0, 0.4, 1.9, 4.4):
            R, Z = mb.ring_rz(phi, lay)
            for t in (0.0, 1.0, 2.5, 4.0):
                r0, z0 = _vmec(phi, t, [x for x in kept if x[0] == 0])
                r1, z1 = _vmec(phi, t, [x for x in kept if x[0] > 0])
                assert abs(mb._ev(R, t) - (r0 + lay["thick"] * r1)) < 1e-12
                assert abs(mb._ev(Z, t) - (z0 + lay["thick"] * z1)) < 1e-12


def test_the_drawing_covers_the_tube_and_nothing_else():
    # The union of the four paths is the outline of the whole projected tube: no gaps where bands meet, nothing
    # drawn outside it. The outline comes from a dense mesh of the surface, hidden side included.
    for name, lay, _ in LAYOUTS:
        fine = {**lay, "tol": 0.01, "nd": 3}
        geo = mb.ring_geometry({**lay, "rows": 240})
        quads = []
        n = len(geo)
        for i in range(n):
            for k in range(64):
                t0, t1 = 2 * math.pi * k / 64, 2 * math.pi * (k + 1) / 64
                q = [mb._pt(geo, i, t0), mb._pt(geo, (i + 1) % n, t0), mb._pt(geo, (i + 1) % n, t1), mb._pt(geo, i, t1)]
                quads.append([(lay["cx"] + lay["scale"] * u, lay["cy"] - lay["scale"] * v) for u, v in q])
        size, k = (256, 256), 256 / 64
        mesh = np.zeros((256, 256), bool)
        for q in quads:
            xs, ys = [x * k for x, _ in q], [y * k for _, y in q]
            x0, y0, x1, y1 = int(min(xs)), int(min(ys)), math.ceil(max(xs)), math.ceil(max(ys))
            mesh[y0:y1, x0:x1] |= sm.fill([q], (x0 / k, y0 / k, x1 / k, y1 / k), (x1 - x0, y1 - y0), nonzero=True)
        for phase in (mb.REST, 0.3, 0.55):
            drawn = _steam(phase, fine, size)
            assert sm.iou(drawn, mesh) > 0.985, f"{name}: the drawing and the tube differ ({sm.iou(drawn, mesh):.3f})"


def test_the_colours_are_the_halves_of_theta():
    geo = mb.ring_geometry(mb.RING_S)
    for phase in (mb.REST, 0.1, 0.77):
        for row in geo:
            lo = mb.halves(phase)
            a, b = mb._clip(row["iv"], lo), mb._clip(row["iv"], lo + math.pi)
            length = sum(e - s for s, e in row["iv"])
            assert abs(sum(e - s for s, e in a + b) - length) < 1e-9
            for s_, e in a:
                assert ((s_ - lo) % (2 * math.pi)) <= math.pi + 1e-9 and ((e - lo) % (2 * math.pi) or 2 * math.pi) <= math.pi + 1e-9


def test_the_colours_turn_down_on_the_outside():
    # As the clock runs, the start of the Dalpha half moves to larger theta. On the outside of the ring (theta 0)
    # that is downwards, and on the inside (theta pi) upwards, as a rising smoke ring turns.
    for lay in (mb.RING_L, mb.RING_S):
        for phi in (0.0, 1.0, 2.1):
            _, Z = mb.ring_rz(phi, lay)
            assert mb._dev(Z, 0.0) < 0 < mb._dev(Z, math.pi)
    assert all(mb.halves(p + 0.01) > mb.halves(p) for p in (0.0, 0.2, 0.5, 0.83))


def test_motion_is_continuous_and_seamless():
    for name, lay, _ in LAYOUTS:
        assert mb.ring_paths(mb.REST, lay) == mb.ring_paths(mb.REST + 1, lay), "the loop has a seam"
        size = (128, 128)
        prev = _paths(mb.ring_paths(mb.REST, lay), size)
        area = np.logical_or.reduce(prev).sum()
        for q in range(1, 13):
            cur = _paths(mb.ring_paths(mb.REST + q / mb.FRAMES, lay), size)
            changed = sum((a ^ b).sum() for a, b in zip(prev, cur)) / 2
            assert changed < 0.12 * area, f"{name}: {changed / area:.2f} of the ring changes colour in one step"
            prev = cur


def test_ring_stays_clear_of_the_cup_and_the_box():
    for name, lay, g in LAYOUTS:
        size = (256, 256)
        p_ = mb.cup_paths(g)
        solid = _fill(p_["bowl"], size) | _fill(p_["handle"], size) | _fill(p_["saucer"], size)
        for q in (0.0, 0.25, 0.5, 0.75):
            m = _steam(mb.REST + q, lay, size)
            assert not (m & solid).any(), f"{name} ring touches the cup"
            assert not m[:8].any() and not m[:, :8].any() and not m[:, -8:].any(), f"{name} ring nears the edge"


def test_small_mark_has_no_sub_pixel_detail():
    # At 32 px one unit is half a pixel. Opening the small ring with a disc 3 units across (1.5 px) keeps nearly
    # all of it, so no part of the tube is thinner than that.
    size, r = (256, 256), 6
    offsets = [(dy, dx) for dy in range(-r, r + 1) for dx in range(-r, r + 1) if dy * dy + dx * dx <= r * r]

    def shifted(m: np.ndarray, dy: int, dx: int) -> np.ndarray:
        return np.pad(m, r)[r + dy: r + dy + m.shape[0], r + dx: r + dx + m.shape[1]]

    for q in (0.0, 0.3, 0.6):
        m = _steam(mb.REST + q, mb.RING_S, size)
        eroded = np.logical_and.reduce([shifted(m, dy, dx) for dy, dx in offsets])
        opened = np.logical_or.reduce([shifted(eroded, dy, dx) for dy, dx in offsets])
        kept = opened.sum() / m.sum()
        assert kept > 0.97, f"{1 - kept:.3f} of the small ring is thinner than 3 units"
    g = mb.CUP_S
    assert g["sh"] >= 4 and g["ro"] - g["ri"] >= 2.5, "saucer and handle stay at least a pixel and a half at 32 px"


def test_page_script_draws_what_the_generator_draws():
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    js = HTML[HTML.index("const ignF ="):HTML.index("\n{\n  // The nav and footer marks")]
    data = json.dumps(mb.inline_data())
    script = f"const IGN = {data};\n{js}\nprocess.stdout.write(JSON.stringify([ignPaths(IGN.rest, 's'), ignPaths(0.31, 'l')]));"
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    for paths, phase, lay in ((out[0], mb.REST, mb.RING_S), (out[1], 0.31, mb.RING_L)):
        js, py = _paths(paths, (256, 256)), _paths(mb.ring_paths(phase, {**lay, "tol": 0.01, "nd": 3}), (256, 256))
        differ = sum((a ^ b).sum() for a, b in zip(js, py)) / sum(b.sum() for b in py)
        assert differ < 0.02, f"the page script's ring differs from the generator's in {differ:.1%} of its area"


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
    assert "@media (prefers-reduced-motion:reduce){.roll{animation:none}}" in mb.mark_animated()
    assert "else draw(0);  // drawn still when motion is off" in HTML


def test_icon_reads_on_its_tile():
    from brand_check import contrast  # scripts/ is on the path via make_brand

    fav = (WEB / "favicon.svg").read_text()
    tile = re.search(r'<rect[^>]*fill="(#[0-9A-Fa-f]{6})"', fav).group(1)
    assert contrast(mb.D["ink"], tile) >= 7 and min(contrast(c, tile) for c in mb.STEAM["dark"]) >= 3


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
    for claim in ("taken one Fourier coefficient at a time", "not a computed equilibrium",
                  "the two halves of the Fourier angle θ", "sway round the tube", "This motion is drawing"):
        assert claim in brand, claim
    for wrong in ("winds across", "flux surface", "straightened out"):
        assert wrong not in brand and wrong not in Path(mb.__file__).read_text(), wrong
