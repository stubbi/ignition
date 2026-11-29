"""How many recorded boundaries have coefficients that VMEC++ never receives?

P1 states that the equilibrium is computed for a truncation of the submitted boundary: constellaration 0.2.6 sets the
resolution from the largest m and the largest signed n with a coefficient above 1e-15, and passes VMEC++ only the
modes m < M_eq and |n| <= N_eq. This builds the VMEC++ input for every boundary in the records repository with the
verifier's own code (vmec_utils.build_vmecpp_indata) and counts the boundaries that lose a nonzero coefficient.

    python analysis/truncation_count.py --records ../ignition-records --out analysis/out/truncation_count.json

It takes about 17 minutes for 25,000 boundaries.
"""

from __future__ import annotations

import argparse
import datetime
import glob
import json
import subprocess
from pathlib import Path

import numpy as np
from constellaration.geometry import surface_rz_fourier
from constellaration.mhd import ideal_mhd_parameters, vmec_settings, vmec_utils


def lost_coefficients(x: dict) -> list[float]:
    """The absolute values of the nonzero coefficients of one boundary that VMEC++ does not receive."""
    rc, zs = np.array(x["r_cos"], float), np.array(x["z_sin"], float)
    b = surface_rz_fourier.SurfaceRZFourier(r_cos=rc, z_sin=zs, n_field_periods=x["n_field_periods"])
    v = vmec_settings.vmec_settings_high_fidelity_fixed_boundary(b)
    ind = vmec_utils.build_vmecpp_indata(ideal_mhd_parameters.boundary_to_ideal_mhd_parameters(b), b, v)
    sent = {"r": np.asarray(ind.rbc), "z": np.asarray(ind.zbs)}
    ntor_in, ntor_eq = (rc.shape[1] - 1) // 2, (sent["r"].shape[1] - 1) // 2
    out = []
    for name, arr in (("r", rc), ("z", zs)):
        for m, j in zip(*np.nonzero(arr)):
            n, c = j - ntor_in, arr[m, j]
            if not (m < sent[name].shape[0] and abs(n) <= ntor_eq and sent[name][m, ntor_eq + n] == c):
                out.append(abs(float(c)))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    total, lost, largest = 0, 0, 0.0
    for f in sorted(glob.glob(f"{a.records}/submissions/*/*/*/*/submission.json")):
        d = json.loads(Path(f).read_text())
        for x in d if isinstance(d, list) else [d]:
            total += 1
            cs = lost_coefficients(x)
            if cs:
                lost += 1
                largest = max(largest, *cs)
    commit = subprocess.run(["git", "-C", a.records, "log", "-1", "--format=%h %cI"], capture_output=True,
                            text=True, check=True).stdout.split()
    res = {"records_commit": commit[0], "records_date": commit[1][:10],
           "run_on": datetime.datetime.now(datetime.timezone.utc).date().isoformat(), "boundaries": total,
           "boundaries_losing_coefficients": lost, "largest_lost_coefficient": largest}
    Path(a.out).write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res))


if __name__ == "__main__":
    main()
