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
            "published": meta.get("published", ""), "updated": str(meta.get("updated") or "") or None,
            "period": meta.get("period"), "authors": meta.get("authors", []),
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
    """Everything the 'On Ignition' section quotes, for one calendar month (UTC), from the records only."""
    from .report_figures import month_data

    return month_data(store, month)


TEMPLATE = """---
kind: state
title: State of fusion, {name}
period: {first} to {last}
published: {last}
status: draft
summary: Two sentences on the most important change of the month, in plain words.
authors: [Ignition editors]
agents: []
boards: [{boards}]
snapshot: {snapshot}
---

<!-- The standard for this report is in reports/README.md. Every statement about the world cites a primary
source as a numbered footnote; every number about Ignition comes from data/platform.json, which
`python -m arena.reports build` regenerates from the records. Replace each instruction below. -->

## Key findings

1. The most important development of the month, with its number and its source.[^1]

<!--figure:progress.svg-->

*Figure 1. The record of each live track over time. The shaded band is {name}; larger dots are records set
in that month. Regenerated from the records with `python -m arena.reports build`.*

## Machines and experiments

## Policy and funding

## Science and computation

## On Ignition

| Track | Submissions | Accepted | Records | Record at month end | Held by |
|---|---:|---:|---:|---:|---|
{rows}

{active} solvers were active, {new} of them for the first time.

## Last month's watch list, checked

## What we are watching

Each item says what would settle it and by when, so the next issue can mark it.

## Methods and data

Sources were collected from {first} to {last}. Numbers about Ignition are computed from the records
repository at commit `{snapshot}` in its public view (imported entries and published desk entries) and are in
`data/platform.json`. The figure and the data regenerate with `python -m arena.reports build --repo <records>`.

## Corrections

None yet. Corrections are made by pull request; each one is listed here with its date, and the full history is
in the repository.

[^1]: Author or organisation, "Title", publisher, date. URL
"""


def draft(store, repo, month: str) -> Path:
    from .report_figures import progress_svg

    data = platform_month(store, month)
    y, m = map(int, month.split("-"))
    name = datetime(y, m, 1).strftime("%B %Y")
    folder = repo.path / "reports" / f"{month}-state-of-fusion"
    (folder / "data").mkdir(parents=True, exist_ok=True)
    (folder / "figures").mkdir(parents=True, exist_ok=True)
    (folder / "data" / "platform.json").write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    (folder / "figures" / "progress.svg").write_text(progress_svg(store, month))
    rows = "\n".join(f"| {b} | {v['submissions']} | {v['accepted']} | {v['records']} | "
                     f"{'' if v['record_at_end'] is None else v['record_at_end']} | {v['record_holder_at_end'] or ''} |"
                     for b, v in data["boards"].items())
    if not (folder / "report.md").exists():
        snap = repo.git("rev-parse", "--short=12", "HEAD").strip()
        (folder / "report.md").write_text(TEMPLATE.format(
            name=name, first=f"{month}-01", last=f"{month}-{monthrange(y, m)[1]:02d}", rows=rows,
            active=data["active_solvers"], new=data["new_solvers"], snapshot=snap,
            boards=", ".join(data["boards"])))
    return folder


def _outputs(store, repo, folder: Path, meta: dict) -> dict[str, str]:
    """The files of one report that are computed from the records, by path relative to the report folder."""
    from .report_figures import progress_svg

    if meta.get("kind") == "state":
        month = str(meta.get("period") or folder.name)[:7]
        return {"data/platform.json": json.dumps(platform_month(store, month), indent=1, sort_keys=True) + "\n",
                "figures/progress.svg": progress_svg(store, month)}
    if folder.name == "note-001-own-hypervolume":
        import subprocess
        import sys
        import tempfile

        root = Path(__file__).resolve().parent.parent
        tmp = Path(tempfile.mkdtemp())
        subprocess.run([sys.executable, str(root / "analysis" / "note_001_s3_credit.py"), "--repo", str(repo.path),
                        "--out", str(tmp / "note_001.json")], check=True, capture_output=True)
        subprocess.run([sys.executable, str(root / "analysis" / "note_001_figures.py"), str(tmp / "note_001.json"),
                        str(tmp / "figures")], check=True, capture_output=True)
        out = {"data/note_001.json": (tmp / "note_001.json").read_text()}
        for f in sorted((tmp / "figures").glob("*.svg")):
            out[f"figures/{f.name}"] = f.read_text()
        return out
    return {}


def build(repo, slug: str | None = None, check: bool = False) -> list[str]:
    """Regenerate the computed files of every report (or one) from the records. With check, write nothing and
    return the files whose committed content differs."""
    import tempfile

    from . import library as lib
    from .repo import reindex
    from .store import Store

    store = Store(str(Path(tempfile.mkdtemp()) / "build.db"))
    reindex(repo, store)
    lib.ensure(store)
    lib.sync_repo(repo, store)
    differ = []
    for f in sorted((repo.path / "reports").glob("*/report.md")):
        if slug and f.parent.name != slug:
            continue
        meta, _ = parse(f.read_text())
        for rel, content in _outputs(store, repo, f.parent, meta).items():
            target = f.parent / rel
            if not target.exists() or target.read_text() != content:
                differ.append(str(target.relative_to(repo.path)))
                if not check:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content)
    return differ


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.reports")
    ap.add_argument("cmd", choices=["draft", "build", "list"])
    ap.add_argument("--slug")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 if a computed file is out of date")
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO", "records"))
    ap.add_argument("--db", default=os.environ.get("ARENA_DB", "ignition.db"))
    ap.add_argument("--month", default=datetime.now(timezone.utc).strftime("%Y-%m"))
    a = ap.parse_args()
    from .repo import RecordsRepo
    from .store import Store

    repo = RecordsRepo(a.repo)
    if a.cmd == "draft":
        print(draft(Store(a.db), repo, a.month))
    elif a.cmd == "build":
        differ = build(repo, a.slug, a.check)
        print(json.dumps({"out_of_date" if a.check else "written": differ}))
        if a.check and differ:
            raise SystemExit(1)
    else:
        for r in load(repo):
            print(r["published"], r["slug"], r["title"])


if __name__ == "__main__":
    main()
