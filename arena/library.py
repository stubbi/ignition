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
LIBRARY_NAME, LIBRARY_EMAIL = "Ignition library", "library@ignition.cafe"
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
                 "scored with VMEC++ equilibria. Ignition's verifier runs the benchmark's frozen version, "
                 "constellaration 0.2.6.",
         tags=f"{B} plasma-shape benchmark stellarator"),
    dict(kind="paper", title="CoilStellaration: A Dataset and Benchmark for Engineering-Aware Stellarator Coilset Generation",
         authors="J.-H. Ewers; S. A. Cadena; N. Foppiani; A. Merlo", published="2026-11", source="arXiv (Proxima Fusion)",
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
         summary="Fourteen tasks on 39 harmonised signals from 11,573 MAST shots, built on the FAIR-MAST open data. No task "
                 "scores a disruption forecast. Basis of the planned plasma-prediction track.",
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
                 "is left open, which is what Ignition's problem P11 asks for.",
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
         summary="The Lean 4 mathematics library that Ignition's Lean problems build on.", tags="lean codes"),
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
    dict(kind="news", title="Pacific Fusion receives a radioactive materials licence for its New Mexico campus",
         source="Pacific Fusion",
         published="2026-11",
         url="https://www.pacificfusion.com/resources/pacific-fusion-secures-key-license-to-advance-clean-fusion-energy-in-new-mexico",
         summary="The company describes it as the first radioactive materials licence New Mexico has issued to a private "
                 "fusion company; it covers the Albuquerque campus.", tags="pulsed-power regulation"),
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
    """One commit for everything a collection run staged under library/; None when nothing changed. The library
    collector is its author, so the history says which program added an entry."""
    with repo.lock:
        if not repo.git("diff", "--cached", "--name-only", "--", "library").strip():
            return None
        return repo._commit(message, LIBRARY_NAME, LIBRARY_EMAIL, _now(), _now())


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


# ---------------------------------------------------------------------- which problems an entry bears on
# Tags that name a problem's track or an earlier internal id say so directly; otherwise specific terms in the title,
# summary and tags decide. Terms are chosen to be specific: a word that also appears in unrelated work (transport,
# prediction, material) is only used inside a phrase. tests/test_knowledge.py pins the rule with examples.
PROBLEM_TAGS = {"s1-geometrical": "P1", "s2-simple-to-build": "P1", "s3-mhd-stable": "P1", "n1-coils-certified": "P4",
                "n2-alpha-confinement": "P2", "n3-breeding-blanket": "P8", "n5-tokamak-scenario": "P6",
                "n6-plasma-prediction": "P7", "lean-grad-small-n": "P11", "lean-quasisymmetry": "P12"}
PROBLEM_TERMS = {
    "P1": r"quasi-?isodynamic|stellarator (?:optimi[sz]\w*|design|boundar\w*)|constellaration|plasma boundar\w*",
    "P2": r"alpha[- ]particle|energetic[- ]particle|fast[- ](?:ion|particle)s?\b|collisionless (?:orbit|loss)",
    "P3": r"turbulen\w*|gyrokinetic|anomalous transport|\bITG\b|trapped[- ]electron mode|heat transport",
    "P4": r"\bcoils?\b|coil ?sets?|winding surface|\bHTS\b|high[- ]temperature supercond\w*|superconducting magnet|"
          r"toroidal field magnet",
    "P5": r"divertor|power exhaust|scrape[- ]off|\bdetach\w*|plasma[- ]facing|heat (?:load|flux)e?s? (?:on|to|at)",
    "P6": r"operating scenario|plasma scenario|ramp[- ]up|current drive|burn control|\bH-mode\b|pedestal",
    "P7": r"disruption|plasma prediction|surrogate model|digital twin|predict\w* (?:of )?(?:the )?plasma",
    "P8": r"tritium|breeding|blanket|fuel cycle",
    "P9": r"irradiat\w*|neutron damage|displacement damage|\btungsten\b|structural material|reduced[- ]activation|"
          r"embrittl\w*|helium bubble|fusion materials?",
    "P10": r"cost of electricity|levelized|\bLCOE\b|cost model|capital cost|plant cost|fusion economics",
    "P11": r"grad'?s conjecture|magnetohydrostatic|(?:three-dimensional|3-?d) (?:mhd |ideal-mhd )?equilibri\w*|"
           r"nested (?:flux )?surfaces|force[- ]free",
    "P12": r"quasi-?symmetr\w*|quasi-?helical|quasi-?axisymmetr\w*",
}
_TERMS = {pid: re.compile(rx, re.I) for pid, rx in PROBLEM_TERMS.items()}
TAG_LABELS = {"s1-geometrical": "P1, track S1", "s2-simple-to-build": "P1, track S2", "s3-mhd-stable": "P1, track S3",
              "n1-coils-certified": "P4, coils", "n2-alpha-confinement": "P2, alpha particles",
              "n3-breeding-blanket": "P8, breeding blanket", "n5-tokamak-scenario": "P6, operating scenario",
              "n6-plasma-prediction": "P7, plasma prediction", "lean-grad-small-n": "P11, Lean",
              "lean-quasisymmetry": "P12, Lean", "hts": "HTS magnets", "frc": "field-reversed configuration",
              "iter": "ITER", "autoresearch": "automated research", "codes": "code"}
HIDDEN_TAGS = {"t1", "t2", "journal", "arxiv", "news", "dataset", "verifier"}


def problems_for(it: dict) -> list[str]:
    """The Ignition Problems an entry bears on, in problem order."""
    tags = (it.get("tags") or "").split()
    found = {PROBLEM_TAGS[t] for t in tags if t in PROBLEM_TAGS}
    text = " ".join(str(it.get(k) or "") for k in ("title", "summary")) + " " + " ".join(tags)
    found |= {pid for pid, rx in _TERMS.items() if rx.search(text)}
    return sorted(found, key=lambda p: int(p[1:]))


def tag_list(it: dict) -> list[dict]:
    """Tags a reader can understand, with problems first."""
    out = [{"tag": f"problem:{p}", "label": p} for p in problems_for(it)]
    out += [{"tag": t, "label": TAG_LABELS.get(t, t.replace("-", " "))} for t in (it.get("tags") or "").split()
            if t not in HIDDEN_TAGS and not (t in PROBLEM_TAGS and not t.startswith("s"))]
    return out


def for_problem(store: Store, pid: str, k: int = 12) -> list[dict]:
    """Entries that bear on a problem: summarised ones first (papers, codes, datasets, then news), then the newest
    not yet summarised."""
    ensure(store)
    rows = [r for r in store.q("SELECT * FROM library WHERE status IN ('listed', 'indexed') AND kind<>'report'")
            if pid in problems_for(r)]
    kind_order = {"paper": 0, "code": 1, "dataset": 2, "news": 3}
    newest = sorted(rows, key=lambda r: r["published"] or "", reverse=True)
    listed = sorted((r for r in newest if r["status"] == "listed"), key=lambda r: kind_order.get(r["kind"], 4))
    new = [r for r in newest if r["status"] != "listed"]
    return (listed + new)[:k]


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
# Not references: adverts for jobs, internships, events and newsletters that some feeds carry.
NOT_REFERENCE = re.compile(r"\b(?:intern(?:ship)?s?|vacanc(?:y|ies)|careers? fairs?|webinars?|"
                           r"register (?:now|today)|call for (?:applications|abstracts|papers|nominations))\b", re.I)
TRACKING = re.compile(r"^(?:utm_\w+|mc_cid|mc_eid|fbclid|gclid|_hsenc|_hsmi|mkt_tok|icid|cmpid)$", re.I)
PUBLISHERS = {"economist.com": "The Economist", "asia.nikkei.com": "Nikkei Asia", "nikkei.com": "Nikkei",
              "tehrantimes.com": "Tehran Times", "world-nuclear-news.org": "World Nuclear News",
              "ans.org": "ANS Nuclear Newswire", "reuters.com": "Reuters", "bloomberg.com": "Bloomberg",
              "ft.com": "Financial Times", "nature.com": "Nature", "science.org": "Science", "iaea.org": "IAEA",
              "iter.org": "ITER", "energy.gov": "US Department of Energy", "techcrunch.com": "TechCrunch",
              "bbc.co.uk": "BBC", "bbc.com": "BBC", "nytimes.com": "The New York Times", "wsj.com": "The Wall Street Journal",
              "theguardian.com": "The Guardian", "physicsworld.com": "Physics World", "news.mit.edu": "MIT News",
              "fusionindustryassociation.org": "Fusion Industry Association", "cnbc.com": "CNBC",
              "washingtonpost.com": "The Washington Post", "axios.com": "Axios", "neimagazine.com": "Nuclear Engineering International",
              "interestingengineering.com": "Interesting Engineering", "nucnet.org": "NucNet",
              "businesswire.com": "Business Wire", "prnewswire.com": "PR Newswire", "thefusionreport.substack.com": "The Fusion Report"}


def clean_url(url: str) -> str:
    """https, and without tracking parameters (newsletter and campaign ids)."""
    u = urllib.parse.urlsplit(re.sub(r"^http://", "https://", (url or "").strip()))
    q = [(k, v) for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if not TRACKING.match(k)]
    return urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, urllib.parse.urlencode(q), ""))


def url_key(url: str) -> str:
    """Two links to the same page compare equal: no scheme, no www, no trailing slash, no tracking."""
    u = urllib.parse.urlsplit(clean_url(url))
    return (u.netloc.lower().removeprefix("www.") + u.path.rstrip("/") + ("?" + u.query if u.query else "")).lower()


def publisher(url: str, fallback: str) -> str:
    """Who published a linked page: a feed that collects other outlets' articles is not their source."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")
    for h in sorted(PUBLISHERS, key=len, reverse=True):
        if host == h or host.endswith("." + h):
            return PUBLISHERS[h]
    return host or fallback


GENERIC = frozenset("""fusion energy nuclear power plasma first world worlds national government industry program
programme news week says machine machines reactor reactors startup start selected launches launch unveils announces
releases release strategy roadmap development market framework convening secures licence license campus about working
could needed would will with from that this their into over after more than year years plans plan heat gets tech
technology company companies global international research science scientists major new key million millions
billion billions degrees support wins record records""".split())


def story_words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (title or "").lower().replace("’", "'")) if len(w) >= 4
            and w not in GENERIC and not w.isdigit()}


def same_story(a: dict, b: dict, days: int = 3) -> bool:
    """Two news items about one event: the same page, the same title, or a distinctive word in common within a
    few days (France, IAEA, Helical; not fusion or energy). Different outlets' coverage counts as one entry."""
    if url_key(a["url"]) == url_key(b["url"]):
        return True
    ta, tb = title_key(a["title"]), title_key(b["title"])
    if len(ta) >= 20 and ta == tb:
        return True
    def day(v: str):
        v = (v or "")[:10]
        try:
            return datetime.fromisoformat(v if len(v) == 10 else v + "-15")  # a month alone: its middle
        except ValueError:
            return None

    da, db = day(a.get("published")), day(b.get("published"))
    if da is None or db is None:
        return False
    exact = len((a.get("published") or "")[:10]) == 10 and len((b.get("published") or "")[:10]) == 10
    near_in_time = abs((da - db).days) <= days if exact else (a.get("published") or "")[:7] == (b.get("published") or "")[:7]
    return near_in_time and bool(story_words(a["title"]) & story_words(b["title"]))


def known_news(store: Store, url: str, title: str, published: str = "") -> bool:
    new = {"url": url, "title": title, "published": published}
    return any(same_story(new, r) for r in store.q("SELECT url, title, published FROM library WHERE kind='news'"))


def _license(w: dict) -> str | None:
    """The licence OpenAlex records for the open copy (cc-by -> CC BY); open access alone is not a licence."""
    lic = ((w.get("best_oa_location") or {}).get("license") or (w.get("primary_location") or {}).get("license") or "")
    return lic.upper().replace("CC-", "CC ").replace("-", " ") if lic.startswith("cc") else (lic or None)


def _byline(w: dict) -> str:
    """Authors as the paper prints them (raw_author_name), not OpenAlex's profile names."""
    names = [(a.get("raw_author_name") or (a.get("author") or {}).get("display_name") or "").strip()
             for a in w.get("authorships") or []]
    names = [x for x in names if x]
    return "; ".join(names[:12]) + ("; et al." if len(names) > 12 else "")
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


def _arxiv_snippet(abstract: str) -> str:
    """A bounded first-sentence stub, keeping initials and citation abbreviations.

    This is a conservative metadata heuristic, not a general sentence tokenizer.
    Bracketed citations and parenthetical examples may contain several periods.
    """
    text = " ".join(abstract.split())[:400]
    for boundary in re.finditer(r'''[.!?]["'’”)\]]*(?=\s|$)''', text):
        prefix = text[:boundary.end()]
        if prefix.count("(") > prefix.count(")") or prefix.count("[") > prefix.count("]"):
            continue
        if text[boundary.start()] == ".":
            word = re.search(r"([A-Za-z.]+)\.$", text[:boundary.start() + 1])
            following = text[boundary.end():].lstrip()
            if word:
                token = word[1]
                if re.fullmatch(r"(?:[A-Za-z]\.)+[A-Za-z]", token):  # e.g., i.e.
                    continue
                if re.fullmatch(r"[A-Z]", token) and following[:1].isupper():
                    continue
                if token.lower() in {"al", "fig", "eq", "ref", "dr", "prof"} and following[:1].islower():
                    continue
        return prefix
    return text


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
                        "summary": _arxiv_snippet(abstract),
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
            if (feed.get("match") and not NEWS_TERMS.search(title)) or NOT_REFERENCE.search(title):
                continue
            link = clean_url(link)
            if known_news(store, link, title, date):
                continue
            add(store, {"kind": "news", "title": title, "url": link, "published": date,
                        "source": publisher(link, feed["source"]),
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
                "select": "id,doi,title,publication_date,authorships,open_access,cited_by_count,primary_location,"
                          "best_oa_location",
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
                authors = _byline(w)
                low = title.lower()
                tags = {t for k, t in AUTO_TAGS.items() if k in low} | {"journal"}
                add(store, {"kind": "paper", "title": title, "authors": authors, "published": w.get("publication_date"),
                            "source": j["name"], "url": f"https://doi.org/{doi}", "doi": doi,
                            "code_url": None, "data_url": None, "ext_id": w.get("id"),
                            "cited_by": int(w.get("cited_by_count") or 0), "summary": "",
                            "summary_by": "", "tags": " ".join(sorted(tags)), "status": "indexed",
                            "license": _license(w)},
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


def repair(store: Store, repo) -> dict:
    """Bring collected entries up to the current rules in one commit: bylines and licences from OpenAlex, clean
    links and the real publisher for news, one entry per story (other outlets kept as `also`), no adverts.
    Curated entries are kept and only gain `also` links."""
    files = {}
    for f in sorted((repo.path / "library").glob("*/*.json")):
        d = json.loads(f.read_text())
        files[d["id"]] = (f, d)
    touched, removed = set(), []
    for iid, (f, d) in list(files.items()):
        if d.get("status") != "indexed":
            continue
        if d.get("license") == "open access":
            d.pop("license"); touched.add(iid)
        if d["kind"] == "news":
            url = clean_url(d["url"])
            src = publisher(url, d.get("source") or "")
            if (url, src) != (d["url"], d.get("source")):
                d["url"], d["source"] = url, src; touched.add(iid)
            if NOT_REFERENCE.search(d["title"]):
                removed.append(iid)
    news = sorted((d for iid, (f, d) in files.items() if d["kind"] == "news" and iid not in removed),
                  key=lambda d: (d.get("status") != "listed", d.get("added") or 0, d["id"]))
    kept: list[dict] = []
    for d in news:
        home = None if d.get("status") == "listed" else next((k for k in kept if same_story(k, d)), None)
        if home is None:
            kept.append(d)
            continue
        if d.get("status") == "indexed":
            also = home.setdefault("also", [])
            if not any(url_key(a["url"]) == url_key(d["url"]) for a in also) and url_key(d["url"]) != url_key(home["url"]):
                also.append({"url": d["url"], "source": d.get("source") or publisher(d["url"], "")})
            removed.append(d["id"]); touched.add(home["id"])
    dois = [d["doi"] for iid, (f, d) in files.items() if d.get("status") == "indexed" and d.get("doi")]
    for i in range(0, len(dois), 40):
        url = "https://api.openalex.org/works?" + urllib.parse.urlencode({
            "filter": "doi:" + "|".join(dois[i:i + 40]), "per-page": 50, "mailto": "editors@ignition.cafe",
            "select": "doi,authorships,best_oa_location,primary_location"})
        for w in json.loads(_get(url, 60)).get("results") or []:
            doi = (w.get("doi") or "").removeprefix("https://doi.org/").lower()
            for iid, (f, d) in files.items():
                if (d.get("doi") or "").lower() == doi and d.get("status") == "indexed":
                    by, lic = _byline(w), _license(w)
                    if by and by != d.get("authors"):
                        d["authors"] = by; touched.add(iid)
                    if lic != d.get("license"):
                        if lic:
                            d["license"] = lic
                        else:
                            d.pop("license", None)
                        touched.add(iid)
        time.sleep(0.2)
    with repo.lock:
        for iid in sorted(touched - set(removed)):
            f, d = files[iid]
            f.write_text(json.dumps({k: v for k, v in d.items() if v not in (None, "")}, indent=2, ensure_ascii=False) + "\n")
        for iid in sorted(set(removed)):
            files[iid][0].unlink()
        repo.git("add", "-A", "library")
    sha = commit_staged(repo, f"Library: repair collected entries ({len(touched - set(removed))} corrected, "
                              f"{len(set(removed))} removed)\n\nBylines and licences from OpenAlex, the publisher of each "
                              "news link, links without tracking parameters, one entry per story, no adverts.")
    return {"corrected": len(touched - set(removed)), "removed": sorted(set(removed)), "commit": sha}


def summary_queue(store: Store, limit: int = 25) -> list[dict]:
    """Entries waiting for a summary: collected, not yet summarised, bearing on at least one problem; newest first.
    The daily summary task reads this list, so a run that finds it empty does nothing."""
    rows = store.q("SELECT * FROM library WHERE status='indexed' AND kind<>'report' ORDER BY COALESCE(published, '') DESC, id")
    out = []
    for r in rows:
        probs = problems_for(r)
        if probs:
            out.append({"id": r["id"], "file": f"library/{r['kind']}/{r['id']}.json", "kind": r["kind"],
                        "title": r["title"], "url": r["url"], "doi": r.get("doi"), "arxiv": r.get("arxiv"),
                        "published": r.get("published"), "problems": probs})
        if len(out) >= limit:
            break
    return out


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
    ap.add_argument("cmd", choices=["seed", "sync", "collect", "repair", "queue", "arxiv", "journals", "openalex",
                                    "feeds", "export"])
    ap.add_argument("--limit", type=int, default=25)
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
    elif a.cmd == "queue":
        sync_repo(repo, store)
        print(json.dumps(summary_queue(store, a.limit), indent=1, ensure_ascii=False))
    elif a.cmd == "repair":
        print(json.dumps(repair(store, repo)))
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
