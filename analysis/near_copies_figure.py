"""Draw analysis/out/near_copies.json: how far each result moved from the nearest earlier design and what it gained.

    python analysis/near_copies_figure.py --out figure.png

Left, S1 and S2: every record step against the nearest earlier design with a score, with the copies of the S1
record scored in analysis/out/copy_scores.json. Right, S3: every point that joined the front, against the area it
added on its own. Distances at or below 1e-15 are drawn at 1e-15.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from arena import engine  # noqa: E402

INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
SERIES = {"S1": "#257de0", "S2": "#f47230", "S3": "#00b894"}
FLOOR = 1e-15
NO_GAIN = 2e-12  # where results that gained nothing are drawn


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "analysis" / "out" / "near_copies.json"))
    ap.add_argument("--copies", default=str(ROOT / "analysis" / "out" / "copy_scores.json"))
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    d = json.loads(Path(a.data).read_text())
    copies = json.loads(Path(a.copies).read_text()) if Path(a.copies).exists() else {}
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED,
                         "ytick.color": MUTED, "text.color": INK})
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 4.6), sharex=True)
    low, high = engine.GAIN_PER_DISTANCE
    xs = [1e-16, 1]
    for ax in (left, right):
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.grid(True, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        ax.axvspan(1e-16, engine.COPY, color="#f2f2f2", zorder=0)
        ax.axvline(engine.COPY, color=MUTED, linewidth=1)
        ax.text(engine.COPY * 0.6, 0.97, f"same surface\n(within {engine.COPY:g})", transform=ax.get_xaxis_transform(),
                ha="right", va="top", color=MUTED)
        ax.set_xlim(*xs)
        ax.set_xlabel("distance to the nearest earlier design (mean minor radii)")
    for name, board in (("S1", "s1-geometrical"), ("S2", "s2-simple-to-build")):
        pts = [(r["distance_scored"], r["gain_over_scored"]) for r in d[board]
               if r["record"] and r.get("distance_scored") is not None and r["gain_over_scored"] > 0]
        left.scatter([max(x, FLOOR) for x, _ in pts], [y for _, y in pts], s=26, color=SERIES[name],
                     edgecolor="white", linewidth=0.8, label=f"{name} record steps ({len(pts)})", zorder=3)
    cs = [(c["distance"], c["gain"], k) for k, c in copies.get("copies", {}).items() if c.get("gain") is not None]
    if cs:
        ys = [y if y > 0 else NO_GAIN for _, y, _ in cs]
        left.scatter([max(x, FLOOR) for x, _, _ in cs], ys, s=34, facecolor="none", edgecolor=INK, linewidth=1.2,
                     marker="D", label="copies of the S1 record, scored", zorder=4)
        for (x, _, k), y in zip(cs, ys):
            left.annotate(k, (max(x, FLOOR), y), xytext=(4, 4), textcoords="offset points", color=MUTED, fontsize=8)
    left.axhline(NO_GAIN * 2.2, color=GRID, linewidth=0.8)
    left.text(1.5e-16, NO_GAIN, "no gain", color=MUTED, va="center", fontsize=8)
    band = [x for x in (engine.COPY, engine.NEAR)]
    left.plot(band, [low * x for x in band], color=INK, linewidth=1.5)
    left.plot(band, [high * x for x in band], color=INK, linewidth=1.5)
    left.axvline(engine.NEAR, color=MUTED, linewidth=1, linestyle=(0, (3, 3)))
    left.text(engine.NEAR * 1.15, 1e-9, f"beyond {engine.NEAR:g}:\nany gain", color=MUTED, va="bottom")
    left.text(2e-6, high * 2e-6 * 2.2, f"at most {high:g} per minor radius", rotation=26, color=INK, fontsize=8)
    left.text(2e-6, low * 2e-6 / 5.5, f"at least {low:g} per minor radius", rotation=26, color=INK, fontsize=8)
    left.set_ylim(1e-12, 1)
    left.set_ylabel("gain over that design's score")
    left.set_title("S1 and S2: record steps", loc="left", fontsize=10)
    left.legend(loc="upper left", bbox_to_anchor=(0.0, 0.86), frameon=False, fontsize=8)
    pts = [(r["distance"], r["gain"]) for r in d.get("s3-mhd-stable", []) if r.get("distance") is not None
           and r["gain"] > 0]
    right.scatter([max(x, FLOOR) for x, _ in pts], [y for _, y in pts], s=10, color=SERIES["S3"], alpha=0.6,
                  linewidth=0, label=f"S3 points within {d['s3_cap']:g} of a front point ({len(pts)})", zorder=3)
    zero = d["s3-counts"]["within_cap"] - len(pts)
    right.text(1.5e-16, NO_GAIN, f"{zero} points that add no area on their own are not drawn", color=MUTED,
               va="center", fontsize=8)
    right.set_ylim(1e-12, 1)
    right.set_ylabel("hypervolume the point adds on its own")
    right.set_title("S3: points that joined the front", loc="left", fontsize=10)
    right.legend(loc="upper left", bbox_to_anchor=(0.0, 0.86), frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(a.out, dpi=160)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
