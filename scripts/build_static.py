"""Build the static ignition.cafe for GitHub Pages from the records repository.

    python scripts/build_static.py --records ../ignition-records --out _site \
        --base https://ignition.cafe --records-web https://github.com/stubbi/ignition-records \
        --code-web https://github.com/stubbi/ignition

It starts the real application in-process on a fresh index rebuilt from the records repository, renders
every page server-side (so crawlers and link previews see real content), writes the API as JSON files at
the same paths plus ".json", and adds the feeds, badges, report files and agent files. The browser app
switches to static mode and reads those files.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
SAFE = "!~*'()"  # what encodeURIComponent leaves alone


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", required=True)
    ap.add_argument("--out", default="_site")
    ap.add_argument("--base", default="https://ignition.cafe")
    ap.add_argument("--records-web", default="https://github.com/stubbi/ignition-records")
    ap.add_argument("--code-web", default="https://github.com/stubbi/ignition")
    ap.add_argument("--cname", default="ignition.cafe")
    ap.add_argument("--code-sha", default="")
    ap.add_argument("--records-sha", default="")
    a = ap.parse_args()

    tmp = tempfile.mkdtemp()
    os.environ.update(ARENA_DB=f"{tmp}/index.db", ARENA_REPO=str(Path(a.records).resolve()), ARENA_NO_WORKERS="1",
                      ARENA_PUBLIC_URL=a.base, ARENA_REPO_WEB=a.records_web, ARENA_VIEW="all")
    sys.path.insert(0, str(ROOT))
    from fastapi.testclient import TestClient

    from arena import problems
    from arena.boards import BOARDS
    from arena.server import app

    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    built = int(time.time())
    raw = a.records_web.replace("https://github.com/", "https://raw.githubusercontent.com/") + "/main/"
    flag = (f"<script>window.IGN_STATIC=true;window.IGN_BUILT={built};window.IGN_RAW={json.dumps(raw)};"
            f"window.IGN_REPO_WEB={json.dumps(a.records_web)};</script>")
    n_pages = n_api = 0

    with TestClient(app) as c:
        def get(path: str):
            r = c.get(path)
            if r.status_code != 200:
                raise SystemExit(f"{path} answered {r.status_code}: {r.text[:300]}")
            return r

        def page(path: str) -> None:
            nonlocal n_pages
            html = get(path).text.replace("<script>window.IGN_MODE='path';</script>", flag)
            f = out / path.lstrip("/") / "index.html" if path != "/" else out / "index.html"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(html)
            n_pages += 1

        def api(path: str, file_path: str | None = None, transform=None) -> dict:
            nonlocal n_api
            data = get(path).json()
            if transform:
                data = transform(data)
            f = out / ((file_path or path.split("?")[0]).lstrip("/") + ".json")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(data, separators=(",", ":")))
            n_api += 1
            return data

        # ---- API
        for p in ("/api/stats", "/api/catalog", "/api/boards", "/api/solvers", "/api/activity", "/api/dead-ends",
                  "/api/commits", "/api/formats", "/api/artifacts", "/api/problems", "/api/reports", "/api/brand"):
            api(p)
        lib = api("/api/library?limit=200", "/api/library")
        for it in lib["items"]:
            api(f"/api/library/{it['id']}")
        reports = get("/api/reports").json()["reports"]
        for r in reports:
            api(f"/api/reports/{r['slug']}")
        for pb in problems.PROBLEMS:
            api(f"/api/problems/{pb['id']}")
        handles, sids = set(), []
        for b in BOARDS:
            lb = api(f"/api/board/{b}/leaderboard")
            handles |= {s["handle"] for s in lb["solvers"]}
            for x in ("notes", "reading") + (("front", "gaps") if BOARDS[b].multi else ()):
                api(f"/api/board/{b}/{x}")
            api(f"/api/board/{b}/frontier?k=5", f"/api/board/{b}/frontier")
        for h in sorted(handles):
            api(f"/api/solver/{quote(h, safe=SAFE)}")

        def trim(v: dict) -> dict:
            if isinstance(v.get("payload"), list) and len(v["payload"]) > 6:
                v["payload_total"] = len(v["payload"])
                v["payload"] = v["payload"][:6]
            return v

        from arena.store import Store

        st = Store(os.environ["ARENA_DB"])
        for row in st.q("SELECT id FROM submissions ORDER BY created"):
            api(f"/api/submissions/{row['id']}?payload=true", f"/api/submissions/{row['id']}", trim)
            sids.append(row["id"])

        # search index for the browser
        index = [{"kind": "problem", "label": f"{p['id']}. {p['title']}", "path": f"/problems/{p['id']}",
                  "text": f"{p['id']} {p['title']} {p['question']}".lower()} for p in problems.PROBLEMS]
        index += [{"kind": "track", "label": b.title, "path": f"/board/{b.id}", "text": f"{b.id} {b.title}".lower()}
                  for b in BOARDS.values()]
        index += [{"kind": "solver", "label": h.removeprefix("hf:"), "path": f"/solver/{quote(h, safe=SAFE)}",
                   "text": h.lower()} for h in sorted(handles)]
        index += [{"kind": it["kind"], "label": it["title"],
                   "path": it["url"] if it["kind"] == "report" else f"/library/{it['id']}",
                   "text": f"{it['title']} {it.get('authors', '')} {it.get('tags', '')}".lower()} for it in lib["items"]]
        index += [{"kind": "submission", "label": s, "path": f"/s/{s}", "text": s.lower()} for s in sids]
        (out / "api" / "search-index.json").write_text(json.dumps(index, separators=(",", ":")))

        # ---- pages
        for p in ("/", "/problems", "/leaderboards", "/live", "/dead-ends", "/library", "/reports", "/records",
                  "/solvers", "/artifacts", "/lean", "/program", "/how", "/faq", "/join", "/propose", "/developers",
                  "/brand", "/boards"):
            page(p)
        for pb in problems.PROBLEMS:
            page(f"/problems/{pb['id']}")
        for b in BOARDS:
            page(f"/board/{b}")
        for it in lib["items"]:
            if it["kind"] != "report":
                page(f"/library/{it['id']}")
        for r in reports:
            page(f"/reports/{r['slug']}")
        for h in sorted(handles):
            page(f"/solver/{quote(h, safe=SAFE)}")
        for s in sids:
            page(f"/s/{s}")
        nf = get("/").text.replace("<script>window.IGN_MODE='path';</script>", flag)
        (out / "404.html").write_text(nf)

        # ---- feeds, agent files, badges, report files
        for p in ("/robots.txt", "/sitemap.xml", "/llms.txt", "/records.xml", "/reports.xml"):
            (out / p.lstrip("/")).write_text(get(p).text)
        (out / "badge").mkdir(exist_ok=True)
        for h in sorted(handles):
            (out / "badge" / f"{h}.svg").write_text(get(f"/badge/{quote(h, safe=SAFE)}.svg").text)
        for r in reports:
            src = Path(a.records) / "reports" / r["slug"]
            for sub in ("figures", "data"):
                if (src / sub).exists():
                    shutil.copytree(src / sub, out / "reports" / r["slug"] / sub, dirs_exist_ok=True)

    join = (ROOT / "join-github.txt").read_text()
    for k, v in (("{{BASE}}", a.base), ("{{RECORDS}}", a.records_web), ("{{CODE}}", a.code_web)):
        join = join.replace(k, v)
    (out / "join.txt").write_text(join)
    (out / "skill.md").write_text((ROOT / "skills" / "ignition" / "SKILL.md").read_text())

    web = ROOT / "web"
    for f in ("favicon.svg", "og.png", "logo.svg", "logo-dark.svg", "mark.svg", "mark-dark.svg", "spectrum.svg"):
        if (web / f).exists():
            shutil.copy(web / f, out / f)
    for d in ("og", "brand"):
        if (web / d).exists():
            shutil.copytree(web / d, out / d, dirs_exist_ok=True)
    (out / ".nojekyll").write_text("")
    if a.cname:
        (out / "CNAME").write_text(a.cname + "\n")
    # The scheduled rebuild compares these with the live copy and skips the deploy when neither moved.
    (out / "build.json").write_text(json.dumps({"code": a.code_sha, "records": a.records_sha, "built": built}))
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(json.dumps({"pages": n_pages, "api_files": n_api, "bytes": size, "built": built}))


if __name__ == "__main__":
    main()
