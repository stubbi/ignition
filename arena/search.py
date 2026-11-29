"""One search over everything Ignition publishes: problems, tracks, report sections, library entries,
solvers and submissions with a method note.

Two rankings are merged by reciprocal rank fusion (Cormack, Clarke and Buettcher, SIGIR 2009):
- lexical: SQLite FTS5 with bm25, porter stemming, label weighted above body text;
- semantic: cosine similarity of static embeddings from a small open model (model2vec,
  minishlab/potion-retrieval-32M, MIT licence), used when the package and the model are available.

Without the model, search is lexical and every response says so. The static site ships the documents and
the vectors as files, so an agent's MCP server can run the same ranking against GitHub Pages.
"""

from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

MODEL = os.environ.get("ARENA_EMBED_MODEL", "minishlab/potion-retrieval-32M")
RRF_K = 60
POOL = 50
# Cosine similarity below which a neighbour is not shown as related. Chosen by reading the neighbours of
# every problem in the November 2026 records: relevant entries scored 0.44 and above, loose ones 0.40 and below.
RELATED_MIN = 0.42
STOP = frozenset("a an and are as at be by for from how in is it of on or the to what which why with does do "
                 "can we our you your this that these those there their into about".split())
_TAG = re.compile(r"<[^>]+>")
_model_lock = threading.Lock()
_model: dict = {}


def plain(h: str | None) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", h or "")).split())


def load_model():
    """The embedding model, or None when semantic search is off, not installed or not downloadable."""
    if os.environ.get("ARENA_SEMANTIC", "1") == "0":
        return None
    with _model_lock:
        if "m" not in _model:
            try:
                from model2vec import StaticModel

                _model["m"] = StaticModel.from_pretrained(MODEL)
            except Exception:  # noqa: BLE001 - a missing model degrades to lexical search
                _model["m"] = None
        return _model["m"]


def _slug(text: str) -> str:
    from markdown.extensions.toc import slugify

    return slugify(text, "-")


def report_sections(r: dict) -> list[dict]:
    """A report as one document per second-level section, linked by the anchor the renderer writes."""
    out, head, buf = [], None, []
    for line in (r.get("body_md") or "").splitlines() + ["## "]:
        if line.startswith("## "):
            if head and buf:
                out.append({"id": f"report:{r['slug']}#{_slug(head)}", "kind": "report section",
                            "label": f"{r['title']}: {head}", "path": f"/reports/{r['slug']}#{_slug(head)}",
                            "text": plain(" ".join(buf)), "date": r.get("published")})
            head, buf = line[3:].strip(), []
        elif head:
            buf.append(re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line))
    return out


def _visible_from_env(s: dict) -> bool:
    return not (os.environ.get("ARENA_VIEW", "all") == "public" and s.get("source") == "arena"
                and s.get("visibility") != "public")


def documents(store, reports: list[dict] | None = None, visible=None) -> list[dict]:
    from . import problems
    from .boards import BOARDS

    visible = visible or _visible_from_env
    docs: list[dict] = []
    for p in problems.PROBLEMS:
        st = p.get("statement")
        try:
            st = st() if callable(st) else st
        except Exception:  # noqa: BLE001
            st = ""
        docs.append({"id": f"problem:{p['id']}", "kind": "problem", "label": f"{p['id']}. {p['title']}",
                     "path": f"/problems/{p['id']}", "date": None, "keys": [p["id"].lower()],
                     "text": " ".join(str(x) for x in (p.get("question"), p.get("why"), plain(st), p.get("resolution"),
                                                     p.get("area")) if x)})
    for b in BOARDS.values():
        s = b.spec()
        cons = "; ".join(str(c) for c in s.get("constraints") or [])
        docs.append({"id": f"track:{b.id}", "kind": "track", "label": s["title"], "path": f"/board/{b.id}",
                     "date": None, "keys": [b.id, b.id.split("-")[0]], "text": " ".join(str(s.get(k) or "") for k in ("summary", "plant_term", "objective",
                                                                                  "score")) + " " + cons})
    for r in reports or []:
        docs.append({"id": f"report:{r['slug']}", "kind": "report", "label": r["title"],
                     "path": f"/reports/{r['slug']}", "date": r.get("published"), "keys": [r["slug"]],
                     "text": (r.get("summary") or "") + " " + plain(r.get("body_md"))[:1500]})
        docs.extend(report_sections(r))
    from .library import problems_for

    for it in store.q("SELECT * FROM library WHERE status IN ('listed','indexed') AND kind<>'report'"):
        docs.append({"id": f"library:{it['id']}", "kind": it["kind"], "label": it["title"],
                     "path": f"/library/{it['id']}", "date": it.get("published"), "status": it["status"],
                     "keys": [k.lower() for k in (it["id"], it.get("arxiv"), it.get("doi")) if k],
                     "text": " ".join(str(it.get(k) or "") for k in ("summary", "authors", "venue", "source", "tags"))
                     + " " + " ".join(problems_for(it))})
    try:
        subs = store.q("SELECT id, board, handle, source, visibility, method, created FROM submissions")
    except sqlite3.OperationalError:
        subs = []
    for s in subs:
        if visible(s):
            note = (s.get("method") or "").strip()
            real = s["source"] != "hf" and len(note) > 80  # imported entries carry a one-line stub
            docs.append({"id": f"submission:{s['id']}", "kind": "submission", "label": f"{s['id']} on {s['board']}",
                         "path": f"/s/{s['id']}", "date": None, "semantic": real, "keys": [s["id"].lower()],
                         "text": f"{s['handle'].removeprefix('hf:')} {note[:3000] if real else ''}".strip()})
    try:
        handles = [r["handle"] for r in store.q("SELECT DISTINCT handle, source, visibility FROM submissions "
                                                "WHERE status='accepted'") if visible(r)]
    except sqlite3.OperationalError:
        handles = []
    from urllib.parse import quote

    for h in sorted(set(handles)):
        docs.append({"id": f"solver:{h}", "kind": "solver", "label": h.removeprefix("hf:"),
                     "path": f"/solver/{quote(h, safe=':')}", "date": None, "text": h, "semantic": False,
                     "keys": [h.lower(), h.removeprefix("hf:").lower()]})
    return docs


def _fts_query(q: str) -> str:
    words = [w for w in re.findall(r"\w+", q.lower()) if w not in STOP]
    return " OR ".join(f'"{w}"*' for w in words[:12])


TEXT_MAX = 8000  # characters of each document that are indexed and exported


class Index:
    def __init__(self, docs: list[dict], model=None):
        self.docs = docs
        self.model = model
        self.built = time.time()
        self._lock = threading.Lock()
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute("CREATE VIRTUAL TABLE fts USING fts5(label, text, tokenize='porter unicode61')")
        # The same text the static export carries, so both rank identically.
        self.db.executemany("INSERT INTO fts(rowid, label, text) VALUES (?,?,?)",
                            [(i, d["label"], d["text"][:TEXT_MAX]) for i, d in enumerate(docs)])
        self.rows: list[int] = [i for i, d in enumerate(docs) if d.get("semantic", True)]
        self.vecs = None
        if model is not None and self.rows:
            import numpy as np

            v = np.asarray(model.encode([self._etext(docs[i]) for i in self.rows]), dtype="float32")
            self.vecs = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)

    @staticmethod
    def _etext(d: dict) -> str:
        return f"{d['label']}. {d['text'][:2000]}"

    @property
    def semantic(self) -> bool:
        return self.vecs is not None

    def lexical(self, q: str, k: int = POOL) -> list[int]:
        """bm25, with documents that contain every word of the query ahead of those that contain some."""
        words = [w for w in re.findall(r"\w+", q.lower()) if w not in STOP][:12]
        if not words:
            return []
        out: list[int] = []
        with self._lock:
            for fq in ([" AND ".join(f'"{w}"*' for w in words)] if len(words) > 1 else []) + [_fts_query(q)]:
                for (i,) in self.db.execute("SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY bm25(fts, 6.0, 1.0) "
                                            "LIMIT ?", (fq, k)).fetchall():
                    if i not in out:
                        out.append(i)
        return out[:k]

    def exact(self, q: str) -> list[int]:
        """Documents whose id is the query: a problem id (P4), a track (S1), a report slug, a submission id,
        a solver handle, an arXiv id or DOI."""
        qn = q.strip().lower()
        return [i for i, d in enumerate(self.docs) if qn in (d.get("keys") or ())] if qn else []

    def nearest(self, qv, k: int = POOL) -> list[tuple[int, float]]:
        import numpy as np

        sims = self.vecs @ qv
        top = np.argsort(-sims)[:k]
        return [(self.rows[i], float(sims[i])) for i in top]

    def semantic_ids(self, q: str, k: int = POOL) -> list[int]:
        if not self.semantic or not q.strip():
            return []
        import numpy as np

        qv = np.asarray(self.model.encode([q])[0], dtype="float32")
        qv /= max(float(np.linalg.norm(qv)), 1e-9)
        return [i for i, _ in self.nearest(qv, k)]

    def search(self, q: str, kind: str | None = None, limit: int = 20, mode: str = "hybrid") -> list[dict]:
        lists = []
        if mode in ("hybrid", "lexical"):
            lists.append(self.lexical(q))
        if mode in ("hybrid", "semantic"):
            lists.append(self.semantic_ids(q))
        score: dict[int, float] = {}
        for ranked in lists:
            for r, i in enumerate(ranked):
                score[i] = score.get(i, 0.0) + 1.0 / (RRF_K + r + 1)
        for i in self.exact(q):
            score[i] = score.get(i, 0.0) + 1.0
        # A title that contains every word of the query beats a text that only mentions them, and among such
        # titles the site's own problems and tracks come first. One RRF rank step at the top is about 0.0003.
        words = [w for w in re.findall(r"\w+", q.lower()) if w not in STOP]
        if words:
            for i in list(score):
                label = set(re.findall(r"\w+", self.docs[i]["label"].lower()))
                if all(any(t.startswith(w) for t in label) for w in words):
                    score[i] += 0.003 if self.docs[i]["kind"] in ("problem", "track") else 0.001
        out = []
        for i, s in sorted(score.items(), key=lambda x: -x[1]):
            d = self.docs[i]
            if kind and d["kind"] != kind and not (kind == "library" and d["id"].startswith("library:")):
                continue
            out.append(hit(d, s))
            if len(out) >= limit:
                break
        return out

    def related(self, doc_id: str, k: int = 6, prefix: str | None = None, min_score: float = RELATED_MIN,
                kinds: tuple[str, ...] | None = None) -> list[dict]:
        """Nearest neighbours of a document by meaning, above a similarity floor; empty without the model."""
        if not self.semantic:
            return []
        pos = next((n for n, i in enumerate(self.rows) if self.docs[i]["id"] == doc_id), None)
        if pos is None:
            return []
        out = []
        for i, s in self.nearest(self.vecs[pos], k * 4 + 1):
            d = self.docs[i]
            if s < min_score:
                break
            if d["id"] == doc_id or (prefix and not d["id"].startswith(prefix)) or d["kind"] == "report section" \
                    or (kinds and d["kind"] not in kinds):
                continue
            out.append(hit(d, s))
            if len(out) >= k:
                break
        return out

    def export(self, out: Path) -> dict:
        """Files for the static site: the documents, and the vectors as little-endian float16 rows."""
        out.mkdir(parents=True, exist_ok=True)
        docs = [{k: d.get(k) for k in ("id", "kind", "label", "path", "date", "status", "keys")} | {"text": d["text"][:TEXT_MAX]}
                for d in self.docs]
        (out / "search-docs.json").write_text(json.dumps(docs, separators=(",", ":")))
        meta = {"model": MODEL if self.semantic else None, "dim": 0, "rows": self.rows if self.semantic else [],
                "rrf_k": RRF_K, "built": self.built}
        if self.semantic:
            meta["dim"] = int(self.vecs.shape[1])
            (out / "search-vectors.f16").write_bytes(self.vecs.astype("<f2").tobytes())
        (out / "search-meta.json").write_text(json.dumps(meta, separators=(",", ":")))
        return meta


def hit(d: dict, score: float) -> dict:
    t = d["text"]
    return {"id": d["id"], "kind": d["kind"], "label": d["label"], "path": d["path"], "date": d.get("date"),
            "status": d.get("status"), "snippet": (t[:220] + "…") if len(t) > 220 else t, "score": round(score, 5)}


# ---------------------------------------------------------------------- the same ranking from static files
class StaticIndex(Index):
    """The exported index, loaded back (by the MCP server against GitHub Pages). bm25 is recomputed in
    memory with FTS5, the vectors are read as float16, and queries are embedded locally when model2vec is
    installed; otherwise the ranking is lexical."""

    def __init__(self, docs: list[dict], meta: dict, vec_bytes: bytes | None, model=None):
        self.docs, self.model, self.built = docs, None, meta.get("built", 0)
        self._lock = threading.Lock()
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute("CREATE VIRTUAL TABLE fts USING fts5(label, text, tokenize='porter unicode61')")
        self.db.executemany("INSERT INTO fts(rowid, label, text) VALUES (?,?,?)",
                            [(i, d["label"], d["text"]) for i, d in enumerate(docs)])
        self.rows, self.vecs = list(meta.get("rows") or []), None
        if vec_bytes and meta.get("dim") and model is not None and meta.get("model") == MODEL:
            import numpy as np

            self.vecs = np.frombuffer(vec_bytes, dtype="<f2").astype("float32").reshape(-1, meta["dim"])
            self.model = model


def mrr_recall(index: Index, cases: list[tuple[str, set[str]]], mode: str, k: int = 5) -> dict:
    """Mean reciprocal rank at 10 and recall at k over (query, relevant ids) pairs."""
    rr, rec = [], []
    for q, gold in cases:
        ids = [h["id"] for h in index.search(q, limit=10, mode=mode)]
        first = next((n for n, i in enumerate(ids) if i in gold), None)
        rr.append(0.0 if first is None else 1.0 / (first + 1))
        rec.append(len(gold & set(ids[:k])) / len(gold))
    n = max(len(cases), 1)
    return {"mrr@10": round(sum(rr) / n, 3), f"recall@{k}": round(sum(rec) / n, 3),
            "zero_hit": sum(1 for x in rr if x == 0.0)}


_current: dict = {"index": None}


def current() -> Index | None:
    return _current["index"]


_building = threading.Lock()


def rebuild(store, reports: list[dict], visible=None) -> Index:
    with _building:
        _current["index"] = Index(documents(store, reports, visible), load_model())
    return _current["index"]


def ensure(store, reports_fn, max_age: float = 600, visible=None) -> Index:
    """The current index. The first request gets a lexical index at once; the semantic index is built in
    the background, and again whenever the current one is older than max_age. `visible` decides which
    submissions it may hold (by default ARENA_VIEW; a desk passes its own rule, so private rows stay out)."""
    i = _current["index"]
    if i is None:
        i = _current["index"] = Index(documents(store, reports_fn(), visible), None)
    if (not i.semantic or time.time() - i.built > max_age) and not _building.locked():
        threading.Thread(target=rebuild, args=(store, reports_fn(), visible), daemon=True).start()
    return i

