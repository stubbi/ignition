"""The brand assets in web/ are exactly what scripts/make_brand.py draws, and the mark keeps the
properties its design depends on: one timing everywhere, a still mark under reduced motion and a
pause control, steam that never collides with itself or the cup, a handle that fits the cup's side,
wisps that are true mirror images, and an icon that reads on light and dark tab bars."""

import importlib.util
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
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
    assert data["period"] == mb.PERIOD_S
    assert f"animation:w0 {mb.PERIOD_S}s" in mb.mark_animated()
    assert "IGN ? IGN.period" in HTML, "the Brand page must read the period from the mark's data"


def test_motion_can_be_paused_and_follows_reduced_motion():
    assert ":root[data-motion=off] *" in HTML and "animation:none!important" in HTML
    assert 'data-motion-toggle aria-pressed="false"' in HTML, "the footer needs the pause control"
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in HTML
    assert "@media (prefers-reduced-motion:reduce){.w0,.w1,.w2{animation:none}}" in mb.mark_animated()


def _poly(frac, i, n=96):
    k = mb.WISP_SIZE / mb.EXTENT
    return [(mb.WISP_X[i] + k * x, mb.WISP_Y[i] - k * z) for x, z in mb.section(frac, n)]


def _inside(p, poly):
    x, y, c = p[0], p[1], False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def test_steam_never_collides_over_a_cycle():
    for step in range(24):
        polys = [_poly(f, i) for i, f in enumerate(mb.wisp_fracs(step / 24))]
        for a, b in ((0, 1), (1, 2)):
            assert not any(_inside(p, polys[b]) for p in polys[a]) and not any(_inside(p, polys[a]) for p in polys[b])
            gap = min(math.dist(p, q) for p in polys[a] for q in polys[b])
            assert gap > 1.0, f"wisps {a} and {b} come within {gap:.2f} units at step {step}"
        for poly in polys:
            assert max(y for _, y in poly) < mb.MUG["top"] - 0.5, "steam must clear the cup's rim"
            assert min(y for _, y in poly) > 1 and min(x for x, _ in poly) > 1 and max(x for x, _ in poly) < 63


def test_handle_fits_and_its_hole_reads_at_16_px():
    for g, scale in ((mb.MUG, 1.0), (mb.MUG_SMALL, 0.9)):
        mb.mug_path(g)  # raises when the fillets miss the straight side
        width = (g["hx"] + g["ri"] - g["x1"]) * scale * 16 / 64
        assert width >= (1.0 if g is mb.MUG_SMALL else 0.8), f"handle hole is {width:.2f} px wide at 16 px"


def test_outer_wisps_are_mirror_images():
    # Stellarator symmetry: the cut at -phi is the cut at +phi turned upside down.
    a, b = mb.section(mb.SPREAD, 180), mb.section(-mb.SPREAD, 180)
    worst = max(min(math.dist((x, -z), q) for q in b) for x, z in a)
    assert worst < 2e-3 * mb.EXTENT


def test_icon_reads_on_its_tile():
    from brand_check import contrast  # scripts/ is on the path via make_brand

    fav = (WEB / "favicon.svg").read_text()
    tile = re.search(r'<rect[^>]*fill="(#[0-9A-Fa-f]{6})"', fav).group(1)
    assert contrast(mb.D["ink"], tile) >= 7 and contrast(mb.STEAM["dark"], tile) >= 3


def test_colour_wording_does_not_claim_true_line_colours():
    assert "Every interface colour is an emission line" not in HTML
    assert "not measured from the lines" in HTML and "not measured from the lines" in (WEB / "brand" / "tokens.css").read_text()


def test_brand_files_exist():
    from arena.site import BRAND_FILES

    missing = [f for f in BRAND_FILES if not (WEB / f).is_file()]
    assert not missing, f"run python scripts/make_brand.py --og: {missing} are missing"
