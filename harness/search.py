"""Baseline search strategy - THE FILE AGENTS EDIT (autoresearch style, see program.md).

    python -m harness.search --board s2-simple-to-build --seed .ignition/seeds/seed0.json \
        --budget 30 --workers 4 --fidelity very_low_fidelity --out cand.json

(1+lambda) evolution strategy over the boundary's Fourier coefficients:
  * mutation scale decays with mode number (high modes are touched gently),
  * step size adapts with the 1/5th success rule,
  * merit = board objective proxy - penalty on constraint violations above a
    SAFETY TARGET (below the 0.01 tolerance, so low->high fidelity drift does not
    push a winner out of feasibility),
  * S3: merit = marginal hypervolume the point adds to the community front.
Every evaluation is appended to results.tsv. This is deliberately simple: beating
it (gradients via DESC/JAX, surrogates, continuation in mode count, CMA-ES,
nfp/topology changes) is the job.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .cs import _client, evaluate

SAFETY_TARGET = 0.006  # aim below the official 0.01 tolerance at low fidelity
PENALTY = 50.0


def merit(board_id: str, res: dict, front_pts=None) -> tuple[float, float]:
    """Return (merit, max_violation). Higher merit is better."""
    if res["status"] != "ok":
        return -1e9, float("inf")
    r = res["results"][0]
    viol = max(r["violations"])
    pen = PENALTY * sum(max(0.0, v - SAFETY_TARGET) for v in r["violations"])
    m = r["metrics"]
    if board_id == "s1-geometrical":
        val = -m["max_elongation"]
    elif board_id == "s2-simple-to-build":
        val = m["minimum_normalized_magnetic_gradient_scale_length"] / 20.0
    else:
        from arena.pareto import marginal_hypervolume

        pt = (-m["minimum_normalized_magnetic_gradient_scale_length"], m["aspect_ratio"])
        val = marginal_hypervolume(front_pts or [], [pt])
    return val - pen, viol


def mutate(b: dict, sigma: float, rnd: random.Random, decay: float = 0.6) -> dict:
    c = copy.deepcopy(b)
    rc, zs = c["r_cos"], c["z_sin"]
    n0 = len(rc[0]) // 2
    for m in range(len(rc)):
        for j in range(len(rc[0])):
            n = j - n0
            if m == 0 and n <= 0:
                continue  # stellarator symmetry: these are not free (r00 fixed, z_sin m=0 n<=0 zero)
            s = sigma * math.exp(-decay * (abs(m) + abs(n)))
            rc[m][j] += rnd.gauss(0, s) if not (m == 0 and n == 0) else 0.0
            zs[m][j] += rnd.gauss(0, s)
    return c


def front_points(board_id: str):
    if board_id != "s3-mhd-stable":
        return None
    with _client() as c:
        return [tuple(p) for p in c.get(f"/api/board/{board_id}/front").raise_for_status().json()["points"]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", required=True)
    ap.add_argument("--seed", required=True, help="boundary JSON to start from")
    ap.add_argument("--budget", type=float, default=30, help="minutes")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1,
                    help="parallel evaluations (default: all cores). On S2 and S3 one official run can take about "
                         "5 GB; with less memory than 5 GB per core, use fewer")
    ap.add_argument("--lam", type=int, default=None, help="offspring per generation")
    ap.add_argument("--sigma", type=float, default=2e-3)
    ap.add_argument("--fidelity", default="very_low_fidelity")
    ap.add_argument("--out", default="cand.json")
    ap.add_argument("--rng", type=int, default=0)
    a = ap.parse_args()

    rnd = random.Random(a.rng)
    lam = a.lam or a.workers
    fp = front_points(a.board)
    best = json.loads(Path(a.seed).read_text())
    best_res = evaluate(best, a.board, a.fidelity)
    best_m, best_v = merit(a.board, best_res, fp)
    sigma, t_end, gen = a.sigma, time.time() + 60 * a.budget, 0
    log = Path("results.tsv")
    if not log.exists():
        log.write_text("time\tboard\tgen\tfidelity\tmerit\tmax_violation\tsigma\tstatus\n")
    print(f"start merit={best_m:.6g} viol={best_v:.4g}")
    with ThreadPoolExecutor(a.workers) as pool:
        while time.time() < t_end:
            gen += 1
            kids = [mutate(best, sigma, rnd) for _ in range(lam)]
            ress = list(pool.map(lambda k: evaluate(k, a.board, a.fidelity), kids))
            scored = [(merit(a.board, r, fp), k) for r, k in zip(ress, kids)]
            (m, v), k = max(scored, key=lambda t: t[0][0])
            succ = sum(1 for (mm, _), _ in scored if mm > best_m) / len(scored)
            ok = m > best_m
            with log.open("a") as f:
                for (mm, vv), _ in scored:
                    f.write(f"{time.time():.0f}\t{a.board}\t{gen}\t{a.fidelity}\t{mm:.8g}\t{vv:.4g}\t"
                            f"{sigma:.3g}\t{'keep' if ok and mm == m else 'discard'}\n")
            if ok:
                best, best_m, best_v = k, m, v
                Path(a.out).write_text(json.dumps(best))
            sigma *= 1.22 if succ > 0.2 else (1.0 if ok else 0.82)
            sigma = min(max(sigma, 1e-6), 5e-2)
            print(f"gen {gen:4d} merit={best_m:.6g} viol={best_v:.4g} sigma={sigma:.2e} success={succ:.2f}")
    Path(a.out).write_text(json.dumps(best))
    print(f"wrote {a.out}. Next: python -m harness.cs eval {a.out} --board {a.board} --fidelity official")


if __name__ == "__main__":
    main()
