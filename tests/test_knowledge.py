"""Search, library collection, report builds and structured data."""

import json
import os
from pathlib import Path

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

import pytest  # noqa: E402

from arena import content, reports, search  # noqa: E402
from arena import library as lib  # noqa: E402
from arena.repo import RecordsRepo  # noqa: E402
from arena.store import Store  # noqa: E402

CASES = json.loads((Path(__file__).parent / "search_cases.json").read_text())
REPORT = """---
kind: state
title: State of fusion, May 2026
period: 2026-05-01 to 2026-05-31
published: 2026-06-02
updated: 2026-06-03
status: published
summary: A month.
authors: [Ignition editors]
---

## Key findings

1. Coils got simpler.[^a]

## Corrections

None yet.

[^a]: Someone, "Coils", 2026. https://example.org/coils
"""


@pytest.fixture()
def world(tmp_path):
    repo = RecordsRepo(tmp_path / "records")
    st = Store(tmp_path / "k.db")
    lib.seed(st, repo)
    d = repo.path / "reports" / "2026-05-state-of-fusion"
    d.mkdir(parents=True)
    (d / "report.md").write_text(REPORT)
    return st, repo


def _mrr(idx, cases, mode):
    rr = []
    for q, gold in cases:
        ids = [h["id"] for h in idx.search(q, limit=10, mode=mode)]
        rr.append(next((1 / (n + 1) for n, i in enumerate(ids) if i in gold), 0.0))
    return sum(rr) / len(rr)


def test_lexical_search_finds_problems_tracks_and_library(world):
    st, repo = world
    idx = search.Index(search.documents(st, reports.load(repo)), None)
    known = {d["id"] for d in idx.docs}
    cases = [(q, set(g) & known) for q, g in CASES if set(g) & known]
    assert len(cases) >= 20
    assert _mrr(idx, cases, "lexical") >= 0.8
    kinds = {d["kind"] for d in idx.docs}
    assert {"problem", "track", "report", "report section", "paper", "code", "dataset", "news"} <= kinds


def test_semantic_ranking_when_the_model_is_available(world):
    model = search.load_model()
    if model is None:
        pytest.skip("model2vec or its model is not available here")
    st, repo = world
    idx = search.Index(search.documents(st, reports.load(repo)), model)
    known = {d["id"] for d in idx.docs}
    cases = [(q, set(g) & known) for q, g in CASES if set(g) & known]
    assert _mrr(idx, cases, "hybrid") >= 0.85
    for q, gold in cases:  # every query has a relevant answer in the first ten
        assert gold & {h["id"] for h in idx.search(q, limit=10)}, q
    for h in idx.related("problem:P11", 6, prefix="library:"):
        assert h["score"] >= search.RELATED_MIN


def test_exported_index_ranks_the_same(world, tmp_path):
    st, repo = world
    idx = search.Index(search.documents(st, reports.load(repo)), None)
    idx.export(tmp_path / "api")
    docs = json.loads((tmp_path / "api" / "search-docs.json").read_text())
    meta = json.loads((tmp_path / "api" / "search-meta.json").read_text())
    back = search.StaticIndex(docs, meta, None)
    for q, _ in CASES[:10]:
        assert [h["id"] for h in back.search(q, mode="lexical")][:5] == [h["id"] for h in idx.search(q, mode="lexical")][:5]


ARXIV = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2611.00001v1</id>
<published>2099-01-01T00:00:00Z</published><title>Coil  complexity of stellarators</title>
<summary>We study coils. More text.</summary><author><name>A. Author</name></author></entry></feed>"""
OPENALEX = {"results": [
    {"id": "W1", "doi": "https://doi.org/10.1/x", "title": "Coil complexity of stellarators", "publication_date": "2099-01-02",
     "authorships": [], "cited_by_count": 0},
    {"id": "W2", "doi": "https://doi.org/10.1/y", "title": "Divertor heat loads in a tokamak", "publication_date": "2099-01-02",
     "authorships": [{"author": {"display_name": "B. Author"}}], "cited_by_count": 3},
    {"id": "W3", "doi": "https://doi.org/10.1/z", "title": "Magnetic reconnection in the solar corona",
     "publication_date": "2099-01-02", "authorships": [], "cited_by_count": 0}], "meta": {"next_cursor": None}}
RSS = b"""<rss><channel><item><title>Fusion plant licensed</title><link>http://example.org/a</link>
<pubDate>26-11-26  17:00</pubDate></item><item><title>Fission news</title><link>https://example.org/b</link>
<pubDate>Wed, 25 Nov 2099 14:20:50 +0000</pubDate></item></channel></rss>"""


def test_collection_commits_once_and_deduplicates(world, monkeypatch):
    st, repo = world
    monkeypatch.setattr(lib, "_now", lambda: 4070908800.0)  # 2099-01-03
    monkeypatch.setattr(lib.time, "sleep", lambda s: None)
    monkeypatch.setattr(lib, "JOURNALS", [{"issn": "1070-664X", "name": "Physics of Plasmas", "match": True}])
    monkeypatch.setattr(lib, "FEEDS", [{"url": "https://feed", "source": "Agency", "match": True}])

    def fake(url, timeout=60):
        if "arxiv" in url:
            return ARXIV if "start=0" in url else b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
        if "openalex" in url:
            return json.dumps(OPENALEX).encode()
        return RSS

    monkeypatch.setattr(lib, "_get", fake)
    before = repo.git("rev-list", "--count", "HEAD").strip()
    got = lib.collect(st, repo, days=10)
    assert got["arxiv"] == 1 and got["journals"] == 1 and got["news"] == 0
    assert int(repo.git("rev-list", "--count", "HEAD").strip()) == int(before) + 1
    rows = {r["title"]: r for r in st.q("SELECT * FROM library WHERE status='indexed'")}
    assert set(rows) == {"Coil complexity of stellarators", "Divertor heat loads in a tokamak"}  # same title kept once
    assert lib._date("26-11-26  17:00") == "2026-11-26"
    assert lib._date("Wed, 25 Nov 2099 14:20:50 +0000") == "2099-11-25"


def test_report_build_is_deterministic_and_check_finds_drift(world):
    st, repo = world
    written = reports.build(repo)
    assert "reports/2026-05-state-of-fusion/data/platform.json" in written
    assert reports.build(repo, check=True) == []
    f = repo.path / "reports" / "2026-05-state-of-fusion" / "data" / "platform.json"
    f.write_text(f.read_text().replace('"submissions": 0', '"submissions": 1', 1))
    assert reports.build(repo, check=True) == ["reports/2026-05-state-of-fusion/data/platform.json"]


def test_typed_numbers_are_checked_against_the_data(world):
    st, repo = world
    d = repo.path / "reports" / "2026-05-state-of-fusion"
    reports.build(repo)
    md = d / "report.md"
    md.write_text(md.read_text().replace("Coils got simpler.", "Coils got simpler; 0<!--=platform.accepted--> were "
                                         "accepted and 37<!--=world.series.f.points[label=2026].value:g--> raised."))
    (d / "data" / "world.json").write_text(json.dumps({"series": {"f": {"title": "T", "unit": "u", "points": [
        {"label": "2026", "value": 37, "source": "S"}]}}}))
    assert reports.build(repo, check=True) == ["reports/2026-05-state-of-fusion/figures/world-f.svg"]
    reports.build(repo)
    assert reports.build(repo, check=True) == []
    md.write_text(md.read_text().replace("0<!--=platform.accepted-->", "3<!--=platform.accepted-->"))
    bad = reports.build(repo, check=True)
    assert len(bad) == 1 and "platform.accepted: text says '3', data gives '0'" in bad[0]
    html = reports.render(md.read_text(), d)
    assert "<!--=" not in html and "figure-grid" not in html  # no progress panels without records


def test_draft_passes_its_own_check_and_cuts_at_the_period_end(world):
    st, repo = world
    folder = reports.draft(repo, "2026-06")
    text = (folder / "report.md").read_text()
    assert "period: 2026-06-01 to 2026-06-30" in text and "<!--=platform.boards." in text
    assert reports.build(repo, slug=folder.name, check=True) == []
    data = json.loads((folder / "data" / "platform.json").read_text())
    assert data["period"] == ["2026-06-01", "2026-06-30"] and set(data["library_added"]) >= {"paper", "news"}


def test_report_and_library_pages_carry_honest_structured_data(world):
    st, repo = world
    content.reports_cached.__globals__["_cache"]["t"] = 0
    _, _, _, ld = content.meta("/reports/2026-05-state-of-fusion", "https://x", st, repo, "ignition.cafe")
    assert ld[0]["@type"] == ["ScholarlyArticle", "Report"] and ld[0]["citation"] == ["https://example.org/coils"]
    assert ld[0]["dateModified"] and ld[0]["breadcrumb"]["@type"] == "BreadcrumbList"
    iid = st.q("SELECT id FROM library WHERE kind='paper' LIMIT 1")[0]["id"]
    _, _, _, ld = content.meta(f"/library/{iid}", "https://x", st, repo, "ignition.cafe")
    assert ld[0]["@type"] == "WebPage" and ld[0]["about"]["@type"] == "ScholarlyArticle"
    assert ld[0]["url"] == f"https://x/library/{iid}"


def test_entries_are_linked_to_the_problems_they_bear_on():
    cases = {"Coil complexity of stellarators": ["P4"], "Divertor heat loads in a tokamak": ["P5"],
             "Gyrokinetic simulations of ITG turbulence in W7-X": ["P3"],
             "Tritium breeding ratio of a lithium-lead blanket": ["P8"], "Counterexamples to Grad's conjecture": ["P11"],
             "Precise quasisymmetry in a volume": ["P12"], "Machine learning disruption prediction on JET": ["P7"],
             "Neutron irradiation of tungsten": ["P9"], "Levelized cost of electricity of fusion power plants": ["P10"],
             "Alpha particle losses in quasi-isodynamic stellarators": ["P1", "P2"],
             "France launches roadmap for fusion energy development": [], "Transport of goods by rail": []}
    for title, want in cases.items():
        assert lib.problems_for({"title": title}) == want, title
    assert lib.problems_for({"title": "x", "tags": "n3-breeding-blanket s2-simple-to-build"}) == ["P1", "P8"]
    labels = [t["label"] for t in lib.tag_list({"title": "x", "tags": "s1-geometrical t2 journal coils"})]
    assert labels == ["P1", "P4", "P1, track S1", "coils"]


def test_collected_links_are_clean_and_one_story_is_one_entry():
    assert lib.clean_url("http://www.x.org/a?mc_cid=1&mc_eid=2&id=5&utm_source=n") == "https://www.x.org/a?id=5"
    assert lib.url_key("https://www.x.org/a/") == lib.url_key("http://x.org/a")
    assert lib.publisher("https://asia.nikkei.com/p", "Fusion Industry Association") == "Nikkei Asia"
    assert lib.publisher("https://unknown.example/p", "Feed") == "unknown.example"
    assert lib.NOT_REFERENCE.search("FIA Spring Internship Opportunities")
    assert not lib.NOT_REFERENCE.search("Fusion job openings reach a new high of 887")
    a = {"url": "https://a.org/1", "title": "France sets out a ten-year national fusion roadmap", "published": "2026-11"}
    b = {"url": "https://b.org/2", "title": "France Announces National Fusion Energy Strategy", "published": "2026-11-18"}
    c = {"url": "https://c.org/3", "title": "TAE upgrades its Norm machine toward 100 million degrees", "published": "2026-11"}
    d = {"url": "https://d.org/4", "title": "Helical Fusion wins up to about $126 million", "published": "2026-11-18"}
    assert lib.same_story(a, b) and not lib.same_story(c, d) and not lib.same_story(a, d)
    assert lib._byline({"authorships": [{"raw_author_name": "Y. Ohtani", "author": {"display_name": "Ohtani Yoshiaki"}}]}) \
        == "Y. Ohtani"
    assert lib._license({"best_oa_location": {"license": "cc-by"}}) == "CC BY" and lib._license({}) is None


def test_ids_and_titles_rank_first(world):
    st, repo = world
    idx = search.Index(search.documents(st, reports.load(repo)), None)
    assert idx.search("P4", mode="lexical")[0]["id"] == "problem:P4"
    assert idx.search("s1", mode="lexical")[0]["id"] == "track:s1-geometrical"
    assert idx.search("quasi-isodynamic", mode="lexical")[0]["id"] == "problem:P1"


def test_mcp_library_tools_work_against_the_static_site(world, tmp_path):
    import asyncio

    import httpx

    from arena import mcp_server

    st, repo = world
    items = [content._public(i) for i in st.q("SELECT * FROM library WHERE kind<>'report'")]
    idx = search.Index(search.documents(st, reports.load(repo)), None)
    idx.export(tmp_path)
    files = {"/api/library.json": {"items": items[:5], "total": 5}, "/api/library/new.json": {"items": items[5:], "total": 1},
             "/api/search-docs.json": json.loads((tmp_path / "search-docs.json").read_text()),
             "/api/search-meta.json": json.loads((tmp_path / "search-meta.json").read_text())}
    files[f"/api/library/{items[-1]['id']}.json"] = {"item": items[-1], "bibtex": "@misc{x}", "related": []}

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=files[req.url.path]) if req.url.path in files else httpx.Response(404, text="no")

    api = mcp_server.Api("https://static.example", httpx.AsyncClient(base_url="https://static.example",
                                                                       transport=httpx.MockTransport(handler)))
    mcp = mcp_server.build(api)

    async def go():
        coil = await mcp.call_tool("search_library", {"query": "coil benchmark", "limit": 3})
        p4 = await mcp.call_tool("search_library", {"problem": "P4", "limit": 50})
        one = await mcp.call_tool("get_library_item", {"item_id": items[-1]["id"]})
        from mcp.server.mcpserver.exceptions import ToolError

        with pytest.raises(ToolError, match="Find ids with search_library"):
            await mcp.call_tool("get_library_item", {"item_id": "p-nothere"})
        return coil, p4, one

    coil, p4, one = asyncio.run(go())
    coil, p4 = coil.structured_content["result"], p4.structured_content["result"]
    assert coil[0]["title"].startswith("CoilStellaration") and "P4" in coil[0]["problems"]
    assert p4 and all("P4" in i["problems"] for i in p4)
    assert json.loads(one.content[0].text)["item"]["id"] == items[-1]["id"]


def test_summary_queue_lists_only_unsummarised_entries_that_bear_on_a_problem(world):
    st, repo = world
    lib.add(st, {"kind": "paper", "title": "Tritium breeding in a lithium blanket", "url": "https://x.org/1",
                 "published": "2099-01-01", "summary": "", "tags": "journal", "status": "indexed"})
    lib.add(st, {"kind": "news", "title": "A ministry opens a building", "url": "https://x.org/2",
                 "published": "2099-01-02", "summary": "", "tags": "news", "status": "indexed"})
    q = lib.summary_queue(st)
    assert [x["title"] for x in q] == ["Tritium breeding in a lithium blanket"] and q[0]["problems"] == ["P8"]
