"""Reproduce the S1-to-S2 mirror screen with Python 3 and ignition-records.
Usage: python transfer.py /path/to/ignition-records
For the published cohort, use git revision c487ec19cb2e2dbb2c32513b3da1494e66c9e759.
No solver, network access or non-standard packages are required.
"""
import json
import sys
from pathlib import Path


def cohort(root):
    best = {}
    for file in sorted(root.glob("submissions/s1-geometrical/*/*/*/rerun/[0-9]*.json")):
        d = json.loads(file.read_text())
        if d["verifier"]["versions"].get("constellaration") != "0.2.6":
            continue
        for row in d["results"]:
            if row["status"] != "ok" or not (row.get("second") or {}).get("match"):
                continue
            r = row["result"]
            if not r["feasible"]:
                continue
            key = row["boundary_sha256"]
            point = dict(id=d["submission"], hash=key, source=file.relative_to(root).as_posix(),
                         time=d["finished"], elongation=r["metrics"]["max_elongation"],
                         mirror=r["metrics"]["edge_magnetic_mirror_ratio"])
            if point["mirror"] is not None and (key not in best or best[key]["time"] < point["time"]):
                best[key] = point
    return sorted(best.values(), key=lambda p: p["elongation"])


if __name__ == "__main__":
    points = cohort(Path(sys.argv[1]))
    print(json.dumps(dict(samples=points, passed=sum(p["mirror"] <= .20 * 1.01 for p in points)), indent=2))
