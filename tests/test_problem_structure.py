"""The problem collection is one structure: every status is explained, every track and board belongs to
exactly one problem, and the derived lists (plant chain, tracks) come from the problems themselves."""

import re

from arena import problems
from arena.boards import BOARDS, CATALOG


def test_every_problem_has_an_explained_status():
    d = problems.all_public()
    stage_ids = [st["id"] for st in d["stages"]]
    assert stage_ids == ["draft", "released", "live"]
    listed = [pid for st in d["stages"] for pid in st["problems"]]
    assert sorted(listed) == sorted(p["id"] for p in problems.PROBLEMS), "each problem in exactly one stage"
    for p in d["problems"]:
        assert p["status_label"] and p["status_text"] and p["you_can"], p["id"]
        if p["status"] != "live":
            assert p["why_not"] and p["to_open"], f"{p['id']} must say why it is not open and what it takes"


def test_status_follows_the_statement_version_and_the_checker_state():
    prefix = {"pinned": "Pinned", "chosen": "Chosen, not pinned", "building": "Being built", "none": "None chosen"}
    for p in map(problems.public, problems.PROBLEMS):
        st, ck = p["status"], p["checker_state"]
        assert p["checker"].startswith("<p>" + prefix[ck]), f"{p['id']}: checker text says otherwise than {ck}"
        if st == "live":
            assert p["statement_released"] and ck == "pinned" and any(b in BOARDS for b in p["boards"]), p["id"]
        elif st == "released":
            assert p["statement_released"] and ck in ("chosen", "building"), p["id"]
        else:
            assert not p["statement_released"], p["id"]
            assert p["statement_label"].startswith(("Draft", "Not stated")), p["id"]
        assert bool(p["draft"]) == p["statement_label"].startswith("Draft"), p["id"]
        assert not (p["version"] and p["draft"]), f"{p['id']}: a draft has a date, a release has a number"
        if p["version"]:
            assert re.fullmatch(r"[1-9][0-9]*\.[0-9]+", p["version"]), f"{p['id']}: release numbers start at 1.0"


def test_every_track_belongs_to_exactly_one_problem_and_says_which():
    for bid in [*BOARDS, *(c["id"] for c in CATALOG)]:
        owners = [p["id"] for p in problems.PROBLEMS if bid in p["boards"]]
        assert len(owners) == 1, f"{bid} belongs to {owners}"
    for c in CATALOG:
        assert bid_owner(c["id"]) == c["problem"]
    for e in [*map(problems.live_entry, BOARDS.values()), *problems.catalog()]:
        assert e["problem"] in e["label"] and e["problem_title"], e["id"]
        assert e["status"] in ("draft", "released", "live") and e["status_label"], e["id"]


def bid_owner(bid):
    return next(p["id"] for p in problems.PROBLEMS if bid in p["boards"])


def test_track_names_are_the_board_titles_everywhere():
    p1 = problems.by_id("P1")
    assert [t["label"] for t in p1["tracks"]] == ["S1", "S2", "S3", "S4"]
    drafts = {d["id"]: d for d in p1["draft_tracks"]}
    for t in p1["tracks"]:
        if t["id"] in drafts:
            assert f"Track {t['label']}" not in p1["statement"], "a draft track stays out of the released text"
        else:
            assert f"Track {t['label']}: {t['name']}" in p1["statement"]
        if t["id"] in BOARDS:
            assert t["url"] == f"/board/{t['id']}" and t["status"] == "live"
            assert BOARDS[t["id"]].title == f"{t['label']} {t['name']}"
        else:
            assert t["url"] is None and t["status"] == "draft"


def test_decisive_problems_have_parts_not_tracks():
    for p in map(problems.public, problems.PROBLEMS):
        if p["kind"] == "decisive":
            assert p["tracks"] == []
    p11 = problems.by_id("P11")
    assert [x["id"] for x in p11["parts"]] == ["a", "b"]
    assert all([c["n"] for c in x["cases"]] == [2, 3, 4, 5] for x in p11["parts"])
    for x in p11["parts"]:
        assert f'id="part-{x["id"]}"' in p11["statement"]


def test_plant_chain_takes_only_from_earlier_stages():
    stage = {link["id"]: link["stage"] for link in problems.PLANT_CHAIN}
    assert len(stage) == len(problems.PLANT_CHAIN)
    assert set(stage) <= {p["id"] for p in problems.PROBLEMS}
    for link in problems.PLANT_CHAIN:
        for src in link["takes"]:
            assert stage[src] < link["stage"], f"{link['id']} takes {src} from a later stage"
    assert [link["stage"] for link in problems.PLANT_CHAIN] == sorted(stage.values())
    pl = problems.plant_links()
    assert pl["total"] == len(stage) and pl["live"] == 1


def test_known_errors_stay_out():
    text = " ".join(str(v) for p in map(problems.public, problems.PROBLEMS) for v in p.values())
    text += " ".join(str(c) for c in CATALOG) + " ".join(b.summary for b in BOARDS.values()) + problems.SCOPE
    for wrong in (r"between 2 and 5", r"range real stellarators use", r"in plant order", r"D-shaped",
                  r"from the plasma outward", r"only for tokamaks", r"N = 2 to 5 is unsolved", r"1\.859835",
                  r"\bmission"):
        assert not re.search(wrong, text), wrong
    assert "(M, N) ≠ (0, 0)" in problems.by_id("P12")["statement"]


def test_released_text_never_changes_without_a_new_version():
    import json

    lock = json.loads(problems.STATEMENT_LOCK.read_text())
    now = problems.lock_entries()
    for key, h in now.items():
        assert key in lock, f"{key} is released but not locked: run python -m arena.problems lock"
        assert lock[key] == h, f"{key} changed after release: give it a new version and a dated amendment"
    assert problems.update_lock({**lock, "P1@1.1": "old"})["P1@1.1"] == "old", "a recorded hash is never replaced"
    for p in problems.PROBLEMS:
        if problems.released(p) and p["version"] != "1.0":
            assert p.get("amendments") and p["amendments"][-1]["version"] == p["version"], p["id"]


def test_p11_records_the_n2_constructions_honestly():
    p11 = problems.by_id("P11")
    for part in p11["parts"]:
        answers = {c["n"]: c["answer"] for c in part["cases"]}
        assert answers == {2: "constructed", 3: "unsolved", 4: "unsolved", 5: "unsolved"}
    st = p11["statement"]
    assert "Landreman (2026)" in st and "two field periods" in st and "N = 3, 4 and 5 are unsolved" in st


def test_p7_is_a_draft_that_lists_every_tokamark_task():
    p7 = problems.by_id("P7")
    assert p7["status"] == "draft" and not p7["statement_released"] and p7["withdrawn"]["version"] == "1.0"
    st = p7["statement"]
    for pinned in ("OS_v2.0", "1a200f4", "/mast/tokamark/v1", "M8 and M9", "3,109", "NRMSE_mean"):
        assert pinned in st, pinned
    tasks = re.findall(r"<tr><td>(\d-\d)</td>", p7["statement"])
    assert tasks == ["1-1", "1-2", "1-3", "2-1", "2-2", "2-3", "3-1", "3-2", "3-3", "4-1", "4-2", "4-3", "4-4", "4-5"]


def test_the_stated_resolution_rule_is_the_verifiers():
    from constellaration.geometry import surface_rz_fourier
    from constellaration.mhd import vmec_settings

    def settings(m_hi, coef):
        rc = [[0.0] * 31 for _ in range(16)]
        zs = [[0.0] * 31 for _ in range(16)]
        rc[0][15], rc[1][15], zs[1][15] = 1.0, 0.1, 0.1
        rc[m_hi][15 + m_hi] = coef
        b = surface_rz_fourier.SurfaceRZFourier(r_cos=rc, z_sin=zs, n_field_periods=3)
        v = vmec_settings.vmec_settings_high_fidelity_fixed_boundary(b)
        return v.n_poloidal_modes, v.max_toroidal_mode

    assert settings(14, 1e-14) == (14, 14), "a coefficient of 1e-14 raises the resolution"
    assert settings(14, 1e-16) == (10, 10), "a coefficient of 1e-16 does not"
    st = problems.by_id("P1")["statement"]
    assert "10<sup>−15</sup>" in st and "max(10, m*)" in st and "R<sub>14,14</sub> = 10<sup>−14</sup>" in st
    assert "none is dropped" not in st


def test_the_stated_truncation_is_what_vmec_receives():
    import numpy as np
    from constellaration.geometry import surface_rz_fourier
    from constellaration.mhd import ideal_mhd_parameters, vmec_settings, vmec_utils

    def indata(m, n, coef):
        rc, zs = np.zeros((16, 31)), np.zeros((16, 31))
        rc[0, 15], rc[1, 15], zs[1, 15] = 1.0, 0.1, 0.1
        zs[m, 15 + n] = coef
        b = surface_rz_fourier.SurfaceRZFourier(r_cos=rc, z_sin=zs, n_field_periods=3)
        v = vmec_settings.vmec_settings_high_fidelity_fixed_boundary(b)
        d = vmec_utils.build_vmecpp_indata(ideal_mhd_parameters.boundary_to_ideal_mhd_parameters(b), b, v)
        zbs = np.asarray(d.zbs)
        ntor = (zbs.shape[1] - 1) // 2
        kept = m < zbs.shape[0] and abs(n) <= ntor and zbs[m, ntor + n] == coef
        return v.n_poloidal_modes, v.max_toroidal_mode, kept

    assert indata(10, 2, 0.003) == (10, 10, False), "m = m* >= 10 never reaches VMEC++, whatever its size"
    assert indata(9, 2, 0.003) == (10, 10, True)
    assert indata(3, -12, 0.003) == (10, 10, False), "n* is signed, so a large negative n is dropped"
    assert indata(3, 12, 0.003) == (10, 12, True)
    st = problems.by_id("P1")["statement"]
    assert "never reach" in st and "as a signed number" in st and "|n| ≤ <var>N</var><sub>eq</sub>" in st


def test_the_stated_qi_residual_is_the_verifiers():
    import inspect

    from constellaration.omnigeneity import qi

    s = qi.QISettings()
    assert (s.n_field_lines, s.n_toroidal_points, s.n_field_contours, s.n_output_toroidal_points) == (75, 601, 401, 2000)
    src = inspect.getsource(qi.quasi_isodynamicity_residual)
    assert "penalty / np.sqrt(nphi_out)" in src and "out / np.sqrt(nalpha)" in src
    assert "(modb - np.min(modb)) / (np.max(modb) - np.min(modb))" in src, "|B| is rescaled to [0, 1]"
    st = problems.by_id("P1")["statement"]
    assert "mean of (B̂<sub>QI</sub> − B̂)²" in st and "√2000 · √75" in st and "s = 1 − 1/196" in st


def test_every_released_text_is_kept_and_readable():
    import json

    lock = json.loads(problems.STATEMENT_LOCK.read_text())
    for e in problems.HISTORY:
        key = f"{e['problem']}@{e['key']}"
        assert lock[key] == problems.text_hash(e), key
        v = problems.version_public(e["problem"], e["key"])
        assert v["statement"] == e["statement"] and v["commit"] in ("5109f5a", "a07301f", "742b05e")
        if e["key"].endswith("-edited"):
            assert e["note"], f"{key} must say that it was edited in place"
    for pid, keys in {"P1": ["1.0", "1.1", "1.1-edited", "1.2"], "P7": ["1.0", "1.0-edited"],
                      "P11": ["1.0", "1.0-edited", "1.1"], "P12": ["1.0", "1.0-edited", "1.1"]}.items():
        assert [v["key"] for v in problems.by_id(pid)["versions"]] == keys, pid
    assert problems.version_public("P1", "1.1")["superseded_by"]["key"] == "1.1-edited"
    assert problems.version_public("P7", "1.0-edited")["superseded_by"] is None


def test_version_pages_and_api(monkeypatch, tmp_path):
    from arena import content

    t, _, html, _ = content.meta("/problems/P1/1.0", "https://x", None, None, "Ignition")
    assert "superseded" in t and "5109f5a" in html and "Read the current page of P1" in html
    assert content.meta("/problems/P1/9.9", "https://x", None, None, "Ignition") is None
    _, _, page, _ = content.meta("/problems/P1", "https://x", None, None, "Ignition")
    assert "/problems/P1/1.1-edited" in page and "Draft track S4" in page
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "desk.db"))
    import importlib

    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    with TestClient(srv.app) as c:
        assert c.get("/api/problems/P11/versions/1.0").json()["key"] == "1.0"
        assert c.get("/api/problems/P11/versions/7.0").status_code == 404
        assert c.get("/problems/P1/1.1", headers={"accept": "text/html"}).status_code == 200


def test_single_track_problems_have_one_name_everywhere():
    for c in problems.catalog():
        p = problems.by_id_raw(c["problem"])
        if not c.get("track"):
            assert c["title"] == p["title"], c["id"]
        assert c["label"].startswith(c["problem"])


def test_counts_add_up():
    d = problems.all_public()
    c = d["counts"]
    stage = {st["id"]: len(st["problems"]) for st in d["stages"]}
    assert c["released"] == stage["released"] + stage["live"]
    assert c["drafts"] + c["not_stated"] == stage["draft"]
    assert c["released"] + c["drafts"] + c["not_stated"] == c["problems"]


def test_status_words_are_not_overloaded():
    for p in map(problems.public, problems.PROBLEMS):
        text = " ".join(str(p[k] or "") for k in ("resolution", "checker", "why_not", "to_open", "you_can"))
        assert not re.search(r">\s*Open\.\s*<", text), f"{p['id']}: 'Open' means unsolved, not a status"


def test_navigation_links_the_whole_collection():
    ps = [problems.public(p) for p in problems.PROBLEMS]
    assert ps[0]["prev"] is None and ps[-1]["next"] is None
    for a, b in zip(ps, ps[1:]):
        assert a["next"] == b["id"] and b["prev"] == a["id"]
