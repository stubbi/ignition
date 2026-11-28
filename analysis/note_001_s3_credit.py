"""Ignition technical note 1: on the S3 board, does ranking by own hypervolume reward progress?

Reproduce:
    python -m arena.repo reindex --repo <records repo> --db /tmp/n1.db
    python analysis/note_001_s3_credit.py --db /tmp/n1.db --out analysis/out/note_001.json

Three measures per solver, all on the official S3 objective (minimise -L_gradB and aspect ratio,
reference point (1, 20)):
  own_hv        hypervolume of the solver's own best submission (what the Hugging Face board ranks)
  moved         hypervolume the solver's submissions added to the community front, in submission
                order (what Ignition credits)
  exclusive     hypervolume that would vanish from today's community front if the solver's
                points were removed (who holds the front up now)
It also counts how many of each solver's front points were exact or near duplicates (within 1e-9
in both coordinates) of points already submitted by someone else.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arena.pareto import REFERENCE_POINT, front, hypervolume  # noqa: E402
from arena.store import Store  # noqa: E402

BOARD = "s3-mhd-stable"


def kendall_tau(a: list[str], b: list[str]) -> float:
    pos = {k: i for i, k in enumerate(b)}
    items = [k for k in a if k in pos]
    n, s = len(items), 0
    for i in range(n):
        for j in range(i + 1, n):
            s += 1 if pos[items[i]] < pos[items[j]] else -1
    return s / (n * (n - 1) / 2) if n > 1 else 1.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    st = Store(a.db)
    subs = st.q("SELECT id, handle, created FROM submissions WHERE board=? AND status='accepted' ORDER BY created, id",
                (BOARD,))
    pts = defaultdict(list)
    for r in st.q("SELECT submission, x, y FROM front_points WHERE board=?", (BOARD,)):
        pts[r["submission"]].append((r["x"], r["y"]))

    own = defaultdict(float)
    moved = defaultdict(float)
    dup = defaultdict(lambda: [0, 0])  # [duplicates, total front points]
    community: list[tuple[float, float]] = []
    seen: dict[tuple[float, float], str] = {}
    timeline = []
    for s in subs:
        p = pts.get(s["id"], [])
        own[s["handle"]] = max(own[s["handle"]], hypervolume(p))
        before = hypervolume(community)
        for q in front(p):
            dup[s["handle"]][1] += 1
            if any(abs(q[0] - k[0]) < 1e-9 and abs(q[1] - k[1]) < 1e-9 and h != s["handle"] for k, h in seen.items()):
                dup[s["handle"]][0] += 1
        for q in p:
            seen.setdefault(q, s["handle"])
        community = front(community + p)
        gain = hypervolume(community) - before
        moved[s["handle"]] += gain
        timeline.append({"t": s["created"], "submission": s["id"], "handle": s["handle"],
                         "community_hv": hypervolume(community), "gain": gain})

    final_hv = hypervolume(community)
    owner = {q: seen[q] for q in community}
    exclusive = {}
    for h in own:
        rest = [q for q in community if owner[q] != h]
        exclusive[h] = final_hv - hypervolume(rest)

    by_own = sorted(own, key=lambda h: -own[h])
    by_moved = sorted(own, key=lambda h: -moved[h])
    rows = [{"handle": h, "rank_own": by_own.index(h) + 1, "rank_moved": by_moved.index(h) + 1,
             "own_hv": round(own[h], 4), "moved": round(moved[h], 4), "exclusive": round(exclusive[h], 4),
             "front_points": dup[h][1], "duplicates_of_others": dup[h][0],
             "submissions": sum(1 for s in subs if s["handle"] == h)} for h in by_own]
    out = {"board": BOARD, "reference_point": REFERENCE_POINT, "accepted_submissions": len(subs),
           "solvers": len(own), "community_hv": round(final_hv, 4),
           "kendall_tau_own_vs_moved": round(kendall_tau(by_own, by_moved), 3),
           "front_owners": sorted({owner[q] for q in community}), "rows": rows, "timeline": timeline}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1))
    for r in rows:
        print(f"{r['rank_own']:>2} {r['rank_moved']:>2} {r['handle']:28} own {r['own_hv']:9.3f} moved {r['moved']:8.3f} "
              f"excl {r['exclusive']:7.3f} pts {r['front_points']:3} dup {r['duplicates_of_others']:3} subs {r['submissions']}")
    print("community", out["community_hv"], "tau", out["kendall_tau_own_vs_moved"], "owners", out["front_owners"])


if __name__ == "__main__":
    main()
