"""Figures for Ignition technical note 1, drawn as SVG with the site's colour tokens (var(--ink),
var(--dalpha), ...) so they follow light and dark mode when inlined in the report page.

    python analysis/note_001_figures.py analysis/out/note_001.json <report folder>/figures
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from html import escape
from pathlib import Path

W = 720
FONT = 'font-family="IBM Plex Sans, system-ui, sans-serif"'


def name(h: str) -> str:
    return h.removeprefix("hf:")


def timeline(d: dict) -> str:
    """Community front hypervolume after each accepted submission (a step line), gains as dots."""
    tl = d["timeline"]
    h, ml, mr, mt, mb = 330, 58, 18, 18, 42
    t0, t1 = tl[0]["t"], tl[-1]["t"]
    v1 = 300.0 / 1.04  # axis to 300
    X = lambda t: ml + (t - t0) / ((t1 - t0) or 1) * (W - ml - mr)  # noqa: E731
    Y = lambda v: mt + (1 - v / (v1 * 1.04)) * (h - mt - mb)  # noqa: E731
    path, prev = [], None
    for p in tl:
        x, y = X(p["t"]), Y(p["community_hv"])
        path.append(f"M{x:.1f} {y:.1f}" if prev is None else f"H{x:.1f}V{y:.1f}")
        prev = y
    grid = "".join(f'<line x1="{ml}" x2="{W - mr}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="var(--rule)" stroke-width="1"/>'
                   f'<text x="{ml - 8}" y="{Y(v) + 4:.1f}" text-anchor="end" font-size="12" fill="var(--muted)">{v:g}</text>'
                   for v in (0, 100, 200, 300) if v <= v1 * 1.04)
    months, seen = [], set()
    for p in tl:
        dt = datetime.fromtimestamp(p["t"], timezone.utc)
        key = (dt.year, dt.month)
        if key not in seen:
            seen.add(key)
            first = datetime(dt.year, dt.month, 1, tzinfo=timezone.utc).timestamp()
            if first >= t0:
                months.append((first, dt.strftime("%b %Y")))
    ticks = "".join(f'<text x="{X(t):.1f}" y="{h - mb + 20}" text-anchor="middle" font-size="12" fill="var(--muted)">{m}</text>'
                    f'<line x1="{X(t):.1f}" x2="{X(t):.1f}" y1="{h - mb}" y2="{h - mb + 5}" stroke="var(--muted)"/>'
                    for t, m in months if m.split()[0] in ("Jan", "Apr", "Jul", "Oct"))
    gains = sorted((p for p in tl if p["gain"] > 1e-9), key=lambda p: -p["gain"])
    label_ids = {p["submission"] for p in gains[:3]}
    dots = "".join(
        f'<circle cx="{X(p["t"]):.1f}" cy="{Y(p["community_hv"]):.1f}" r="4" fill="var(--dalpha)" stroke="var(--paper)" '
        f'stroke-width="2"><title>{escape(name(p["handle"]))}, '
        f'{datetime.fromtimestamp(p["t"], timezone.utc):%-d %b %Y}: +{p["gain"]:.2f} (front {p["community_hv"]:.2f})</title></circle>'
        for p in gains)
    def lab(p: dict) -> str:
        x, right = X(p["t"]), X(p["t"]) > W * 0.7
        return (f'<text x="{x + (-10 if right else 8):.1f}" y="{Y(p["community_hv"]) + (4 if right else 18):.1f}" '
                f'text-anchor="{"end" if right else "start"}" font-size="12" fill="var(--ink)">'
                f'{escape(name(p["handle"]))} +{p["gain"]:.1f}</text>')
    labels = "".join(lab(p) for p in gains if p["submission"] in label_ids)
    return (f'<svg viewBox="0 0 {W} {h}" role="img" {FONT} aria-label="Community front hypervolume on S3 after each '
            f'accepted submission, from {tl[0]["community_hv"]:.1f} to {tl[-1]["community_hv"]:.1f}">{grid}{ticks}'
            f'<line x1="{ml}" x2="{W - mr}" y1="{h - mb}" y2="{h - mb}" stroke="var(--ink)" stroke-width="1"/>'
            f'<path d="{"".join(path)}" fill="none" stroke="var(--ink)" stroke-width="2"/>{dots}{labels}</svg>')


def bars(d: dict) -> str:
    """Hypervolume each solver added to the community front, solvers in their Hugging Face rank order."""
    rows = d["rows"]
    bh, gap, ml, mr, mt = 18, 8, 168, 150, 26
    h = mt + len(rows) * (bh + gap) + 30
    vmax = max(r["moved"] for r in rows)
    X = lambda v: ml + v / vmax * (W - ml - mr)  # noqa: E731
    out = [f'<text x="{ml}" y="14" font-size="12" fill="var(--muted)">Hypervolume added to the community front</text>']
    for i, r in enumerate(rows):
        y = mt + i * (bh + gap)
        w = max(0.0, X(r["moved"]) - ml)
        tip = (f"{escape(name(r['handle']))}: Hugging Face rank {r['rank_own']} (own hypervolume {r['own_hv']:.2f}), "
               f"added {r['moved']:.3f}")
        out.append(f'<text x="{ml - 10}" y="{y + 13}" text-anchor="end" font-size="12.5" fill="var(--ink)">'
                   f'{r["rank_own"]}. {escape(name(r["handle"]))}</text>')
        if w >= 1:
            out.append(f'<path d="M{ml} {y}H{ml + w - 4:.1f}a4 4 0 0 1 4 4V{y + bh - 4}a4 4 0 0 1 -4 4H{ml}Z" '
                       f'fill="{"var(--muted)" if r["handle"] == "hf:scadena-pf" else "var(--dalpha)"}" '
                       f'fill-opacity="{.45 if r["handle"] == "hf:scadena-pf" else 1}"><title>{tip}</title></path>')
        else:
            out.append(f'<rect x="{ml}" y="{y}" width="2" height="{bh}" fill="var(--muted)"><title>{tip}</title></rect>')
        if i == 0 or r["moved"] >= 10 or r["moved"] == 0:
            note = " baseline" if r["handle"] == "hf:scadena-pf" else ""
            out.append(f'<text x="{ml + w + 6:.1f}" y="{y + 13}" font-size="12" fill="var(--ink)">{r["moved"]:.2f}{note}</text>')
    out.append(f'<line x1="{ml}" x2="{ml}" y1="{mt - 4}" y2="{h - 26}" stroke="var(--ink)" stroke-width="1"/>')
    return (f'<svg viewBox="0 0 {W} {h}" role="img" {FONT} aria-label="Bar chart: hypervolume each S3 solver added to '
            f'the community front, in Hugging Face rank order. Rank 1 added zero.">{"".join(out)}</svg>')


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text())
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    (out / "front-over-time.svg").write_text(timeline(data))
    (out / "moved-by-rank.svg").write_text(bars(data))
    print("wrote", out / "front-over-time.svg", out / "moved-by-rank.svg")
