"""Check the Ignition palette: WCAG contrast of every text colour on its grounds, and whether
the four spectral accents stay distinguishable under the three common colour-vision deficiencies.

    python scripts/brand_check.py            # prints the report, exits 1 on any failure
    python scripts/brand_check.py --json     # machine-readable, used by the /brand page
"""

from __future__ import annotations

import itertools
import json
import math
import sys

# ------------------------------------------------------------------ the palette (single source of truth)
# Each accent is named after an emission line of a deuterium-tritium plasma or its helium ash; the hues are
# chosen for contrast on our grounds, not measured from the lines. The ground is vessel steel.
SPECTRUM = {
    "d-alpha": {"nm": 656.1, "line": "Deuterium Balmer-alpha", "role": "Live, frontier, focus, primary action",
                "light": "#C4245C", "dark": "#F2618F"},
    "he-d3": {"nm": 587.6, "line": "Helium I D3", "role": "Records (helium is what D-T fusion makes)",
              "light": "#E3A21A", "dark": "#F4C25A", "text_light": "#7A4D00", "mark_light": "#B47C00"},
    "h-beta": {"nm": 486.1, "line": "Balmer-beta", "role": "Verified by the pinned verifier",
               "light": "#0C5E8C", "dark": "#4FC3D9"},
    "h-gamma": {"nm": 434.0, "line": "Balmer-gamma", "role": "Proved in Lean",
                "light": "#6B2FBF", "dark": "#AE9CFF"},
}
NEUTRAL = {
    "light": {"paper": "#EEF1F4", "panel": "#F8FAFB", "ink": "#13203A", "body-ink": "#2B3850", "muted": "#566274",
              "rule": "#CCD3DC", "warn": "#9A4A00"},
    "dark": {"paper": "#0E1726", "panel": "#152137", "ink": "#E8EDF5", "body-ink": "#C8D2DF", "muted": "#9CA9BB",
             "rule": "#2B3950", "warn": "#E39A4E"},
}
# matplotlib "plasma" (van der Walt and Smith): perceptually uniform, readable in greyscale and under CVD
PLASMA = ["#0D0887", "#5302A3", "#8B0AA5", "#B83289", "#DB5C68", "#F48849", "#FEBC2A", "#F0F921"]
# Track identity in charts (--t1..--t3): the Balmer hues, re-stepped in dark mode to sit in the chart lightness band.
# Checked here for 3:1 non-text contrast; the categorical CVD check is the dataviz validator's (docs: wt-notes/boards.md).
TRACKS = {"s1-geometrical": {"light": "#0C5E8C", "dark": "#38AFC8"},
          "s2-simple-to-build": {"light": "#C4245C", "dark": "#EE5A8A"},
          "s3-mhd-stable": {"light": "#6B2FBF", "dark": "#9C86F7"}}


# ------------------------------------------------------------------ colour maths
def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def luminance(h: str) -> float:
    r, g, b = (_lin(c) for c in rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# The mark: an ink knot whose one colour is the bead, Dalpha of the other theme, which stands out most against
# the knot it sits on. The knot must clear 3:1 on its grounds; the bead must clear 3:1 on the knot and stay
# apart from it under each colour-vision deficiency.
MARK = {"knot": {"light": NEUTRAL["light"]["ink"], "dark": NEUTRAL["dark"]["ink"]},
        "bead": {"light": SPECTRUM["d-alpha"]["dark"], "dark": SPECTRUM["d-alpha"]["light"]}}


# Machado, Oliveira and Fernandes (2009), severity 1.0, applied in linear RGB
CVD = {
    "protanopia": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    "deuteranopia": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
    "tritanopia": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]],
}


def simulate(h: str, kind: str) -> tuple[float, float, float]:
    lin = [_lin(c) for c in rgb(h)]
    m = CVD[kind]
    out = [max(0.0, min(1.0, sum(m[i][j] * lin[j] for j in range(3)))) for i in range(3)]
    return tuple(out)  # type: ignore[return-value]


def _lab(lin: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = lin
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116  # noqa: E731
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(a: tuple, b: tuple) -> float:
    return math.dist(_lab(a), _lab(b))


# ------------------------------------------------------------------ the checks
def report() -> dict:
    out = {"contrast": [], "cvd": [], "failures": []}
    for mode in ("light", "dark"):
        n = NEUTRAL[mode]
        pairs = [("ink", n["ink"], 7.0), ("body-ink", n["body-ink"], 7.0), ("muted", n["muted"], 4.5),
                 ("warn", n["warn"], 4.5)]
        for k, v in SPECTRUM.items():
            if k == "he-d3" and mode == "light":  # light gold is a fill under ink text; marks and text use darker steps
                pairs += [("he-d3 mark", v["mark_light"], 3.0), ("he-d3 text", v["text_light"], 4.5)]
            else:
                pairs.append((k, v[mode], 4.5 if k != "he-d3" else 3.0))
        for ground in ("paper", "panel"):
            for name, col, need in pairs:
                c = contrast(col, n[ground])
                row = {"mode": mode, "colour": name, "hex": col, "on": ground, "ratio": round(c, 2), "need": need,
                       "ok": c >= need}
                out["contrast"].append(row)
                if not row["ok"]:
                    out["failures"].append(f"{mode}: {name} {col} on {ground} = {c:.2f}, needs {need}")
        # ink on gold fill (record pill)
        c = contrast(n["ink"] if mode == "light" else NEUTRAL["light"]["ink"], SPECTRUM["he-d3"][mode])
        out["contrast"].append({"mode": mode, "colour": "ink on he-d3 fill", "hex": SPECTRUM["he-d3"][mode],
                                "on": "he-d3", "ratio": round(c, 2), "need": 4.5, "ok": c >= 4.5})
        if c < 4.5:
            out["failures"].append(f"{mode}: ink on gold fill = {c:.2f}")
        # accents must separate from each other under each deficiency (deltaE76 >= 18 is clearly different)
        for kind in ("normal", *CVD):
            for (ka, va), (kb, vb) in itertools.combinations(SPECTRUM.items(), 2):
                sa = tuple(_lin(c) for c in rgb(va[mode])) if kind == "normal" else simulate(va[mode], kind)
                sb = tuple(_lin(c) for c in rgb(vb[mode])) if kind == "normal" else simulate(vb[mode], kind)
                d = delta_e(sa, sb)
                row = {"mode": mode, "vision": kind, "a": ka, "b": kb, "delta_e": round(d, 1), "ok": d >= 18}
                out["cvd"].append(row)
                if not row["ok"]:
                    out["failures"].append(f"{mode}/{kind}: {ka} vs {kb} deltaE {d:.1f}")
        knot, bead = MARK["knot"][mode], MARK["bead"][mode]
        for name, a, b in (("mark knot on paper", knot, n["paper"]), ("mark knot on panel", knot, n["panel"]),
                           ("mark bead on knot", bead, knot)):
            c = contrast(a, b)
            out["contrast"].append({"mode": mode, "colour": name, "hex": a, "on": b, "ratio": round(c, 2), "need": 3.0,
                                    "ok": c >= 3.0})
            if c < 3.0:
                out["failures"].append(f"{mode}: {name} = {c:.2f}, needs 3")
        for kind in ("normal", *CVD):
            sa = tuple(_lin(c) for c in rgb(knot)) if kind == "normal" else simulate(knot, kind)
            sb = tuple(_lin(c) for c in rgb(bead)) if kind == "normal" else simulate(bead, kind)
            d = delta_e(sa, sb)
            out["cvd"].append({"mode": mode, "vision": kind, "a": "mark knot", "b": "mark bead", "delta_e": round(d, 1),
                               "ok": d >= 18})
            if d < 18:
                out["failures"].append(f"{mode}/{kind}: mark bead vs knot deltaE {d:.1f}")
        for track, v in TRACKS.items():
            for ground in ("paper", "panel"):
                c = contrast(v[mode], n[ground])
                out["contrast"].append({"mode": mode, "colour": f"chart {track}", "hex": v[mode], "on": ground,
                                        "ratio": round(c, 2), "need": 3.0, "ok": c >= 3.0})
                if c < 3.0:
                    out["failures"].append(f"{mode}: chart colour {track} {v[mode]} on {ground} = {c:.2f}, needs 3")
    return out


if __name__ == "__main__":
    r = report()
    if "--json" in sys.argv:
        print(json.dumps(r, indent=1))
    else:
        for row in r["contrast"]:
            print(f"{row['mode']:5} {row['colour']:18} {row['hex']} on {row['on']:6} {row['ratio']:5.2f} "
                  f"(needs {row['need']}) {'ok' if row['ok'] else 'FAIL'}")
        worst = {}
        for row in r["cvd"]:
            k = (row["mode"], row["vision"])
            if k not in worst or row["delta_e"] < worst[k]["delta_e"]:
                worst[k] = row
        for (mode, vision), row in worst.items():
            print(f"{mode:5} {vision:13} closest pair {row['a']}/{row['b']} deltaE {row['delta_e']}")
        print("FAILURES:" if r["failures"] else "all checks pass")
        for f in r["failures"]:
            print("  " + f)
    sys.exit(1 if r["failures"] else 0)
