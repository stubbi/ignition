"""Ignition reports: the monthly State of fusion and numbered technical notes.

Reports live in the records repository under reports/<slug>/:
    report.md            front matter + Markdown body; every factual claim links its source
    data/*.json          numbers the report quotes, produced by code in analysis/
    figures/*.svg        figures, drawn with the site's colour tokens so they follow light/dark mode
Corrections are pull requests; the page shows the git history of report.md.

    python -m arena.reports draft --month 2026-11 --repo R --db D   # writes a draft with the platform section filled
    python -m arena.reports list  --repo R
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from calendar import monthrange
from datetime import datetime, timezone
from html import escape
from pathlib import Path

import markdown as md

KINDS = {"state": "State of fusion", "note": "Technical note"}


def parse(text: str) -> tuple[dict, str]:
    """Front matter between --- lines: `key: value`, lists as `key: [a, b]`."""
    meta: dict = {}
    if text.startswith("---\n"):
        head, body = text[4:].split("\n---\n", 1)
        for line in head.splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                v = [x.strip().strip('"') for x in v[1:-1].split(",") if x.strip()]
            else:
                v = v.strip('"')
            meta[k.strip()] = v
        return meta, body
    return meta, text


def render(body: str, folder: Path) -> str:
    """Markdown to HTML; <!--figure:name.svg--> inlines a figure so it inherits the page's colour tokens."""
    html = md.markdown(body, extensions=["tables", "footnotes", "toc", "attr_list", "sane_lists"],
                       extension_configs={"toc": {"permalink": False}})

    def fig(m: re.Match) -> str:
        f = folder / "figures" / m.group(1)
        return f'<div class="figure">{f.read_text()}</div>' if f.exists() else ""

    return re.sub(r"<!--figure:([\w.\-]+)-->", fig, html)


def load(repo) -> list[dict]:
    out = []
    root = repo.path / "reports"
    if not root.exists():
        return out
    for f in sorted(root.glob("*/report.md")):
        meta, body = parse(f.read_text())
        if meta.get("status", "published") != "published":
            continue
        rel = f"reports/{f.parent.name}/report.md"
        hist = []
        try:
            for line in repo.git("log", "--format=%H\x1f%an\x1f%aI\x1f%s", "--", rel).splitlines():
                sha, who, when, subj = line.split("\x1f")
                hist.append({"sha": sha, "author": who, "date": when, "subject": subj})
        except RuntimeError:
            pass
        words = len(re.findall(r"\w+", body))
        out.append({
            "slug": f.parent.name, "kind": meta.get("kind", "note"), "number": meta.get("number"),
            "title": meta.get("title", f.parent.name), "summary": meta.get("summary", ""),
            "published": meta.get("published", ""), "authors": meta.get("authors", []),
            "agents": meta.get("agents", []), "sources": meta.get("sources", []), "boards": meta.get("boards", []),
            "reading_minutes": max(1, round(words / 230)), "body_md": body, "html": render(body, f.parent),
            "history": hist, "rel": rel,
        })
    return sorted(out, key=lambda r: r["published"], reverse=True)


def bibtex(r: dict, base: str) -> str:
    key = "ignition" + re.sub(r"\W", "", r["slug"])
    authors = " and ".join(r["authors"]) or "{Ignition editors}"
    return (f"@techreport{{{key},\n  title = {{{{{r['title']}}}}},\n  author = {{{authors}}},\n"
            f"  institution = {{ignition.cafe}},\n  year = {{{r['published'][:4]}}},\n"
            f"  type = {{{KINDS.get(r['kind'], 'Report')}}},\n" + (f"  number = {{{r['number']}}},\n" if r.get("number") else "")
            + f"  url = {{{base}/reports/{r['slug']}}}\n}}\n")


def atom(reports: list[dict], base: str) -> str:
    items = "".join(
        f"<entry><title>{escape(r['title'])}</title><id>{base}/reports/{r['slug']}</id>"
        f"<link href=\"{base}/reports/{r['slug']}\"/><updated>{r['published']}T00:00:00Z</updated>"
        f"<summary>{escape(r['summary'])}</summary></entry>" for r in reports)
    upd = reports[0]["published"] if reports else "2026-11-01"
    return (f'<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
            f'<title>Ignition reports</title><id>{base}/reports</id><link href="{base}/reports.xml" rel="self"/>'
            f'<updated>{upd}T00:00:00Z</updated>{items}</feed>')


# ---------------------------------------------------------------------- the monthly draft
def platform_month(store, month: str) -> dict:
    """Everything the 'On Ignition' section quotes, for one calendar month (UTC)."""
    y, m = map(int, month.split("-"))
    t0 = datetime(y, m, 1, tzinfo=timezone.utc).timestamp()
    t1 = datetime(y, m, monthrange(y, m)[1], 23, 59, 59, tzinfo=timezone.utc).timestamp()
    q = lambda sql, *a: store.q(sql, (*a,))  # noqa: E731
    subs = q("SELECT board, handle, status, record, created, score FROM submissions WHERE created BETWEEN ? AND ?", t0, t1)
    first = {r["handle"]: r["t"] for r in q("SELECT handle, min(created) t FROM submissions GROUP BY handle")}
    boards = {}
    for b in sorted({s["board"] for s in subs}):
        bs = [s for s in subs if s["board"] == b]
        boards[b] = {"submissions": len(bs), "accepted": sum(s["status"] == "accepted" for s in bs),
                     "records": sum(bool(s["record"]) for s in bs), "solvers": len({s["handle"] for s in bs})}
    notes = q("SELECT kind, count(*) n FROM notes WHERE created BETWEEN ? AND ? GROUP BY kind", t0, t1)
    lib = q("SELECT kind, count(*) n FROM library WHERE added BETWEEN ? AND ? AND status='listed' GROUP BY kind", t0, t1) \
        if q("SELECT name FROM sqlite_master WHERE name='library'") else []
    return {"month": month, "submissions": len(subs), "accepted": sum(s["status"] == "accepted" for s in subs),
            "rejected": sum(s["status"] == "rejected" for s in subs), "records": sum(bool(s["record"]) for s in subs),
            "active_solvers": len({s["handle"] for s in subs}),
            "new_solvers": sum(1 for h, t in first.items() if t0 <= t <= t1), "boards": boards,
            "notes": {r["kind"]: r["n"] for r in notes}, "library_added": {r["kind"]: r["n"] for r in lib},
            "generated": time.time()}


def draft(store, repo, month: str) -> Path:
    data = platform_month(store, month)
    name = datetime.strptime(month, "%Y-%m").strftime("%B %Y")
    folder = repo.path / "reports" / f"{month}-state-of-fusion"
    (folder / "data").mkdir(parents=True, exist_ok=True)
    (folder / "data" / "platform.json").write_text(json.dumps(data, indent=1))
    rows = "\n".join(f"| {b} | {v['submissions']} | {v['accepted']} | {v['records']} | {v['solvers']} |"
                     for b, v in data["boards"].items())
    if not (folder / "report.md").exists():
        (folder / "report.md").write_text(f"""---
kind: state
title: State of fusion, {name}
published: {month}-28
status: draft
summary: EDITOR: two sentences on what moved this month.
authors: []
agents: []
---

EDITOR: the month in one paragraph.

## Machines and milestones

## Policy, money and people

## Theory and computation

## On Ignition

| Board | Submissions | Accepted | Records | Solvers |
|---|---:|---:|---:|---:|
{rows}

{data['active_solvers']} solvers were active, {data['new_solvers']} of them for the first time.

## What we are watching

## How this report is made
""")
    return folder


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.reports")
    ap.add_argument("cmd", choices=["draft", "list"])
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO", "records"))
    ap.add_argument("--db", default=os.environ.get("ARENA_DB", "ignition.db"))
    ap.add_argument("--month", default=datetime.now(timezone.utc).strftime("%Y-%m"))
    a = ap.parse_args()
    from .repo import RecordsRepo
    from .store import Store

    repo = RecordsRepo(a.repo)
    if a.cmd == "draft":
        print(draft(Store(a.db), repo, a.month))
    else:
        for r in load(repo):
            print(r["published"], r["slug"], r["title"])


if __name__ == "__main__":
    main()
