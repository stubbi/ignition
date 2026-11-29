"""Coordinate search on a few low-order Fourier coefficients of an S2 boundary, at the verifier's fidelity.

    PYTHONPATH=<ignition checkout> python coord_search.py --seed seed.json --out cand.json --trace results.tsv \
        --coords rc:0:1,zs:0:1,rc:1:1,zs:1:1 --step 5e-4 --budget 9

Each trial moves one coefficient by +step (then -step if + did not help), and then scales every m >= 1
coefficient so the aspect ratio returns to --target-ar. The aspect ratio is computed from the Fourier series the
way VMEC defines it (R_major = V / (2 pi^2 a^2), a = sqrt(mean cross-section area / pi)); on the seed it matches
the official value to 1e-13, so the binding constraint is held fixed without an equilibrium solve. A trial is kept
when the official objective (minimum normalized L_gradB) rises and every normalized violation stays at or below
--max-viol (0.008, the robust margin), so the result does not ride the 0.01 tolerance.

--fidelity low_fidelity screens cheaply on low-mode boundaries (VMEC mpol and ntor = largest mode + 2, against at
least 10 for the official preset). On a 15 x 29 boundary the low preset is the larger one, so screen at official
fidelity there. --max-qi holds the QI residual, which low fidelity reads lower than the official scorer.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np

from harness.cs import evaluate

BOARD = "s2-simple-to-build"
COLS = ["trial", "coord", "delta", "minor_scale", "fidelity", "status", "feasible", "score", "objective",
        "max_normalized_violation", "aspect_ratio", "edge_iota_per_nfp", "qi_residual", "edge_mirror_ratio",
        "max_elongation", "elapsed_s", "decision"]


def aspect_ratio(b: dict, nt: int = 128, nz: int = 128) -> float:
    rc, zs = np.asarray(b["r_cos"]), np.asarray(b["z_sin"])
    nfp = b["n_field_periods"]
    M, N = rc.shape
    n0 = N // 2
    T, P = np.meshgrid(np.linspace(0, 2 * np.pi, nt, endpoint=False),
                       np.linspace(0, 2 * np.pi / nfp, nz, endpoint=False), indexing="ij")
    R = np.zeros_like(T)
    Zt = np.zeros_like(T)
    for m in range(M):
        for j in range(N):
            if rc[m, j] == 0 and zs[m, j] == 0:
                continue
            a = m * T - (j - n0) * nfp * P
            R += rc[m, j] * np.cos(a)
            Zt += zs[m, j] * m * np.cos(a)
    area = np.mean(R * Zt, axis=0) * 2 * np.pi
    vol = np.mean(0.5 * R**2 * Zt) * (2 * np.pi) ** 2
    a = np.sqrt(abs(np.mean(area)) / np.pi)
    return abs(vol) / (2 * np.pi**2 * a**2) / a


def scale_minor(b: dict, s: float) -> dict:
    c = {**b, "r_cos": [list(r) for r in b["r_cos"]], "z_sin": [list(r) for r in b["z_sin"]]}
    for m in range(1, len(c["r_cos"])):
        c["r_cos"][m] = [x * s for x in c["r_cos"][m]]
        c["z_sin"][m] = [x * s for x in c["z_sin"][m]]
    return c


def project_aspect(b: dict, target: float) -> tuple[dict, float]:
    s0, s1 = 1.0, 1.0 + 1e-4
    f0, f1 = aspect_ratio(scale_minor(b, s0)) - target, aspect_ratio(scale_minor(b, s1)) - target
    for _ in range(30):
        if abs(f1) < 1e-12 or f1 == f0:
            break
        s0, s1, f0 = s1, s1 - f1 * (s1 - s0) / (f1 - f0), f1
        f1 = aspect_ratio(scale_minor(b, s1)) - target
    return scale_minor(b, s1), s1


def moved(b: dict, coord: str, delta: float) -> dict:
    kind, m, n = coord.split("@")[0].split(":")
    key = {"rc": "r_cos", "zs": "z_sin"}[kind]
    c = {**b, "r_cos": [list(r) for r in b["r_cos"]], "z_sin": [list(r) for r in b["z_sin"]]}
    c[key][int(m)][len(c[key][0]) // 2 + int(n)] += delta
    return c


CGROUP = "/sys/fs/cgroup/memory" + next((ln.split(":", 2)[2].strip() for ln in open("/proc/self/cgroup") if ":memory:" in ln), "") + "/memory.stat"


def others_rss_mb() -> float:
    """Resident memory of everything else in this machine's shared memory group, in MB."""
    try:
        stat = dict(line.split() for line in open(CGROUP))
        return int(stat.get("total_rss", stat.get("rss", 0))) / 2**20
    except OSError:
        return 0.0


FIDELITY = "official"


def official(b: dict, retries: int, budget_mb: float, log_fault) -> dict:
    """One official evaluation. The QI step peaks near 4.8 GB, so wait until the shared group has room, and run
    again when the operating system killed the worker for memory (a fault, never a verdict)."""
    for attempt in range(retries + 1):
        waited = 0
        while others_rss_mb() > budget_mb and waited < 1800:
            time.sleep(15)
            waited += 15
        ev = evaluate(b, BOARD, FIDELITY)
        if ev["status"] != "fault" or attempt == retries:
            return ev
        log_fault(ev)
    return ev


def row(trial, coord, delta, s, ev, decision) -> dict:
    out = {"trial": trial, "coord": coord, "delta": delta, "minor_scale": f"{s:.12f}", "fidelity": FIDELITY,
           "status": ev["status"], "elapsed_s": round(ev.get("elapsed_s") or 0, 1),
           "decision": decision + (f" ({' '.join(ev['reason'].split())[:160]})" if ev.get("reason") else "")}
    if ev["status"] == "ok":
        r = ev["results"][0]
        m = r["metrics"]
        out.update(feasible=r["feasible"], score=r["score"], objective=r["objective"],
                   max_normalized_violation=max(r["violations"]), aspect_ratio=m["aspect_ratio"],
                   edge_iota_per_nfp=m["edge_rotational_transform_over_n_field_periods"], qi_residual=m["qi"],
                   edge_mirror_ratio=m["edge_magnetic_mirror_ratio"], max_elongation=m["max_elongation"])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", required=True)
    ap.add_argument("--out", default="cand.json")
    ap.add_argument("--trace", default="results.tsv")
    ap.add_argument("--coords", default="rc:0:1,zs:0:1,rc:1:1,zs:1:1")
    ap.add_argument("--step", type=float, default=5e-4)
    ap.add_argument("--target-ar", type=float, default=10.0799)
    ap.add_argument("--max-viol", type=float, default=0.008)
    ap.add_argument("--budget", type=int, default=9, help="official evaluations, the seed included")
    ap.add_argument("--max-qi", type=float, default=None,
                    help="also keep the QI residual at or below this; low fidelity reads QI lower than official")
    ap.add_argument("--fidelity", default="official", choices=["official", "low_fidelity", "very_low_fidelity"])
    ap.add_argument("--retries", type=int, default=3, help="re-runs of an evaluation the OS killed for memory")
    ap.add_argument("--others-mb", type=float, default=1100, help="start an evaluation only below this shared RSS")
    a = ap.parse_args()
    global FIDELITY
    FIDELITY = a.fidelity

    trace = Path(a.trace)
    new = not trace.exists()
    with trace.open("a") as f:
        if new:
            f.write("\t".join(COLS) + "\n")

    def log(r: dict) -> None:
        with trace.open("a") as f:
            f.write("\t".join(str(r.get(k, "")) for k in COLS) + "\n")
        print(json.dumps(r), flush=True)

    seed = json.loads(Path(a.seed).read_text())
    ev = official(seed, a.retries, a.others_mb, lambda e: log(row(0, "seed", 0, 1.0, e, "retry")))
    log(row(0, "seed", 0, 1.0, ev, "baseline"))
    best, best_obj = seed, ev["results"][0]["objective"]
    robust_best, robust_obj = None, -1.0  # best trial within the robust margin, kept or not
    used, trial = 1, 0
    for coord in a.coords.split(","):
        for sign in ((0,) if coord == "ar" else (+1, -1)):
            if used >= a.budget:
                break
            trial += 1
            step = float(coord.split("@")[1]) if "@" in coord else a.step
            # "ar" moves no coefficient: it only scales the cross-sections to the target aspect ratio.
            cand, s = project_aspect(best if coord == "ar" else moved(best, coord, sign * step), a.target_ar)
            t = time.time()
            ev = official(cand, a.retries, a.others_mb,
                          lambda e: log(row(trial, coord, sign * step, s, e, "retry")))
            used += 1
            ok = ev["status"] == "ok" and ev["results"][0]["feasible"] and \
                max(ev["results"][0]["violations"]) <= a.max_viol and ev["results"][0]["objective"] > best_obj and \
                (a.max_qi is None or ev["results"][0]["metrics"]["qi"] <= a.max_qi)
            log(row(trial, coord, sign * step, s, ev, "keep" if ok else "discard"))
            r0 = ev["results"][0] if ev["status"] == "ok" else None
            if r0 and r0["feasible"] and max(r0["violations"]) <= a.max_viol and r0["objective"] > robust_obj and \
                    (a.max_qi is None or r0["metrics"]["qi"] <= a.max_qi):
                robust_best, robust_obj = cand, r0["objective"]
            if ok:
                best, best_obj = cand, ev["results"][0]["objective"]
                Path(a.out).write_text(json.dumps(best))
                break
            print(f"  {coord} {sign:+d}: {time.time() - t:.0f}s", flush=True)
    if best is seed and robust_best is not None:
        Path(a.out).write_text(json.dumps(robust_best))  # nothing beat the seed: keep the best robust trial
    print(json.dumps({"best_objective": best_obj, "best_robust_trial_objective": robust_obj, "evaluations": used}))


if __name__ == "__main__":
    main()
