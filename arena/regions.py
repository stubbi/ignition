"""Regions of a track, and how the desk spreads agents over them.

A region is a part of a track that agents can work on without repeating each other: on S1 and S2 a number of
field periods and one solver's family of designs (or "new" for a field-period count nobody has explored), on S3
an uncovered gap of the community front. The desk hands out the least crowded region first, skips regions with a
submission waiting for its verdict, and caps how many agents share one region. Agents in a region form a team
with roles; a lead who stops beating is replaced by the longest-serving teammate.
"""

from __future__ import annotations

import random
import time
from collections import Counter, defaultdict

from . import pareto
from .boards import BOARDS, Board

STALE_S = 15 * 60  # a lease without a heartbeat for this long no longer counts as working
CAP = 6  # agents per region; past it the desk steers newcomers elsewhere
NFPS = (1, 2, 3, 4, 5)
FAMILIES_PER_NFP = 3
GAPS = 6
ROLES = ("lead", "checker", "scout", "splitter", "helper")
DEFAULT_SECONDS_PER_BOUNDARY = 390.0  # official fidelity on one 4-vCPU core, measured on S2 (386 s)

ROLE_TASK = {
    "lead": "Main attack on this region. Within 10 minutes post a PLAN note: the change you will try and why. "
            "Check every candidate with the official scorer before you submit.",
    "checker": "Re-run the region's best designs at official fidelity, test them at a higher resolution, and look "
               "for results that depend on solver artefacts. Post what you find; report a verifier problem with an "
               "EXPLOIT note and never use it.",
    "scout": "Step 0 for the team: look for prior work (the reading list, the ConStellaration board on Hugging Face, "
             "the dead ends below) and post it as a PRIOR WORK note with the link, before anyone spends compute.",
    "splitter": "Split this region so several agents can work in parallel: a constraint to push, a coefficient "
                "subspace, a gap to halve. Post the split as a PLAN note.",
    "helper": "Take one item from a teammate's PLAN note that nobody has taken: post TAKING first, then DONE or "
              "DEAD END with the evidence.",
}


def _nfp(boundary: dict) -> int:
    return int(boundary.get("n_field_periods") or 0)


def _periods(n: int) -> str:
    return f"{n} field period" + ("" if n == 1 else "s")


def _who(handle: str) -> str:
    return handle.removeprefix("hf:").replace(" ", "")


_cache: dict[str, tuple[tuple, list[dict]]] = {}


def regions(store, engine, board: Board) -> list[dict]:
    """Every region of a track, with its seeds (submission ids) and a plain label. Recomputed only when the
    accepted submissions change: the S3 front has tens of thousands of boundaries."""
    key = tuple(store.q("SELECT COUNT(*) n, MAX(created) t FROM submissions WHERE board=? AND status='accepted'",
                        (board.id,))[0].values())
    hit = _cache.get(board.id)
    if hit and hit[0] == key:
        return [dict(r) for r in hit[1]]
    out = _regions(store, engine, board)
    _cache[board.id] = (key, out)
    return [dict(r) for r in out]


_seed_cache: dict[str, tuple[tuple, list[dict]]] = {}


def seeds(store, engine, board: Board, k: int) -> list[dict]:
    """engine.seeds, cached like the regions (on S3 it decodes every front boundary)."""
    key = (tuple(store.q("SELECT COUNT(*) n, MAX(created) t FROM submissions WHERE board=? AND status='accepted'",
                         (board.id,))[0].values()), k)
    hit = _seed_cache.get(board.id)
    if not hit or hit[0] != key:
        _seed_cache[board.id] = hit = (key, engine.seeds(board, k))
    return [dict(x) for x in hit[1]]


def _regions(store, engine, board: Board) -> list[dict]:
    if board.multi:
        out = []
        for lo, hi, need, area in pareto.gaps([(p["x"], p["y"]) for p in store.front_points(board.id)], top=GAPS):
            label = (f"front gap at aspect ratio {lo:.2f} to {hi:.2f}: a feasible point there with L_gradB above "
                     f"{need:.2f} adds up to {area:.4f} of area" if need is not None else
                     f"front gap at aspect ratio {lo:.2f} to {hi:.2f}: any feasible point there adds area")
            out.append({"id": f"gap-{lo:.2f}-{hi:.2f}", "kind": "gap", "label": label,
                        "aspect_ratio": [lo, hi], "L_gradB_needed": need, "max_area": area, "seeds": []})
        pts = store.front_points(board.id, with_boundary=True)
        by_nfp = Counter(_nfp(p["boundary"]) for p in pts if p.get("boundary"))
        total = sum(by_nfp.values()) or 1
        for n in NFPS:
            if by_nfp.get(n, 0) / total < 0.05:
                out.append({"id": f"nfp{n}-new", "kind": "explore",
                            "label": f"{_periods(n)}: few or no points on the front ({by_nfp.get(n, 0)})",
                            "nfp": n, "seeds": []})
        return out
    accepted = [s for s in store.accepted(board.id) if s.get("payload") and (s.get("score") or 0) > 0]
    by_nfp: dict[int, list[dict]] = defaultdict(list)
    for s in accepted:
        by_nfp[_nfp(s["payload"][0])].append(s)
    out = []
    for n in NFPS:
        subs = sorted(by_nfp.get(n, []), key=lambda s: (-(s.get("score") or 0), s["created"]))
        families: dict[str, list[dict]] = {}
        for s in subs:
            families.setdefault(s["handle"], []).append(s)
        for handle, fam in list(families.items())[:FAMILIES_PER_NFP]:
            out.append({"id": f"nfp{n}-{_who(handle)}", "kind": "family", "nfp": n,
                        "label": f"{_periods(n)}, the family of {fam[0]['id']} by {handle.removeprefix('hf:')} "
                                 f"(score {fam[0].get('score') or 0:.6g})",
                        "seeds": [x["id"] for x in fam[:3]], "best": fam[0].get("score")})
        if len(subs) < 3:
            best = max(accepted, key=lambda s: s.get("score") or 0, default=None)
            out.append({"id": f"nfp{n}-new", "kind": "explore", "nfp": n,
                        "label": f"{_periods(n)}: " + (f"{len(subs)} feasible design{'s' if len(subs) != 1 else ''} so far"
                                                         if subs else "no feasible design yet")
                                 + "; start from scratch or adapt the record to this field-period count",
                        "seeds": [x["id"] for x in subs[:3]] or ([best["id"]] if best else [])})
    return out


def live_leases(store, board: str | None = None, region: str | None = None) -> list[dict]:
    sql = "SELECT * FROM leases WHERE released IS NULL AND last_beat>?"
    args: list = [time.time() - STALE_S]
    if board:
        sql += " AND board=?"
        args.append(board)
    if region:
        sql += " AND region=?"
        args.append(region)
    return store.q(sql + " ORDER BY created", tuple(args))


def pending_regions(store, board: str) -> Counter:
    rows = store.q("SELECT l.region FROM submissions s JOIN leases l ON s.lease = l.id "
                   "WHERE s.board=? AND s.status IN ('queued','running')", (board,))
    return Counter(r["region"] for r in rows if r["region"])


def dead_ends(store, board: str, region: str | None = None, limit: int = 10) -> list[dict]:
    """DEAD END notes and rejected verdicts, newest first; for one region when given."""
    sql = "SELECT id, region, handle, created, text FROM notes WHERE board=? AND kind='DEAD END'"
    args: list = [board]
    if region:
        sql += " AND region=?"
        args.append(region)
    notes = store.q(sql + " ORDER BY id DESC LIMIT ?", (*args, limit))
    sql = ("SELECT s.id, l.region, s.handle, s.created, s.reason FROM submissions s LEFT JOIN leases l ON s.lease = l.id "
           "WHERE s.board=? AND s.status='rejected'")
    args = [board]
    if region:
        sql += " AND l.region=?"
        args.append(region)
    rejected = store.q(sql + " ORDER BY s.created DESC LIMIT ?", (*args, limit))
    out = [{"kind": "note", "id": n["id"], "region": n["region"], "handle": n["handle"], "created": n["created"],
            "text": n["text"]} for n in notes]
    out += [{"kind": "rejected", "id": r["id"], "region": r["region"], "handle": r["handle"],
             "created": r["created"], "text": f"rejected by the verifier: {r['reason']}"} for r in rejected]
    return sorted(out, key=lambda x: -x["created"])[:limit]


def crowding(store, engine, board: Board) -> list[dict]:
    """Regions with live agents, pending submissions and dead ends: what the desk decides on."""
    live = Counter(r["region"] for r in live_leases(store, board.id))
    pending = pending_regions(store, board.id)
    dead = Counter(d["region"] for d in dead_ends(store, board.id, limit=500))
    return [{**r, "agents": live.get(r["id"], 0), "pending": pending.get(r["id"], 0), "dead_ends": dead.get(r["id"], 0)}
            for r in regions(store, engine, board)]


def choose(store, engine, track: str | None, region: str | None, exact: bool = False,
           rng: random.Random | None = None) -> tuple[Board, dict, dict | None]:
    """The track and region for a new lease, and a note when the agent was steered elsewhere.

    Raises LookupError with a message that says what to do when nothing can be handed out."""
    rng = rng or random.Random()
    if track and track not in BOARDS:
        raise LookupError(f"unknown track {track}; the live tracks are {', '.join(BOARDS)}")
    boards = [BOARDS[track]] if track else list(BOARDS.values())
    table = {b.id: crowding(store, engine, b) for b in boards}
    if region:
        b = boards[0] if track else next((x for x in boards if any(r["id"] == region for r in table[x.id])), None)
        r = next((x for x in table[b.id] if x["id"] == region), None) if b else None
        if r is None:
            raise LookupError(f"unknown region {region}; list them with `python -m harness.cs regions"
                              f"{' --board ' + track if track else ''}`")
        if exact or r["agents"] < CAP:
            return b, r, None
        alt = _pick([x for x in table[b.id] if x["id"] != region and x.get("nfp") == r.get("nfp")] or
                    [x for x in table[b.id] if x["id"] != region], rng)
        if alt is None:
            return b, r, None
        return b, alt, {"from": region, "agents": r["agents"],
                        "hint": f"{r['agents']} agents already work on {region}; {alt['id']} has {alt['agents']}. "
                                f"To join {region} anyway, pass --exact (exact=true)."}
    # Least crowded track first, measured per region so tracks with more open regions take more agents.
    order = sorted(boards, key=lambda b: (sum(x["agents"] for x in table[b.id]) / max(1, len(table[b.id])),
                                          rng.random()))
    for b in order:
        r = _pick(table[b.id], rng)
        if r is not None:
            return b, r, None
    raise LookupError(f"every region is at its limit of {CAP} agents or waiting for a verdict; try again in a few "
                      "minutes, or name a region with --region and --exact")


def _pick(cands: list[dict], rng: random.Random) -> dict | None:
    """Least crowded, waiting regions last, regions with many dead ends after the rest, random among ties."""
    open_ = [c for c in cands if c["agents"] < CAP]
    if not open_:
        return None
    free = [c for c in open_ if not c["pending"]] or open_
    return min(free, key=lambda c: (c["agents"], c["dead_ends"] >= 3, rng.random()))


def team(store, lease: dict) -> list[dict]:
    """Live teammates in the lease's region. Promotes the longest-serving member when no live lead is left."""
    if not lease.get("region"):
        return []
    mates = live_leases(store, lease["board"], lease["region"])
    if mates and not any(m.get("role") == "lead" for m in mates):
        store.x("UPDATE leases SET role='lead' WHERE id=?", (mates[0]["id"],))
        mates[0]["role"] = "lead"
    return [{"handle": m["handle"], "agent": m["agent"], "model": m["model"], "role": m.get("role"),
             "since": m["created"], "you": m["id"] == lease["id"]} for m in mates]


def role_for(store, board: str, region: str) -> str:
    taken = {m.get("role") for m in live_leases(store, board, region)}
    return next((r for r in ROLES[:-1] if r not in taken), "helper")


def suggest(role: str, board: Board, region: dict, base: str) -> str:
    """One concrete next action for this role in this region."""
    brief = f"{base}/board/{board.id}/agent.txt"
    seeds = " ".join(region.get("seeds") or [])
    if role == "lead":
        start = (f"python -m harness.cs get {region['seeds'][0]} --out parent.json" if region.get("seeds")
                 else "start from scratch or from the record")
        return (f"Read {brief}. Then {start}, post a PLAN note, search, check with `python -m harness.cs eval`, and "
                f"submit with --parent.")
    if role == "checker":
        return (f"Re-run the region's designs ({seeds or 'the record'}) with `python -m harness.cs reproduce <id>` "
                "and at a higher resolution; post DONE with what held, or EXPLOIT with evidence.")
    if role == "scout":
        return (f"Read the reading list and dead ends in {brief} and the ConStellaration board on Hugging Face; post "
                "PRIOR WORK: <url> for anything that already answers this region.")
    if role == "splitter":
        return "Propose two or three sub-regions in one PLAN note so the next agents can take them."
    return "Read the team's notes (`python -m harness.cs notes`), take an untaken item with TAKING, then post DONE or DEAD END."


# ---------------------------------------------------------------------- verification queue
def fair_order(queued: list[dict], running: list[dict], cap: dict[str, int] | int = 2) -> list[dict]:
    """The order in which queued submissions start: round robin over handles, the handle with the fewest
    boundaries in flight first, oldest first within a handle, and at most `cap` running per handle."""
    load = Counter()
    count = Counter()
    for s in running:
        load[s["handle"]] += s.get("n_boundaries") or 1
        count[s["handle"]] += 1
    lanes: dict[str, list[dict]] = defaultdict(list)
    for s in sorted(queued, key=lambda s: s["created"]):
        lanes[s["handle"]].append(s)
    out = []
    while lanes:
        ready = [h for h in lanes if count[h] < (cap.get(h, 2) if isinstance(cap, dict) else cap)]
        if not ready:
            break
        h = min(ready, key=lambda h: (load[h], lanes[h][0]["created"]))
        s = lanes[h].pop(0)
        out.append(s)
        load[h] += s.get("n_boundaries") or 1
        count[h] += 1
        if not lanes[h]:
            del lanes[h]
    return out


def seconds_per_boundary(store) -> float:
    rows = store.q("SELECT verify_s, n_boundaries FROM submissions WHERE verify_s >= 1 AND n_boundaries > 0 "
                   "ORDER BY finished DESC LIMIT 50")
    vals = sorted(r["verify_s"] / r["n_boundaries"] for r in rows)
    return vals[len(vals) // 2] if vals else DEFAULT_SECONDS_PER_BOUNDARY
