"""Evidence for the minimum record improvement per track.

For recent record boundaries on S1 and S2 this computes the official score, then the same metric of the
same equilibrium on a finer sample grid. The official scorer takes a maximum (S1: elongation) or a
minimum (S2: gradient scale length) over a grid at the Nyquist resolution of the equilibrium, so a score
can move by up to the grid's discretisation error without the shape getting better. Record steps smaller
than that error are not resolved by the scorer.

The equilibria are solved at VMEC++'s low-fidelity preset to keep the run to minutes; the sample grid is
the official one (the Nyquist grid of the high-fidelity resolution) and finer multiples of it. The grid
error is a property of the shape and the grid, so the equilibrium's fidelity does not change its size;
`recorded_score` is kept next to `official_grid` so the effect of the faster equilibrium is visible.

    python analysis/record_threshold.py --records ../ignition-records --db index.db --out analysis/out/record_threshold.json
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path

import numpy as np
from constellaration import forward_model as fm
from constellaration.geometry import surface_rz_fourier, surface_utils
from constellaration.mhd import geometry_utils, magnetics_utils, vmec_settings

FINE = (1, 4, 8)


def official_grid(boundary) -> tuple[int, int]:
    hf = vmec_settings.vmec_settings_high_fidelity_fixed_boundary(boundary)
    return surface_utils.n_poloidal_toroidal_points_to_satisfy_nyquist_criterion(
        n_poloidal_modes=hf.n_poloidal_modes, max_toroidal_mode=hf.max_toroidal_mode)


def s1_scores(eq, npol: int, ntor: int) -> dict:
    out = {}
    for k in FINE:
        e = geometry_utils.max_elongation(equilibrium=eq, n_poloidal_points=k * npol, n_toroidal_points=k * ntor)
        out[k] = 1 - float(np.clip((e - 1) / 9, 0, 1))
    return out


def s2_scores(eq, npol: int, ntor: int) -> dict:
    ub = 2 * np.pi / eq.n_field_periods / (1 + int(not eq.lasym))
    out = {}
    for k in FINE:
        grid = surface_utils.make_theta_phi_grid(n_theta=k * npol, n_phi=k * ntor, phi_upper_bound=ub,
                                                 include_endpoints=True)
        lgb = float(np.min(magnetics_utils.normalized_magnetic_gradient_scale_length(eq, grid)) * eq.n_field_periods)
        out[k] = float(np.clip(lgb / 20, 0, 1))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--last", type=int, default=5)
    a = ap.parse_args()
    db = sqlite3.connect(a.db)
    db.row_factory = sqlite3.Row
    res = {}
    for bid, fn in (("s1-geometrical", s1_scores), ("s2-simple-to-build", s2_scores)):
        rows = db.execute("SELECT id, created, score FROM submissions WHERE board=? AND record=1 ORDER BY created DESC "
                          "LIMIT ?", (bid, a.last)).fetchall()
        res[bid] = []
        for r in rows:
            path = next(Path(a.records, "submissions", bid).glob(f"*/*/{r['id']}/submission.json"))
            boundary = surface_rz_fourier.SurfaceRZFourier.model_validate(json.loads(path.read_text()))
            t0 = time.time()
            settings = fm.ConstellarationSettings.default_high_fidelity_skip_qi()
            settings.vmec_preset_settings.fidelity = "low_fidelity"
            _, eq = fm.forward_model(boundary, settings=settings)
            sc = fn(eq, *official_grid(boundary))
            row = {"id": r["id"], "recorded_score": r["score"], "official_grid": sc[1], "grid_4x": sc[4],
                   "grid_8x": sc[8], "discretisation_error": abs(sc[8] - sc[1]), "seconds": round(time.time() - t0, 1)}
            res[bid].append(row)
            print(bid, json.dumps(row), flush=True)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    main()
