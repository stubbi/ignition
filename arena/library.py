"""The Ignition library: papers, news, codes, datasets and Ignition's own reports in one index.

Source of truth is the records repository: one JSON file per item under library/<kind>/<id>.json
(format library-item.v1), contributed by pull request or through the API, and indexed here with
SQLite FTS5. Every item is tagged with the boards and plant links it bears on, so a board page can
show its reading list and an agent can ask "what should I read before working on S3?".

What is stored: bibliographic metadata, links, and a summary written by Ignition or the
contributor. Never other people's full texts. arXiv and OpenAlex metadata are CC0; news items keep
only headline, source, date and link.

    python -m arena.library seed     [--repo R] --db D      # curated, verified starting set
    python -m arena.library sync     --repo R --db D        # rebuild the index from the repository
    python -m arena.library arxiv    [--repo R] --db D [--days 7]   # ingest new papers (network)
    python -m arena.library openalex --db D                 # add citation counts (network)
    python -m arena.library export   --db D --format bibtex|ris|csl [--tag s3-mhd-stable]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from .store import Store

FORMAT = "library-item.v1"
KINDS = ("paper", "news", "code", "dataset", "report")
KIND_LABEL = {"paper": "Paper", "news": "News", "code": "Code", "dataset": "Dataset", "report": "Ignition report"}
USER_AGENT = "ignition.cafe library ingester (mailto:library@ignition.cafe)"
# Without an Accept header some sites (the FIA's, for one) answer a script with an HTML page instead of the feed.
ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, application/json;q=0.9, */*;q=0.8"

SCHEMA = """
CREATE TABLE IF NOT EXISTS library (
  id TEXT PRIMARY KEY, kind TEXT, title TEXT, authors TEXT, published TEXT, source TEXT, url TEXT,
  doi TEXT, arxiv TEXT, code_url TEXT, data_url TEXT, license TEXT,
  summary TEXT, summary_by TEXT, tags TEXT, ext_id TEXT, cited_by INTEGER,
  added REAL, added_by TEXT, status TEXT DEFAULT 'listed', commit_sha TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS library_fts USING fts5(
  id UNINDEXED, title, authors, summary, tags, source, tokenize = 'porter unicode61 remove_diacritics 2'
);
"""

# ---------------------------------------------------------------------- curated, verified seed
# Each entry was checked against its source on 2026-11-28. Summaries are Ignition's own words.
B = "s1-geometrical s2-simple-to-build s3-mhd-stable"
SEED: list[dict] = [
    # ---------------- papers: benchmarks Ignition builds on
    dict(kind="paper", title="ConStellaration: A dataset of QI-like stellarator plasma boundaries and optimization benchmarks",
         authors="S. A. Cadena; A. Merlo; E. Laude; et al.", published="2025-06-24", source="arXiv; NeurIPS 2025 Datasets and Benchmarks",
         url="https://arxiv.org/abs/2506.19583", arxiv="2506.19583",
         data_url="https://huggingface.co/datasets/proxima-fusion/constellaration",
         code_url="https://github.com/proximafusion/constellaration",
         summary="The dataset and three benchmark problems that Ignition's live boards S1 to S3 continue. Boundaries are "
                 "scored with VMEC++ equilibria; Ignition's verifier pins constellaration 0.2.6 and reproduces the "
                 "Hugging Face scores bit for bit.",
         tags=f"{B} plasma-shape benchmark stellarator"),
    dict(kind="paper", title="CoilStellaration: A Dataset and Benchmark for Engineering-Aware Stellarator Coilset Generation",
         authors="J.-H. Ewers; N. Foppiani; S. A. Cadena; A. Merlo", published="2026-11", source="arXiv (Proxima Fusion)",
         url="https://arxiv.org/abs/2611.12689", arxiv="2611.12689",
         data_url="https://huggingface.co/datasets/proxima-fusion/coilstellaration",
         code_url="https://github.com/proximafusion/coilstellaration",
         summary="About 177,000 filamentary coilsets optimised with DESC for 14,496 ConStellaration boundaries. The task is "
                 "one-shot coil prediction under four engineering limits, scored by a geometric mean of soft-feasibility "
                 "scores. The best released baseline is strictly feasible on 4.4% of the fixed-shape track, so field "
                 "accuracy is the open problem. Candidate scorer for Ignition's coils board.",
         tags="n1-coils-certified coils benchmark stellarator dataset"),
    dict(kind="paper", title="TokaMark: A Comprehensive Benchmark for MAST Tokamak Plasma Models",
         authors="C. Rousseau; S. Jackson; R. H. Ordonez-Hurtado; et al.", published="2026-02-05",
         source="arXiv; KDD 2026 Datasets and Benchmarks", url="https://arxiv.org/abs/2602.10132", arxiv="2602.10132",
         code_url="https://github.com/UKAEA-IBM-STFC-Fusion-FMs/tokamark_baseline",
         data_url="https://huggingface.co/datasets/UKAEA-IBM-STFC/tokamark-v1",
         summary="Fourteen tasks on 39 harmonised signals from 11,573 MAST shots, from equilibrium reconstruction to "
                 "disruption forecasting, built on the FAIR-MAST open data. Basis of the planned plasma-prediction board.",
         tags="n6-plasma-prediction tokamak benchmark dataset"),
    dict(kind="paper", title="Offline Reinforcement Learning for Plasma Control in Nuclear Fusion: Codebase and Benchmark",
         authors="Y. Fu; H. Bao; R. Sonker; X. Hu; A. Venugopal; J. Schneider; J. Chen", published="2026-05-19",
         source="arXiv; NeurIPS 2026", url="https://arxiv.org/abs/2606.07550", arxiv="2606.07550",
         code_url="https://github.com/LucasCJYSDL/Offline-RL-Kit-for-Nuclear-Fusion",
         summary="RL4F: closed-loop evaluation of offline RL controllers on four profile-tracking tasks (rotation, density, "
                 "temperature, pressure) with dynamics learned from DIII-D discharges. Model-based methods lead on average; "
                 "no method wins every task.",
         tags="n5-tokamak-scenario control benchmark tokamak"),
    # ---------------- papers: equilibrium theory and the Grad conjecture
    dict(kind="paper", title="Counterexamples to Grad's conjecture", authors="J. Gómez-Serrano; L. Liehr; M. Taylor",
         published="2026-09-21", source="arXiv", url="https://arxiv.org/abs/2609.24739", arxiv="2609.24739",
         summary="Smooth magnetohydrostatic equilibria on a solid torus whose only Euclidean symmetry is a cyclic rotation "
                 "group, for every sufficiently large number of periods N. The main theorem is certified in Lean 4. Small N "
                 "is left open, which is the target of Ignition's Lean mission.",
         tags="lean-grad-small-n lean theory equilibrium"),
    dict(kind="paper", title="Analytic toroidal 3D MHD equilibria and steady Euler flows with invariant surfaces",
         authors="M. Landreman", published="2026-09-22", source="arXiv", url="https://arxiv.org/abs/2609.26742",
         arxiv="2609.26742",
         summary="Two explicit families of non-axisymmetric equilibria with exact nested flux surfaces, which are further "
                 "counterexamples to Grad's conjecture and exact test cases for equilibrium codes. The formulas were "
                 "checked numerically with DESC.",
         tags="lean-grad-small-n theory equilibrium verification"),
    dict(kind="paper", title="Analytic non-axisymmetric 3D MHD equilibria without stellarator symmetry",
         authors="O. Issan; J. Citrin; M. Landreman; B. Tracey", published="2026-10-05", source="arXiv",
         url="https://arxiv.org/abs/2610.07304", arxiv="2610.07304",
         summary="Adds a symmetry-breaking parameter to each of Landreman's two families, so the exact solutions no longer "
                 "need stellarator symmetry. The authors report that agents proposed the candidates and that every "
                 "derivation was checked independently.",
         tags="lean-grad-small-n theory equilibrium verification"),
    dict(kind="paper", title="Statistical equilibrium model for stellarators", authors="M. Ruth; J. W. Burby; W. Sengupta; et al.",
         published="2026-04-10", source="arXiv", url="https://arxiv.org/abs/2604.08878", arxiv="2604.08878", license="CC BY 4.0",
         summary="Argues that standard 3D MHD equilibrium generally has no smooth solutions without symmetry, and replaces it "
                 "with a variational principle for the mean field under fluctuations that smooths current sheets. "
                 "Relevant to what an equilibrium-based verifier can certify.",
         tags="theory equilibrium verifier-trust"),
    dict(kind="paper", title="Periodic Korteweg-de Vries soliton potentials generate quasisymmetric magnetic fields",
         authors="W. Sengupta; N. Nikulsin; S. Buller; et al.", published="2026-04-19", source="arXiv (v4)",
         url="https://arxiv.org/abs/2302.13924", arxiv="2302.13924", license="CC BY 4.0",
         summary="Links quasisymmetric field strength to finite-gap KdV soliton potentials, which cuts the free parameters "
                 "of |B| on a surface to three and bounds how much volume can be quasisymmetric. Background for the "
                 "quasisymmetry-in-a-volume mission.",
         tags="lean-quasisymmetry theory quasisymmetry"),
    dict(kind="paper", title="MRX: A differentiable 3D MHD equilibrium solver without nested flux surfaces",
         authors="T. Blickhan; J. Stratton; A. A. Kaptanoglu", published="2025-10-30", source="arXiv",
         url="https://arxiv.org/abs/2510.26986", arxiv="2510.26986", code_url="https://mrx.readthedocs.io/",
         summary="Magnetic relaxation with structure-preserving finite elements, so div B = 0 holds to machine precision "
                 "and islands are allowed. Pure JAX and differentiable. A candidate second code for cross-checking "
                 "frontier designs at fidelity tier T2.",
         tags=f"{B} equilibrium codes t2"),
    dict(kind="paper", title="SPECTRE: A robust solver for 3D equilibria with arbitrary topology", authors="",
         published="2026-07", source="arXiv", url="https://arxiv.org/abs/2607.27135", arxiv="2607.27135",
         summary="A multi-region relaxed MHD solver that minimises the force in real space with a trust-region method. It "
                 "agrees with VMEC when surfaces are nested and reproduces the W7-X vacuum island divertor chain.",
         tags="equilibrium codes t2 stellarator"),
    dict(kind="paper", title="Tokamak level performance in the optimized stellarator Wendelstein 7-X with stable peaked density profiles",
         authors="Wendelstein 7-X team", published="2026-07-01", source="Physical Review E 114, 015201",
         url="https://journals.aps.org/pre/abstract/10.1103/q59k-8m26", doi="10.1103/q59k-8m26",
         summary="Reports a triple product of (1.10 ± 0.15) × 10^20 m^-3 keV s held for 1.9 s in W7-X, in line with H-mode "
                 "tokamaks of similar size, attributed to strong density gradients that suppress ITG turbulence. "
                 "Experimental evidence that optimised quasi-isodynamic shaping pays off.",
         tags="stellarator experiment confinement"),
    dict(kind="paper", title="Prove2Me: An Open Collaborative Platform for Scaling Math Formalization",
         authors="S. Chen; X. Lu; K. Marwaha; T. Peng; H. Yuen", published="2026-08-28", source="arXiv; NeurIPS 2026",
         url="https://arxiv.org/abs/2608.28433", arxiv="2608.28433",
         summary="Missions with a human-audited statement core, proof sketches that split hard theorems, and an immutable "
                 "library of reusable results. The model for Ignition's Lean desk.",
         tags="lean infrastructure autoresearch"),
    # ---------------- codes
    dict(kind="code", title="VMEC++", source="Proxima Fusion", url="https://github.com/proximafusion/vmecpp",
         summary="C++ reimplementation of the VMEC fixed-boundary equilibrium code with a Python API. The equilibrium "
                 "engine behind the S1 to S3 verifier.", tags=f"{B} equilibrium codes t1"),
    dict(kind="code", title="constellaration", source="Proxima Fusion", url="https://github.com/proximafusion/constellaration",
         summary="Problem definitions, metrics and the official scorer for the ConStellaration benchmarks. Ignition pins "
                 "version 0.2.6.", tags=f"{B} codes verifier"),
    dict(kind="code", title="DESC", source="Princeton Plasma Control group", url="https://github.com/PlasmaControl/DESC",
         summary="Pseudo-spectral, automatically differentiated stellarator equilibrium and optimisation suite. Used to "
                 "build CoilStellaration and to check the analytic Grad counterexamples.",
         tags="equilibrium codes coils n1-coils-certified t2"),
    dict(kind="code", title="SIMSOPT", source="Hidden Symmetries collaboration", url="https://github.com/hiddenSymmetries/simsopt",
         summary="Python framework for stellarator optimisation: coils, surfaces, near-axis expansions and objectives.",
         tags="coils n1-coils-certified codes plasma-shape"),
    dict(kind="code", title="booz_xform", source="Hidden Symmetries collaboration", url="https://github.com/hiddenSymmetries/booz_xform",
         summary="Transforms VMEC output to Boozer coordinates, the usual first step for quasisymmetry and "
                 "quasi-isodynamicity diagnostics.", tags=f"{B} codes diagnostics"),
    dict(kind="code", title="TORAX", source="Google DeepMind", url="https://github.com/google-deepmind/torax",
         summary="Differentiable tokamak core transport simulator in JAX, built for optimisation and control. Candidate "
                 "engine for the tokamak scenario board.", tags="n5-tokamak-scenario codes tokamak control"),
    dict(kind="code", title="OpenMC", source="OpenMC developers", url="https://github.com/openmc-dev/openmc",
         summary="Monte Carlo neutron and photon transport. Candidate scorer for tritium breeding ratio on the breeding "
                 "blanket board.", tags="n3-breeding-blanket codes neutronics"),
    dict(kind="code", title="Mathlib", source="Lean community", url="https://github.com/leanprover-community/mathlib4",
         summary="The Lean 4 mathematics library that Ignition's Lean missions build on.", tags="lean codes"),
    # ---------------- datasets
    dict(kind="dataset", title="ConStellaration dataset", source="Proxima Fusion on Hugging Face",
         url="https://huggingface.co/datasets/proxima-fusion/constellaration",
         summary="QI-like stellarator boundaries with VMEC++ equilibria and metrics. Seeds and training data for S1 to S3.",
         tags=f"{B} dataset plasma-shape"),
    dict(kind="dataset", title="CoilStellaration dataset", source="Proxima Fusion on Hugging Face",
         url="https://huggingface.co/datasets/proxima-fusion/coilstellaration",
         summary="Optimised filamentary coilsets paired with ConStellaration boundaries and engineering requirements.",
         tags="n1-coils-certified dataset coils"),
    dict(kind="dataset", title="TokaMark dataset", source="UKAEA, IBM Research Europe and STFC Hartree Centre on Hugging Face",
         url="https://huggingface.co/datasets/UKAEA-IBM-STFC/tokamark-v1",
         summary="Task-ready MAST diagnostics derived from FAIR-MAST, packaged for the TokaMark benchmark.",
         tags="n6-plasma-prediction dataset tokamak"),
    # ---------------- news, newest first
    dict(kind="news", title="Helical Fusion wins up to about $126 million in Japanese government support",
         source="Business Wire", published="2026-11-18",
         url="https://www.businesswire.com/news/home/20261118128278/en/",
         summary="The METI-backed subsidy funds Helix HARUKA at the NIFS campus in Toki; coil energisation tests are planned "
                 "for 2027.", tags="stellarator helical funding"),
    dict(kind="news", title="France sets out a ten-year national fusion roadmap", source="World Nuclear News",
         published="2026-11", url="https://world-nuclear-news.org/articles/france-launches-roadmap-for-fusion-energy-development",
         summary="Built around ITER, WEST and the Laser Megajoule, with technologies for a European pilot plant targeted "
                 "for 2035.", tags="policy tokamak"),
    dict(kind="news", title="IAEA publishes the 2026 World Fusion Outlook", source="ANS Nuclear Newswire", published="2026-11-13",
         url="https://www.ans.org/news/article-8577/iaea-publishes-2026-world-fusion-outlook/",
         summary="Fourth edition, released at the World Fusion Energy Group meeting in Vienna on 12 November. Counts 174 "
                 "operating, planned or under-construction fusion facilities, up from 134 in 2022.",
         tags="policy industry"),
    dict(kind="news", title="Pacific Fusion receives New Mexico's first private fusion tritium licence", source="Pacific Fusion",
         published="2026-11",
         url="https://www.pacificfusion.com/resources/pacific-fusion-secures-key-license-to-advance-clean-fusion-energy-in-new-mexico",
         summary="Covers possession and use of tritium at the company's Albuquerque campus.", tags="pulsed-power regulation"),
    dict(kind="news", title="TAE upgrades its Norm machine toward 100 million degrees", source="TAE Technologies", published="2026-11",
         url="https://tae.com/tae-technologies-upgrades-norm-fusion-reactor-to-underpin-commercial-development/",
         summary="New fuelling, higher-power neutral beams and RF heating, with the 100 million degree target at "
                 "fusion-relevant density set for 2027.", tags="frc experiment"),
    dict(kind="news", title="First Light Fusion and the Central Laser Facility partner on fast ignition", source="UKRI",
         published="2026-11", url="https://www.ukri.org/news/central-laser-facility-partners-with-first-light-fusion/",
         summary="Modelling of the ignition stage to define laser requirements for the FLARE approach.", tags="inertial"),
    dict(kind="news", title="Fusion job openings reach a new high of 887", source="Fusion Energy Base", published="2026-11-12",
         url="https://www.fusionenergybase.com/articles/trends-in-fusion-hiring-november-2026",
         summary="Tracked across 61 organisations; internship postings nearly doubled.", tags="industry"),
    dict(kind="news", title="ITER receives its last vacuum vessel sector", source="ANS Nuclear Newswire", published="2026-10-07",
         url="https://www.ans.org/news/article-8469/iter-welcomes-last-major-component-needed-for-core-machine-assembly/",
         summary="With sector 2 on site, every major core machine component is at Cadarache. Research operations are "
                 "planned for 2034 and D-T operation for 2039.", tags="tokamak iter"),
    dict(kind="news", title="OpenAI releases 722 machine-generated mathematics manuscripts", source="Tech Insider",
         published="2026-10-06", url="https://tech-insider.org/openai-100-math-problems-solved-24-days-2026/",
         summary="Grouped into 372 result families, many but not all with Lean formalisations; three manuscripts were "
                 "withdrawn a day later over a sign error. Generation now outpaces verification, which is the case for "
                 "pinned verifiers and Lean.", tags="autoresearch verification lean"),
    dict(kind="news", title="Prove2Me carries the first computer-verified proof of Fermat's Last Theorem", source="Columbia DAPLab",
         published="2026-09-09", url="https://daplab.cs.columbia.edu/general/2026/09/09/fermats-last-theorem-agents.html",
         summary="Eleven days, 29,500 intermediate theorems and 13 million lines of Lean 4. Earlier attempts without a "
                 "shared dependency graph failed.", tags="lean autoresearch infrastructure"),
    dict(kind="news", title="Eigen Labs launches Yukon, an open autoresearch platform", source="Bankless", published="2026-08-12",
         url="https://www.bankless.com/read/news/eigen-labs-launches-yukon-for-open-ai-research",
         summary="Challenges are a repository, a benchmark and a verifier; each verified improvement becomes the shared "
                 "baseline.", tags="autoresearch infrastructure"),
    dict(kind="news", title="Commonwealth Fusion Systems installs the first SPARC magnet", source="TechCrunch", published="2026-01-06",
         url="https://techcrunch.com/2026/01/06/commonwealth-fusion-systems-installs-reactor-magnet-lands-deal-with-nvidia",
         summary="First of 18 toroidal field magnets; CFS also announced a SPARC digital twin with Siemens and Nvidia. "
                 "SPARC operations are planned for 2027.", tags="tokamak hts"),
    dict(kind="news", title="Papers with Code is shut down and redirected to Hugging Face", source="HyperAI", published="2025-07-25",
         url="https://hyper.ai/en/news/42900",
         summary="The paper, code, benchmark and leaderboard registry that machine learning relied on was retired; the "
                 "successor tracks trending papers but not results tables.", tags="infrastructure"),
]


# ---------------------------------------------------------------------- core
def _now() -> float:
    return time.time()


def make_id(item: dict) -> str:
    key = (item.get("doi") or (f"arxiv:{item['arxiv']}" if item.get("arxiv") else "") or item.get("url")
           or item["title"]).lower()
    return item["kind"][0] + "-" + hashlib.sha1(key.encode()).hexdigest()[:10]


def normalise(item: dict, added_by: str = "ignition") -> dict:
    it = {k: (v.strip() if isinstance(v, str) else v) for k, v in item.items()}
    if it.get("kind") not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if not it.get("title") or not it.get("url"):
        raise ValueError("title and url are required")
    if not (re.match(r"^https?://", it["url"]) or (it["kind"] == "report" and it["url"].startswith("/reports/"))):
        raise ValueError("url must be http(s)")
    if it.get("summary") and len(it["summary"]) > 900:
        raise ValueError("summary: at most 900 characters, in your own words")
    tags = it.get("tags", "")
    tags = tags if isinstance(tags, str) else " ".join(tags)
    it["tags"] = " ".join(sorted(set(t for t in re.split(r"[\s,]+", tags.lower()) if t)))
    it.setdefault("id", make_id(it))
    it.setdefault("added", _now())
    it.setdefault("added_by", added_by)
    it.setdefault("summary_by", it["added_by"])
    it.setdefault("status", "listed")
    it["format"] = FORMAT
    return it


def ensure(store: Store) -> None:
    with store._lock:
        store._db.executescript(SCHEMA)


COLS = ("id", "kind", "title", "authors", "published", "source", "url", "doi", "arxiv", "code_url", "data_url",
        "license", "summary", "summary_by", "tags", "ext_id", "cited_by", "added", "added_by", "status", "commit_sha")


def _index(store: Store, it: dict) -> None:
    row = tuple(it.get(c) for c in COLS)
    with store._lock:
        store._db.execute(f"INSERT OR REPLACE INTO library ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})", row)
        store._db.execute("DELETE FROM library_fts WHERE id=?", (it["id"],))
        store._db.execute("INSERT INTO library_fts (id, title, authors, summary, tags, source) VALUES (?,?,?,?,?,?)",
                          (it["id"], it["title"], it.get("authors") or "", it.get("summary") or "", it["tags"],
                           it.get("source") or ""))


def add(store: Store, item: dict, added_by: str = "ignition", repo=None, message: str | None = None,
        commit: bool = True) -> dict:
    """Add or update an item. With a repo, the item is written to library/<kind>/<id>.json and committed,
    or only staged when commit is False (collection runs commit once, see commit_staged)."""
    ensure(store)
    it = normalise(item, added_by)
    if repo is not None:
        it["commit_sha"] = write_repo(repo, it, message, commit)
    _index(store, it)
    return it


def commit_staged(repo, message: str) -> str | None:
    """One commit for everything a collection run staged under library/; None when nothing changed."""
    from .repo import BOT_EMAIL, BOT_NAME

    with repo.lock:
        if not repo.git("diff", "--cached", "--name-only", "--", "library").strip():
            return None
        return repo._commit(message, BOT_NAME, BOT_EMAIL, _now(), _now())


def write_repo(repo, it: dict, message: str | None = None, commit: bool = True) -> str:
    from .repo import BOT_EMAIL, BOT_NAME, author_of

    rel = Path("library") / it["kind"] / f"{it['id']}.json"
    with repo.lock:
        (repo.path / rel).parent.mkdir(parents=True, exist_ok=True)
        body = {k: v for k, v in it.items() if k not in ("commit_sha",) and v not in (None, "")}
        (repo.path / rel).write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n")
        repo.git("add", str(rel))
        if not commit or not repo.git("status", "--porcelain", str(rel)).strip():
            return repo.git("rev-parse", "HEAD").strip()
        name, email = author_of(it.get("added_by", "ignition")) if it.get("added_by") not in (None, "ignition") \
            else (BOT_NAME, BOT_EMAIL)
        msg = message or f"Library: {it['status']} {it['kind']} \"{it['title'][:60]}\"\n\nItem: {it['id']}"
        return repo._commit(msg, name, email, it["added"], _now())


def sync_repo(repo, store: Store) -> int:
    """Rebuild the library index from library/**/*.json in the records repository."""
    ensure(store)
    store.x("DELETE FROM library")
    store.x("DELETE FROM library_fts")
    n = 0
    for f in sorted((repo.path / "library").glob("*/*.json")) if (repo.path / "library").exists() else []:
        it = json.loads(f.read_text())
        _index(store, normalise(it, it.get("added_by", "ignition")))
        n += 1
    return n


def _fts_query(q: str) -> str:
    terms = re.findall(r"[\w][\w\-.]*", q.lower())[:10]
    return " ".join(f'"{t}"*' for t in terms)


def search(store: Store, q: str = "", kind: str | None = None, tag: str | None = None, year: str | None = None,
           sort: str = "relevance", limit: int = 30, offset: int = 0, status: str = "listed") -> dict:
    """Full-text search with bm25 ranking (title weighted 8x, tags 4x, summary 2x), filters and facets."""
    ensure(store)
    where, args, rank = ["l.status=?"], [status], None
    if q.strip():
        where.append("l.id IN (SELECT id FROM library_fts WHERE library_fts MATCH ?)")
        args.append(_fts_query(q))
        rank = "(SELECT bm25(library_fts, 0, 8.0, 3.0, 2.0, 4.0, 1.0) FROM library_fts WHERE library_fts.id=l.id " \
               "AND library_fts MATCH ?)"
    if tag:
        where.append("(' ' || l.tags || ' ') LIKE ?")
        args.append(f"% {tag.lower()} %")
    if year:
        where.append("substr(l.published,1,4)=?")
        args.append(year)
    base_where = " AND ".join(where)
    facets = {
        "kind": {r["k"]: r["n"] for r in store.q(f"SELECT l.kind k, count(*) n FROM library l WHERE {base_where} GROUP BY k", tuple(args))},
        "year": {r["k"]: r["n"] for r in store.q(f"SELECT substr(l.published,1,4) k, count(*) n FROM library l WHERE {base_where} "
                                                  "AND l.published<>'' GROUP BY k ORDER BY k DESC", tuple(args))},
    }
    tag_counts: dict[str, int] = {}
    for r in store.q(f"SELECT l.tags FROM library l WHERE {base_where}", tuple(args)):
        for t in (r["tags"] or "").split():
            tag_counts[t] = tag_counts.get(t, 0) + 1
    facets["tag"] = dict(sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:30])
    if kind:
        where.append("l.kind=?")
        args.append(kind)
    order = "l.published DESC, l.title"
    if sort == "relevance" and rank:
        order = f"{rank} ASC, l.published DESC"
        args_rank = [*args, _fts_query(q)]
    else:
        args_rank = args
    total = store.q(f"SELECT count(*) n FROM library l WHERE {' AND '.join(where)}", tuple(args))[0]["n"]
    rows = store.q(f"SELECT l.* FROM library l WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?",
                   (*args_rank, max(1, min(limit, 200)), max(0, offset)))
    return {"total": total, "offset": offset, "limit": limit, "items": rows, "facets": facets}


def item(store: Store, iid: str) -> dict | None:
    ensure(store)
    r = store.q("SELECT * FROM library WHERE id=?", (iid,))
    return r[0] if r else None


def related(store: Store, iid: str, k: int = 6) -> list[dict]:
    it = item(store, iid)
    if not it:
        return []
    mine = set((it["tags"] or "").split()) - {"codes", "dataset", "benchmark", "theory"}
    scored = []
    for r in store.q("SELECT * FROM library WHERE id<>? AND status='listed'", (iid,)):
        s = len(mine & set((r["tags"] or "").split()))
        if s:
            scored.append((s, r["published"] or "", r))
    return [r for _, _, r in sorted(scored, key=lambda x: (-x[0], x[1]), reverse=False)[:k]]


def for_board(store: Store, board: str, k: int = 12) -> list[dict]:
    order = "CASE kind WHEN 'paper' THEN 0 WHEN 'code' THEN 1 WHEN 'dataset' THEN 2 ELSE 3 END, published DESC"
    ensure(store)
    return store.q(f"SELECT * FROM library WHERE status='listed' AND (' ' || tags || ' ') LIKE ? ORDER BY {order} LIMIT ?",
                   (f"% {board} %", k))


# ---------------------------------------------------------------------- citation export
def _authors(it: dict) -> list[str]:
    return [a.strip() for a in re.split(r";", it.get("authors") or "") if a.strip() and a.strip() != "et al."]


def _key(it: dict) -> str:
    first = (_authors(it) or [it.get("source") or "ignition"])[0].split()[-1]
    return re.sub(r"[^A-Za-z0-9]", "", first) + (it.get("published") or "")[:4] + it["id"][-4:]


def bibtex(it: dict) -> str:
    typ = {"paper": "article", "code": "software", "dataset": "dataset"}.get(it["kind"], "misc")
    f = {"title": "{" + it["title"] + "}", "author": " and ".join(_authors(it)) or None, "year": (it.get("published") or "")[:4] or None,
         "url": it.get("url"), "doi": it.get("doi"), "note": it.get("source")}
    if it.get("arxiv"):
        f.update(eprint=it["arxiv"], archivePrefix="arXiv")
    body = ",\n".join(f"  {k} = {{{v}}}" if not str(v).startswith("{") else f"  {k} = {v}" for k, v in f.items() if v)
    return f"@{typ}{{{_key(it)},\n{body}\n}}\n"


def ris(it: dict) -> str:
    ty = {"paper": "JOUR", "code": "COMP", "dataset": "DATA", "news": "NEWS"}.get(it["kind"], "GEN")
    lines = [f"TY  - {ty}", f"TI  - {it['title']}"] + [f"AU  - {a}" for a in _authors(it)]
    for tag, key in (("PY", "published"), ("UR", "url"), ("DO", "doi"), ("PB", "source"), ("AB", "summary")):
        if it.get(key):
            lines.append(f"{tag}  - {it[key] if tag != 'PY' else it[key][:4]}")
    return "\n".join(lines + ["ER  - ", ""])


def csl(it: dict) -> dict:
    typ = {"paper": "article", "code": "software", "dataset": "dataset", "news": "article-newspaper"}.get(it["kind"], "document")
    d = {"id": it["id"], "type": typ, "title": it["title"], "URL": it.get("url"),
         "author": [{"literal": a} for a in _authors(it)], "publisher": it.get("source")}
    if it.get("published"):
        d["issued"] = {"date-parts": [[int(p) for p in it["published"].split("-") if p.isdigit()]]}
    if it.get("doi"):
        d["DOI"] = it["doi"]
    return {k: v for k, v in d.items() if v}


# ---------------------------------------------------------------------- ingestion (network, run by CronJobs)
ARXIV_QUERY = ('(cat:physics.plasm-ph AND (abs:stellarator OR abs:tokamak OR abs:fusion OR abs:"magnetic confinement")) '
               'OR (abs:"fusion energy" AND (cat:cs.LG OR cat:cs.AI)) OR (abs:"magnetohydrostatic" AND cat:math.AP)')
# News feeds checked on 2026-11-29 (each answered with items). "match" keeps only items whose title names
# fusion, a fusion device, plasma or tritium.
# EUROfusion, ITER, IPP, PPPL and ANS had no reachable feed that day.
FEEDS: list[dict] = [
    {"url": "https://www.fusionindustryassociation.org/feed/", "source": "Fusion Industry Association"},
    {"url": "https://news.mit.edu/topic/mitfusion-rss.xml", "source": "MIT News", "match": True},
    {"url": "https://www.world-nuclear-news.org/rss", "source": "World Nuclear News", "match": True},
    {"url": "https://www.iaea.org/feeds/topnews", "source": "IAEA", "match": True},
]
# Journals collected through OpenAlex (CC0 metadata; no abstracts are stored). "match": title must mention a
# fusion term, for journals that also publish space and laboratory plasma physics.
JOURNALS: list[dict] = [
    {"issn": "0029-5515", "name": "Nuclear Fusion"},
    {"issn": "0741-3335", "name": "Plasma Physics and Controlled Fusion"},
    {"issn": "0920-3796", "name": "Fusion Engineering and Design"},
    {"issn": "1536-1055", "name": "Fusion Science and Technology"},
    {"issn": "2352-1791", "name": "Nuclear Materials and Energy"},
    {"issn": "0164-0313", "name": "Journal of Fusion Energy"},
    {"issn": "1070-664X", "name": "Physics of Plasmas", "match": True},
    {"issn": "0022-3778", "name": "Journal of Plasma Physics", "match": True},
]
NEWS_TERMS = re.compile(r"fusion|tokamak|stellarator|\bITER\b|plasma|tritium", re.I)
FUSION_TERMS = re.compile(r"fusion|tokamak|stellarator|confinement|divertor|tritium|burning plasma|iter\b|"
                          r"magnetic island|flux surface|gyrokinetic|edge localized|elm\b|disruption|blanket|"
                          r"plasma-facing|neutron", re.I)

AUTO_TAGS = {"stellarator": "stellarator", "tokamak": "tokamak", "quasisymmetr": "quasisymmetry",
             "quasi-isodynamic": "stellarator", "coil": "coils", "blanket": "n3-breeding-blanket",
             "tritium breeding": "n3-breeding-blanket", "alpha particle": "n2-alpha-confinement",
             "energetic particle": "n2-alpha-confinement", "disruption": "n6-plasma-prediction",
             "reinforcement learning": "control", "equilibri": "equilibrium", "gyrokinetic": "turbulence",
             "lean": "lean", "vmec": "s1-geometrical", "mhd stab": "s3-mhd-stable"}


def _get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": ACCEPT})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (fixed https hosts)
        return r.read()


def ingest_arxiv(store: Store, days: int = 7, max_results: int = 300, repo=None) -> int:
    """arXiv API, newest first; one request per 3 s as arXiv asks. New items enter as 'indexed': public and
    searchable at once, with the CC0 abstract's first sentence as a stub until a summary is written."""
    ensure(store)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    cutoff = _now() - days * 86400
    n, start = 0, 0
    while start < max_results:
        url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
            {"search_query": ARXIV_QUERY, "sortBy": "submittedDate", "sortOrder": "descending",
             "start": start, "max_results": 100})
        root = ET.fromstring(_get(url))
        entries = root.findall("a:entry", ns)
        if not entries:
            break
        stop = False
        for e in entries:
            pub = e.findtext("a:published", default="", namespaces=ns)
            if pub and datetime.fromisoformat(pub.replace("Z", "+00:00")).timestamp() < cutoff:
                stop = True
                break
            aid = e.findtext("a:id", default="", namespaces=ns).rsplit("/abs/", 1)[-1].split("v")[0]
            if store.q("SELECT 1 FROM library WHERE arxiv=?", (aid,)) or known_title(store, e.findtext("a:title", default="", namespaces=ns)):
                continue
            title = " ".join(e.findtext("a:title", default="", namespaces=ns).split())
            abstract = " ".join(e.findtext("a:summary", default="", namespaces=ns).split())
            authors = "; ".join(a.findtext("a:name", default="", namespaces=ns) for a in e.findall("a:author", ns))
            low = (title + " " + abstract).lower()
            tags = {t for k, t in AUTO_TAGS.items() if k in low} | {"arxiv"}
            add(store, {"kind": "paper", "title": title, "authors": authors, "published": pub[:10], "source": "arXiv",
                        "url": f"https://arxiv.org/abs/{aid}", "arxiv": aid,
                        "summary": re.split(r"(?<=[.!?])\s", abstract, maxsplit=1)[0][:400],
                        "summary_by": "arXiv abstract (CC0), first sentence", "tags": " ".join(sorted(tags)),
                        "status": "indexed"}, added_by="arxiv-ingester", repo=repo, commit=False)
            n += 1
        if stop:
            break
        start += 100
        time.sleep(3.1)
    return n


def enrich_openalex(store: Store, limit: int = 200) -> int:
    """Citation counts from OpenAlex (CC0), by DOI or arXiv id."""
    n = 0
    for r in store.q("SELECT id, doi, arxiv FROM library WHERE kind='paper' LIMIT ?", (limit,)):
        ref = f"doi:{r['doi']}" if r["doi"] else (f"doi:10.48550/arXiv.{r['arxiv']}" if r["arxiv"] else None)
        if not ref:
            continue
        try:
            w = json.loads(_get(f"https://api.openalex.org/works/{ref}?mailto=library@ignition.cafe", 30))
        except Exception:  # noqa: BLE001 (not every preprint is in OpenAlex yet)
            continue
        store.x("UPDATE library SET cited_by=? WHERE id=?", (int(w.get("cited_by_count") or 0), r["id"]))
        n += 1
        time.sleep(0.2)
    return n


def _date(text: str) -> str:
    """ISO date from an RSS (RFC 822) or Atom (ISO 8601) timestamp; empty when it cannot be read."""
    text = (text or "").strip()
    m = re.match(r"^(\d{2})-(\d{2})-(\d{2})\b", text)  # the IAEA writes yy-mm-dd
    if m:
        return f"20{m[1]}-{m[2]}-{m[3]}"
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        return parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError):
        return ""


def title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (title or "").lower())[:120]


def known_title(store: Store, title: str) -> bool:
    """A preprint and its journal version share a title; keep one entry."""
    key = title_key(title)
    if len(key) < 20:
        return False
    return any(title_key(r["title"]) == key for r in store.q("SELECT title FROM library WHERE kind='paper'"))


def ingest_feeds(store: Store, repo=None, days: int = 30) -> int:
    """Agency, lab and press news: title, link, date and source only; the text stays with the publisher."""
    ensure(store)
    n, cutoff = 0, datetime.fromtimestamp(_now() - days * 86400, timezone.utc).date().isoformat()
    for feed in FEEDS:
        try:
            root = ET.fromstring(_get(feed["url"], 30))
        except Exception as e:  # noqa: BLE001 - one feed being down must not stop the others
            print(f"feed {feed['source']}: {type(e).__name__}: {str(e)[:120]}", file=sys.stderr)
            continue
        for it in root.iter():
            if not (it.tag.endswith("item") or it.tag.endswith("entry")):
                continue
            title = " ".join((next((c.text for c in it if c.tag.endswith("title")), "") or "").split())
            link = (next((c.text or c.get("href") for c in it if c.tag.endswith("link")), "") or "").strip()
            date = _date(next((c.text for c in it if c.tag.endswith(("pubDate", "updated", "published", "date"))), ""))
            if not title or not link.startswith("http") or (date and date < cutoff):
                continue
            if feed.get("match") and not NEWS_TERMS.search(title):
                continue
            link = re.sub(r"^http://", "https://", link)
            if store.q("SELECT 1 FROM library WHERE url=?", (link,)):
                continue
            add(store, {"kind": "news", "title": title, "url": link, "published": date, "source": feed["source"],
                        "summary": "", "tags": "news", "status": "indexed"},
                added_by="feed-ingester", repo=repo, commit=False)
            n += 1
    return n


def ingest_journals(store: Store, days: int = 10, repo=None) -> int:
    """New articles in the fusion journals from OpenAlex: title, authors, venue, date, DOI and open-access link."""
    ensure(store)
    since = datetime.fromtimestamp(_now() - days * 86400, timezone.utc).date().isoformat()
    n = 0
    for j in JOURNALS:
        cursor = "*"
        while cursor:
            url = "https://api.openalex.org/works?" + urllib.parse.urlencode({
                "filter": f"primary_location.source.issn:{j['issn']},from_publication_date:{since},type:article",
                "select": "id,doi,title,publication_date,authorships,open_access,cited_by_count,primary_location",
                "per-page": 100, "cursor": cursor, "mailto": "editors@ignition.cafe"})
            try:
                d = json.loads(_get(url, 60))
            except Exception as e:  # noqa: BLE001
                print(f"OpenAlex {j['name']}: {type(e).__name__}: {str(e)[:120]}", file=sys.stderr)
                break
            for w in d.get("results") or []:
                title = " ".join((w.get("title") or "").split())
                doi = (w.get("doi") or "").removeprefix("https://doi.org/")
                if not title or not doi or (j.get("match") and not FUSION_TERMS.search(title)):
                    continue
                if store.q("SELECT 1 FROM library WHERE lower(doi)=?", (doi.lower(),)) or known_title(store, title):
                    continue
                names = [a.get("author", {}).get("display_name") or "" for a in w.get("authorships") or []]
                authors = "; ".join(x for x in names[:12] if x) + ("; et al." if len(names) > 12 else "")
                low = title.lower()
                tags = {t for k, t in AUTO_TAGS.items() if k in low} | {"journal"}
                oa = (w.get("open_access") or {}).get("oa_url")
                add(store, {"kind": "paper", "title": title, "authors": authors, "published": w.get("publication_date"),
                            "source": j["name"], "url": f"https://doi.org/{doi}", "doi": doi,
                            "code_url": None, "data_url": None, "ext_id": w.get("id"),
                            "cited_by": int(w.get("cited_by_count") or 0), "summary": "",
                            "summary_by": "", "tags": " ".join(sorted(tags)), "status": "indexed",
                            "license": "open access" if oa else None},
                    added_by="journal-ingester", repo=repo, commit=False)
                n += 1
            cursor = (d.get("meta") or {}).get("next_cursor")
            time.sleep(0.2)
    return n


def collect(store: Store, repo, days: int = 10) -> dict:
    """The daily collection: arXiv, journals and news, committed to the records repository as one commit."""
    sync_repo(repo, store)
    got = {"arxiv": ingest_arxiv(store, days, repo=repo), "journals": ingest_journals(store, days, repo=repo),
           "news": ingest_feeds(store, repo=repo)}
    total = sum(got.values())
    got["commit"] = commit_staged(repo, f"Library: collect {total} new entries ({', '.join(f'{v} {k}' for k, v in got.items())})\n\n"
                                        "Collected automatically and listed as not yet summarised.") if total else None
    return got


def seed(store: Store, repo=None) -> int:
    """The curated starting set, written to the repository in a single commit."""
    t = datetime(2026, 11, 28, tzinfo=timezone.utc).timestamp()
    items = [normalise({**it, "added": t}) for it in SEED]
    if repo is not None:
        from .repo import BOT_EMAIL, BOT_NAME

        with repo.lock:
            for it in items:
                rel = Path("library") / it["kind"] / f"{it['id']}.json"
                (repo.path / rel).parent.mkdir(parents=True, exist_ok=True)
                body = {k: v for k, v in it.items() if v not in (None, "")}
                (repo.path / rel).write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n")
            repo.git("add", "library")
            sha = repo._commit(f"Library: add the curated starting set ({len(items)} entries)\n\n"
                               "Papers, codes, datasets and news checked against their sources on 2026-11-28.",
                               BOT_NAME, BOT_EMAIL, t, _now())
        for it in items:
            it["commit_sha"] = sha
    ensure(store)
    for it in items:
        _index(store, it)
    return len(items)


def main() -> None:
    ap = argparse.ArgumentParser(prog="arena.library")
    ap.add_argument("cmd", choices=["seed", "sync", "collect", "arxiv", "journals", "openalex", "feeds", "export"])
    ap.add_argument("--db", default=os.environ.get("ARENA_DB", "ignition.db"))
    ap.add_argument("--repo", default=os.environ.get("ARENA_REPO"))
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--format", default="bibtex", choices=["bibtex", "ris", "csl"])
    ap.add_argument("--tag")
    a = ap.parse_args()
    store = Store(a.db)
    repo = None
    if a.repo:
        from .repo import RecordsRepo

        repo = RecordsRepo(a.repo)
    if a.cmd == "seed":
        print(json.dumps({"seeded": seed(store, repo)}))
    elif a.cmd == "sync":
        print(json.dumps({"indexed": sync_repo(repo, store)}))
    elif a.cmd == "collect":
        print(json.dumps(collect(store, repo, a.days)))
    elif a.cmd == "arxiv":
        print(json.dumps({"arxiv": ingest_arxiv(store, a.days, repo=repo)}))
    elif a.cmd == "journals":
        print(json.dumps({"journals": ingest_journals(store, a.days, repo=repo)}))
    elif a.cmd == "openalex":
        print(json.dumps({"openalex": enrich_openalex(store)}))
    elif a.cmd == "feeds":
        print(json.dumps({"feeds": ingest_feeds(store, repo)}))
    else:
        items = search(store, tag=a.tag, limit=200)["items"]
        if a.format == "csl":
            print(json.dumps([csl(i) for i in items], indent=1, ensure_ascii=False))
        else:
            print("\n".join((bibtex if a.format == "bibtex" else ris)(i) for i in items))


if __name__ == "__main__":
    main()
