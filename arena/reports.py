"""Ignition reports: the monthly State of fusion and numbered technical notes.

Reports live in the records repository under reports/<slug>/:
    report.md            front matter + Markdown body; every factual claim links its source
    data/*.json          numbers the report quotes, produced by code in analysis/
    figures/*.svg        figures, drawn with the site's colour tokens so they follow light/dark mode
Corrections are pull requests; the page shows the git history of report.md.

    python -m arena.reports draft --month 2026-11 --repo R   # a draft with the platform section filled
    python -m arena.reports build --repo R [--check]         # regenerate data/ and figures/; check typed numbers
    python -m arena.reports list  --repo R

A number in report.md that comes from the data is written with its source right after it, as an HTML comment
that neither GitHub nor the site shows: `0.69558<!--=platform.boards.s2-simple-to-build.record_at_end:.5f-->`.
The path starts with the data file's name (data/platform.json -> platform), then keys; `rows[rank_own=3]`
picks the list element whose field has that value. `build --check` fails when the text no longer matches.
"""

from __future__ import annotations

import argparse
import json
import os
import re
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


ANNOTATION = re.compile(r"(?P<text>[^\s|*(\[]*?)<!--=(?P<path>(?:[^:\s>\[]|\[[^\]]*\])+)(?::(?P<fmt>[^\s>]*))?-->")


def strip_annotations(body: str) -> str:
    return re.sub(r"<!--=[^>]*-->", "", body)


def _lookup(data: dict, path: str):
    """`platform.boards.s1.record_at_end` or `note_001.rows[rank_own=3].moved` against {stem: json}."""
    parts = re.findall(r"[^.\[\]]+(?:\[[^\]]*\])?", path)
    cur = data
    for part in parts:
        m = re.fullmatch(r"([^\[]+)(?:\[([^=\]]+)=([^\]]*)\])?", part)
        if m is None or not isinstance(cur, dict) or m.group(1) not in cur:
            raise KeyError(path)
        cur = cur[m.group(1)]
        if m.group(2):
            cur = next((x for x in cur if str(x.get(m.group(2))) == m.group(3)), None)
            if cur is None:
                raise KeyError(path)
    return cur


def _shown(value, fmt: str | None) -> str:
    if value is None:
        return "-"
    if fmt:
        return format(value, fmt)
    return value if isinstance(value, str) else json.dumps(value)


def check_numbers(body: str, data: dict) -> list[str]:
    """Every number in the text marked as coming from the data, compared with the data."""
    bad = []
    for m in ANNOTATION.finditer(body):
        try:
            want = _shown(_lookup(data, m.group("path")), m.group("fmt"))
        except (KeyError, TypeError, ValueError):
            bad.append(f"{m.group('path')}: not in the data")
            continue
        if m.group("text").replace("\u2212", "-") != want:
            bad.append(f"{m.group('path')}: text says {m.group('text')!r}, data gives {want!r}")
    return bad


def _records_table(folder: Path) -> str:
    f = folder / "data" / "records.json"
    if not f.exists():
        return ""
    from .boards import BOARDS

    data = json.loads(f.read_text())
    rows = "".join(f"<tr><td>{escape(BOARDS[b].title if b in BOARDS else b)}</td><td>{escape(r['date'])}</td>"
                   f"<td class=\"r num\">{r['value']}</td><td>{escape(r['set_by'])}</td></tr>"
                   for b, rs in data.items() for r in rs[::-1])
    return (f'<details class="figtable"><summary>The records in this figure, as a table</summary><div class="scroll">'
            f'<table><thead><tr><th>Track</th><th>Date</th><th class="r">Record</th><th>Set by</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div></details>')


def _world_table(folder: Path) -> str:
    f = folder / "data" / "world.json"
    if not f.exists():
        return ""
    series = json.loads(f.read_text()).get("series", {})
    rows = "".join(f"<tr><td>{escape(sr['title'])}</td><td>{escape(str(p['label']))}</td>"
                   f"<td class=\"r num\">{p['value']:g}</td><td>{escape(sr['unit'])}</td>"
                   f"<td>{escape(p.get('source', ''))}</td></tr>"
                   for _, sr in sorted(series.items()) for p in sr["points"])
    return (f'<details class="figtable"><summary>The numbers in this figure, with their sources</summary>'
            f'<div class="scroll"><table><thead><tr><th>Series</th><th>When</th><th class="r">Value</th><th>Unit</th>'
            f'<th>Source</th></tr></thead><tbody>{rows}</tbody></table></div></details>')


def render(body: str, folder: Path) -> str:
    """Markdown to HTML. <!--figure:name.svg--> inlines a figure so it inherits the page's colour tokens;
    <!--figure:name--> inlines every figures/name-*.svg as one figure laid out in a row (a column on a phone),
    followed by its data as a table."""
    html = md.markdown(strip_annotations(body), extensions=["tables", "footnotes", "toc", "attr_list", "sane_lists"],
                       extension_configs={"toc": {"permalink": False}})
    html = html.replace("<table>", '<div class="scroll"><table>').replace("</table>", "</table></div>")  # wide on a phone

    def fig(m: re.Match) -> str:
        name = m.group(1)
        f = folder / "figures" / name
        if f.suffix == ".svg":
            return f'<div class="figure">{f.read_text()}</div>' if f.exists() else ""
        panels = sorted((folder / "figures").glob(f"{name}-*.svg"))
        if not panels:
            return ""
        return (f'<div class="figure figure-grid">{"".join(p.read_text() for p in panels)}</div>'
                + (_records_table(folder) if name == "progress" else _world_table(folder) if name == "world" else ""))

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
            "reading_minutes": max(1, round(words / 230)), "body_md": strip_annotations(body),
            "html": render(body, f.parent),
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
        f"<link href=\"{base}/reports/{r['slug']}\"/><published>{r['published']}T00:00:00Z</published>"
        f"<updated>{r.get('updated') or r['published']}T00:00:00Z</updated>"
        f"<summary>{escape(r['summary'])}</summary></entry>" for r in reports)
    upd = max((r.get("updated") or r["published"] for r in reports), default="2026-11-01")
    return (f'<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
            f'<title>Ignition reports</title><id>{base}/reports</id><link href="{base}/reports.xml" rel="self"/>'
            f'<updated>{upd}T00:00:00Z</updated>{items}</feed>')


# ---------------------------------------------------------------------- the monthly draft
def period_of(meta: dict, folder: Path) -> tuple[str, str]:
    """`period: 2026-11-01 to 2026-11-28` in the front matter, or the calendar month in the folder name."""
    from .report_figures import month_period

    m = re.fullmatch(r"\s*(\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2})\s*", str(meta.get("period") or ""))
    return (m.group(1), m.group(2)) if m else month_period(folder.name[:7])


def cut_of(meta: dict) -> str | None:
    """The last day a technical note takes records from: the end of `period` when the front matter gives one,
    otherwise the day the note was published. A note with neither (a draft) follows the records as they are.
    Like an issue of the report, a published note is cut there, so a submission that arrives later never
    changes it; only a change to the records of that time does, and then the check fails until a dated
    correction is made."""
    m = re.fullmatch(r"\s*\d{4}-\d{2}-\d{2}\s+to\s+(\d{4}-\d{2}-\d{2})\s*", str(meta.get("period") or ""))
    day = m.group(1) if m else str(meta.get("published") or "").strip()
    return day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else None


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

<!--figure:progress-->

*Figure 1. The standing record of each live track of problem P1 since its first submission. The shaded band
is {name}; larger dots are records set in that period. The
table under the figure lists every record and who set it. Regenerated from the records with
`python -m arena.reports build`.*

## Machines and experiments

## Policy and funding

## Science and computation

## On Ignition

| Track | Submissions | Accepted | Records | Record at {last} | Record set by |
|---|---:|---:|---:|---:|---|
{rows}

{active} solvers were active, {new} of them for the first time.

## Last month's watch list, checked

## What we are watching

Each item says what would settle it and by when, so the next issue can mark it.

## Methods and data

Sources were collected from {first} to {last}. Numbers about Ignition are computed from the records
repository in its public view (imported entries and published desk entries), cut at the end of {last}, and are in
`data/platform.json`. The figure and the data regenerate with `python -m arena.reports build --repo <records>`;
CI fails when a committed file, or a number in this text marked as coming from the data, no longer matches.

## Corrections

None yet. Corrections are made by pull request; each one is listed here with its date, and the full history is
in the repository.

[^1]: Author or organisation, "Title", publisher, date. URL
"""


def draft(repo, month: str) -> Path:
    """Write the month's draft (if there is none) and compute its data and figure the same way `build` does, so
    a fresh draft always passes `build --check`."""
    from .report_figures import month_period

    first, last = month_period(month)
    y, m = map(int, month.split("-"))
    name = datetime(y, m, 1).strftime("%B %Y")
    folder = repo.path / "reports" / f"{month}-state-of-fusion"
    if not (folder / "report.md").exists():
        from .boards import BOARDS

        folder.mkdir(parents=True, exist_ok=True)
        rows = "\n".join(
            f"| {BOARDS[b].title} | 0<!--=platform.boards.{b}.submissions--> | 0<!--=platform.boards.{b}.accepted--> "
            f"| 0<!--=platform.boards.{b}.records--> | 0<!--=platform.boards.{b}.record_at_end--> "
            f"| -<!--=platform.boards.{b}.record_set_by--> |" for b in sorted(BOARDS))
        snap = repo.git("rev-parse", "--short=12", "HEAD").strip()
        (folder / "report.md").write_text(TEMPLATE.format(
            name=name, first=first, last=last, rows=rows, active="0<!--=platform.active_solvers-->",
            new="0<!--=platform.new_solvers-->", snapshot=snap, boards=", ".join(sorted(BOARDS))))
    build(repo, folder.name)
    fill_numbers(folder)
    return folder


def fill_numbers(folder: Path) -> list[str]:
    """Rewrite every annotated number in report.md from the data (for drafts; published text is checked, not
    rewritten)."""
    f = folder / "report.md"
    data = {p.stem: json.loads(p.read_text()) for p in sorted((folder / "data").glob("*.json"))}
    changed = []

    def sub(m: re.Match) -> str:
        try:
            want = _shown(_lookup(data, m.group("path")), m.group("fmt"))
        except (KeyError, TypeError, ValueError):
            return m.group(0)
        if want != m.group("text"):
            changed.append(m.group("path"))
        return want + m.group(0)[len(m.group("text")):]

    f.write_text(ANNOTATION.sub(sub, f.read_text()))
    return changed


def _outputs(store, repo, folder: Path, meta: dict) -> dict[str, str]:
    """The files of one report that are computed from the records, by path relative to the report folder."""
    from .report_figures import period_data, period_records, progress_panels, world_panels

    if meta.get("kind") == "state":
        first, last = period_of(meta, folder)
        out = {"data/platform.json": json.dumps(period_data(store, first, last, repo), indent=1, sort_keys=True) + "\n",
               "data/records.json": json.dumps(period_records(store, first, last, repo), indent=1, sort_keys=True) + "\n"}
        out.update(progress_panels(store, first, last, repo))
        out.update(world_panels(folder))
        return out
    if folder.name == "note-001-own-hypervolume":
        import subprocess
        import sys
        import tempfile

        root = Path(__file__).resolve().parent.parent
        tmp = Path(tempfile.mkdtemp())
        until = cut_of(meta)
        subprocess.run([sys.executable, str(root / "analysis" / "note_001_s3_credit.py"), "--repo", str(repo.path),
                        "--out", str(tmp / "note_001.json"), *(["--until", until] if until else [])],
                       check=True, capture_output=True)
        subprocess.run([sys.executable, str(root / "analysis" / "note_001_figures.py"), str(tmp / "note_001.json"),
                        str(tmp / "figures")], check=True, capture_output=True)
        out = {"data/note_001.json": (tmp / "note_001.json").read_text()}
        for f in sorted((tmp / "figures").glob("*.svg")):
            out[f"figures/{f.name}"] = f.read_text()
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
        return out
    return {}


def build(repo, slug: str | None = None, check: bool = False) -> list[str]:
    """Regenerate the computed files of every report (or one) from the records. With check, write nothing and
    return the files whose committed content differs."""
    import tempfile

    from . import library as lib
    from .repo import reindex
    from .store import Store

    import shutil

    tmp = tempfile.mkdtemp(prefix="ignition-reports-")
    try:
        store = Store(str(Path(tmp) / "build.db"))
        reindex(repo, store)
        lib.ensure(store)
        lib.sync_repo(repo, store)
        differ = []
        for f in sorted((repo.path / "reports").glob("*/report.md")):
            if slug and f.parent.name != slug:
                continue
            text = f.read_text()
            meta, body = parse(text)
            outputs = _outputs(store, repo, f.parent, meta)
            for rel, content in outputs.items():
                target = f.parent / rel
                if not target.exists() or target.read_text() != content:
                    differ.append(str(target.relative_to(repo.path)))
                    if not check:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(content)
            data = {Path(rel).stem: json.loads(c) for rel, c in outputs.items() if rel.startswith("data/")}
            for p in sorted((f.parent / "data").glob("*.json")):
                data.setdefault(p.stem, json.loads(p.read_text()))
            differ += [f"{f.relative_to(repo.path)}: {e}" for e in check_numbers(body, data)]
        return differ
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.reports")
    ap.add_argument("cmd", choices=["draft", "build", "list"])
    ap.add_argument("--slug")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 if a computed file is out of date")
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO", "records"))
    ap.add_argument("--db", help="unused; kept so older workflow lines still run")
    ap.add_argument("--month", default=datetime.now(timezone.utc).strftime("%Y-%m"))
    a = ap.parse_args()
    from .repo import RecordsRepo

    repo = RecordsRepo(a.repo)
    if a.cmd == "draft":
        print(draft(repo, a.month))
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
