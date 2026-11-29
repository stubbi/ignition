"""Library and reports on the web: JSON API, citation exports, feeds, figures, and server-rendered
page content (title, description, crawlable HTML, JSON-LD) for /library, /reports and /brand."""

from __future__ import annotations

import html
import json
import time
from pathlib import Path

from fastapi import Body, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response

from . import library as lib
from . import problems as prob
from . import reports as rep
from . import search

esc = html.escape
_cache: dict = {"t": 0.0, "reports": []}


def reports_cached(repo) -> list[dict]:
    if time.time() - _cache["t"] > 30:
        _cache["reports"] = rep.load(repo)
        _cache["t"] = time.time()
    return _cache["reports"]


def startup(store, repo) -> None:
    """The library lives in the records repo; seed it there once, then index from it."""
    lib.ensure(store)
    if not (repo.path / "library").exists():
        lib.seed(store, repo)
    lib.sync_repo(repo, store)
    for r in reports_cached(repo):  # reports are library items too, so search finds them
        lib._index(store, lib.normalise({
            "id": "r-" + r["slug"], "kind": "report", "title": r["title"], "published": r["published"],
            "source": "ignition.cafe", "url": f"/reports/{r['slug']}", "summary": r["summary"],
            "authors": "; ".join(r["authors"]), "tags": " ".join(r["boards"] + ["ignition", r["kind"]])}))


def _public(it: dict) -> dict:
    out = {k: v for k, v in it.items() if v not in (None, "")}
    if it.get("kind") != "report" and "title" in it:
        out["problems"] = lib.problems_for(it)
        out["tag_list"] = lib.tag_list(it)
    return out


def _clip(text: str, n: int = 300) -> str:
    """At most n characters, ending at a sentence if one ends in the second half, else at a word."""
    if len(text) <= n:
        return text
    cut = text[:n]
    end = max(cut.rfind(". "), cut.rfind("? "))
    return cut[:end + 1] if end > n // 2 else cut[:cut.rfind(" ")].rstrip(",;:") + "…"


def register(app, store, repo, base) -> None:
    @app.get("/api/problems")
    @app.get("/api/problems.json", include_in_schema=False)  # the same path as on the static site
    def api_problems():
        """The Ignition Problems: every problem with its formal statement, status and tracks."""
        return prob.all_public()

    @app.get("/api/problems/{pid}")
    def api_problem(pid: str):
        p = prob.by_id(pid.removesuffix(".json"))
        if not p:
            raise HTTPException(404, "unknown problem; see /api/problems")
        return {**p, **prob.checker_evidence(prob.by_id_raw(p["id"]), rerun_progress(store)),
                "reading": [_public(i) for i in lib.for_problem(store, p["id"], 12)]}

    @app.get("/api/problems/{pid}/versions/{key}")
    def api_problem_version(pid: str, key: str):
        """A superseded statement exactly as it was published, with the commit it came from and what replaced it."""
        v = prob.version_public(pid.upper(), key.removesuffix(".json"))
        if not v:
            raise HTTPException(404, f"unknown version; the versions of a problem are listed under 'versions' in "
                                     f"/api/problems/{pid.upper()}")
        return v

    @app.get("/api/library")
    def api_library(q: str = "", kind: str | None = None, tag: str | None = None, year: str | None = None,
                    sort: str = "relevance", limit: int = 30, offset: int = 0, problem: str | None = None,
                    status: str = "listed"):
        """Search papers, news, codes, datasets and reports. Ranked by bm25; facets for kind, year and tag.
        problem (e.g. P4) keeps entries that bear on that problem; status=indexed searches the entries not yet
        summarised, status=all both."""
        statuses = ("listed", "indexed") if status == "all" else (status,)
        if problem:
            pid = problem.strip().upper()
            rows = []
            for st in statuses:
                rows += lib.search(store, q, kind, tag, year, sort, 1000, 0, status=st)["items"]
            rows = [i for i in rows if pid in lib.problems_for(i)]
            r = {"total": len(rows), "items": rows[offset:offset + limit], "facets": {}}
        elif len(statuses) == 1:
            r = lib.search(store, q, kind, tag, year, sort, limit, offset, status=statuses[0])
        else:
            rows = [i for st in statuses for i in lib.search(store, q, kind, tag, year, sort, 1000, 0, status=st)["items"]]
            r = {"total": len(rows), "items": rows[offset:offset + limit], "facets": {}}
        r["items"] = [_public(i) for i in r["items"]]
        return r

    @app.get("/api/library/export.bib", response_class=PlainTextResponse)
    def api_library_bib(tag: str | None = None, kind: str | None = None):
        return "\n".join(lib.bibtex(i) for i in lib.search(store, "", kind, tag, limit=200)["items"])

    @app.get("/api/library/export.ris", response_class=PlainTextResponse)
    def api_library_ris(tag: str | None = None, kind: str | None = None):
        return "\n".join(lib.ris(i) for i in lib.search(store, "", kind, tag, limit=200)["items"])

    @app.get("/api/library/export.csl.json")
    def api_library_csl(tag: str | None = None, kind: str | None = None):
        return [lib.csl(i) for i in lib.search(store, "", kind, tag, limit=200)["items"]]

    @app.get("/api/library/new")
    def api_library_new(limit: int = 300):
        """Collected automatically and not yet summarised, newest first: arXiv, journals and news."""
        limit = max(1, min(limit, 500))
        rows = store.q("SELECT * FROM library WHERE status='indexed' ORDER BY COALESCE(published, '') DESC, added DESC "
                       "LIMIT ?", (limit,))
        n = store.q("SELECT COUNT(*) n FROM library WHERE status='indexed'")[0]["n"]
        return {"items": [_public(r) for r in rows], "total": n}

    @app.get("/api/library/{iid}")
    def api_library_item(iid: str):
        it = lib.item(store, iid)
        if not it:
            raise HTTPException(404, "unknown library item")
        idx = search.ensure(store, lambda: reports_cached(repo))
        near = [lib.item(store, h["id"].split(":", 1)[1]) for h in idx.related(f"library:{iid}", 6, prefix="library:")]
        near = [r for r in near if r and r["status"] == "listed"] or lib.related(store, iid)
        return {"item": _public(it), "related": [_public(r) for r in near],
                "bibtex": lib.bibtex(it), "ris": lib.ris(it), "csl": lib.csl(it),
                "file": f"library/{it['kind']}/{it['id']}.json" if it["kind"] != "report" else None}

    @app.post("/api/library/propose")
    def api_library_propose(body: dict = Body(...)):
        """Propose a paper, code, dataset or news item. It is committed to the records repository with
        status 'proposed' and listed after an editor reviews the summary."""
        handle = str(body.get("handle") or "").strip()
        if not handle:
            raise HTTPException(400, "handle (your GitHub login) is required")
        try:
            it = lib.add(store, {**{k: body.get(k) for k in ("kind", "title", "authors", "published", "source", "url",
                                                              "doi", "arxiv", "code_url", "data_url", "license",
                                                              "summary", "tags") if body.get(k)},
                                 "status": "proposed", "summary_by": handle}, added_by=handle, repo=repo)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"id": it["id"], "status": it["status"], "commit": it.get("commit_sha")}

    @app.get("/api/board/{bid}/reading")
    def api_board_reading(bid: str):
        items = lib.for_board(store, bid)
        pid = lib.PROBLEM_TAGS.get(bid)
        if pid:
            items += [i for i in lib.for_problem(store, pid, 12) if i["id"] not in {x["id"] for x in items}]
        return {"board": bid, "items": [_public(i) for i in items[:12]]}

    @app.get("/api/reports")
    def api_reports():
        return {"reports": [{k: v for k, v in r.items() if k not in ("html", "body_md")}
                            for r in reports_cached(repo)]}

    @app.get("/api/reports/{slug}")
    def api_report(slug: str, request: Request):
        r = next((x for x in reports_cached(repo) if x["slug"] == slug), None)
        if not r:
            raise HTTPException(404, "unknown report")
        return {**r, "bibtex": rep.bibtex(r, base(request)),
                "sources_items": [_public(i) for s in r["sources"] if (i := lib.item(store, s))]}

    @app.get("/reports/{slug}/figures/{name}", include_in_schema=False)
    def report_figure(slug: str, name: str):
        f = repo.path / "reports" / slug / "figures" / Path(name).name
        if not f.exists():
            raise HTTPException(404)
        return Response(f.read_bytes(), media_type="image/svg+xml")

    @app.get("/reports/{slug}/data/{name}", include_in_schema=False)
    def report_data(slug: str, name: str):
        f = repo.path / "reports" / slug / "data" / Path(name).name
        if not f.exists():
            raise HTTPException(404)
        return Response(f.read_bytes(), media_type="application/json")

    @app.get("/reports.xml", include_in_schema=False)
    def reports_feed(request: Request):
        return Response(rep.atom(reports_cached(repo), base(request)), media_type="application/atom+xml")

    @app.get("/api/brand")
    def api_brand():
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        import brand_check  # noqa: PLC0415

        r = brand_check.report()
        return {"spectrum": brand_check.SPECTRUM, "neutral": brand_check.NEUTRAL, "plasma": brand_check.PLASMA,
                "contrast": r["contrast"], "cvd": r["cvd"], "failures": r["failures"]}


def rerun_progress(store) -> dict[str, dict]:
    """Per track, the imported boundaries and how many the pinned checker has re-run and matched."""
    out: dict[str, dict] = {}
    for r in store.q("SELECT board, rerun FROM submissions WHERE source='hf' AND rerun IS NOT NULL"):
        s = json.loads(r["rerun"]) if r["rerun"] else None
        if not s or not s.get("total"):
            continue
        t = out.setdefault(r["board"], {"boundaries": 0, "done": 0, "match": 0})
        t["boundaries"] += s["total"]
        t["done"] += s.get("done", 0)
        t["match"] += s.get("match", 0)
    return out


def crumbs(b: str, trail: list[tuple[str, str]]) -> dict:
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": b + u} for i, (n, u) in enumerate(trail)]}


def meta(path: str, b: str, store, repo, site: str):
    """(title, description, ssr_html, json_ld) for library, report and brand pages, else None."""
    parts = [p for p in path.strip("/").split("/") if p]
    if not parts:
        return None
    if parts[0] == "problems" and len(parts) == 1:
        allp = prob.all_public()
        rows = "".join(f"<li><a href='/problems/{p['id']}'>{p['id']}. {esc(p['title'])}</a>: {esc(p['question'])} "
                       f"{esc(p['kind_label'])}. Status: {esc(p['status_label'])}."
                       + (f" Missing: {esc(p['missing'])}." if p["missing"] else "") + "</li>" for p in allp["problems"])
        stages = "".join(f"<dt id='stage-{st['id']}'>{esc(st['label'])}</dt><dd>{esc(st['text'])}</dd>"
                         for st in allp["stages"])
        terms = "".join(f"<dt id='kind-{k['id']}'>{esc(k['label'])}</dt><dd>{esc(k['text'])}</dd>" for k in allp["kinds"])
        terms += "".join(f"<dt id='term-{t['id']}'>{esc(t['id'].capitalize())}</dt><dd>{esc(t['text'])}</dd>"
                         for t in allp["terms"])
        desc = ("The Ignition Problems: twelve computational problems between today's experiments and a fusion power "
                "plant, each with an exact statement, a checker and a rule for what counts.")
        return (f"The Ignition Problems · {site}", desc,
                f"<h1>The Ignition Problems</h1><p>{esc(desc)}</p><ol>{rows}</ol><h2>Status</h2>"
                f"<p>{esc(allp['opening_rule'])}</p><dl>{stages}</dl><h2>Terms</h2><dl>{terms}</dl>"
                f"<h2>The collection</h2><p>{esc(allp['scope'])}</p>",
                [{"@context": "https://schema.org", "@type": "ItemList", "name": "The Ignition Problems",
                  "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": p["title"],
                                       "url": f"{b}/problems/{p['id']}"} for i, p in enumerate(allp["problems"])]}])
    if parts[0] == "problems" and len(parts) == 3:
        v = prob.version_public(parts[1].upper(), parts[2])
        if not v:
            return None
        if v["current"]:
            return meta(v["canonical"], b, store, repo, site)
        pid = v["problem"]
        later = v["superseded_by"]
        short = v["label"].removeprefix("Version ").split(",")[0]
        head = (f"<p><strong>This is a superseded text.</strong> {esc(v['label'])}, at commit "
                f"<code>{esc(v['commit'])}</code>. " + (f"It was replaced by {esc(later['label'].lower())}. " if later else
                                                       "The statement is now a draft again. ")
                + f"<a href='/problems/{pid}'>Read the current page of {pid}</a>.</p>"
                + (f"<p>{esc(v['note'])}</p>" if v["note"] else ""))
        lst = "".join(f"<li><a href='{x['url']}'>{esc(x['label'])}</a></li>" for x in v["versions"])
        amend = "".join(f"<li>{esc(m['label'])}. {esc(m['text'])}</li>" for m in v["amendments"])
        ssr = (f"<h1>{pid}. {esc(v['title'])}, {esc(short)}</h1>{head}"
               f"<p>{esc(v['question'])}</p><h2>Statement</h2>{v['statement']}<h2>What counts</h2>{v['resolution']}"
               f"<h2>How answers were to be checked</h2>{v['checker']}"
               + (f"<h2>Change notes at the time</h2><ul>{amend}</ul>" if amend else "")
               + f"<h2>All versions of {pid}</h2><ul>{lst}</ul>")
        return (f"{pid} {short} (superseded). {v['title']} · The Ignition Problems",
                _clip(f"{pid}, {v['label']}: a superseded text of the statement, kept as it was published."), ssr, [])
    if parts[0] == "problems" and len(parts) == 2:
        p = prob.by_id(parts[1])
        if not p:
            return None
        if store is not None:
            p.update(prob.checker_evidence(prob.by_id_raw(p["id"]), rerun_progress(store)))
        desc = _clip(f"{p['id']}. {p['title']}: {p['question']} {p['why']}")
        status = f"<h2>Status: <a href='/problems#stage-{p['status']}'>{esc(p['status_label'])}</a></h2>"
        if p["evidence"]:
            links = "".join(f"<li><a href='{esc(u)}'>{esc(t)}</a></li>" for t, u in p["evidence_links"])
            status += f"<h3>What the checker has shown</h3><p>{esc(p['evidence'])}</p><ul>{links}</ul>"
        if p["missing"]:
            status += (f"<h3>Why it does not accept submissions yet</h3><p>Missing: {esc(p['missing'])}."
                       + (" <a href='#not-fixed'>What the draft does not fix</a>" if p["status"] == "draft" else "")
                       + "</p>")
        for k, t in (("to_open", "What it takes"), ("you_can", "What you can do now")):
            if p[k]:
                status += f"<h3>{t}</h3><p>{esc(p[k])}</p>"
        subs = "".join(f"<li><a href='{t['url']}'>Track {esc(t['label'])}: {esc(t['name'])}</a></li>" if t["url"] else
                       f"<li>Track {esc(t['label'])}: {esc(t['name'])} ({esc(prob.STAGE_LABEL[t['status']].lower())})</li>"
                       for t in p["tracks"] if t["label"])
        subs += "".join(f"<li>Part ({x['id']}), {esc(x['title'])}: {esc(x['question'])}</li>" for x in p["parts"])
        allp = prob.all_public()["problems"]
        here = " aria-current='page'"
        rail = "".join(f"<li><a href='/problems/{q['id']}'{here if q['id'] == p['id'] else ''}>{q['id']}</a></li>"
                       for q in allp)
        amend = "".join(f"<li>{esc(m['label'])}. {esc(m['text'])}</li>" for m in p["amendments"])
        refs = "".join(f"<li><a href='{esc(u)}' rel='noopener'>{esc(t)}</a></li>" for t, u in p["refs"])
        versions = "".join(f"<li>{esc(x['label'])} (current). Permalink: <a href='{x['permalink']}'>{x['permalink']}</a>"
                           f"</li>" if x["current"] else
                           f"<li><a href='{x['url']}'>{esc(x['label'])}</a></li>" for x in p["versions"])
        near = "".join(f"<a href='/problems/{q}' rel='{r}'>{lab}: {q}</a> " for q, r, lab in
                       ((p["prev"], "prev", "Previous"), (p["next"], "next", "Next")) if q)
        ssr = (f"<nav aria-label='All problems'><ol>{rail}</ol></nav>"
               f"<h1>{p['id']}. {esc(p['title'])}</h1><p>{esc(p['question'])}</p>"
               f"<p><a href='/problems#kind-{p['kind']}'>{esc(p['kind_label'])}</a>. {esc(p['area_title'])}. "
               f"{esc(p['statement_label'])}.</p>"
               f"<h2>Why it matters</h2><p>{esc(p['why'])}</p>"
               f"<h2>Statement</h2>{p['statement']}<h2>What counts</h2>{p['resolution']}"
               f"<h2>How answers are checked</h2>{p['checker']}"
               f"{status}"
               + (f"<h2>{'Tracks' if p['tracks'] else 'Parts'}</h2><ul>{subs}</ul>" if subs else "")
               + "".join(f"<h2 id=\"draft-{esc(d['label'].lower())}\">Draft track {esc(d['label'])}: {esc(d['name'])}</h2><p>Draft of "
                         f"{esc(d['draft'])}, not part of version {esc(p['version'])}.</p>{d['text']}" for d in p["draft_tracks"])
               + (f"<h2>Change notes</h2><details><summary>Show the change notes</summary><ul>{amend}</ul></details>"
                  if amend else "")
               + ("<h2>Versions</h2>" + (f"<p>Version {esc(p['withdrawn']['version'])} was withdrawn on "
                                          f"{esc(p['withdrawn']['date'])}. {esc(p['withdrawn']['text'])}</p>"
                                          if p["withdrawn"] else "") + f"<ul>{versions}</ul>"
                  if p["versions"] or p["withdrawn"] else "")
               + (f"<h2>References</h2><ul>{refs}</ul>" if refs else "")
               + (f"<nav aria-label='Previous and next problem'>{near}</nav>" if near else ""))
        return (f"{p['id']}. {p['title']} · The Ignition Problems", desc, ssr,
                [{"@context": "https://schema.org", "@type": "DefinedTerm", "name": p["title"], "termCode": p["id"],
                  "description": p["question"], "url": f"{b}/problems/{p['id']}",
                  "inDefinedTermSet": {"@type": "DefinedTermSet", "name": "The Ignition Problems", "url": f"{b}/problems"}}])
    if parts[0] == "leaderboards":
        desc = "Every live track of the Ignition Problems: records, solvers and the full leaderboards."
        return (f"Leaderboards · {site}", desc, f"<h1>Leaderboards</h1><p>{esc(desc)}</p>", [])
    if parts[0] == "library" and len(parts) == 1:
        res = lib.search(store, "", limit=60)
        rows = "".join(f"<li><a href='/library/{esc(i['id'])}'>{esc(i['title'])}</a> ({esc(lib.KIND_LABEL[i['kind']])}, "
                       f"{esc(i['published'] or '')}). {esc(i['summary'] or '')}</li>" for i in res["items"])
        desc = (f"The fusion research library on {site}: {res['total']} papers, codes, datasets, news items and "
                f"reports, each tagged to the boards it bears on. Search, filter, and export BibTeX, RIS or CSL.")
        return (f"Library · {site}", desc, f"<h1>Library</h1><p>{esc(desc)}</p><ul>{rows}</ul>",
                [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{site} library",
                  "url": f"{b}/library", "description": desc}])
    if parts[0] == "library" and len(parts) > 1:
        it = lib.item(store, parts[1])
        if not it:
            return None
        typ = {"paper": "ScholarlyArticle", "news": "NewsArticle", "code": "SoftwareSourceCode",
               "dataset": "Dataset", "report": "Report"}[it["kind"]]
        work = {"@type": typ, "name": it["title"], "url": it["url"] if it["url"].startswith("http") else b + it["url"],
                "datePublished": it["published"] or None, "publisher": it.get("source") or None,
                "author": [{"@type": "Person", "name": a} for a in lib._authors(it)] or None,
                "sameAs": f"https://doi.org/{it['doi']}" if it.get("doi") else None}
        # The page summarises someone else's work: it is a page about the work, not the work itself.
        ld = {"@context": "https://schema.org", "@type": "WebPage", "name": f"{it['title']} · {site} library",
              "url": f"{b}/library/{it['id']}", "description": it["summary"] or None,
              "about": {k: v for k, v in work.items() if v},
              "breadcrumb": crumbs(b, [("Library", "/library"), (it["title"][:80], f"/library/{it['id']}")])}
        desc = (it["summary"] or it["title"])[:300]
        ssr = (f"<h1>{esc(it['title'])}</h1><p>{esc(it.get('authors') or '')}</p><p>{esc(it.get('source') or '')}, "
               f"{esc(it.get('published') or '')}</p><p>{esc(it.get('summary') or '')}</p>"
               f"<p><a href='{esc(it['url'])}'>Read at the source</a></p>")
        return (f"{it['title']} · {site} library", desc, ssr, [{k: v for k, v in ld.items() if v}])
    if parts[0] == "reports" and len(parts) == 1:
        rs = reports_cached(repo)
        rows = "".join(f"<li><a href='/reports/{esc(r['slug'])}'>{esc(r['title'])}</a> ({esc(r['published'])}). "
                       f"{esc(r['summary'])}</li>" for r in rs)
        desc = (f"{site} reports: the monthly State of fusion and numbered technical notes built from verified "
                f"platform data. Every claim links its source; corrections are pull requests.")
        return (f"Reports · {site}", desc, f"<h1>Reports</h1><p>{esc(desc)}</p><ul>{rows}</ul>", [])
    if parts[0] == "reports" and len(parts) > 1:
        r = next((x for x in reports_cached(repo) if x["slug"] == parts[1]), None)
        if not r:
            return None
        import re as _re

        cited = list(dict.fromkeys(_re.findall(r"^\[\^[^\]]+\]:.*?(https?://\S+)", r["body_md"], _re.M)))
        ld = {"@context": "https://schema.org", "@type": ["ScholarlyArticle", "Report"], "name": r["title"],
              "headline": r["title"][:110], "datePublished": r["published"],
              "dateModified": r["history"][0]["date"][:10] if r.get("history") else r["published"],
              "url": f"{b}/reports/{r['slug']}", "description": r["summary"],
              "publisher": {"@type": "Organization", "name": site, "url": b + "/"},
              "author": [{"@type": "Organization", "name": a} for a in r["authors"]] or None,
              "creditText": ("Written with the help of " + ", ".join(r["agents"])) if r.get("agents") else None,
              "isPartOf": {"@type": "Periodical", "name": "State of fusion" if r["kind"] == "state"
                           else f"{site} technical notes"},
              "citation": cited or None, "wordCount": len(_re.findall(r"\w+", r["body_md"])),
              "isAccessibleForFree": True, "license": "https://creativecommons.org/licenses/by/4.0/",
              "breadcrumb": crumbs(b, [("Reports", "/reports"), (r["title"], f"/reports/{r['slug']}")])}
        return (f"{r['title']} · {site}", r["summary"], f"<article><h1>{esc(r['title'])}</h1>{r['html']}</article>",
                [{k: v for k, v in ld.items() if v}])
    if parts[0] == "brand":
        desc = (f"The {site} brand: a cup whose latte art is a stellarator's flux surfaces, and a palette taken "
                "from the emission lines of a D-T plasma and its helium ash. Logos, colours, rules and checks.")
        return (f"Brand · {site}", desc, f"<h1>Brand</h1><p>{esc(desc)}</p>", [])
    return None
