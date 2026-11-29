"""The brand assets in web/ are exactly what scripts/make_brand.py draws, and the mark keeps the properties
its design depends on: a cup that is not a stock coffee icon, a band that follows the long axis of the plasma's
cross-section and shows three crossovers in every pose, no slivers or gaps, colours far from Java's, motion
that is seamless and travels round the ring, poses shipped prebuilt and one timing everywhere, a pause control,
a still mark under reduced motion, a small inline footprint, true wording, and an icon that reads on light and
dark tab bars."""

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
                "brand/mark-strip.svg": mb.strip_file(),
                "mark-animated.svg": mb.mark_animated(), "mark-animated-dark.svg": mb.mark_animated("dark"),
                "logo.svg": mb.lockup(), "logo-dark.svg": mb.lockup("dark")}
    stale = [name for name, svg in expected.items() if (WEB / name).read_text() != svg]
    assert not stale, f"run python scripts/make_brand.py: {stale} are out of date"


def test_nav_draws_the_same_shapes_and_timing():
    assert mb.inline_defs() in HTML, "run python scripts/make_brand.py: the nav mark differs from the assets"
    data = json.loads(re.search(r'<script type="application/json" id="ign-plasma">(.*?)</script>', HTML).group(1))
    assert data["turn"] == mb.TURN_S and data["frames"] == mb.FRAMES and data["strip"] == "/brand/mark-strip.svg"
    assert f"animation:ign-roll {mb.TURN_S}s steps({mb.FRAMES}) infinite" in HTML, "the nav strip's CSS timing"
    assert f"turn {mb.TURN_S}s steps(" in mb.mark_animated()
    assert "IGN ? IGN.turn" in HTML, "the Brand page must read the timing from the mark's data"
    # The still band in the page is the strip's first pose, so nothing jumps when the strip takes over.
    assert f'<g id="ign-f0">{mb.steam()}</g>' in mb.strip_file() and f'<g id="ign-r0" class="ign-ring">{mb.steam()}</g>' in HTML


def test_poses_are_shipped_not_computed_in_the_page():
    assert "fetch(IGN.strip)" in HTML
    for name in ("ignGeometry", "ignPaths", "Math.atan2", "facing"):
        assert name not in HTML, f"the page computes the band ({name})"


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
LAYOUTS = (("large", mb.FINE, mb.CUP_L), ("small", mb.COARSE, mb.CUP_S))


def _fill(d: str, size=SIZE) -> np.ndarray:
    return sm.fill(sm.polygons(d), BOX, size)


def _cup(g: dict, size=SIZE) -> np.ndarray:
    p = mb.cup_paths(g)
    return _fill(p["outline"] + p["opening"], size) | _fill(p["handle"], size) | _fill(p["saucer"], size)


def _pieces(frame: int, q: dict) -> tuple:
    return mb.ring_frames(mb.FRAMES, q["rows"])[frame]


def _steam(frame: int, q: dict, size=SIZE) -> np.ndarray:
    return np.logical_or.reduce([sm.fill([poly], BOX, size, nonzero=True) for _, poly in _pieces(frame, q)])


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
        ours = _cup(g) | _steam(0, p)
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


# ------------------------------------------------------------------ the band is the stellarator
def test_the_cross_section_is_elongated_and_makes_half_a_turn_per_period():
    # What the Brand page says: an elongated cross-section that makes half a turn in each of the three field
    # periods, one and a half turns round the machine. Computed from every mode of the median boundary.
    rows = 240
    angles = mb.axis_angles(rows)
    per_period = rows // mb.REF["n_field_periods"]
    assert abs(abs(angles[per_period] - angles[0]) - math.pi) < 0.02
    assert abs(abs(angles[-1] - angles[0]) + math.pi * 3 / rows - 3 * math.pi) < 0.05
    assert all(mb.long_axis(mb.section(2 * math.pi * k / 36))[1] > 1.8 for k in range(36)), "elongated all the way round"
    for i in range(0, rows, 17):
        a = mb.long_axis(mb.section(2 * math.pi * i / rows))[0]
        assert abs((angles[i] - a + math.pi / 2) % math.pi - math.pi / 2) < 1e-9, "the band follows the long axis"


def test_every_pose_shows_three_crossovers():
    # Three pieces between three crossovers, and the colour changes at two of them: a band with three
    # half-twists has one side.
    for q in (mb.COARSE, mb.FINE):
        for frame in range(0, mb.FRAMES, 5 if q is mb.COARSE else 18):
            colours = [c for c, _ in _pieces(frame, q)]
            assert len(colours) == 3 and sorted(colours) in ([0, 0, 1], [0, 1, 1]), (frame, colours)


def _area(poly) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]))) / 2


def _self_crossings(poly) -> int:
    n, hits = len(poly), 0
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            r, s_ = poly[j], poly[(j + 1) % n]
            d = (q[0] - p[0]) * (s_[1] - r[1]) - (q[1] - p[1]) * (s_[0] - r[0])
            if abs(d) < 1e-12:
                continue
            t = ((r[0] - p[0]) * (s_[1] - r[1]) - (r[1] - p[1]) * (s_[0] - r[0])) / d
            u = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / d
            hits += 1e-9 < t < 1 - 1e-9 and 1e-9 < u < 1 - 1e-9
    return hits


def test_no_slivers_hooks_or_tears():
    # Each piece is a simple polygon of real size, and together they cover the band exactly: the union matches a
    # dense mesh of the band surface, so there are no gaps at the crossovers and nothing outside the band.
    for frame in (0, 17, 40):
        pieces = mb.ring_frames(mb.FRAMES, mb.COARSE["rows"])[frame]
        total = sum(_area(p) for _, p in pieces)
        for _, poly in pieces:
            assert _area(poly) > 0.12 * total, f"frame {frame}: a sliver of {_area(poly) / total:.1%}"
            assert _self_crossings(mb._simplify(poly, mb.FINE["tol"])) == 0, f"frame {frame}: a piece crosses itself"
        pts, _ = mb._band(frame / mb.FRAMES, 480)
        size, k = (256, 256), 4
        mesh = np.zeros(size, bool)
        for i in range(480):
            a, b = pts[i], pts[(i + 1) % 480]
            quad = [a[0][:2], a[1][:2], b[1][:2], b[0][:2]] if i < 479 else [a[0][:2], a[1][:2], b[0][:2], b[1][:2]]
            xs, ys = [x * k for x, _ in quad], [y * k for _, y in quad]
            x0, y0, x1, y1 = int(min(xs)), int(min(ys)), math.ceil(max(xs)), math.ceil(max(ys))
            mesh[y0:y1, x0:x1] |= sm.fill([quad], (x0 / k, y0 / k, x1 / k, y1 / k), (x1 - x0, y1 - y0), nonzero=True)
        drawn = _steam(frame, mb.FINE, size)
        assert sm.iou(drawn, mesh) > 0.97, f"frame {frame}: drawing and band differ ({sm.iou(drawn, mesh):.3f})"


def test_motion_travels_round_and_loops():
    # The seam crossover is followed from pose to pose; on screen it moves with the turning band.
    seams, seam = [], None
    for q in range(mb.FRAMES + 1):
        _, seam = mb.band_pieces(q / mb.FRAMES, mb.COARSE["rows"], seam)
        seams.append(seam + 2 * math.pi * q / mb.FRAMES)
    steps = [(b - a + math.pi) % (2 * math.pi) - math.pi for a, b in zip(seams, seams[1:])]
    assert max(abs(s) for s in steps) < math.radians(25), "the crossovers jump"
    assert abs(abs(sum(steps)) - 2 * math.pi) < 0.2, "the crossovers travel once round the ring in a turn"
    last, _ = mb.band_pieces(1.0, mb.COARSE["rows"], seams[-2] - 2 * math.pi * (mb.FRAMES - 1) / mb.FRAMES)
    first = mb.ring_frames(mb.FRAMES, mb.COARSE["rows"])[0]
    assert [c for c, _ in last] == [c for c, _ in first], "the loop has a seam"
    size = (128, 128)
    for q in range(0, mb.FRAMES, 9):
        a, b = _steam(q, mb.COARSE, size), _steam((q + 1) % mb.FRAMES, mb.COARSE, size)
        assert (a ^ b).sum() < 0.25 * a.sum(), f"step {q} changes too much"


def test_band_is_no_wider_than_the_bowl_and_clear_of_the_cup():
    for name, q, g in LAYOUTS:
        size = (256, 256)
        p = mb.cup_paths(g)
        solid = _fill(p["outline"], size) | _fill(p["handle"], size) | _fill(p["saucer"], size)
        for frame in (0, 18, 36, 54):
            m = _steam(frame, q, size)
            cols = np.nonzero(m.any(axis=0))[0]
            assert (cols[-1] - cols[0] + 1) / 4 <= 2 * g["rx"] + 1, f"{name}: the band is wider than the bowl"
            assert not (m & solid).any(), f"{name} band touches the cup"
            assert not m[:8].any() and not m[:, :8].any() and not m[:, -8:].any(), f"{name} band nears the edge"


def test_small_mark_has_no_sub_pixel_detail():
    # At 32 px one unit is half a pixel. Opening the band with a disc 3 units across (1.5 px) keeps all of it
    # but the pointed ends at the crossovers.
    size, r = (256, 256), 6
    offsets = [(dy, dx) for dy in range(-r, r + 1) for dx in range(-r, r + 1) if dy * dy + dx * dx <= r * r]

    def shifted(m: np.ndarray, dy: int, dx: int) -> np.ndarray:
        return np.pad(m, r)[r + dy: r + dy + m.shape[0], r + dx: r + dx + m.shape[1]]

    for frame in (0, 25, 50):
        m = _steam(frame, mb.COARSE, size)
        eroded = np.logical_and.reduce([shifted(m, dy, dx) for dy, dx in offsets])
        opened = np.logical_or.reduce([shifted(eroded, dy, dx) for dy, dx in offsets])
        kept = opened.sum() / m.sum()
        assert kept > 0.85, f"{1 - kept:.3f} of the small band is thinner than 3 units"
    g = mb.CUP_S
    assert g["lip"] >= 3 and g["ro"] - g["ri"] >= 3 and 2 * g["sry"] >= 8, "lip, handle and saucer stay 1.5 px wide at 32 px"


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
    assert "@media (prefers-reduced-motion:reduce){.turn{animation:none}}" in mb.mark_animated()
    assert 'if (!ready || !motionOn()) { show("#ign-r0"); return; }' in HTML, "still when motion is off"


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
    source = Path(mb.__file__).read_text()
    for claim in ("taken one Fourier coefficient at a time", "not a computed equilibrium",
                  "an elongated shape that makes half a turn in each of the three field periods",
                  "Its round path and its width are drawing", "has only one side", "This motion is drawing"):
        assert claim in brand, claim
    for wrong in ("bean", "winds across", "flux surface", "straightened out", "halves of the Fourier angle"):
        assert wrong not in brand and wrong not in source, wrong
