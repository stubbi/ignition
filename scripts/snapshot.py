"""Freeze the live site into one self-contained HTML file (for sharing a static preview).

    python scripts/snapshot.py --url http://localhost:8787 --out dist/index.html [--base https://ignition.org]

The page renders exactly like the live site, reading every API response from an
embedded snapshot instead of the network.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx

BOARDS = ["s1-geometrical", "s2-simple-to-build", "s3-mhd-stable"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8787")
    ap.add_argument("--out", default="dist/index.html")
    ap.add_argument("--base", default=None, help="URL shown in the join line")
    a = ap.parse_args()
    paths = ["/api/stats", "/api/catalog", "/api/boards", "/api/solvers",
             "/api/board/s2-simple-to-build/frontier?k=1", "/api/board/s1-geometrical/frontier?k=1",
             "/api/board/s3-mhd-stable/front"]
    paths += [f"/api/board/{b}/leaderboard" for b in BOARDS]
    api = {}
    with httpx.Client(base_url=a.url, timeout=60) as c:
        for p in paths:
            api[p] = c.get(p).raise_for_status().json()
    # keep the snapshot lean: drop raw metrics from recent submissions
    for b in BOARDS:
        for s in api[f"/api/board/{b}/leaderboard"]["recent"]:
            s.pop("versions", None)
    snap = {"generated": time.time(), "base": a.base or a.url, "api": api}
    html = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text()
    tag = "<script>window.IGN_SNAPSHOT = " + json.dumps(snap, separators=(",", ":")).replace("</", "<\\/") + ";</script>\n"
    html = html.replace("<script>\nconst SNAP", tag + "<script>\nconst SNAP", 1)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
