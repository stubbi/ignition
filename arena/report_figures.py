"""Numbers and figures for reports, computed from the records repository alone.

`python -m arena.reports build --repo <records>` regenerates them; `--check` fails when a committed file no
longer matches what the records give, so a report cannot silently drift from the data it quotes.
Output is deterministic: no wall-clock times, fixed number formats, sorted keys.
"""

from __future__ import annotations

import html
from calendar import monthrange
from datetime import datetime, timezone

from .boards import BOARDS
from .pareto import front, hypervolume

PUBLIC = "(source != 'arena' OR visibility = 'public')"


def month_bounds(month: str) -> tuple[float, float]:
    y, m = map(int, month.split("-"))
    t0 = datetime(y, m, 1, tzinfo=timezone.utc).timestamp()
    t1 = datetime(y, m, monthrange(y, m)[1], 23, 59, 59, tzinfo=timezone.utc).timestamp()
    return t0, t1


def record_series(store, board: str) -> list[dict]:
    """Each moment the community record improved: time, value, who, which submission. For a multi-objective
    track the value is the hypervolume of the community front after that submission."""
    b = BOARDS[board]
    subs = store.q(f"SELECT id, handle, created, score FROM submissions WHERE board=? AND status='accepted' AND {PUBLIC} "
                   "ORDER BY created, id", (board,))
    out, best = [], None
    if b.multi:
        pts: dict[str, list] = {}
        for r in store.q("SELECT submission, x, y FROM front_points WHERE board=?", (board,)):
            pts.setdefault(r["submission"], []).append((r["x"], r["y"]))
        community: list = []
        for s in subs:
            community = front(community + pts.get(s["id"], []))
            v = hypervolume(community)
            if best is None or v > best + 1e-12:
                best = v
                out.append({"t": s["created"], "value": round(v, 6), "handle": s["handle"], "id": s["id"]})
    else:
        for s in subs:
            if s["score"] is not None and (best is None or s["score"] > best + 1e-12):
                best = s["score"]
                out.append({"t": s["created"], "value": round(s["score"], 8), "handle": s["handle"], "id": s["id"]})
    return out


def month_data(store, month: str) -> dict:
    """What a State of fusion's 'On Ignition' section quotes, for one calendar month (UTC), public view."""
    t0, t1 = month_bounds(month)
    subs = store.q(f"SELECT board, handle, status, record FROM submissions WHERE created BETWEEN ? AND ? AND {PUBLIC}",
                   (t0, t1))
    first = {r["handle"]: r["t"] for r in store.q(f"SELECT handle, min(created) t FROM submissions WHERE {PUBLIC} "
                                                   "GROUP BY handle")}
    boards = {}
    for b in sorted(BOARDS):
        bs = [s for s in subs if s["board"] == b]
        series = record_series(store, b)
        start = [r for r in series if r["t"] < t0]
        end = [r for r in series if r["t"] <= t1]
        boards[b] = {"submissions": len(bs), "accepted": sum(s["status"] == "accepted" for s in bs),
                     "records": sum(1 for r in series if t0 <= r["t"] <= t1),
                     "solvers": len({s["handle"] for s in bs}),
                     "record_at_start": start[-1]["value"] if start else None,
                     "record_at_end": end[-1]["value"] if end else None,
                     "record_holder_at_end": end[-1]["handle"].removeprefix("hf:") if end else None}
    lib = store.q("SELECT kind, status, count(*) n FROM library WHERE added BETWEEN ? AND ? AND kind<>'report' "
                  "GROUP BY kind, status", (t0, t1)) if store.q("SELECT name FROM sqlite_master WHERE name='library'") else []
    return {"month": month, "submissions": len(subs), "accepted": sum(s["status"] == "accepted" for s in subs),
            "rejected": sum(s["status"] == "rejected" for s in subs),
            "records": sum(v["records"] for v in boards.values()),
            "active_solvers": len({s["handle"] for s in subs}),
            "new_solvers": sum(1 for t in first.values() if t0 <= t <= t1), "boards": boards,
            "library_added": {f"{r['kind']} {r['status']}": r["n"] for r in sorted(lib, key=lambda r: (r["kind"], r["status"]))},
            "view": "public: imported entries and published desk entries; desk notes are not in the records"}


def _fmt(v: float) -> str:
    return f"{v:.4g}" if abs(v) < 10 else f"{v:.1f}"


def progress_svg(store, month: str) -> str:
    """Small multiples: the record of each live track over time, with the report's month shaded.
    Colours are CSS variables, so the figure follows the reader's theme."""
    t0, t1 = month_bounds(month)
    W, H, pad, gap = 960, 340, 50, 36
    pw = (W - 2 * pad - gap * (len(BOARDS) - 1)) / len(BOARDS)
    parts = []
    for k, b in enumerate(sorted(BOARDS)):
        s = [r for r in record_series(store, b) if r["t"] <= t1]
        if not s:
            continue
        x0 = pad + k * (pw + gap)
        tmin, tmax = s[0]["t"], t1
        vmin, vmax = min(r["value"] for r in s), max(r["value"] for r in s)
        if vmax - vmin < 1e-12:
            vmax = vmin + 1
        X = lambda t: x0 + (t - tmin) / (tmax - tmin) * pw  # noqa: E731
        Y = lambda v: H - pad - (v - vmin) / (vmax - vmin) * (H - 2 * pad - 30)  # noqa: E731
        d, last = "", None
        for r in s:
            x, y = X(r["t"]), Y(r["value"])
            d += f"M{x:.1f},{y:.1f}" if last is None else f"H{x:.1f}V{y:.1f}"
            last = (x, y)
        d += f"H{X(tmax):.1f}"
        title = html.escape(BOARDS[b].title)
        parts.append(
            f'<g><rect x="{X(t0):.1f}" y="{pad - 6}" width="{max(X(t1) - X(t0), 3):.1f}" height="{H - 2 * pad + 6}" '
            f'style="fill:color-mix(in srgb,var(--he) 30%,transparent)"/>'
            f'<text x="{x0:.1f}" y="24" font-size="17" font-weight="600" fill="var(--ink)">{title}</text>'
            f'<line x1="{x0:.1f}" x2="{x0 + pw:.1f}" y1="{H - pad}" y2="{H - pad}" stroke="var(--rule)"/>'
            f'<path d="{d}" fill="none" stroke="var(--ink)" stroke-width="2"/>'
            + "".join(f'<circle cx="{X(r["t"]):.1f}" cy="{Y(r["value"]):.1f}" r="{4 if r["t"] >= t0 else 2.5}" '
                      f'fill="{"var(--he-mark)" if r["t"] >= t0 else "var(--ink)"}"><title>'
                      f'{html.escape(r["handle"].removeprefix("hf:"))}: {_fmt(r["value"])}</title></circle>' for r in s)
            + f'<text x="{x0:.1f}" y="{Y(s[0]["value"]) - 10:.1f}" fill="var(--muted)">{_fmt(s[0]["value"])}</text>'
            f'<text x="{x0:.1f}" y="{H - pad + 22}" fill="var(--muted)">'
              f'{datetime.fromtimestamp(tmin, timezone.utc):%b %Y}</text>'
            f'<text x="{x0 + pw:.1f}" y="{H - pad + 22}" fill="var(--muted)" text-anchor="end">'
            f'{datetime.fromtimestamp(t1, timezone.utc):%-d %b %Y}</text>'
            f'<text x="{x0 + pw:.1f}" y="{Y(s[-1]["value"]) - 10:.1f}" text-anchor="end" fill="var(--ink)" '
            f'font-size="17" font-weight="600">{_fmt(s[-1]["value"])}</text></g>')
    label = (f"Record of each live track over time; the shaded band is {month}; larger dots are records set in "
             f"that month.")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(label)}" '
            f'font-family="inherit" font-size="15">{"".join(parts)}</svg>\n')
