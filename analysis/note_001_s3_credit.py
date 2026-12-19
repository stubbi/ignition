"""Ignition technical note 1: on the S3 board, does ranking by own hypervolume reward progress?

Reproduce (reads the records repository directly; no database):
    python analysis/note_001_s3_credit.py --repo <records repo> --out note_001.json
or, with the figures, `python -m arena.reports build --repo <records repo> --slug note-001-own-hypervolume`.

A published note describes the records up to one day. `--until 2026-11-28` leaves out every submission made
after that day (UTC); the report build passes the day the note was published, so a submission that arrives
later does not rewrite it. Without `--until` the analysis takes the records as they are today.

Each submission's points are its feasible points as recorded: objectives.json for imported entries, the
receipt's per-boundary results for entries verified here. (The rebuilt index keeps only points that are on
the community front, so it cannot give a submission's own hypervolume.)

Three measures per solver, all on the official S3 objective (minimise -L_gradB and aspect ratio,
reference point (1, 20)):
  own_hv        hypervolume of the solver's own best submission (what the Hugging Face board ranks)
  moved         hypervolume the solver's submissions added to the community front, in submission
                order (what Ignition credits)
  exclusive     hypervolume that would vanish from today's community front if every point the solver
                submitted first were removed; points of others that the solver's points dominated come back,
                so this is computed from all submitted points, not from today's front alone
It also counts how many of each solver's front points were exact or near duplicates (within 1e-9
in both coordinates) of points already submitted by someone else.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arena.boards import BOARDS  # noqa: E402
from arena.pareto import REFERENCE_POINT, front, hypervolume  # noqa: E402

BOARD = "s3-mhd-stable"


def kendall_tau(a: list[str], b: list[str]) -> float:
    pos = {k: i for i, k in enumerate(b)}
    items = [k for k in a if k in pos]
    n, s = len(items), 0
    for i in range(n):
        for j in range(i + 1, n):
            s += 1 if pos[items[i]] < pos[items[j]] else -1
    return s / (n * (n - 1) / 2) if n > 1 else 1.0


def end_of_day(day: str) -> float:
    """The last second of a `YYYY-MM-DD` day in UTC, as the records store time."""
    return datetime.fromisoformat(day).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc).timestamp()


def from_records(repo: Path, until: str | None = None) -> tuple[list[dict], dict]:
    """Accepted S3 submissions in the public view, in submission order, and each one's feasible points. With
    `until`, only those submitted up to the end of that day."""
    tol = BOARDS[BOARD].tolerance
    last = end_of_day(until) if until else None
    subs, pts = [], {}
    for mf in sorted((repo / "submissions" / BOARD).glob("*/*/*/meta.json")):
        d = mf.parent
        m = json.loads(mf.read_text())
        rc = json.loads((d / "receipt.json").read_text()) if (d / "receipt.json").exists() else {}
        if rc.get("status") != "accepted" or (m.get("source") == "arena" and m.get("visibility") != "public"):
            continue
        if last is not None and m["created"] > last:
            continue
        subs.append({"id": m["id"], "handle": m["handle"], "created": m["created"]})
        if (d / "objectives.json").exists():
            pts[m["id"]] = [(float(x), float(y)) for x, y, f, _ in json.loads((d / "objectives.json").read_text())
                            if f <= tol]
        else:
            pts[m["id"]] = [(float(r["point"][0]), float(r["point"][1])) for r in rc.get("results") or []
                            if r.get("feasible")]
    subs.sort(key=lambda s: (s["created"], s["id"]))
    return subs, pts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, help="the records repository")
    ap.add_argument("--out", required=True)
    ap.add_argument("--until", metavar="YYYY-MM-DD", help="leave out submissions made after this day (UTC)")
    a = ap.parse_args()
    subs, pts = from_records(Path(a.repo), a.until)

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
        rest = front([q for q, first in seen.items() if first != h])
        exclusive[h] = final_hv - hypervolume(rest)

    by_own = sorted(own, key=lambda h: -own[h])
    by_moved = sorted(own, key=lambda h: -moved[h])
    rows = [{"handle": h, "rank_own": by_own.index(h) + 1, "rank_moved": by_moved.index(h) + 1,
             "own_hv": round(own[h], 4), "moved": round(moved[h], 4), "exclusive": round(exclusive[h], 4),
             "front_points": dup[h][1], "duplicates_of_others": dup[h][0],
             "submissions": sum(1 for s in subs if s["handle"] == h)} for h in by_own]
    first_hv = timeline[0]["community_hv"] if timeline else 0.0
    added = final_hv - first_hv
    after_first = defaultdict(float)
    for e in timeline[1:]:
        after_first[e["handle"]] += e["gain"]
    top3 = sorted(after_first, key=lambda h: -after_first[h])[:3]
    out = {"board": BOARD, "reference_point": REFERENCE_POINT, "accepted_submissions": len(subs),
           "solvers": len(own), "community_hv": round(final_hv, 4), "first_hv": round(first_hv, 4),
           "added_since_first": round(added, 4),
           "top3_after_first": [{"handle": h, "added": round(after_first[h], 4)} for h in top3],
           "top3_share_pct": round(100 * sum(after_first[h] for h in top3) / added, 1) if added else 0.0,
           "max_exclusive": round(max(exclusive.values(), default=0.0), 4),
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
