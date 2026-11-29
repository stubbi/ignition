"""The problem collection is one structure: every status is explained, every track and board belongs to
exactly one problem, and the derived lists (plant chain, tracks) come from the problems themselves."""

import re

from arena import problems
from arena.boards import BOARDS, CATALOG


def test_every_problem_has_an_explained_status():
    d = problems.all_public()
    stage_ids = [st["id"] for st in d["stages"]]
    assert stage_ids == ["waiting", "draft", "released", "live"]
    listed = [pid for st in d["stages"] for pid in st["problems"]]
    assert sorted(listed) == sorted(p["id"] for p in problems.PROBLEMS), "each problem in exactly one stage"
    for p in d["problems"]:
        assert p["status_label"] and p["status_text"] and p["you_can"], p["id"]
        if p["status"] != "live":
            assert 3 <= len(p["missing"].split()) <= 5, f"{p['id']}: say what is missing in 3 to 5 words"
        if p["status"] in ("waiting", "released"):
            assert p["to_open"], f"{p['id']} must say what it takes"
        if p["status"] == "draft":
            assert not p["to_open"], f"{p['id']}: the draft's own list says what it takes"
            assert re.search(r'<p id="not-fixed">Not fixed yet', p["statement"]), f"{p['id']}: the list the card links to"


def test_status_follows_the_statement_version_and_the_checker_state():
    prefix = {"pinned": "Pinned", "chosen": "Chosen, not pinned", "named": "Named, not pinned", "building": "Being built",
              "none": "None chosen"}
    for p in map(problems.public, problems.PROBLEMS):
        st, ck = p["status"], p["checker_state"]
        assert p["checker"].startswith("<p>" + prefix[ck]), f"{p['id']}: checker text says otherwise than {ck}"
        if st == "live":
            assert p["statement_released"] and ck == "pinned" and any(b in BOARDS for b in p["boards"]), p["id"]
        elif st == "released":
            assert p["statement_released"] and ck in ("named", "chosen", "building"), p["id"]
        else:
            assert not p["statement_released"], p["id"]
            assert p["statement_label"].startswith(("Draft", "No statement")), p["id"]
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
    assert set(lock) == set(now), f"locked but no longer published: {sorted(set(lock) - set(now))}"
    assert problems.update_lock({**lock, "P1@1.1": "old"})["P1@1.1"] == "old", "a recorded hash is never replaced"
    import pytest

    with pytest.raises(ValueError, match="P1@0.9"):
        problems.update_lock({**lock, "P1@0.9": "a text that statement_history.json does not keep"})
    for p in problems.PROBLEMS:
        if problems.released(p) and p["version"] != "1.0":
            assert p.get("amendments") and p["amendments"][-1]["version"] == p["version"], p["id"]


def test_the_lock_covers_the_checker_and_the_references():
    import json

    lock = json.loads(problems.STATEMENT_LOCK.read_text())
    for p in problems.PROBLEMS:
        if problems.released(p):
            key = f"{p['id']}@{p['version']}#checker"
            assert lock[key] == problems.checker_hash(p), key
            changed = {**p, "checker": p["checker"].replace("single-threaded", "multi-threaded").replace("<p>", "<p> ")}
            assert problems.checker_hash(changed) != lock[key]
            assert problems.checker_hash({**p, "refs": p["refs"][:-1]}) != lock[key]
    for e in problems.HISTORY:
        assert lock[f"{e['problem']}@{e['key']}#checker"] == problems.checker_hash(e), e["key"]


def test_a_version_is_released_on_a_date_and_its_change_note_has_the_same_label():
    from pathlib import Path

    for p in map(problems.public, problems.PROBLEMS):
        assert "amended" not in p["statement_label"] and "amended" not in p, p["id"]
        labels = {v["key"]: v["label"] for v in p["versions"]}
        if p["statement_released"]:
            assert p["statement_label"] == labels[p["version"]], p["id"]
        for m in p["amendments"]:
            assert m["label"] == labels[m["version"]], (p["id"], m["version"])
    assert problems.by_id("P11")["statement_label"] == "Version 1.2, released 2026-11-29"
    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    from arena import content

    page = content.meta("/problems/P1", "https://x", None, None, "Ignition")[2]
    for text in (html, page):
        assert "Amendments" not in text and "Change notes" in text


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
    assert "field_line_averaged_normalization += 1 / nalpha" in src, "the per-line weights add up to 1"
    from constellaration import forward_model

    assert "np.sum(qi_metrics.residuals**2)" in inspect.getsource(forward_model.forward_model)
    st = problems.by_id("P1")["statement"]
    assert "mean of (B̂<sub>QI</sub> − B̂)²" in st and "s = 1 − 1/196" in st
    assert "divides each difference by √2000 · √75 before squaring it" in st and "divided by 150,000" in st
    assert "sum of squares of the differences divided by" not in st


def _booz_xform_modes(mboz: int, nboz: int) -> tuple[int, int]:
    """Largest m and largest |n| (in units of N_fp) that booz_xform returns, on a small synthetic equilibrium."""
    import booz_xform
    import numpy as np

    b = booz_xform.Booz_xform()
    b.verbose, b.asym, b.nfp = 0, False, 3
    mpol, ntor, ns = 3, 2, 5
    xm, xn = zip(*[(m, n * b.nfp) for m in range(mpol) for n in range(-ntor, ntor + 1) if m or n >= 0])
    b.mpol, b.ntor, b.mnmax, b.xm, b.xn = mpol, ntor, len(xm), np.array(xm), np.array(xn)
    b.mpol_nyq, b.ntor_nyq, b.mnmax_nyq, b.xm_nyq, b.xn_nyq = mpol, ntor, len(xm), np.array(xm), np.array(xn)
    s = np.linspace(0, 1, ns)
    z = np.zeros((len(xm), ns))
    i10 = list(zip(xm, xn)).index((1, 0))
    rmnc, zmns, bmnc, bsubu, bsubv = z.copy(), z.copy(), z.copy(), z.copy(), z.copy()
    rmnc[0], rmnc[i10], zmns[i10] = 10.0, np.sqrt(s), np.sqrt(s)
    bmnc[0], bmnc[i10, 1:], bsubu[0, 1:], bsubv[0, 1:] = 1.0, -0.1, 0.1, 10.0
    b.init_from_vmec(ns, np.full(ns, 0.4), rmnc, z, z, zmns, z, z, bmnc, z, bsubu, z, bsubv, z,
                     np.ones(ns), np.zeros(ns), np.zeros(ns), s)
    b.mboz, b.nboz, b.compute_surfs = mboz, nboz, [ns - 2]
    b.run()
    return int(np.max(b.xm_b)), int(np.max(np.abs(b.xn_b))) // b.nfp


def test_the_stated_boozer_resolution_is_the_verifiers():
    import inspect

    import numpy as np
    from constellaration.boozer import boozer
    from constellaration.geometry import surface_rz_fourier
    from constellaration.mhd import ideal_mhd_parameters, vmec_settings, vmec_utils

    src = inspect.getsource(boozer.boozer_settings_from_equilibrium_resolution)
    assert "mpol = max(6 * mhd_equilibrium.mpol, 2)" in src and "ntor = max(2 * mhd_equilibrium.ntor - 1, 0)" in src
    assert "mpol=settings.n_poloidal_modes" in inspect.getsource(boozer.run_boozer)
    assert _booz_xform_modes(6, 3) == (5, 3), "booz_xform keeps m = 0..mboz-1 and |n| <= nboz"
    assert _booz_xform_modes(12, 1) == (11, 1)
    rc, zs = np.zeros((16, 31)), np.zeros((16, 31))
    rc[0, 15], rc[1, 15], zs[1, 15], zs[12, 15 + 13] = 1.0, 0.1, 0.1, 1e-3
    b = surface_rz_fourier.SurfaceRZFourier(r_cos=rc, z_sin=zs, n_field_periods=3)
    v = vmec_settings.vmec_settings_high_fidelity_fixed_boundary(b)
    d = vmec_utils.build_vmecpp_indata(ideal_mhd_parameters.boundary_to_ideal_mhd_parameters(b), b, v)
    assert (d.mpol, d.ntor) == (v.n_poloidal_modes, v.max_toroidal_mode) == (12, 13), "wout mpol, ntor are M_eq, N_eq"
    st = problems.by_id("P1")["statement"]
    assert "m = 0, …, 6<var>M</var><sub>eq</sub> − 1" in st and "|n| ≤ 2<var>N</var><sub>eq</sub> − 1" in st
    assert "up to 6<var>M</var>" not in st


def test_the_stated_mirror_ratio_is_the_verifiers():
    import inspect
    import types

    import numpy as np
    from constellaration import forward_model
    from constellaration.geometry import radial_profile, surface_utils
    from constellaration.mhd import magnetics_utils, vmec_utils

    def flat(f) -> str:
        return re.sub(r"\s+", "", inspect.getsource(f))

    src = flat(magnetics_utils._magnetic_field_strength_nyquist_resolution)
    for part in ("n_poloidal_modes=equilibrium.mpol", "max_toroidal_mode=equilibrium.ntor",
                 "n_radial_points=equilibrium.ns", "include_endpoints=True",
                 "2*np.pi/equilibrium.n_field_periods/(1+int(notequilibrium.lasym))"):
        assert part in src, part
    assert surface_utils.n_poloidal_toroidal_points_to_satisfy_nyquist_criterion(12, 11) == (30, 26)
    g = surface_utils.make_s_theta_phi_grid(5, 30, 26, phi_upper_bound=np.pi / 3, include_endpoints=True)
    assert g[-1, -1, -1].tolist() == [1.0, 2 * np.pi, np.pi / 3], "s = 1, θ = 2π and φ = π/N_fp are sampled"
    mm = flat(magnetics_utils.magnetic_mirror_ratio)
    assert "np.max(magnetic_field_strength,axis=(1,2))" in mm and "rho=np.sqrt(equilibrium.normalized_toroidal_flux_full_grid_mesh)" in mm
    assert "evaluate_at_normalized_effective_radius(magnetic_mirror_ratio,np.array([1.0]))" in flat(forward_model.forward_model)
    mag = flat(vmec_utils.magnetic_field_magnitude)
    assert "equilibrium.bmnc.T[1:,:]" in mag and "is_on_full_mesh=False" in mag and "nyquist_poloidal_mode_numbers" in mag
    ns = 7
    full = np.linspace(0, 1, ns)
    eq = types.SimpleNamespace(normalized_toroidal_flux_full_grid_mesh=full,
                               normalized_toroidal_flux_half_grid_mesh=full - (full[1] - full[0]) / 2)
    half = eq.normalized_toroidal_flux_half_grid_mesh[1:]
    y = (half ** 2)[:, None]
    edge = float(vmec_utils._build_radial_interpolator(eq, y, is_on_full_mesh=False)(1.0)[0])
    assert np.isclose(edge, y[-1, 0] + (y[-1, 0] - y[-2, 0]) / (half[-1] - half[-2]) * (1 - half[-1]), rtol=0, atol=1e-14)
    vals = np.random.default_rng(0).random(ns)
    prof = radial_profile.InterpolatedRadialProfile(rho=np.sqrt(full), values=vals)
    assert np.isclose(radial_profile.evaluate_at_normalized_effective_radius(prof, np.array([1.0]))[0], vals[-1])
    st = problems.by_id("P1")["statement"]
    row = st.split("<tr><td>Δ</td>")[1].split("</tr>")[0]
    assert "Nyquist grid" not in row and "s = 1" in row and "extrapolated linearly" in row
    assert "<var>n</var><sub>θ</sub> × <var>n</var><sub>φ</sub>" in row and "π/<var>N</var><sub>fp</sub>" in row
    assert "The sample grid for e<sub>max</sub>, Δ and L<sub>∇B</sub>" in st and "The grid is part of the definition." in st


def test_the_stated_truncation_count_is_the_analysis_output():
    import json
    from pathlib import Path

    out = json.loads((Path(__file__).parents[1] / "analysis/out/truncation_count.json").read_text())
    st = problems.by_id("P1")["statement"]
    day = __import__("datetime").date.fromisoformat(out["run_on"])
    assert f"As of {day.day} {day:%B %Y}" in st
    assert f"{out['boundaries_losing_coefficients']:,} of {out['boundaries']:,} recorded boundaries" in st
    assert f"{out['largest_lost_coefficient']:.1e}".startswith("5.3e-06") and "5.3 × 10<sup>−6</sup>" in st


def test_every_released_text_is_kept_and_readable():
    import json

    lock = json.loads(problems.STATEMENT_LOCK.read_text())
    for e in problems.HISTORY:
        key = f"{e['problem']}@{e['key']}"
        assert lock[key] == problems.lock_hash(key, e), key
        v = problems.version_public(e["problem"], e["key"])
        assert v["statement"] == e["statement"] and v["commit"] in SERVED, f"{key}: only texts served from main"
        if e.get("form") == "edited":
            assert e["note"], f"{key} must say that it was edited in place"
    for pid, keys in {"P1": ["1.0", "1.1-first", "1.1", "1.2"], "P7": ["1.0-first", "1.0"],
                      "P11": ["1.0-first", "1.0", "1.1", "1.2"], "P12": ["1.0-first", "1.0", "1.1", "1.2"]}.items():
        assert [v["key"] for v in problems.by_id(pid)["versions"]] == keys, pid
    assert problems.version_public("P1", "1.1-first")["superseded_by"]["key"] == "1.1"
    assert problems.version_public("P7", "1.0")["superseded_by"] is None
    labels = {v["key"]: v["label"] for v in problems.by_id("P1")["versions"]}
    assert labels == {"1.0": "Version 1.0, released 2026-11-28", "1.1-first": "Version 1.1 as first published, 2026-11-29",
                      "1.1": "Version 1.1 as edited in place, 2026-11-29", "1.2": "Version 1.2, released 2026-11-29"}


# Commits on main that served problem texts; a version made only on a branch was never public.
SERVED = ("5109f5a", "a07301f", "742b05e")
# main's statements.lock.json at 6e9c1d8, in main's scheme: sha256 of question, statement and resolution.
MAIN_LOCK = {"P1@1.1": "d19cb802865f98d225d7f792fb3d96213d1c164b75b1da819b307ed6a7ec6889",
             "P11@1.1": "9b70a9c0599b07913a31209e3f935d8f24920e3e8e91e45627d3ee6d2e73ba4d",
             "P12@1.1": "96141a41669b8d8bce1b3602e0c087588f7c0ea3ba87649ded372fe38f35cd95"}


def test_the_lock_keeps_what_main_served():
    import json

    lock = json.loads(problems.STATEMENT_LOCK.read_text())
    for key, h in MAIN_LOCK.items():
        assert lock[key] == h and problems.lock_entries()[key] == h, f"{key} must keep main's hash"
    p1 = problems.version_public("P1", "1.1")
    assert p1["commit"] == "742b05e", "P1@1.1 is the text main served and locked"
    assert problems.version_public("P1", "1.1-first")["commit"] == "a07301f"
    for e in problems.HISTORY:
        assert e["commit"] in SERVED, f"{e['problem']} {e['key']} was never served from main"


def test_version_pages_and_api(monkeypatch, tmp_path):
    from arena import content

    t, _, html, _ = content.meta("/problems/P1/1.0", "https://x", None, None, "Ignition")
    assert "superseded" in t and "5109f5a" in html and "Read the current page of P1" in html
    assert content.meta("/problems/P1/9.9", "https://x", None, None, "Ignition") is None
    canonical = content.meta("/problems/P1", "https://x", None, None, "Ignition")
    _, _, page, _ = canonical
    assert "/problems/P1/1.1-first" in page and "Draft track S4" in page and 'id="draft-s4"' in page
    assert content.meta("/problems/P1/1.2", "https://x", None, None, "Ignition") == canonical, "the current version"
    cur = problems.version_public("P1", "1.2")
    assert cur["current"] and cur["superseded_by"] is None and cur["statement"] == problems.by_id("P1")["statement"]
    assert cur["canonical"] == "/problems/P1" and cur["permalink"] == "/problems/P1/1.2"
    assert not problems.version_public("P1", "1.1")["current"]
    t, _, _, _ = content.meta("/problems/P1/1.1-first", "https://x", None, None, "Ignition")
    assert t.startswith("P1 1.1 as first published (superseded)"), "the server's title uses the version's label"
    for p in problems.PROBLEMS:
        for v in problems.versions(p):
            assert v["permalink"] == f"/problems/{p['id']}/{v['key']}"
            assert problems.version_public(p["id"], v["key"])["key"] == v["key"]
    monkeypatch.setenv("ARENA_DB", str(tmp_path / "desk.db"))
    import importlib

    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    with TestClient(srv.app) as c:
        assert c.get("/api/problems/P11/versions/1.0").json()["key"] == "1.0"
        assert c.get("/api/problems/P11/versions/7.0").status_code == 404
        assert c.get("/problems/P1/1.1", headers={"accept": "text/html"}).status_code == 200
        assert c.get("/api/problems/P1/versions/1.2").json()["current"] is True
        assert c.get("/api/problems/P1/versions/1.2.json").json()["key"] == "1.2"
        cur = c.get("/problems/P1/1.2", headers={"accept": "text/html"})
        assert cur.status_code == 200 and re.search(r'<link rel="canonical" href="[^"]*/problems/P1">', cur.text)
        old = c.get("/problems/P1/1.1-first", headers={"accept": "text/html"}).text
        assert re.search(r'<link rel="canonical" href="[^"]*/problems/P1/1\.1-first">', old)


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
    assert c["drafts"] == stage["draft"] and c["waiting"] == stage["waiting"]
    assert c["released"] + c["drafts"] + c["waiting"] == c["problems"]


def test_status_words_are_not_overloaded():
    for p in map(problems.public, problems.PROBLEMS):
        text = " ".join(str(p[k] or "") for k in ("resolution", "checker", "missing", "to_open", "you_can"))
        assert not re.search(r">\s*Open\.\s*<", text), f"{p['id']}: 'Open' means unsolved, not a status"


def test_navigation_links_the_whole_collection():
    ps = [problems.public(p) for p in problems.PROBLEMS]
    assert ps[0]["prev"] is None and ps[-1]["next"] is None
    for a, b in zip(ps, ps[1:]):
        assert a["next"] == b["id"] and b["prev"] == a["id"]


def test_the_version_rule_is_dated_and_names_every_text_edited_in_place():
    from pathlib import Path

    rule = problems.all_public()["version_rule"]
    assert "29 November 2026" in rule and "742b05e" in rule
    for e in problems.HISTORY:
        if e.get("form") == "edited":
            assert f"{e['problem']} {e['version']}" in rule, e["problem"]
    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    assert "released text is never edited" not in html
    assert "d.version_rule" not in html, "each problem's Versions card lists the texts edited in place"
    assert "of those problem accepts" not in html and "1 ? \"problem accepts\"" not in html


def _sentences(html: str) -> set[str]:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    return {s.strip() for s in re.split(r"(?<=[.;:?])\s+", text) if len(s.split()) > 8}


def test_each_sentence_has_one_home():
    """A sentence of more than 8 words is said on one route only: the index holds the definitions, a problem's page
    holds what is about that problem."""
    d = problems.all_public()
    routes = {"/problems": " ".join([d["scope"], d["opening_rule"], *(x["text"] for x in d["stages"]),
                                     *(x["text"] for x in d["terms"]), *(x["text"] for x in d["kinds"])])}
    for p in d["problems"]:
        routes[f"/problems/{p['id']}"] = " ".join(str(x) for x in [
            p["why"], p["statement"], p["resolution"], p["checker"], p["derived"], p["evidence"], p["missing"],
            p["to_open"], p["you_can"], *(m["text"] for m in p["amendments"]), *(t["text"] for t in p["draft_tracks"]),
            *(x["known"] for x in p["parts"]), (p["withdrawn"] or {}).get("text")] if x)
    seen: dict[str, str] = {}
    for route, text in routes.items():
        for s in _sentences(text):
            assert seen.setdefault(s, route) == route, f"said on {seen[s]} and {route}: {s}"
    from pathlib import Path

    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    page = html[html.index("function statusCard("):html.index("async function pLeaderboards(")]
    for field in ("status_text", "kind_text", "terms.find", "p.checker_label"):
        assert field not in page, f"a problem's page links to the definition on /problems instead of {field}"
    for term in d["terms"]:
        assert term["text"] not in d["opening_rule"] + " ".join(x["text"] for x in d["stages"])
    assert not re.search(r"exact version|fresh run", d["opening_rule"] + " ".join(x["text"] for x in d["stages"])), \
        "pinned is defined once, in the terms"


# Every commit a draft names was read from the upstream repository at that tag on 2026-11-29 (git ls-remote).
_UPSTREAM = {"8a8ee83": "google-deepmind/torax tag v2.0.0", "c0ae5b2": "ukaea/PROCESS tag v3.4.2",
             "1a200f4": "UKAEA-IBM-STFC-Fusion-FMs/tokamark tag OS_v2.0",
             "1e7c489": "UKAEA-IBM-STFC-Fusion-FMs/tokamark_baseline tag OS_v2.0"}


def test_drafts_name_only_confirmed_versions_and_sources():
    for p in map(problems.public, problems.PROBLEMS):
        if p["statement_released"]:
            continue
        text = " ".join(str(p[k] or "") for k in ("statement", "checker", "missing", "to_open", "you_can"))
        for c in re.findall(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7}\b", text):
            assert c in _UPSTREAM and c[:4] in text, f"{p['id']} names commit {c}, which nobody confirmed"
    p3 = problems.by_id("P3")["statement"]
    assert "collisionless" not in p3 and "collision frequency" in p3
    p5 = problems.by_id("P5")
    assert p5["refs"][0][1] == "https://arxiv.org/abs/2602.24049v3" and "64 MW" in p5["statement"]
    p6 = problems.by_id("P6")["statement"]
    assert "Ohmic" in p6 and "Q_fusion" in p6 and "tag v2.0.0" in p6
    p7 = problems.by_id("P7")["statement"]
    for exact in ("src/tokamark/metadata/TokaMark_temporal_data_splits.csv", "11,188", "3,109", "6,525", "1,554",
                  "src/tokamark/metadata/random_split_signals_stats.yaml", "3,107", "6,473", "1,547"):
        assert exact in p7, exact
    p8 = problems.by_id("P8")
    assert "FENDL-3.2c" in p8["statement"] and "INDC(NDS)-0905" in p8["statement"]
    assert not re.search(r"with FENDL-3\.2(?![bc])", p8["statement"] + p8["checker"] + p8["missing"])
    p10 = problems.by_id("P10")["statement"]
    assert "tag v3.4.2" in p10 and "14 August 2026" in p10 and "1000 MW" in p10


_CHECKER_WORDS = ("checker", "code", "evaluator", "SIMPLE", "GX", "TORAX", "OpenMC", "PROCESS", "Lean", "Mathlib",
                  "constellaration")


def test_fixed_and_pinned_each_have_one_meaning():
    d = problems.all_public()
    assert [t["id"] for t in d["terms"]] == ["fixed", "pinned", "version"] and all(t["text"] for t in d["terms"])
    for p in d["problems"]:
        text = " ".join(re.sub(r"<[^>]+>", "", str(p[k] or "")) for k in
                        ("statement", "checker", "missing", "to_open", "you_can", "evidence", "status_text"))
        for s in re.split(r"(?<=[.;])\s+", text):
            if re.search(r"\bpin(ned|s|ning)?\b", s, re.IGNORECASE):
                assert any(w in s for w in _CHECKER_WORDS), f"{p['id']}: 'pinned' is only said of a checker: {s}"
        if not p["statement_released"] or p["id"] == "P1":
            assert not re.search(r"\b[Dd]ecided\b", text), f"{p['id']}: say 'fixed', not 'decided'"
    assert "Everything is pinned" not in problems.READINESS["P7"]["missing"]


def test_p1_states_what_the_checker_does_with_a_failed_or_slow_run():
    import inspect

    from arena import engine, eval_worker, github_verify, verifier

    p1 = problems.by_id("P1")
    st = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", p1["statement"]))
    assert "infeasible" not in st, "a run that fails is rejected, not infeasible"
    rule = st[st.index("If VMEC++ does not converge"):]
    limits = {b: BOARDS[b].timeout_s for b in ("s1-geometrical", "s2-simple-to-build", "s3-mhd-stable")}
    assert limits == {"s1-geometrical": 1800, "s2-simple-to-build": 3600, "s3-mhd-stable": 3600}
    # The set rule of verifier.decide on fix/pipeline-followups (be4264c), which run_each and run_dir follow here.
    for said in ("If VMEC++ does not converge for a boundary, or the forward model raises an error, the boundary is "
                 "rejected",
                 "1800 s on S1 and 3600 s on S2 and S3, for submissions and for re-runs",
                 "A run that exits without a result or runs out of time, or whose two runs disagree, gives no verdict",
                 "A submission with a rejected boundary is rejected, whatever its other boundaries did, and the first "
                 "rejected boundary names the reason",
                 "Without a rejected boundary, a boundary without a verdict leaves the submission neither scored nor "
                 "rejected"):
        assert said in rule, said
    # The checker: an exception in the forward model is a rejection; a timeout is a fault, which is not a verdict.
    assert 'resp = {"ok": False' in inspect.getsource(eval_worker.main)
    run = inspect.getsource(verifier.run)
    assert 'RunResult("fault", f"{TIMED_OUT}' in run and 'RunResult("rejected", f"forward model failed' in run
    assert "timeout_s=board.timeout_s" in inspect.getsource(verifier.run_each)
    assert "verifier.run_each(board, boundaries)" in inspect.getsource(engine.Engine.process)
    R = verifier.RunResult
    runs = [R("fault", verifier.TIMED_OUT, [], 1.0, {}), R("rejected", "forward model failed: a", [], 1.0, {}),
            R("rejected", "forward model failed: b", [], 1.0, {})]
    d = verifier.decide(runs)
    assert d.status == "rejected" and d.reason == "boundary 2: forward model failed: a", "the first rejection decides"
    assert verifier.decide(runs[:1] + [R("ok", "", [{}], 1.0, {})]).status == "fault", "else no verdict"
    assert github_verify.ORDER[0] == "rejected" and set(github_verify.ORDER[1:]) == {"unstable", "fault"}
    assert "for st in ORDER" in inspect.getsource(github_verify._merge), "the parts of a set merge by the same rule"
    assert "single-threaded" in p1["checker"] and "each boundary runs in its own process" in st.lower()
    note = next(m["text"] for m in p1["amendments"] if m["version"] == "1.2")
    assert "as in constellaration and on the ConStellaration leaderboard" not in note
    assert "The time limits are Ignition's" in note, "neither constellaration nor the leaderboard has one"


def test_p1_states_the_exception_for_imported_records_once():
    p1 = problems.by_id("P1")
    assert "Records imported from the ConStellaration leaderboard" in p1["resolution"]
    assert "an independent re-run must reproduce the result first" in p1["resolution"]
    elsewhere = " ".join(str(p1[k] or "") for k in ("statement", "checker", "evidence", "you_can", "why"))
    assert "imported" not in elsewhere, "one home: What counts"
    assert "Ties go to the earlier submission" not in p1["resolution"], "the statement states the tie rule"


def test_p1_says_what_each_re_run_outcome_does_to_an_imported_record():
    import inspect

    from arena import rerun

    assert rerun.COMPLETED == ("match", "differs"), "only these replace the imported numbers"
    assert "classify(e, i, r)[\"outcome\"] in COMPLETED" in inspect.getsource(rerun.overrides)
    outcomes = {"match", "differs", "fails", "unstable", "unfinished"}
    assert outcomes == {c for c in re.findall(r'"outcome": "(\w+)"', inspect.getsource(rerun.classify))} | {"differs"}
    res = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", problems.by_id("P1")["resolution"]))
    assert "A re-run with the pinned checker that gives a result, matching or not, replaces that score" in res
    assert "A re-run that fails, gives two different results or does not finish leaves the leaderboard's score" in res
    assert "completes" not in res


def test_p1_states_how_q_samples_its_points():
    import inspect

    from constellaration.omnigeneity import qi

    src = inspect.getsource(qi.quasi_isodynamicity_residual)
    assert "output_phi = np.linspace(phi_start, phi_end, nphi_out)" in src, "both ends of the field period"
    assert "UnivariateSpline(phis, modb[:, ialpha], k=1, s=0)" in src, "B is interpolated linearly"
    row = re.sub(r"\s+", " ", problems.by_id("P1")["statement"].split("<tr><td>Q</td>")[1].split("</tr>")[0])
    assert "both ends included" in row.split("2000")[1] and "linear interpolations" in row


def test_p1_status_claims_only_what_the_evidence_shows():
    import json
    from pathlib import Path

    p1 = problems.by_id("P1")
    runs = json.loads((Path(__file__).parents[1] / "analysis/out/record_threshold.json").read_text())
    assert sorted(runs) == ["s1-geometrical", "s2-simple-to-build"] and [len(v) for v in runs.values()] == [3, 3]
    assert all(r["reproduces"] and r["official_grid"] == r["recorded_score"] for v in runs.values() for r in v)
    assert p1["evidence"] is None, "the evidence is computed from the landed re-run, never written by hand"
    progress = {"s1-geometrical": {"boundaries": 58, "done": 58, "match": 58},
                "s2-simple-to-build": {"boundaries": 42, "done": 42, "match": 40},
                "s3-mhd-stable": {"boundaries": 4000, "done": 3986, "match": 3986}}
    ev = problems.checker_evidence(problems.by_id_raw("P1"), progress)
    assert ev["evidence"] == ("S1: 58 of 58 imported boundaries re-run, 58 with the same verdict. S2: 42 of 42 imported "
                              "boundaries re-run, 40 with the same verdict. S3: 3,986 of 4,000 imported boundaries re-run, "
                              "3,986 with the same verdict.")
    assert [r["track"] for r in ev["evidence_rows"]] == ["S1", "S2", "S3"]
    assert problems.checker_evidence(problems.by_id_raw("P2"), progress) == {}, "only a problem that is live"
    pinned = next(t["text"] for t in problems.all_public()["terms"] if t["id"] == "pinned")
    assert "reproduced the recorded results of known submissions" in pinned
    assert "accepted known proofs and rejected known non-proofs" in pinned, "a proof checker can be pinned too"
    urls = [u for _, u in p1["evidence_links"]]
    assert urls == ["/rerun"]
    for p in problems.all_public()["problems"]:
        for k in ("status_text", "checker", "missing", "to_open", "you_can"):
            assert "reproduces known results" not in str(p[k] or ""), (p["id"], k)
    assert "reproduces known results" not in problems.OPENING_RULE


def test_p4_says_what_a_visitor_can_do_now_and_which_target_is_proposed():
    import json
    from pathlib import Path

    p4 = problems.by_id("P4")
    assert "submit" not in p4["you_can"].lower() and "GitHub" in p4["you_can"] and "nothing is scored" in p4["you_can"]
    runs = json.loads((Path(__file__).parents[1] / "analysis/out/record_threshold.json").read_text())
    s2 = max(runs["s2-simple-to-build"], key=lambda r: r["recorded_score"])
    st = p4["statement"]
    assert f"submission {s2['id']}" in st and "Not fixed yet: the target boundary" in st
    assert "target" in p4["missing"]


def test_an_agent_reads_the_evidence_and_every_version_address_over_mcp():
    import asyncio
    import json

    import httpx

    from arena import mcp_server

    progress = {"s1-geometrical": {"boundaries": 58, "done": 58, "match": 58}}
    files = {f"/api/problems/{p['id']}.json": {**problems.public(p), **problems.checker_evidence(p, progress)}
             for p in problems.PROBLEMS}

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=files[req.url.path]) if req.url.path in files else httpx.Response(404, text="no")

    api = mcp_server.Api("https://static.example", httpx.AsyncClient(base_url="https://static.example",
                                                                       transport=httpx.MockTransport(handler)))
    res = asyncio.run(mcp_server.build(api).call_tool("get_problem", {"problem_id": "P1"}))
    p1 = json.loads(res.content[0].text)
    assert "imported boundaries re-run" in p1["evidence"] and p1["version"] == "1.2"
    assert [v["url"] for v in p1["versions"]][-2:] == ["https://static.example/problems/P1/1.1",
                                                       "https://static.example/problems/P1/1.2"]


def test_client_navigation_keeps_the_canonical_address_and_the_server_title():
    from pathlib import Path

    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    route = html[html.index("async function route()"):html.index("let routedOnce")]
    assert "setCanonical(path)" in route and "CANON = null" in route
    assert "if (v.current) { CANON = v.canonical;" in html, "the current version's address is the problem's page"
    board = html[html.index("async function pBoard("):html.index("const geo = seed")]
    assert "${b.title} leaderboard" not in board, "the board title names its track once"
    assert 'leaderboard · Ignition`' in board and '", " + prob.id' in board


def test_reproducibility_is_stated_per_platform():
    """Two runs on the checker's platform agree bit for bit; on another CPU, rounding moves numbers by up to 1e-6
    relative (S-d4bb65522d70: the QI residual by 9.4e-8), with the same feasibility and record decision."""
    for p in map(problems.public, problems.PROBLEMS):
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", " ".join(str(p[k] or "") for k in (
            "statement", "resolution", "checker", "evidence", "missing", "to_open", "you_can"))))
        for s in re.split(r"(?<=[.;])\s+", text):
            if "bit for bit" in s:
                assert "one machine" in s, f"{p['id']}: bit for bit holds on one machine only: {s}"
    st = re.sub(r"\s+", " ", problems.by_id("P1")["statement"])
    assert "match the ConStellaration leaderboard bit for bit" not in st
    assert "Two runs on one machine give the same numbers bit for bit" in st
    assert "9.4 × 10<sup>−8</sup> relative" in st and "S-d4bb65522d70" in st, "what was measured, not a bound"
    assert "says whether its feasibility and record decisions are the same as recorded" in st
    assert "within 10<sup>−6</sup>" not in st and "agree within" not in st, "no promise the checker cannot keep"


def test_a_problem_that_cannot_be_stated_says_what_it_waits_for():
    p9 = problems.by_id("P9")
    assert p9["status"] == "waiting" and p9["status_label"] == "Waiting for data" and p9["missing"] == "fusion irradiation data"
    assert p9["stage"] == 0, "not a step on the way to accepting submissions"
    assert "irradiation data" in p9["statement"]


def test_open_means_unsolved_only():
    from pathlib import Path

    d = problems.all_public()
    texts = [d["scope"], d["opening_rule"], *(x["text"] + " " + x["label"] for x in d["stages"]),
             *(t["text"] for t in d["terms"]), *(o["reason"] for o in d["out_of_scope"])]
    for p in d["problems"]:
        texts += [str(p[k] or "") for k in ("why", "statement", "resolution", "checker", "derived", "missing",
                                             "to_open", "you_can", "statement_label", "status_label")]
    for t in texts:
        t = re.sub(r"<[^>]+>", " ", t)
        assert not re.search(r"\bopen(s|ed|ly)?\b(?!-source)", t, re.I), f"'open' only for unsolved problems: {t[:120]}"
    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    for said in ("open for review", "Opens when", "How a problem opens", "checked by pinned programs"):
        assert said not in html, said


def test_index_rows_say_what_is_missing_and_drafts_link_to_their_list():
    from pathlib import Path

    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    row = html[html.index("function problemRow("):html.index("const plistHead")]
    assert "Missing: ${esc(p.missing)}" in row
    card = html[html.index("function statusCard("):html.index("function subCard(")]
    assert 'href="#not-fixed"' in card and "p.why_not" not in card
    from arena import content

    page = content.meta("/problems/P6", "https://x", None, None, "Ignition")[2]
    assert "Missing: limits, flat-top window, heating floor." in page and "href='#not-fixed'" in page


def test_problem_pages_put_status_before_reading_and_show_no_library_summaries():
    from pathlib import Path

    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    page = html[html.index("async function pProblem("):html.index("async function pLeaderboards(")]
    assert page.index('<aside class="pside">') < page.index("From the library"), "status and tracks come first"
    assert "libList(p.reading.slice(0, 3), {summary: false})" in page, "a summary's home is its library page"
    assert 'L("/library?problem=" + p.id)' in page, "the link to the rest opens the library on the problem"
    assert "Not yet summarised by Ignition. Read it at the source." not in html, "an entry with no summary shows none"


def test_library_text_on_problem_pages_claims_bit_for_bit_only_for_one_machine():
    """Problem pages show library titles and authors; the seed's summaries feed the library pages they link to."""
    from arena import library

    for it in library.SEED:
        for field in ("title", "summary"):
            text = str(it.get(field) or "")
            if "bit for bit" in text or "bit-identical" in text:
                assert "one machine" in text, f"{it['title']}: {text}"


def test_rendered_problem_pages_say_each_sentence_once():
    """The HTML a crawler reads for /problems and every problem's page: a sentence of more than 8 words appears on
    one route only. Superseded version pages are archives and are not checked."""
    from arena import content

    seen: dict[str, str] = {}
    for route in ["/problems", *(f"/problems/{p['id']}" for p in problems.PROBLEMS)]:
        html = content.meta(route, "https://x", None, None, "Ignition")[2]
        html = re.sub(r"<(nav)\b.*?</\1>", " ", html, flags=re.S)
        blocks = re.sub(r"</?(h[1-6]|p|li|dt|dd|td|th|summary|tr)\b[^>]*>", "\n", html)
        for s in {x for b in blocks.split("\n") for x in _sentences(b) if not x.endswith("?")}:  # the question names it
            assert seen.setdefault(s, route) == route, f"said on {seen[s]} and {route}: {s}"


def test_a_problem_off_the_scale_is_not_read_as_step_zero():
    import json
    import subprocess
    from pathlib import Path

    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    start = html.index("const ST_LABEL = ")
    code = html[start:html.index("const WORDS = ", start)] + ("const esc = s => s;\nconsole.log(JSON.stringify("
                                                               "[stageMeter('waiting'), stageMeter('draft')]));")
    waiting, draft = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60).stdout)
    assert "step 0" not in waiting and "Waiting for data" in waiting and "step 1 of 3" in draft


def test_each_source_line_names_its_own_sources():
    seen = {}
    for p in problems.PROBLEMS:
        if p["derived"]:
            assert seen.setdefault(p["derived"], p["id"]) == p["id"], f"{p['id']} repeats {seen[p['derived']]}'s line"



def test_the_evidence_is_computed_from_the_stored_re_run(tmp_path):
    import json

    from arena import content
    from arena.store import Store

    store = Store(tmp_path / "t.db")
    for i, (bid, total, done, match) in enumerate([("s1-geometrical", 1, 1, 1), ("s1-geometrical", 1, 1, 0),
                                                    ("s3-mhd-stable", 3, 2, 2)]):
        store.insert_submission(id=f"hf-{i}", board=bid, handle="hf:x", source="hf", created=float(i), status="accepted",
                                payload="[]", payload_hash=str(i), n_boundaries=total, reason="",
                                rerun=json.dumps({"total": total, "done": done, "match": match}))
    progress = content.rerun_progress(store)
    assert progress["s1-geometrical"] == {"boundaries": 2, "done": 2, "match": 1}
    ev = problems.checker_evidence(problems.by_id_raw("P1"), progress)
    assert ev["evidence"] == ("S1: 2 of 2 imported boundaries re-run, 1 with the same verdict. S3: 2 of 3 imported "
                              "boundaries re-run, 2 with the same verdict.")
    page = content.meta("/problems/P1", "https://x", store, None, "Ignition")[2]
    assert "2 of 2 imported boundaries re-run" in page


def test_pinned_is_said_only_as_defined():
    d = problems.all_public()
    for p in d["problems"]:
        text = " ".join(re.sub(r"<[^>]+>", "", str(p[k] or "")) for k in ("checker", "missing", "to_open", "you_can"))
        assert not re.search(r"\bpin(s|ned|ning)?\b[^.;]*\bversions?\b", text, re.I), f"{p['id']}: a checker is pinned"
        assert not re.search(r"\bPinning\b", text), f"{p['id']}: {text}"
        assert "Pin SIMPLE and reproduce" not in text


def test_the_product_is_not_the_subject_of_a_statement():
    for p in map(problems.public, problems.PROBLEMS):
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", " ".join(str(p[k] or "") for k in (
            "statement", "resolution", "checker"))))
        for s in re.split(r"(?<=[.;:])\s+", text):
            assert not re.match(r"Ignition('s)?\b", s), f"{p['id']}: {s}"
        assert "until Ignition" not in text and "no rule yet" not in text, p["id"]


def test_superseded_notes_point_to_the_change_note_without_a_count():
    note = problems.version_public("P1", "1.1")["note"]
    assert "change note of version 1.2" in note and not re.search(r"\b(two|three|four) things\b", note)


def test_the_low_findings_of_round_7_stay_fixed():
    from pathlib import Path

    from arena import content

    p8 = problems.by_id("P8")["statement"]
    nf = p8.split('<p id="not-fixed">')[1].split("</p>")[0]
    assert "geometry" in nf and "materials" in nf and "FENDL release" in nf
    assert "flat-top" in problems.by_id("P6")["missing"] and "GX version" in problems.by_id("P3")["missing"]
    assert "held-out" not in problems.by_id("P7")["missing"]
    assert problems.by_id("P11")["missing"] == problems.by_id("P12")["missing"] == "an audited Lean statement core"
    p1 = problems.by_id("P1")
    assert p1["draft_tracks"][0]["draft"] == "2026-11-29"
    page = content.meta("/problems/P1", "https://x", None, None, "Ignition")[2]
    assert "<h2>How answers are checked</h2>" in page and "<h2>Checker</h2>" not in page
    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    assert "fmt(lb.community_value" not in html, "a record is rounded one way: sv(), as on its board"



def test_p1_statements_follow_the_code_they_describe():
    import inspect

    from arena import rerun
    from harness import cs

    src = inspect.getsource(rerun)
    assert "timeout_s=board.timeout_s" in src and "BOUNDARY_TIMEOUT_S" not in src, "re-runs use the track's limit"
    assert "def _decision(" in inspect.getsource(cs) and "feasible" in cs.EXACT, "reproduce compares the decisions"
    assert rerun.TOLERANCE == cs.TOLERANCE, "a re-run has the same verdict by reproduce's rule"
    st = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", problems.by_id("P1")["statement"]))
    assert ("re-runs a submission, says whether its feasibility and record decisions are the same as recorded, and lists "
            "every number that differs") in st
    assert "the near-copy rule of fix/near-copies" in inspect.getsource(problems), "a marked place for its paragraph"


def test_a_released_text_fixes_its_checker():
    p2 = problems.by_id("P2")
    assert not p2["statement_released"] and p2["draft"] and p2["status"] == "draft", "P2 left SIMPLE unfixed"
    nf = re.sub(r"<[^>]+>", "", p2["statement"].split('<p id="not-fixed">')[1].split("</p>")[0])
    assert "SIMPLE version" in nf and "integration settings" in nf and "random number generator" in nf
    for p in map(problems.public, problems.PROBLEMS):
        if p["checker_state"] == "chosen":
            assert re.search(r"\d+\.\d+|tag ", p["checker"]), f"{p['id']}: chosen means its version is named"
        if p["statement_released"]:
            assert p["checker_state"] in ("pinned", "building", "chosen", "named")
    assert problems.by_id("P3")["checker_state"] == problems.by_id("P12")["checker_state"] == "named"


def test_the_index_says_what_the_collection_holds_from_its_counts():
    from arena import content

    _, desc, html, _ = content.meta("/problems", "https://x", None, None, "Ignition")
    c = problems.all_public()["counts"]
    for text in (desc, html):
        assert "each with an exact statement, a checker and a rule for what counts" not in text
        assert problems.count_sentence(c) in text
    assert problems.count_sentence(c) == ("Three have a released statement and one accepts submissions; eight are "
                                          "drafts and one waits for data.")


def test_one_thing_is_said_once_on_decisive_and_record_pages():
    from pathlib import Path

    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    card = html[html.index("function subCard("):html.index("// Every released text of a problem")]
    assert "x.known" not in card, "the statement's known results, not the card, say what is known"
    assert "One question, settled by" not in card, "What counts says how a decisive problem is settled"
    for p in map(problems.public, problems.PROBLEMS):
        assert not p["resolution"].startswith("<p>A record problem"), f"{p['id']}: the kind label says it"
    p9 = problems.by_id("P9")
    text = " ".join(str(p9[k]) for k in ("statement", "resolution", "derived", "statement_label", "checker"))
    assert len(re.findall(r"\b(not stated|not defined|no statement)\b", text, re.I)) <= 1, text


def test_the_round_8_low_findings_stay_fixed():
    import json
    from pathlib import Path

    html = (Path(__file__).parents[1] / "web/index.html").read_text()
    assert "N\\u00a0=\\u00a0" in html, "N = 2 does not break"
    assert "const dated = t =>" in html and "dated(v.label)" in html, "a date does not break at its hyphens"
    assert ".pstat caption{" in html and "text-align:left" in html[html.index(".pstat caption{"):][:60]
    assert 'problemRail(allp, prob ? prob.id : null, "location")' in html, "a board page is not P1's page"
    assert "groupSolvers(lb).length" in html[html.index("function subCard("):html.index("// Every released text")]
    assert "From the library" in html and "Read before you start" not in html
    assert 'L("/library?problem=" + p.id)' in html and 'get("problem")' in html, "the filter lives in the URL"
    assert problems.by_id("P4")["missing"] == "target boundary, limits"
    assert problems.by_id("P8")["missing"] == "data, geometry, materials, source, fluence"
    assert next(m for m in problems.by_id("P11")["amendments"] if m["version"] == "1.2")["text"].startswith("Wording only")
    p12 = problems.version_public("P12", "1.1")
    assert p12["derived"] == "Statement by the Ignition editors; open for review.", "main's source line"
    lock = json.loads(problems.STATEMENT_LOCK.read_text())
    assert all(f"{k}#context" in lock for k in lock if "#" not in k), "the lock covers the source line and why"


def test_what_counts_says_the_direction_once():
    p7 = problems.by_id("P7")
    assert "Lower is better" not in p7["statement"] and "a lower score than the standing record" in p7["resolution"]
