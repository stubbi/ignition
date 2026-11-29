"""Every record step in the history against the reproduce tolerance (engine.TOLERANCE).

    ARENA_REPO=<records> python analysis/record_steps.py

S1 and S2: each record step under the rule on main (any higher score), with its gain over the standing record and
that gain relative to its own score. S3: each set that added area, with the area it still adds when its points
move TOLERANCE toward the worse. Then the records under the branch's rule, and every entry whose record or credit
differs. Writes analysis/out/record_steps.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena import engine, pareto  # noqa: E402
from arena import repo as repo_mod  # noqa: E402

sys.path.insert(0, str(ROOT / "analysis"))
from near_copies import entries as main_rule  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO", "../ignition-records"))
    a = ap.parse_args()
    old = main_rule(a.repo)
    rows, s3, base = [], [], []
    for e in old:
        d, b = e["derived"], e["meta"]["board"]
        if b == "s3-mhd-stable":
            if e["receipt"].get("status") != "accepted":
                continue
            ov = e.get("rerun_overrides") or {}
            pts = [(ov[int(i)][0], ov[int(i)][1]) if int(i) in ov else (float(x), float(y))
                   for x, y, f, i in e["objectives"] or [] if (ov[int(i)][3] if int(i) in ov else f <= 1e-2)]
            if d["record"]:
                s3.append({"id": e["meta"]["id"], "gain": d["credit"],
                           "confirmed": pareto.marginal_hypervolume(base, pareto.worse(pts, engine.TOLERANCE))})
            base = pareto.front(base + pts)
        elif d["record"]:
            rows.append({"id": e["meta"]["id"], "board": b, "handle": e["meta"]["handle"], "score": d["score"],
                         "standing": d["prev_record"], "gain": d["credit"],
                         "relative": d["credit"] / abs(d["score"]) if d["score"] else None})
    new = repo_mod.RecordsRepo(a.repo).entries()
    repo_mod.replay(new)
    was = {e["meta"]["id"]: e["derived"] for e in old}
    changed = [{"id": e["meta"]["id"], "record": [was[e["meta"]["id"]]["record"], e["derived"]["record"]],
                "credit": [was[e["meta"]["id"]]["credit"], e["derived"]["credit"]]}
               for e in new if (was[e["meta"]["id"]]["record"], round(was[e["meta"]["id"]]["credit"], 12))
               != (e["derived"]["record"], round(e["derived"]["credit"], 12))]
    commit = repo_mod.RecordsRepo(a.repo).git("rev-parse", "HEAD").strip()
    doc = {"records": commit, "tolerance": engine.TOLERANCE, "single": sorted(rows, key=lambda r: r["relative"] or 1),
           "s3": sorted(s3, key=lambda r: r["confirmed"]), "changed": changed,
           "credit": {"main": sum(d["credit"] for d in was.values()), "branch": sum(e["derived"]["credit"] for e in new)}}
    path = ROOT / "analysis" / "out" / "record_steps.json"
    path.write_text(json.dumps(doc, indent=1) + "\n")
    print(json.dumps({k: doc[k] for k in ("records", "credit")}), "smallest:", doc["single"][0], doc["s3"][0],
          "changed:", len(changed))


if __name__ == "__main__":
    main()
