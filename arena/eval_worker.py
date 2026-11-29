"""Verifier worker: runs INSIDE the pinned verifier environment.

    echo '{"board": "s2-simple-to-build", "boundaries": [...], "fidelity": "official"}' \
        | python -m arena.eval_worker

Prints exactly one JSON line on stdout (last line). Everything else goes to stderr.

`official` reproduces `constellaration.problems.<Problem>.evaluate` step by step
(same settings, same feasibility/score functions) so that scores are exactly
those of constellaration 0.2.6, and additionally returns the full
metrics so the arena can show constraint activity and compute marginal
hypervolume. `low_fidelity` / `very_low_fidelity` are the cheap T0 screens.

Set ARENA_FAKE_EVAL=1 to get a deterministic, physics-free stand-in (tests/CI).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import sys
import time
import traceback

PROBLEM_CLASS = {
    "s1-geometrical": "GeometricalProblem",
    "s2-simple-to-build": "SimpleToBuildQIStellarator",
    "s3-mhd-stable": "MHDStableQIStellarator",
}


def _versions() -> dict:
    if os.environ.get("ARENA_FAKE_EVAL") == "1":
        return {"constellaration": "FAKE", "vmecpp": "FAKE"}
    from importlib.metadata import version

    return {"constellaration": version("constellaration"), "vmecpp": version("vmecpp")}


# ----------------------------------------------------------------------------- fake
def _fake_metrics(b: dict) -> dict:
    """Deterministic stand-in with smooth dependence on the coefficients, so a
    search loop can make progress in tests. NOT physics."""
    rc, zs = b["r_cos"], b["z_sin"]
    flat = [x for row in rc for x in row] + [x for row in zs for x in row]
    hi = sum(x * x for x in flat) - sum(x * x for x in rc[0]) - rc[1][len(rc[1]) // 2] ** 2
    minor = abs(rc[1][len(rc[1]) // 2]) + 1e-9
    seed = int(hashlib.sha256(json.dumps(b, sort_keys=True).encode()).hexdigest()[:8], 16)
    jitter = (seed % 1000) / 1e6
    ar = abs(rc[0][len(rc[0]) // 2]) / minor
    return {
        "aspect_ratio": ar,
        "aspect_ratio_over_edge_rotational_transform": ar / 0.3,
        "max_elongation": 1.0 + 40.0 * hi + jitter,
        "axis_rotational_transform_over_n_field_periods": 0.31,
        "edge_rotational_transform_over_n_field_periods": 0.30 + 5.0 * hi,
        "axis_magnetic_mirror_ratio": 0.15,
        "edge_magnetic_mirror_ratio": 0.15 + hi,
        "average_triangularity": -0.6 + 2.0 * hi,
        "vacuum_well": 0.01 + hi,
        "minimum_normalized_magnetic_gradient_scale_length": 8.0 + 200.0 * hi - 0.1 * ar,
        "qi": 10 ** (-4.5 + 30.0 * hi),
        "flux_compression_in_regions_of_bad_curvature": 0.5 + hi,
    }


def _fake_eval(board_id: str, boundaries: list[dict]) -> list[dict]:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from arena.boards import BOARDS, normalized_violations

    board = BOARDS[board_id]
    out = []
    for b in boundaries:
        m = _fake_metrics(b)
        v = normalized_violations(board, m)
        feas = max(0.0, max(v))
        out.append(_pack(board_id, m, v, feas))
    return out


# ----------------------------------------------------------------------------- real
def _settings(board_id: str, fidelity: str):
    from constellaration import forward_model
    from constellaration.mhd import vmec_settings as vs

    if fidelity == "official":
        if board_id == "s1-geometrical":
            return forward_model.ConstellarationSettings.default_high_fidelity_skip_qi()
        return forward_model.ConstellarationSettings.default_high_fidelity()
    s = forward_model.ConstellarationSettings(
        vmec_preset_settings=vs.VmecPresetSettings(fidelity=fidelity)
    )
    if board_id == "s1-geometrical":
        s.boozer_preset_settings = None
        s.qi_settings = None
    return s


def _pack(board_id: str, m: dict, viol: list[float], feas: float) -> dict:
    tol = 1e-2
    feasible = all(x <= tol for x in viol)
    if board_id == "s1-geometrical":
        obj = m["max_elongation"]
        score = 1.0 - min(max((obj - 1.0) / 9.0, 0.0), 1.0) if feasible else 0.0
    elif board_id == "s2-simple-to-build":
        obj = m["minimum_normalized_magnetic_gradient_scale_length"]
        score = min(max(obj / 20.0, 0.0), 1.0) if feasible else 0.0
    else:
        obj = None
        score = None
    return {
        "metrics": m,
        "violations": viol,
        "feasibility": feas,
        "feasible": feasible,
        "objective": obj,
        "score": score,
        "point": (
            [-m["minimum_normalized_magnetic_gradient_scale_length"], m["aspect_ratio"]]
            if board_id == "s3-mhd-stable"
            else None
        ),
    }


def _real_eval(board_id: str, boundaries: list[dict], fidelity: str) -> list[dict]:
    from constellaration import forward_model, problems
    from constellaration.geometry import surface_rz_fourier

    problem = getattr(problems, PROBLEM_CLASS[board_id])()
    out = []
    for b in boundaries:
        boundary = surface_rz_fourier.SurfaceRZFourier.model_validate_json(json.dumps(b))
        with contextlib.redirect_stdout(sys.stderr):
            metrics, _ = forward_model.forward_model(boundary, settings=_settings(board_id, fidelity))
        viol = [float(x) for x in problem._normalized_constraint_violations(metrics)]
        feas = float(problem.compute_feasibility(metrics))
        rec = _pack(board_id, metrics.model_dump(), viol, feas)
        # Official path: take feasibility + score from the package itself (parity with HF).
        rec["feasible"] = bool(problem.is_feasible(metrics))
        if board_id != "s3-mhd-stable":
            rec["score"] = float(problem._score(metrics)) if rec["feasible"] else 0.0
            rec["objective"] = float(problem.get_objective(metrics)[0])
        out.append(rec)
    # S3: the HF-style batch hypervolume and the marginal credit are computed by
    # the arena from the returned points (arena/pareto.py), against the community front.
    return out


def _peak_rss_mb() -> float | None:
    """Peak resident memory of this worker in MB of 10^6 bytes (ru_maxrss is in KiB on Linux and bytes on macOS).
    None where the resource module does not exist (Windows)."""
    try:
        import resource
    except ImportError:
        return None
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(r * (1 if sys.platform == "darwin" else 1024) / 1e6, 1)


def main() -> None:
    req = json.loads(sys.stdin.read())
    board_id = req["board"]
    fidelity = req.get("fidelity", "official")
    t0 = time.time()
    try:
        if os.environ.get("ARENA_FAKE_EVAL") == "1":
            results = _fake_eval(board_id, req["boundaries"])
        else:
            results = _real_eval(board_id, req["boundaries"], fidelity)
        for r in results:
            for k, v in list(r["metrics"].items()):
                if isinstance(v, float) and not math.isfinite(v):
                    raise ValueError(f"non-finite metric {k}={v}")
        resp = {"ok": True, "results": results}
    except Exception as e:  # fail closed: any exception is a rejection with a reason
        traceback.print_exc(file=sys.stderr)
        resp = {"ok": False, "error": f"{type(e).__name__}: {e}"[:2000]}
    resp["elapsed_s"] = round(time.time() - t0, 3)
    resp["peak_rss_mb"] = _peak_rss_mb()
    resp["versions"] = _versions()
    resp["fidelity"] = fidelity
    sys.stdout.write(json.dumps(resp) + "\n")


if __name__ == "__main__":
    main()
