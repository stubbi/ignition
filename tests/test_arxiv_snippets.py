"""arXiv stubs retain the first sentence rather than stopping inside citations."""

import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from arena import library as lib
from arena.repo import RecordsRepo
from arena.store import Store


PAPERS = json.loads((Path(__file__).parent / "fixtures" / "arxiv-snippets.json").read_text())
CASES = [(p["abstract"], p["expected_summary"]) for p in PAPERS] + [
    ("We study coils. More text.", "We study coils."),
    ("Do coils help? We test this.", "Do coils help?"),
    ("Coils work! More text.", "Coils work!"),
    ("We use [J. J. Thomson, 1906] for coils. More text.", "We use [J. J. Thomson, 1906] for coils."),
    ("We use e.g. coils and i.e. loops. More text.", "We use e.g. coils and i.e. loops."),
    ("We follow Smith et al. in this model. More text.", "We follow Smith et al. in this model."),
    ('We call this "stable." More text.', 'We call this "stable."'),
    ("The result holds (see Fig. 2). More text.", "The result holds (see Fig. 2)."),
    ("We measure 1.5 units. More text.", "We measure 1.5 units."),
    ("We evaluate method A. Next we compare B.", "We evaluate method A."),
    ("We compare devices in the U.S. Next we compare Europe.", "We compare devices in the U.S."),
    ("  We study\n coils.  More text. ", "We study coils."),
    ("An abstract without final punctuation", "An abstract without final punctuation"),
    ("", ""),
    ("A" * 410 + ". More text.", "A" * 400),
]


@pytest.mark.parametrize("abstract,expected", CASES)
def test_arxiv_ingestion_preserves_the_first_sentence(tmp_path, monkeypatch, abstract, expected):
    # Only the external HTTP response is replaced; ingestion, indexing and the
    # staged records file all use the real code.
    root = ET.Element("feed", xmlns="http://www.w3.org/2005/Atom")
    entry = ET.SubElement(root, "entry")
    for tag, text in {"id": "http://arxiv.org/abs/2612.00001v1",
                      "published": "2099-01-01T00:00:00Z",
                      "title": "Stellarator boundary experiments", "summary": abstract}.items():
        ET.SubElement(entry, tag).text = text
    ET.SubElement(ET.SubElement(entry, "author"), "name").text = "A. Author"
    monkeypatch.setattr(lib, "_get", lambda url: ET.tostring(root))
    monkeypatch.setattr(lib.time, "sleep", lambda seconds: None)
    repo = RecordsRepo(tmp_path / "records")
    store = Store(tmp_path / "library.db")

    assert lib.ingest_arxiv(store, max_results=1, repo=repo) == 1
    item = store.q("SELECT * FROM library WHERE arxiv='2612.00001'")[0]
    record = json.loads((repo.path / "library" / "paper" / f"{item['id']}.json").read_text())
    for row in (item, record):
        assert row.get("summary", "") == expected
        assert row["summary_by"] == "arXiv abstract (CC0), first sentence"
        assert row["authors"] == "A. Author"
        assert row["url"] == "https://arxiv.org/abs/2612.00001"
        assert row["status"] == "indexed"
