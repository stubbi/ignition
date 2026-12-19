"""Draw the held-out sentences for the copy rules from a clarity report of the live site, with a fixed seed.

    python tests/clarity/heldout_sample.py REPORT.json > candidates.json

Run once, on 2026-11-29, on the live build (code 742b05e, records 42a3e71). The sentences it drew (20 per kind)
were then labelled by hand, once, in tests/clarity/heldout.json. Sentences of the unit lists in
tests/test_clarity.py are left out, so the rules' own examples cannot score themselves.
"""

import json
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
UNIT = (HERE.parent / "test_clarity.py").read_text()
STRATA = {"statement": r"statement|pstat|pcard", "legend": r"plegend|legi|preadout|kpis|rh-|ovt|pill|bar",
          "empty or error": r"empty|desc|note|prov", "copy": r""}


def main() -> None:
    rep = json.loads(Path(sys.argv[1]).read_text())
    found: dict[str, dict] = {}
    for route, page in sorted(rep["pages"].items()):
        for b in page.get("blocks", []):
            if b["region"] not in ("main", "footer") or b["tag"] in ("td", "th") or "‹code›" in b["text"]:
                continue
            if "crumbs" in b["el"]:
                continue
            for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", b["text"]):
                w = s.split()
                if len(w) < 5 or s in UNIT or sum(bool(re.search(r"\d", x)) for x in w) * 3 > len(w):
                    continue
                kind = next(k for k, rx in STRATA.items() if re.search(rx, b["el"]))
                # one of each templated sentence: names and numbers masked
                key = re.sub(r"\d[\d.,]*", "#", re.sub(r"(was|name) \S+", r"\1 X", s.lower()))
                found.setdefault(key, {"text": s, "route": route, "el": b["el"], "kind": kind})
    rnd = random.Random(20261129)
    out = []
    for kind in STRATA:
        pool = sorted((x for x in found.values() if x["kind"] == kind), key=lambda x: x["text"])
        out += rnd.sample(pool, min(20, len(pool)))
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
