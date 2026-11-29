"""Import the public Hugging Face ConStellaration history as the starting frontier.

    python -m arena.hf_import --db arena.db [--snapshot DIR]

Every HF submission (all are public, including boundaries) becomes an accepted
row with source='hf' and handle 'hf:<user>'. Records and credit are recomputed
chronologically with the arena's rules, so the record chart and the S3
community front start from the true public state of the art.

Scores are taken from the HF results files; nothing is re-run. The Space did
not record which constellaration version scored each result. Boundaries are kept for S1/S2 seeds
and for S3 front members only.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
from datetime import datetime, timezone

from . import engine, pareto, verifier
from .boards import BY_HF_TYPE
from .store import Store

REPO = "proxima-fusion/constellaration-bench-results"


def _ts(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


def _loads(v):
    return json.loads(v) if isinstance(v, str) else v


def snapshot(local_dir: str | None) -> str:
    if local_dir and os.path.isdir(local_dir):
        return local_dir
    from huggingface_hub import snapshot_download

    return snapshot_download(REPO, repo_type="dataset", local_dir=local_dir or "hf_results")


def import_history(store: Store, root: str) -> dict:
    files = sorted(glob.glob(os.path.join(root, "*", "*_results.json")))
    rows = []
    for f in files:
        d = json.load(open(f))
        if d.get("user") in (None, "test") or d.get("problem_type") not in BY_HF_TYPE:
            continue
        rows.append(d)
    rows.sort(key=lambda d: d["submission_time"])
    stats = {}
    best: dict[str, float] = {}
    from .repo import _Designs, measured, similar_history

    history = similar_history()
    designs = {b.id: _Designs(b) for b in BY_HF_TYPE.values()}
    s3_front: list[tuple[tuple[float, float], str, int, dict]] = []
    for d in rows:
        board = BY_HF_TYPE[d["problem_type"]]
        sid = "hf-" + hashlib.sha1(d["submission_filename"].encode()).hexdigest()[:12]
        created = _ts(d["submission_time"])
        handle = "hf:" + str(d["user"]).strip()
        common = dict(id=sid, board=board.id, handle=handle, agent="", model="", lease=None,
                      source="hf", created=created, finished=created, status="accepted",
                      reason="imported from Hugging Face", attempts=1, visibility="public",
                      description=f"HF {d['submission_filename']}",
                      versions=json.dumps({}))  # the Space recorded no version per result
        if not board.multi:
            score = float(d.get("score") or 0.0)
            prev = best.get(board.id, 0.0)
            try:
                payload = [verifier.canonical_boundary(d["boundary_json"], board)]
            except verifier.SchemaError:
                continue
            entry = {"payload": payload[0]}
            copy = (history.get(sid) or measured(entry, board, designs[board.id]))["copy_of"]
            is_rec, credit = engine.single_record(score, prev, copy=bool(copy))
            designs[board.id].add(sid, entry)
            h = verifier.payload_hash(payload)
            store.x("INSERT OR IGNORE INTO submissions (id, board, handle, agent, model, lease, source, "
                    "created, finished, status, reason, attempts, visibility, description, versions, "
                    "payload, payload_hash, n_boundaries, score, objective, feasibility, credit, record, "
                    "robust, prev_record) VALUES (" + ",".join("?" * 25) + ")",
                    (*common.values(), json.dumps(payload), h, 1, score, d.get("objective"),
                     d.get("feasibility"), credit, int(is_rec),
                     int(score > 0 and (d.get("feasibility") or 0) <= board.robust_margin), prev))
            if is_rec:
                best[board.id] = score
        else:
            objs, feas = _loads(d["objectives"]), _loads(d["feasibilities"])
            bjs = _loads(d["boundary_json"])
            new = []
            entry = {"payload": bjs}
            copies = (history.get(sid) or measured(entry, board, designs[board.id]))["copies"]
            designs[board.id].add(sid, entry)
            for i, (o, fe) in enumerate(zip(objs, feas)):
                if fe <= board.tolerance and str(i) not in copies:
                    new.append(((-float(o[0][0]), float(o[1][0])), sid, i, bjs[i]))
            base_pts = [p for p, *_ in s3_front]
            base_hv = pareto.hypervolume(base_pts)
            new_pts = [p for p, *_ in new]
            is_rec, credit = engine.multi_record(pareto.marginal_hypervolume(base_pts, new_pts),
                                                 pareto.marginal_hypervolume(base_pts,
                                                                             pareto.worse(new_pts, engine.TOLERANCE)))
            merged = s3_front + new
            f = set(pareto.front([p for p, *_ in merged]))
            seen = set()
            s3_front = []
            for item in merged:
                if item[0] in f and item[0] not in seen:
                    seen.add(item[0])
                    s3_front.append(item)
            store.x("INSERT OR IGNORE INTO submissions (id, board, handle, agent, model, lease, source, "
                    "created, finished, status, reason, attempts, visibility, description, versions, "
                    "payload_hash, n_boundaries, score, feasibility, credit, record, robust, prev_record) "
                    "VALUES (" + ",".join("?" * 23) + ")",
                    (*common.values(), "hf:" + sid, len(objs), float(d.get("score") or 0.0),
                     max(feas) if feas else None, credit, int(is_rec),
                     int(bool(new) and max(fe for fe in feas if fe <= board.tolerance) <= board.robust_margin),
                     base_hv))
        stats[board.id] = stats.get(board.id, 0) + 1
    # persist the S3 community front (with boundaries, for seeding)
    s3 = BY_HF_TYPE["mhd_stable"]
    by_sid: dict[str, list] = {}
    for (x, y), sid, i, b in s3_front:
        cb = verifier.canonical_boundary(b, s3)
        by_sid.setdefault(sid, []).append((i, x, y, cb))
    for sid, pts in by_sid.items():
        store.add_front_points(s3.id, sid, pts)
    stats["s3_front_points"] = len(s3_front)
    stats["s3_front_hv"] = pareto.hypervolume([p for p, *_ in s3_front])
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.environ.get("ARENA_DB", "arena.db"))
    ap.add_argument("--snapshot", default=None, help="local copy of the HF results dataset")
    a = ap.parse_args()
    store = Store(a.db)
    print(json.dumps(import_history(store, snapshot(a.snapshot)), indent=2))


if __name__ == "__main__":
    main()
