"""Numbers and figures for reports, computed from the records repository alone.

`python -m arena.reports build --repo <records>` regenerates them; `--check` fails when a committed file no
longer matches what the records give, so a report cannot silently drift from the data it quotes.
Output is deterministic: no wall-clock times, fixed number formats, sorted keys.

A report covers a period (front matter `period: YYYY-MM-DD to YYYY-MM-DD`). Everything here is cut at the end of
that period, so entries added later never change a published issue; only a change to the records of that period
(a re-run that changes a verdict, a removed entry) can, and then the check fails until a dated correction is made.
"""

from __future__ import annotations

import html
import json
from calendar import monthrange
from datetime import datetime, timezone
from pathlib import Path

from . import engine
from .boards import BOARDS
from .pareto import front, hypervolume

PUBLIC = "(source != 'arena' OR visibility = 'public')"


def day_bounds(first: str, last: str) -> tuple[float, float]:
    t0 = datetime.fromisoformat(first).replace(tzinfo=timezone.utc).timestamp()
    t1 = datetime.fromisoformat(last).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc).timestamp()
    return t0, t1


def month_period(month: str) -> tuple[str, str]:
    y, m = map(int, month.split("-"))
    return f"{month}-01", f"{month}-{monthrange(y, m)[1]:02d}"


def record_step(board: str) -> float:
    """The record rule has no minimum step (engine.single_record, engine.multi_record); published report data
    keeps the field."""
    return 0.0


def _points_from_records(repo, board: str) -> dict[str, list[tuple[float, float]]]:
    """Each accepted multi-objective submission's feasible points, read from the records (the index keeps only
    points that ended on the community front, which is not enough to replay the front through time)."""
    tol = BOARDS[board].tolerance
    pts: dict[str, list[tuple[float, float]]] = {}
    for mf in sorted((repo.path / "submissions" / board).glob("*/*/*/meta.json")):
        d = mf.parent
        m = json.loads(mf.read_text())
        if (d / "objectives.json").exists():
            pts[m["id"]] = [(float(x), float(y)) for x, y, f, _ in json.loads((d / "objectives.json").read_text())
                            if f <= tol]
        elif (d / "receipt.json").exists():
            rc = json.loads((d / "receipt.json").read_text())
            pts[m["id"]] = [(float(r["point"][0]), float(r["point"][1])) for r in rc.get("results") or []
                            if r.get("feasible") and r.get("point")]
    return pts


def record_series(store, board: str, repo=None) -> list[dict]:
    """Each moment the standing record rose, by the engine's record rule: time, value, who, which submission.
    On a multi-objective track the value is the hypervolume of the community front."""
    subs = store.q(f"SELECT id, handle, created, score FROM submissions WHERE board=? AND status='accepted' AND {PUBLIC} "
                   "ORDER BY created, id", (board,))
    out: list[dict] = []
    standing = None

    def consider(s: dict, v: float, nd: int) -> None:
        nonlocal standing
        if BOARDS[board].multi:
            record = standing is None or engine.multi_record(v - standing)[0]
        else:
            record = standing is None or engine.single_record(v, standing)[0]
        if record:
            standing = v
            out.append({"t": s["created"], "value": round(v, nd), "handle": s["handle"], "id": s["id"]})

    if BOARDS[board].multi:
        if repo is not None:
            pts = _points_from_records(repo, board)
        else:
            pts = {}
            for r in store.q("SELECT submission, x, y FROM front_points WHERE board=?", (board,)):
                pts.setdefault(r["submission"], []).append((r["x"], r["y"]))
        community: list = []
        for s in subs:
            community = front(community + pts.get(s["id"], []))
            consider(s, hypervolume(community), 6)
    else:
        for s in subs:
            if s["score"] is not None:
                consider(s, s["score"], 8)
    return out


def period_data(store, first: str, last: str, repo=None) -> dict:
    """What a State of fusion's 'On Ignition' section quotes, for one period (UTC days), public view."""
    t0, t1 = day_bounds(first, last)
    subs = store.q(f"SELECT board, handle, status FROM submissions WHERE created BETWEEN ? AND ? AND {PUBLIC}", (t0, t1))
    first_seen = {r["handle"]: r["t"] for r in store.q(f"SELECT handle, min(created) t FROM submissions WHERE {PUBLIC} "
                                                        "GROUP BY handle")}
    boards = {}
    for b in sorted(BOARDS):
        bs = [s for s in subs if s["board"] == b]
        series = record_series(store, b, repo)
        start = [r for r in series if r["t"] < t0]
        end = [r for r in series if r["t"] <= t1]
        inside = [r for r in series if t0 <= r["t"] <= t1]
        boards[b] = {"submissions": len(bs), "accepted": sum(s["status"] == "accepted" for s in bs),
                     "records": len(inside), "solvers": len({s["handle"] for s in bs}),
                     "record_step": record_step(b),
                     "record_at_start": start[-1]["value"] if start else None,
                     "record_at_end": end[-1]["value"] if end else None,
                     "record_set_by": end[-1]["handle"].removeprefix("hf:") if end else None,
                     "record_setters": sorted({r["handle"].removeprefix("hf:") for r in inside})}
    has_lib = store.q("SELECT name FROM sqlite_master WHERE name='library'")
    lib = store.q("SELECT kind, count(*) n FROM library WHERE added BETWEEN ? AND ? AND kind<>'report' "
                  "GROUP BY kind", (t0, t1)) if has_lib else []
    return {"period": [first, last], "submissions": len(subs),
            "accepted": sum(s["status"] == "accepted" for s in subs),
            "rejected": sum(s["status"] == "rejected" for s in subs),
            "records": sum(v["records"] for v in boards.values()),
            "active_solvers": len({s["handle"] for s in subs}),
            "new_solvers": sum(1 for t in first_seen.values() if t0 <= t <= t1), "boards": boards,
            "library_added": {k: 0 for k in ("code", "dataset", "news", "paper")} | {r["kind"]: r["n"] for r in lib},
            "view": "public: imported entries and published desk entries; desk notes are not in the records"}


def period_records(store, first: str, last: str, repo=None) -> dict:
    """Every record of every live track up to the end of the period, for the figure's table and for checks."""
    _, t1 = day_bounds(first, last)
    return {b: [{"date": datetime.fromtimestamp(r["t"], timezone.utc).strftime("%Y-%m-%d"), "value": r["value"],
                 "set_by": r["handle"].removeprefix("hf:"), "submission": r["id"]}
                for r in record_series(store, b, repo) if r["t"] <= t1] for b in sorted(BOARDS)}


def _fmt(v: float) -> str:
    return f"{v:.5g}" if abs(v) < 10 else f"{v:.2f}"  # the precision the report's tables use


def progress_panels(store, first: str, last: str, repo=None) -> dict[str, str]:
    """One small figure per live track: the standing record over time, the period shaded, records in the period
    drawn larger. Each panel is its own SVG so the page can lay them out in one row or one column; text stays at
    a readable size on a phone. Colours are CSS variables, so the figure follows the reader's theme."""
    t0, t1 = day_bounds(first, last)
    W, H = 360, 250
    L, R, T, B = 58, 14, 52, 40
    out = {}
    for b in sorted(BOARDS):
        s = [r for r in record_series(store, b, repo) if r["t"] <= t1]
        if not s:
            continue
        tmin, tmax = s[0]["t"], t1
        vmin, vmax = min(r["value"] for r in s), max(r["value"] for r in s)
        if vmax - vmin < 1e-12:
            vmax = vmin + 1
        span = vmax - vmin
        vmin, vmax = vmin - 0.06 * span, vmax + 0.06 * span
        X = lambda t: L + (t - tmin) / (tmax - tmin) * (W - L - R)  # noqa: E731
        Y = lambda v: H - B - (v - vmin) / (vmax - vmin) * (H - T - B)  # noqa: E731
        d = ""
        for i, r in enumerate(s):
            d += f"M{X(r['t']):.1f},{Y(r['value']):.1f}" if i == 0 else f"H{X(r['t']):.1f}V{Y(r['value']):.1f}"
        d += f"H{X(tmax):.1f}"
        lo, hi = min(r["value"] for r in s), max(r["value"] for r in s)
        ticks = "".join(
            f'<line x1="{L - 4}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="var(--rule)"/>'
            f'<text x="{L - 8}" y="{Y(v) + 5:.1f}" text-anchor="end" fill="var(--muted)">{_fmt(v)}</text>'
            for v in ((lo, hi) if hi - lo > 1e-12 else (lo,)))
        last_r = s[-1]
        title = html.escape(BOARDS[b].title)
        dots = "".join(f'<circle cx="{X(r["t"]):.1f}" cy="{Y(r["value"]):.1f}" r="{4.5 if r["t"] >= t0 else 2.5}" '
                       f'fill="{"var(--he-mark)" if r["t"] >= t0 else "var(--ink)"}"/>' for r in s)
        n_in = sum(1 for r in s if r["t"] >= t0)
        label = (f"{BOARDS[b].title}: the record rose from {_fmt(s[0]['value'])} to {_fmt(last_r['value'])}; "
                 f"{n_in} record{'s' if n_in != 1 else ''} in the shaded period; last set by "
                 f"{last_r['handle'].removeprefix('hf:')}.")
        out[f"figures/progress-{b}.svg"] = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="{html.escape(label)}" font-family="inherit" font-size="13">'
            f'<text x="0" y="18" font-size="15" font-weight="600" fill="var(--ink)">{title}</text>'
            f'<text x="0" y="38" fill="var(--muted)">Record {_fmt(last_r["value"])}, set by '
            f'{html.escape(last_r["handle"].removeprefix("hf:"))}</text>'
            f'<rect x="{X(t0):.1f}" y="{T - 4}" width="{max(X(t1) - X(t0), 3):.1f}" height="{H - T - B + 4}" '
            f'style="fill:color-mix(in srgb,var(--he) 28%,transparent)"/>{ticks}'
            f'<path d="{d}" fill="none" stroke="var(--ink)" stroke-width="2"/>{dots}'
            f'<text x="{L}" y="{H - 14}" fill="var(--muted)">{datetime.fromtimestamp(tmin, timezone.utc):%b %Y}</text>'
            f'<text x="{W - R}" y="{H - 14}" fill="var(--muted)" text-anchor="end">'
            f'{datetime.fromtimestamp(t1, timezone.utc):%-d %b %Y}</text></svg>\n')
    return out


def world_panels(folder: Path) -> dict[str, str]:
    """Figures about the field, drawn from the report's hand-kept, sourced data/world.json:
    {"series": {name: {"title", "unit", "caption", "points": [{"label", "value", "source"}]}}}.
    The data is typed from the cited sources; the figure is generated from it, so the two cannot disagree."""
    f = folder / "data" / "world.json"
    if not f.exists():
        return {}
    out = {}
    for name, sr in sorted(json.loads(f.read_text()).get("series", {}).items()):
        pts = sr["points"]
        W, H, L, R, T, B = 360, 250, 14, 14, 52, 40
        vmax = max(p["value"] for p in pts) * 1.12
        bw = (W - L - R) / len(pts)
        bars = "".join(
            f'<rect x="{L + i * bw + bw * 0.18:.1f}" y="{H - B - p["value"] / vmax * (H - T - B):.1f}" '
            f'width="{bw * 0.64:.1f}" height="{p["value"] / vmax * (H - T - B):.1f}" fill="var(--ink)"/>'
            f'<text x="{L + (i + 0.5) * bw:.1f}" y="{H - B - p["value"] / vmax * (H - T - B) - 6:.1f}" '
            f'text-anchor="middle" fill="var(--ink)">{p["value"]:g}</text>'
            f'<text x="{L + (i + 0.5) * bw:.1f}" y="{H - 14}" text-anchor="middle" fill="var(--muted)">'
            f'{html.escape(str(p["label"]))}</text>' for i, p in enumerate(pts))
        label = f'{sr["title"]} ({sr["unit"]}): ' + ", ".join(f'{p["label"]} {p["value"]:g}' for p in pts)
        out[f"figures/world-{name}.svg"] = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(label)}" '
            f'font-family="inherit" font-size="13"><text x="0" y="18" font-size="15" font-weight="600" fill="var(--ink)">'
            f'{html.escape(sr["title"])}</text><text x="0" y="38" fill="var(--muted)">{html.escape(sr["unit"])}</text>'
            f'<line x1="{L}" x2="{W - R}" y1="{H - B}" y2="{H - B}" stroke="var(--rule)"/>{bars}</svg>\n')
    return out
