"""Official scores of copies of the S1 record, written in ways the rule has to see through.

    ARENA_REPO=<records> python analysis/copy_scores.py [--only round6,pad12_3e-7] [--merge earlier.json ...]

Each copy is scored by the pinned verifier (high fidelity, as for any submission) and measured with
arena.similarity.distance. constellaration 0.2.6 sets VMEC's modes to max(10, the largest submitted mode), so
padding changes the resolution only from m or n = 11 up. A run takes 5 to 30 minutes on a shared machine.
Writes analysis/out/copy_scores.json, keeping copies scored before.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena import similarity, verifier  # noqa: E402
from arena.boards import BOARDS  # noqa: E402

RECORD = "hf-ace439211aa4"
S1 = BOARDS["s1-geometrical"]


def copies(b: dict) -> dict:
    rc0, zs0 = np.array(b["r_cos"]), np.array(b["z_sin"])
    rows, cols = rc0.shape
    nt = (cols - 1) // 2

    def make(rc, zs):
        return {"r_cos": np.asarray(rc).tolist(), "z_sin": np.asarray(zs).tolist(),
                "n_field_periods": b["n_field_periods"], "is_stellarator_symmetric": True}

    def pad(amplitude, m):
        rc, zs = np.zeros((m + 1, cols)), np.zeros((m + 1, cols))
        rc[:rows], zs[:rows] = rc0, zs0
        rc[m, nt] = zs[m, nt] = amplitude
        return make(rc, zs)

    def digits(x, k):
        return np.array([[float(f"{v:.{k}g}") for v in row] for row in x])

    nudge = rc0.copy()
    nudge[2, nt + 1] += 1e-9
    return {"round7": make(np.round(rc0, 7), np.round(zs0, 7)), "round6": make(np.round(rc0, 6), np.round(zs0, 6)),
            "sig6": make(digits(rc0, 6), digits(zs0, 6)), "nudge1e-9": make(nudge, zs0),
            "pad10_1e-14": pad(1e-14, 10), "pad12_1e-14": pad(1e-14, 12), "pad12_3e-7": pad(3e-7, 12)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO", "../ignition-records"))
    ap.add_argument("--only", default="")
    ap.add_argument("--merge", nargs="*", default=[], help="results of earlier runs: {name: {score, ...}}")
    a = ap.parse_args()
    path = ROOT / "analysis" / "out" / "copy_scores.json"
    rec = json.loads(next(Path(a.repo).glob(f"submissions/s1-geometrical/*/*/{RECORD}/submission.json")).read_text())
    rec = rec[0] if isinstance(rec, list) else rec
    score = json.loads(next(Path(a.repo).glob(f"submissions/s1-geometrical/*/*/{RECORD}/receipt.json")).read_text())
    doc = json.loads(path.read_text()) if path.exists() else {"record": RECORD, "score": score["score"], "copies": {}}
    for f in a.merge:
        for k, v in json.loads(Path(f).read_text()).items():
            doc["copies"].setdefault(k, {k2: v[k2] for k2 in ("score", "feasible", "secs", "status", "reason")
                                         if v.get(k2) is not None})
    want = [k for k in a.only.split(",") if k] or None
    for name, c in copies(rec).items():
        row = doc["copies"].setdefault(name, {})
        row["distance"] = similarity.distance(rec, c)
        row["modes"] = [len(c["r_cos"]) - 1, (len(c["r_cos"][0]) - 1) // 2]
        if "status" not in row and "score" not in row and (want is None or name in want):
            t = time.time()
            res = verifier.run(S1, [verifier.canonical_boundary(c, S1)], timeout_s=7200)
            r = res.results[0] if res.results else {}
            row.update(status=res.status, score=r.get("score"), feasible=r.get("feasible"), secs=round(time.time() - t))
            if res.status != "ok":
                row["reason"] = res.reason[:200]
        if row.get("score") is not None:
            row["gain"] = row["score"] - doc["score"]
        path.write_text(json.dumps(doc, indent=1))
        print(name, row, flush=True)


if __name__ == "__main__":
    main()
