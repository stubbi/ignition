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
import atexit
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, unquote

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
    ap.add_argument("--records-raw", default="", help="where the payload and notebook download links point; default: the records repo's raw URL")
    ap.add_argument("--code-sha", default="")
    ap.add_argument("--board-cards", action="store_true",
                    help="render each track's share card from the records being built (needs google-chrome); "
                         "without it, or if rendering fails, the cards committed under web/og are published")
    ap.add_argument("--records-sha", default="")
    ap.add_argument("--ledger", type=Path)
    ap.add_argument("--research-sha", default="")
    a = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix="ignition-build-")
    atexit.register(shutil.rmtree, tmp, True)  # the index is about 200 MB per build
    os.environ.update(ARENA_DB=f"{tmp}/index.db", ARENA_REPO=str(Path(a.records).resolve()), ARENA_NO_WORKERS="1",
                      ARENA_PUBLIC_URL=a.base, ARENA_REPO_WEB=a.records_web, ARENA_VIEW="public", ARENA_STATIC="1",
                      ARENA_CODE_WEB=a.code_web)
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
    raw = a.records_raw or a.records_web.replace("https://github.com/", "https://raw.githubusercontent.com/") + "/main/"
    flag = (f"<script>window.IGN_STATIC=true;window.IGN_BUILT={built};"
            f"window.IGN_REPO_WEB={json.dumps(a.records_web)};</script>")
    n_pages = n_api = 0

    with TestClient(app) as c:
        def get(path: str):
            r = c.get(path)
            if r.status_code != 200:
                raise SystemExit(f"{path} answered {r.status_code}: {r.text[:300]}")
            return r

        # GitHub Pages decodes the request path before it looks for a file, so files carry decoded names.
        def page(path: str) -> None:
            nonlocal n_pages
            html = get(path).text.replace("<script>window.IGN_MODE='path';</script>", flag)
            f = out / unquote(path).lstrip("/") / "index.html" if path != "/" else out / "index.html"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(html)
            n_pages += 1

        def api(path: str, file_path: str | None = None, transform=None) -> dict:
            nonlocal n_api
            data = get(path).json()
            if transform:
                data = transform(data)
            f = out / (unquote(file_path or path.split("?")[0]).lstrip("/") + ".json")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(data, separators=(",", ":")))
            n_api += 1
            return data

        # ---- API
        for p in ("/api/stats", "/api/catalog", "/api/boards", "/api/solvers", "/api/activity", "/api/dead-ends",
                  "/api/commits", "/api/formats", "/api/artifacts", "/api/problems", "/api/reports", "/api/brand",
                  "/api/rerun", "/api/aliases"):
            api(p)
        api("/api/identities", transform=lambda d: local_identities(d, c, out))
        lib = api("/api/library?limit=10000", "/api/library")
        new = api("/api/library/new?limit=10000", "/api/library/new")
        for it in lib["items"] + new["items"]:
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
            for x in ("notes", "reading", "progress") + (("front", "gaps", "front-history") if BOARDS[b].multi else ()):
                api(f"/api/board/{b}/{x}")
            api(f"/api/board/{b}/frontier?k=5", f"/api/board/{b}/frontier")

        # Large sets are trimmed here; the full payload is the record's submission.json in the records repository.
        def static_sub(v: dict) -> dict:
            if isinstance(v.get("payload"), list) and len(v["payload"]) > 6:
                v["payload_total"] = len(v["payload"])
                v["payload"] = v["payload"][:6]
            repo = v.get("repo") or {}
            f = next((x["path"] for x in repo.get("files", []) if x["name"] == "submission.json"), None)
            if f:
                v["payload_url"] = raw + f
            if repo.get("notebook"):
                repo["notebook"] = raw + repo["notebook"].removeprefix("/files/")
            return v

        from arena.store import Store

        # The public view: imported entries, and desk entries their owners published.
        st = Store(os.environ["ARENA_DB"])
        for row in st.q("SELECT id, handle FROM submissions WHERE source != 'arena' OR visibility = 'public' "
                        "ORDER BY created"):
            v = api(f"/api/submissions/{row['id']}?payload=true", f"/api/submissions/{row['id']}", static_sub)
            sids.append(row["id"])
            # The files the page reads (the trace and the code) are served from this site, not from GitHub.
            # They are a stranger's files on our origin, so each is published as <name>.txt: GitHub Pages then
            # answers text/plain, and a browser shows index.html or logo.svg as text instead of running it.
            for f in (v.get("repo") or {}).get("files", []):
                if f["name"] == "trace.tsv" or f["name"].startswith("code/"):
                    dst = out / "files" / (f["path"] + ".txt")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(Path(a.records) / f["path"], dst)
            handles.add(row["handle"])
        for h in sorted(handles):
            api(f"/api/solver/{quote(h, safe=SAFE)}")
        known = set(sids)
        for sid in sids:
            v = json.loads((out / "api" / "submissions" / f"{sid}.json").read_text())
            stray = [x for x in (v.get("children") or []) + [v.get("parent")] if x and x not in known]
            if stray:
                raise SystemExit(f"{sid} links to submissions this site does not publish: {stray}")

        # Search: the full index (documents and vectors) for agents, a compact one for the browser.
        from arena import content as _content
        from arena import search as _search

        from arena.server import repo as _repo

        idx = _search.rebuild(st, _content.reports_cached(_repo))
        meta = idx.export(out / "api")
        index = [{"kind": d["kind"], "label": d["label"], "path": d["path"], "keys": d.get("keys") or [],
                  "text": (d["label"] + " " + d["text"][:400]).lower()} for d in idx.docs]
        (out / "api" / "search-index.json").write_text(json.dumps(index, separators=(",", ":")))
        print(json.dumps({"search_docs": len(idx.docs), "semantic": meta["model"]}))

        # ---- pages
        for p in ("/", "/problems", "/leaderboards", "/live", "/dead-ends", "/library", "/reports", "/records",
                  "/solvers", "/artifacts", "/lean", "/program", "/how", "/faq", "/join", "/propose", "/developers",
                  "/brand", "/boards", "/rerun", "/about"):
            page(p)
        for pb in problems.PROBLEMS:
            page(f"/problems/{pb['id']}")
        for b in BOARDS:
            page(f"/board/{b}")
        for it in lib["items"] + new["items"]:
            if it["kind"] != "report":
                page(f"/library/{it['id']}")
        for r in reports:
            page(f"/reports/{r['slug']}")
        for h in sorted(handles):
            page(f"/solver/{quote(h, safe=SAFE)}")
        for s in sids:
            page(f"/s/{s}")
        nf = get("/").text.replace("<script>window.IGN_MODE='path';</script>", flag)
        (out / "404.html").write_text(not_found_page(nf))

        # ---- feeds, agent files, badges, report files
        for p in ("/robots.txt", "/sitemap.xml", "/llms.txt", "/records.xml", "/reports.xml",
                  "/api/library/export.bib", "/api/library/export.ris", "/api/library/export.csl.json"):
            (out / p.lstrip("/")).write_text(get(p).text)
        for p in ("/security.txt", "/.well-known/security.txt"):  # only once a working contact is configured
            r = c.get(p)
            if r.status_code == 200:
                (out / p.lstrip("/")).parent.mkdir(parents=True, exist_ok=True)
                (out / p.lstrip("/")).write_text(r.text)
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
    for f in ("favicon.svg", "favicon.ico", "apple-touch-icon.png", "site.webmanifest", "og.png", "logo.svg",
              "logo-dark.svg", "mark.svg", "mark-dark.svg", "spectrum.svg"):
        if (web / f).exists():
            shutil.copy(web / f, out / f)
    for d in ("og", "brand", "fonts"):
        if (web / d).exists():
            shutil.copytree(web / d, out / d, dirs_exist_ok=True)
    from lab.publish import install
    if install(out, a.code_sha, a.records_sha, a.ledger, a.research_sha):
        n_api += 3 + len(list((out/'api/discovery').glob('*.json')))
    if a.board_cards:
        board_cards(out)
    (out / ".nojekyll").write_text("")
    if a.cname:
        (out / "CNAME").write_text(a.cname + "\n")
    loads = third_party_content(out, a.base)
    if loads:
        raise SystemExit("pages load content from other sites:\n" + "\n".join("  " + x for x in loads[:40]))
    missing = broken_links(out, a.base)
    if missing:
        raise SystemExit("links with no file behind them:\n" + "\n".join(f"  {p}  (from {src})" for p, src in missing))
    # The scheduled rebuild compares these with the live copy and skips the deploy when neither moved.
    (out / "build.json").write_text(json.dumps({"code": a.code_sha, "records": a.records_sha, "research": a.research_sha, "built": built}))
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(json.dumps({"pages": n_pages, "api_files": n_api, "bytes": size, "built": built}))


def current_login(gid: int) -> str | None:
    """The login GitHub account <gid> has now. Logins change hands, ids do not, so profile links use this."""
    import httpx

    api = os.environ.get("ARENA_GITHUB_API", "https://api.github.com").rstrip("/")
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    try:
        r = httpx.get(f"{api}/user/{gid}", timeout=10,
                      headers={"accept": "application/vnd.github+json", **({"authorization": f"Bearer {tok}"} if tok else {})})
        login = r.json().get("login") if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    return login if isinstance(login, str) and re.fullmatch(r"[A-Za-z0-9-]{1,39}", login) else None


def local_identities(d: dict, client, out: Path) -> dict:
    """Write each proved photo into the site (the app fetched it once from GitHub) and resolve each account's
    current login. A photo that cannot be fetched is left out and the page shows initials; a login that
    cannot be resolved leaves the page linking to the pull request instead of the account."""
    (out / "avatars").mkdir(exist_ok=True)
    for v in d.get("github", {}).values():
        r, v["avatar"] = client.get(f"/avatars/{v['id']}.png"), None
        ext = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}.get(
            r.headers.get("content-type", "").split(";")[0])
        if r.status_code == 200 and ext:
            (out / "avatars" / f"{v['id']}.{ext}").write_bytes(r.content)
            v["avatar"] = f"/avatars/{v['id']}.{ext}"
        v["login_now"] = current_login(v["id"])
    return d


HOST = r"""(?:(?:https?|wss?):)?//([^/"'`)\s,]+)"""
CONTENT = re.compile(r"""(?:\bsrc\s*=\s*["']?|\.src\s*=\s*[`"']|setAttribute\(\s*["'](?:src|href)["']\s*,\s*[`"']|url\(\s*["']?"""
                     r"""|@import\s+["']|\b(?:fetch|import|Worker|EventSource|WebSocket|sendBeacon|open)\(\s*(?:["'][A-Z]+["']\s*,\s*)?[`"'])"""
                     + HOST, re.I)
LINKREL = re.compile(r"""<link\b[^>]*\brel=["']?(?:stylesheet|icon|preload|modulepreload|manifest|preconnect|dns-prefetch|"""
                     r"""prefetch|prerender)[^>]*>""", re.I)
SRCSET = re.compile(r"""\bsrcset\s*=\s*["']([^"']*)["']""", re.I)


def not_found_page(home: str) -> str:
    """404.html is the app's shell, so an address the build does not know still reaches the router. It must not
    present itself as the home page: its own title, no canonical address, no structured data, and noindex."""
    t = re.sub(r"<title>.*?</title>", "<title>Not found · Ignition</title>", home, count=1, flags=re.S)
    t = re.sub(r'<link rel="canonical"[^>]*>', '<meta name="robots" content="noindex">', t, count=1)
    t = re.sub(r'<meta property="og:url"[^>]*>', "", t, count=1)
    t = re.sub(r'<script type="application/ld\+json">.*?</script>\n?', "", t, flags=re.S)
    return re.sub(r'(<main id="app"[^>]*>).*?(</main>)',
                  r'\1<h1 class="page">This page does not exist</h1><p class="sub">Try the '
                  r'<a href="/problems">problems</a> or the <a href="/">home page</a>.</p>\2', t, count=1, flags=re.S)


def board_cards(out: Path) -> int:
    """Render each track's share card from the records just built, so a card never names an old record. Best
    effort: if the renderer is missing or fails, the cards committed under web/og stay, and the build goes on."""
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import make_brand

        n = 0
        for b in json.loads((out / "api" / "boards.json").read_text()):
            lb = json.loads((out / "api" / "board" / b["id"] / "leaderboard.json").read_text())
            tmp = out / "og" / f".{b['id']}.png"
            make_brand._shot(make_brand.board_card(b, lb), tmp)
            if tmp.stat().st_size < 10_000:
                raise RuntimeError(f"card for {b['id']} came out empty")
            tmp.replace(out / "og" / f"{b['id']}.png")
            n += 1
        return n
    except Exception as e:  # noqa: BLE001  a share card must never stop a build
        for stray in (out / "og").glob(".*.png"):
            stray.unlink()
        print(f"board cards: kept the committed ones ({e})", file=sys.stderr)
        return 0


def submitted(out: Path, f: Path) -> bool:
    """Whether a file under the output is a copy of a submitter's file. The checks below are about the pages this
    code renders; a submitted file must never be able to fail the build for everyone."""
    return f.relative_to(out).parts[:1] == ("files",)


def third_party_content(out: Path, base: str) -> list[str]:
    """Pages may link anywhere, but everything a page loads by itself comes from this site. A static check;
    tests/test_web_identity.py also reads the requests Chrome makes."""
    own = base.split("//", 1)[-1].split("/", 1)[0]
    bad = set()

    def other(host: str | None) -> bool:
        return bool(host) and host != own

    for f in [*out.rglob("*.html"), *out.rglob("*.css"), *out.rglob("*.svg")]:
        if submitted(out, f):
            continue
        t = f.read_text(errors="replace")
        hits = [m.group(0) for m in CONTENT.finditer(t) if other(m.group(1))]
        hits += [m.group(0) for m in LINKREL.finditer(t)
                 if other((re.search(r"""href=["']?""" + HOST, m.group(0)) or [None, None])[1])]
        hits += [m.group(0) for m in SRCSET.finditer(t) if any(other(h) for h in re.findall(HOST, m.group(1)))]
        bad.update(f"{f.relative_to(out)}: {h[:80]}" for h in hits)
    ids = out / "api" / "identities.json"
    if ids.exists():
        for v in json.loads(ids.read_text()).get("github", {}).values():
            if v.get("avatar") and not str(v["avatar"]).startswith("/"):
                bad.add(f"api/identities.json: photo {v['avatar']}")
    return sorted(bad)


def broken_links(out: Path, base: str) -> list[tuple[str, str]]:
    """Every same-site link in the rendered pages and the sitemap, resolved the way GitHub Pages resolves it."""

    def served(path: str) -> bool:
        p = unquote(path.split("#")[0].split("?")[0]).lstrip("/")
        f = out / p
        return f.is_file() or (f / "index.html").is_file() or (out / (p + ".html")).is_file()

    found: dict[str, str] = {}
    for html in out.rglob("*.html"):
        if submitted(out, html):
            continue
        markup = re.sub(r"<script\b.*?</script>", "", html.read_text(), flags=re.S)
        for m in re.finditer(r'(?:href|src)="(/[^"/][^"]*|/)"', markup):
            found.setdefault(m.group(1).replace("&amp;", "&"), str(html.relative_to(out)))
    for m in re.finditer(r"<loc>([^<]+)</loc>", (out / "sitemap.xml").read_text()):
        if m.group(1).startswith(base):
            found.setdefault(m.group(1)[len(base):] or "/", "sitemap.xml")
    return sorted((p, src) for p, src in found.items() if not served(p))


if __name__ == "__main__":
    main()
