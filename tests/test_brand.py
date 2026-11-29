"""The brand assets in web/ are exactly what scripts/make_brand.py draws, and the mark keeps the
properties its design depends on: a seamless turn, a still mark under reduced motion, a favicon
that follows the colour scheme, and every brand file the Brand page links to."""

import importlib.util
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
spec = importlib.util.spec_from_file_location("make_brand", ROOT / "scripts" / "make_brand.py")
mb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mb)


def test_assets_match_the_generator():
    expected = {"favicon.svg": mb.favicon(), "mark.svg": mb.mark(64), "mark-dark.svg": mb.mark(64, "dark"),
                "mark-animated.svg": mb.mark_animated(), "mark-animated-dark.svg": mb.mark_animated("dark"),
                "logo.svg": mb.lockup(), "logo-dark.svg": mb.lockup("dark")}
    stale = [name for name, svg in expected.items() if (WEB / name).read_text() != svg]
    assert not stale, f"run python scripts/make_brand.py: {stale} are out of date"


def test_nav_draws_the_same_shapes():
    html = (WEB / "index.html").read_text()
    assert mb.inline_defs() in html, "run python scripts/make_brand.py: the nav mark differs from the assets"


def test_turn_is_seamless_and_stops_for_reduced_motion():
    # A rotation by one field period maps the ring onto itself, so a continuous turn has no seam.
    anchors = []
    for sub in mb.plasma_path(cx=0, cy=0).split("M")[1:]:
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", sub)]
        anchors += [(nums[i], nums[i + 1]) for i in range(6, len(nums), 6)]
    t = 2 * math.pi / mb.NFP
    for x, y in anchors:
        rx, ry = x * math.cos(t) - y * math.sin(t), x * math.sin(t) + y * math.cos(t)
        assert min(math.hypot(rx - u, ry - v) for u, v in anchors) < 0.02
    html = (WEB / "index.html").read_text()
    assert re.search(r"@media \(prefers-reduced-motion:reduce\)\{\.ign-plasma\{animation:none\}\}", html)
    assert "prefers-reduced-motion:reduce" in mb.mark_animated()


def test_favicon_follows_the_colour_scheme():
    assert "@media (prefers-color-scheme:dark)" in (WEB / "favicon.svg").read_text()


def test_brand_files_exist():
    from arena.site import BRAND_FILES

    missing = [f for f in BRAND_FILES if not (WEB / f).is_file()]
    assert not missing, f"run python scripts/make_brand.py --og: {missing} are missing"
