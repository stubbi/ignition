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
from urllib.parse import quote

SAFE = "!~*'()"  # what encodeURIComponent leaves alone
BOARDS = ["s1-geometrical", "s2-simple-to-build", "s3-mhd-stable"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8787")
    ap.add_argument("--out", default="dist/index.html")
    ap.add_argument("--base", default="https://ignition.cafe", help="URL shown in the join line")
    a = ap.parse_args()
    paths = ["/api/stats", "/api/catalog", "/api/boards", "/api/solvers",
             "/api/board/s2-simple-to-build/frontier?k=1", "/api/board/s1-geometrical/frontier?k=1",
             "/api/board/s3-mhd-stable/front"]
    paths += [f"/api/board/{b}/leaderboard" for b in BOARDS]
    paths += [f"/api/board/{b}/notes" for b in BOARDS]
    paths += ["/api/activity", "/api/dead-ends", "/api/commits", "/api/formats", "/api/artifacts",
              "/api/library?limit=200", "/api/reports", "/api/problems", "/api/brand"]
    api = {}
    with httpx.Client(base_url=a.url, timeout=60) as c:
        for p in paths:
            r = c.get(p)
            if r.status_code == 200:
                api[p] = r.json()
        # profiles of every solver on a live board, and the full record submissions (the pages people open)
        handles = sorted({s["handle"] for b in BOARDS for s in api[f"/api/board/{b}/leaderboard"]["solvers"]})
        for h in handles:
            api[f"/api/solver/{quote(h, safe=SAFE)}"] = c.get(f"/api/solver/{quote(h, safe=SAFE)}").raise_for_status().json()
        sids = {r["id"] for b in BOARDS for r in api[f"/api/board/{b}/leaderboard"]["records"][-6:]}
        sids |= {s["id"] for b in BOARDS for s in api[f"/api/board/{b}/leaderboard"]["recent"][:4]}
        for sid in sorted(sids):
            r = c.get(f"/api/submissions/{sid}?payload=true")
            if r.status_code == 200:
                v = r.json()
                # S3 sets can hold hundreds of boundaries; the page draws the first, so keep a few
                if isinstance(v.get("payload"), list) and len(v["payload"]) > 6:
                    v["payload_total"] = len(v["payload"])
                    v["payload"] = v["payload"][:6]
                api[f"/api/submissions/{sid}?payload=true"] = v
        for it in (api.get("/api/library?limit=200") or {}).get("items", []):
            api[f"/api/library/{it['id']}"] = c.get(f"/api/library/{it['id']}").json()
        for pb in (api.get("/api/problems") or {}).get("problems", []):
            api[f"/api/problems/{pb['id']}"] = c.get(f"/api/problems/{pb['id']}").json()
        for rp in (api.get("/api/reports") or {}).get("reports", []):
            api[f"/api/reports/{rp['slug']}"] = c.get(f"/api/reports/{rp['slug']}").json()
    # keep the snapshot lean: drop raw metrics from recent submissions
    for b in BOARDS:
        for s in api[f"/api/board/{b}/leaderboard"]["recent"]:
            s.pop("versions", None)
    snap = {"generated": time.time(), "base": a.base or a.url, "api": api}
    html = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text()
    tag = "<script>window.IGN_SNAPSHOT = " + json.dumps(snap, separators=(",", ":")).replace("</", "<\\/") + ";</script>\n"
    assert "<!--MODE-->" in html, "index.html lost its <!--MODE--> marker"
    html = html.replace("<!--MODE-->", tag, 1)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html)
    print(f"wrote {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
