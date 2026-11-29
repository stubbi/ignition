"""How far each result is from the designs before it, and how much it gained (arena.similarity distance).

    ARENA_REPO=<records> python analysis/near_copies.py [--s3-cap 1e-3] [--skip-s3]

S1 and S2: for every accepted entry, the nearest earlier accepted design on the track (any author) and its
distance, with the entry's gain over the standing record and over that design's score.
S3: for every point that joined the community front under the rule on main 6e9c1d8 (copies included), the
nearest point that had been on the front before it, within the cap, and the hypervolume the point adds on its own;
identical points that add nothing are counted, not listed.
Writes analysis/out/near_copies.json; analysis/near_copies_figure.py draws it.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena import engine, pareto, similarity  # noqa: E402
from arena import repo as repo_mod  # noqa: E402


def entries(path: str) -> list[dict]:
    """The records replayed under the rule on main 6e9c1d8: no earlier design rules anything out."""
    es = repo_mod.RecordsRepo(path).entries()
    for e in es:
        e["receipt"] = {k: v for k, v in e["receipt"].items() if k != "similar"}
    saved = engine.near, repo_mod._Designs.similar, repo_mod._Designs.copies
    engine.near = lambda similar, score: None
    repo_mod._Designs.similar = lambda self, b: None
    repo_mod._Designs.copies = lambda self, payload, indices: {}
    try:
        repo_mod.replay(es, history={})
    finally:
        engine.near, repo_mod._Designs.similar, repo_mod._Designs.copies = saved
    return es


def _nearest(s, seen, keep=lambda x: True) -> tuple[float, int | None]:
    best, k_best = math.inf, None
    for low, k in sorted((similarity.lower_bound(x[2], s), k) for k, x in enumerate(seen) if keep(x)):
        if low >= best:
            break
        if similarity.distance(seen[k][2], s, limit=best) < best:
            d = similarity.distance(seen[k][2], s)
            if d < best:
                best, k_best = d, k
    return best, k_best


def single(es: list[dict], board: str) -> list[dict]:
    """Every accepted entry with its nearest earlier design, and its nearest earlier design with a score."""
    rows, seen = [], []  # seen: (id, handle, shape, score)
    for e in es:
        m, rc, der = e["meta"], e["receipt"], e["derived"]
        if m["board"] != board or rc.get("status") != "accepted" or e["payload"] is None:
            continue
        b = e["payload"][0] if isinstance(e["payload"], list) else e["payload"]
        try:
            s = similarity.Shape(b)
        except (ValueError, KeyError, TypeError):
            continue
        score = der.get("score") or 0.0
        row = {"id": m["id"], "handle": m["handle"], "created": m["created"], "score": score, "record": der["record"],
               "prev_record": der.get("prev_record"), "gain": score - (der.get("prev_record") or 0.0)}
        d, k = _nearest(s, seen)
        if k is not None:
            row.update(nearest=seen[k][0], nearest_handle=seen[k][1], distance=d)
        d, k = _nearest(s, seen, keep=lambda x: x[3] > 0)
        if k is not None:
            row.update(nearest_scored=seen[k][0], distance_scored=d, gain_over_scored=score - seen[k][3])
        rows.append(row)
        seen.append((m["id"], m["handle"], s, score))
    return rows


def multi(es: list[dict], cap: float) -> list[dict]:
    idx, owner, rows, base = similarity.Index(), {}, [], []
    for e in es:
        m = e["meta"]
        if m["board"] != "s3-mhd-stable" or e["receipt"].get("status") != "accepted":
            continue
        new = [(i, tuple(p)) for i, p in e["derived"]["front_idx"]]
        for i, p in new:
            hit = idx.nearest(e["payload"][i], cap)
            row = {"set": m["id"], "handle": m["handle"], "created": m["created"], "i": i, "x": p[0], "y": p[1],
                   "gain": pareto.marginal_hypervolume(base, [p])}
            if hit:
                row.update(nearest=hit[0], nearest_handle=owner[hit[0]], distance=hit[1])
            rows.append(row)
        for i, _ in new:
            idx.add(f"{m['id']}#{i}", e["payload"][i])
            owner[f"{m['id']}#{i}"] = m["handle"]
        base = pareto.front(base + [p for _, p in new])
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO", "../ignition-records"))
    ap.add_argument("--s3-cap", type=float, default=1e-3)
    ap.add_argument("--skip-s3", action="store_true")
    ap.add_argument("--s3-from", default=None, help="S3 rows measured earlier (a JSON list), instead of measuring")
    a = ap.parse_args()
    t = time.time()
    es = entries(a.repo)
    out = {"distance": "arena.similarity.distance, mean minor radii", "s3_cap": a.s3_cap}
    for board in ("s1-geometrical", "s2-simple-to-build"):
        out[board] = single(es, board)
    if a.s3_from:
        out["s3-mhd-stable"] = json.loads(Path(a.s3_from).read_text())
    elif not a.skip_s3:
        out["s3-mhd-stable"] = multi(es, a.s3_cap)
    rows = out.get("s3-mhd-stable") or []
    near = [r for r in rows if r.get("distance") is not None]
    out["s3-counts"] = {"joined": len(rows), "within_cap": len(near),
                        "identical": sum(r["distance"] == 0 for r in near),
                        "identical_of_others": sum(r["distance"] == 0 and r["nearest_handle"] != r["handle"] for r in near),
                        "within_1e-12": sum(0 < r["distance"] <= 1e-12 for r in near)}
    # the identical points that add no area are counted above, not listed
    out["s3-mhd-stable"] = [r for r in near if r["distance"] > 0 or r["gain"] > 0]
    out["seconds"] = round(time.time() - t)
    path = ROOT / "analysis" / "out" / "near_copies.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
