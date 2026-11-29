"""How close each accepted design is to designs that were already in the records (arena.similarity distance).

    ARENA_REPO=<records> python analysis/near_copies.py

For S1 and S2: for every accepted entry, the nearest earlier entry (any author) and the nearest earlier entry by
someone else, with the score difference. For S3: for every set, how many of the points it added to the community
front lie within a distance threshold of a point already on the front, and how much hypervolume they add.
Writes analysis/out/near_copies.json.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena import pareto, similarity  # noqa: E402
from arena.repo import RecordsRepo, replay  # noqa: E402

COARSE = {"planes": 8, "points": 64}


def coarse(sa, sb, a, b):
    if a["n_field_periods"] != b["n_field_periods"]:
        return float("inf")
    return similarity.distance(a, b, sa, sb)


def single(entries, board):
    rows, seen = [], []
    for e in entries:
        m, rc, der = e["meta"], e["receipt"], e["derived"]
        if m["board"] != board or rc.get("status") != "accepted" or e["payload"] is None:
            continue
        b = e["payload"][0] if isinstance(e["payload"], list) else e["payload"]
        sc = similarity.sections(b, **COARSE)
        fine = similarity.sections(b)
        score = der.get("score", rc.get("score") or 0.0)
        near, near_other = None, None
        cands = sorted(((coarse(sc, s2, b, b2), k) for k, (b2, s2, _, _, _, _) in enumerate(seen)))[:6]
        exact = []
        for _, k in cands:
            b2, _, f2, who, sid, sc2 = seen[k]
            exact.append((similarity.distance(b, b2, fine, f2), who, sid, sc2))
        exact.sort()
        if exact:
            near = exact[0]
        others = [x for x in exact if x[1] != m["handle"]]
        if others:
            near_other = others[0]
        rows.append({"id": m["id"], "handle": m["handle"], "created": m["created"], "score": score,
                     "record": der["record"], "credit": der["credit"],
                     "nearest": near and {"d": near[0], "handle": near[1], "id": near[2], "score": near[3]},
                     "nearest_other": near_other and {"d": near_other[0], "handle": near_other[1],
                                                      "id": near_other[2], "score": near_other[3]}})
        seen.append((b, sc, fine, m["handle"], m["id"], score))
    return rows


def multi(entries, thresholds=(1e-6, 1e-4, 1e-3)):
    """For each S3 set: the points it added to the community front, how many lie within each threshold of a point
    that was on the front before it (and how many of those were first put there by someone else), and the
    hypervolume the set adds with and without them."""
    out = []
    index = similarity.Index()  # every point that has been on the front, keyed id#i
    owner: dict[str, str] = {}
    base: list[tuple[float, float]] = []
    for e in entries:
        m, der = e["meta"], e["derived"]
        if m["board"] != "s3-mhd-stable" or e["receipt"].get("status") != "accepted":
            continue
        payload = e["payload"] or []
        new = [(i, p) for i, p in der.get("front_idx", []) if 0 <= i < len(payload)]
        row = {"id": m["id"], "handle": m["handle"], "new_front": len(new), "credit": der["credit"],
               "record": der["record"], "near": {}}
        for t in thresholds:
            close, close_other = set(), set()
            for i, _ in new:
                hit = index.nearest(payload[i], limit=t)
                if hit:
                    close.add(i)
                    if owner[hit[0]] != m["handle"]:
                        close_other.add(i)
            kept = [tuple(p) for i, p in new if i not in close]
            row["near"][str(t)] = {"within": len(close), "within_other": len(close_other),
                                   "gain_without": pareto.marginal_hypervolume(base, kept)}
        out.append(row)
        for i, p in new:
            index.add(f"{m['id']}#{i}", payload[i])
            owner[f"{m['id']}#{i}"] = m["handle"]
        base = pareto.front(base + [tuple(p) for _, p in new])
    return out


def main():
    repo = RecordsRepo(os.environ.get("ARENA_REPO", "../ignition-records"))
    entries = repo.entries()
    replay(entries)
    res = {"s1-geometrical": single(entries, "s1-geometrical"), "s2-simple-to-build": single(entries, "s2-simple-to-build")}
    if os.environ.get("S3", "1") == "1":
        res["s3-mhd-stable"] = multi(entries)
    out = ROOT / "analysis" / "out" / "near_copies.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
