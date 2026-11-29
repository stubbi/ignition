"""Search quality on tests/search_cases.json: the two searches before this change and the new rankings.

    ARENA_REPO=../ignition-records python analysis/search_eval.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ARENA_DB", str(Path(tempfile.mkdtemp()) / "eval.db"))

from arena import content, search  # noqa: E402
from arena import library as lib  # noqa: E402
from arena import problems  # noqa: E402
from arena.boards import BOARDS  # noqa: E402
from arena.repo import RecordsRepo  # noqa: E402
from arena.store import Store  # noqa: E402


def score(fn, cases, k=5):
    rr, rec, zero = [], [], 0
    for q, gold in cases:
        ids = fn(q)[:10]
        first = next((n for n, i in enumerate(ids) if i in gold), None)
        rr.append(0 if first is None else 1 / (first + 1))
        zero += first is None
        rec.append(len(set(gold) & set(ids[:k])) / len(gold))
    return {"mrr@10": round(sum(rr) / len(cases), 3), "recall@5": round(sum(rec) / len(cases), 3), "zero_hit": zero}


def main():
    st, repo = Store(os.environ["ARENA_DB"]), RecordsRepo(os.environ.get("ARENA_REPO", "records"))
    content.startup(st, repo)
    reports = content.reports_cached(repo)
    cases = [(q, set(g)) for q, g in json.loads((ROOT / "tests" / "search_cases.json").read_text())]
    idx = search.Index(search.documents(st, reports), search.load_model())
    known = {d["id"] for d in idx.docs}
    missing = sorted({g for _, gold in cases for g in gold if g not in known})
    if missing:  # a case whose answer is gone measures nothing; fix the case, not the score
        raise SystemExit(f"gold answers not in the index: {missing}")

    def old_server(q):  # substring on problems and tracks, FTS on the library, as /api/search did
        ql, out = q.lower(), []
        out += [f"problem:{p['id']}" for p in problems.PROBLEMS
                if ql in p["id"].lower() or ql in p["title"].lower() or ql in p["question"].lower()]
        out += [f"track:{b.id}" for b in BOARDS.values() if ql in b.id or ql in b.title.lower()]
        for it in lib.search(st, q, limit=6)["items"]:
            out.append(f"report:{it['url'].split('/')[-1]}" if it["kind"] == "report" else f"library:{it['id']}")
        return out

    def old_static(q):  # the browser's search-index.json: the whole query as a substring of title, authors, tags
        ql, out = q.lower(), []
        for d in idx.docs:
            if d["kind"] == "report section":
                continue
            hay = (d["label"] + " " + (d["text"] if d["id"].startswith("library:") else "")).lower()
            if ql in hay:
                out.append(d["id"])
        return out

    res = {"before, server": score(old_server, cases), "before, static site": score(old_static, cases),
           "lexical bm25": score(lambda q: [h["id"] for h in idx.search(q, mode="lexical")], cases)}
    if idx.semantic:
        res["semantic"] = score(lambda q: [h["id"] for h in idx.search(q, mode="semantic")], cases)
        res["hybrid (RRF)"] = score(lambda q: [h["id"] for h in idx.search(q, mode="hybrid")], cases)
    print(json.dumps({"cases": len(cases), "model": search.MODEL if idx.semantic else None, "results": res}, indent=1))


if __name__ == "__main__":
    main()
