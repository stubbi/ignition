"""Draw the history against the rule: how far each result is from the designs before it, and what it gained.

    python analysis/near_copies_figure.py --out figure.png

Left, S1 and S2: every record step, at its distance to the nearest earlier design (analysis/out/near_copies.json)
and its gain over the standing record relative to its score (analysis/out/record_steps.json), with the size of the
score change of each copy of the S1 record (analysis/out/copy_scores.json). Right, S3: every point that joined the
front within 1e-3 of an earlier one, against the area it added on its own. Distances at or below 1e-15 are drawn at
1e-15.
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
OUT = ROOT / "analysis" / "out"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    near = json.loads((OUT / "near_copies.json").read_text())
    steps = json.loads((OUT / "record_steps.json").read_text())
    copies = json.loads((OUT / "copy_scores.json").read_text())
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED,
                         "ytick.color": MUTED, "text.color": INK})
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 4.6), sharex=True)
    for ax in (left, right):
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.grid(True, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        ax.axvspan(1e-16, engine.COPY, color="#f2f2f2", zorder=0)
        ax.axvline(engine.COPY, color=MUTED, linewidth=1)
        ax.text(engine.COPY * 0.6, 0.97, f"same surface\n(within {engine.COPY:g})", transform=ax.get_xaxis_transform(),
                ha="right", va="top", color=MUTED)
        ax.set_xlim(1e-16, 1)
        ax.set_xlabel("distance to the nearest earlier design (mean minor radii)")
    distance = {r["id"]: r.get("distance") for b in ("s1-geometrical", "s2-simple-to-build") for r in near[b]}
    for name, board in (("S1", "s1-geometrical"), ("S2", "s2-simple-to-build")):
        pts = [(distance.get(r["id"]), r["relative"]) for r in steps["single"]
               if r["board"] == board and r["standing"] and distance.get(r["id"]) is not None]
        left.scatter([max(x, FLOOR) for x, _ in pts], [y for _, y in pts], s=26, color=SERIES[name],
                     edgecolor="white", linewidth=0.8, label=f"{name} record steps ({len(pts)})", zorder=3)
    cs = [(c["distance"], abs(c["gain"]) / copies["score"], k) for k, c in copies["copies"].items()
          if c.get("gain") not in (None, 0) and abs(c["gain"]) < 0.5]
    left.scatter([max(x, FLOOR) for x, _, _ in cs], [y for _, y, _ in cs], s=34, facecolor="none", edgecolor=INK,
                 linewidth=1.2, marker="D", label="copies of the S1 record: size of the score change (all lost)",
                 zorder=4)
    for x, y, k in cs:
        left.annotate(k, (max(x, FLOOR), y), xytext=(8, -3), textcoords="offset points",
                      ha="left", color=MUTED, fontsize=8)
    left.axhline(engine.TOLERANCE, color=INK, linewidth=1.5)
    left.text(1.5e-16, engine.TOLERANCE * 1.4, f"{engine.TOLERANCE:g} of the score: a record must gain more",
              color=INK, fontsize=8)
    left.set_ylim(1e-9, 1)
    left.set_ylabel("gain over the standing record / score")
    left.set_title("S1 and S2: record steps", loc="left", fontsize=10)
    left.legend(loc="upper left", bbox_to_anchor=(0.0, 0.86), frameon=False, fontsize=8)
    pts = [(r["distance"], r["gain"]) for r in near.get("s3-mhd-stable", []) if r.get("distance") is not None
           and r["gain"] > 0]
    right.scatter([max(x, FLOOR) for x, _ in pts], [y for _, y in pts], s=10, color=SERIES["S3"], alpha=0.6,
                  linewidth=0, label=f"S3 points within {near['s3_cap']:g} of an earlier point ({len(pts)})", zorder=3)
    zero = near["s3-counts"]["within_cap"] - len(pts)
    right.text(1.5e-16, 2e-12, f"{zero} points that add no area on their own are not drawn", color=MUTED,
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
