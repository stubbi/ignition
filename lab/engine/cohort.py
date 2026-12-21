"""Build the frozen benchmark corpus from the public S1 and S2 verifier archive."""
import json
import math
import subprocess
import sys
from pathlib import Path

REV = "c487ec19cb2e2dbb2c32513b3da1494e66c9e759"
ROOT = Path(__file__).parent
BOARDS = ["s1-geometrical", "s2-simple-to-build"]


def features(b):
    # Phase-insensitive summaries available before any equilibrium evaluation.
    out = [b["n_field_periods"]]
    for comp in ("r_cos", "z_sin"):
        rows = b[comp]
        mid = len(rows[0]) // 2
        for poloidal in range(4):
            for toroidal in range(3):
                out.append(round(math.log1p(100 * math.sqrt(math.fsum(
                    x*x for m,row in enumerate(rows) for j,x in enumerate(row)
                    if min(3,m)==poloidal and min(2,abs(j-mid))==toroidal and (m or j!=mid)
                ))), 9))
    return out


def extract(repo):
    rev = subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
    if rev!=REV:
        raise ValueError(f"Use ignition-records at {REV}")
    chosen = {}
    for board in BOARDS:
        for path in sorted((repo/"submissions"/board).glob("*/*/*/rerun/[0-9]*.json")):
            d=json.loads(path.read_text())
            if d['verifier']['versions']!={"constellaration":"0.2.6","vmecpp":"0.4.11"}:
                continue
            row=d["results"][0]
            if row["status"]!="ok" or not (row.get("second") or {}).get("match"):
                continue
            key=row["boundary_sha256"]
            if key in chosen and chosen[key]["finished"]>=d["finished"]:
                continue
            folder=path.parent.parent
            boundary=json.loads((folder/"submission.json").read_text())
            meta=json.loads((folder/"meta.json").read_text())
            m=row["result"]["metrics"]
            chosen[key]=dict(id=d["submission"],track=board[:2],who=meta['handle'],features=features(boundary),
                 receipt=str(path.relative_to(repo)),finished=d["finished"],digest=key,
                 feasible=row["result"]["feasible"],elongation=m["max_elongation"],
                 gradient=m["minimum_normalized_magnetic_gradient_scale_length"],mirror=m["edge_magnetic_mirror_ratio"],
                 boundary=boundary)
    assert len({x['id'] for x in chosen.values()})==len(chosen)
    return sorted(chosen.values(),key=lambda x:x["id"])


if __name__=="__main__":
    data=extract(Path(sys.argv[1]))
    for track in ('s1','s2'):
        rows=[x for x in data if x['track']==track]
        print(track,len(rows),sum(x["feasible"] for x in rows))
    (ROOT/"cohort.json").write_text(json.dumps(data,separators=(',',':'),allow_nan=False)+"\n")

