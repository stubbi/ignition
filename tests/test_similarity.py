"""The surface distance finds every rewrite of a design and never mistakes a different design for it."""

import json
import math
from pathlib import Path

import numpy as np
import pytest

from arena import similarity

RECORD = json.loads((Path(__file__).with_name("record_hf-ace439211aa4.json")).read_text())  # the S1 record


def boundary(rc, zs, nfp):
    return {"r_cos": np.asarray(rc).tolist(), "z_sin": np.asarray(zs).tolist(), "n_field_periods": nfp,
            "is_stellarator_symmetric": True}


def arrays(b):
    return np.array(b["r_cos"], dtype=float), np.array(b["z_sin"], dtype=float)


def canonical(rc, zs):
    """constellaration's form: r_cos zero at m = 0, n < 0 and z_sin zero at m = 0, n <= 0."""
    rc, zs = rc.copy(), zs.copy()
    nt = (rc.shape[1] - 1) // 2
    rc[0, nt + 1:] += rc[0, :nt][::-1]
    zs[0, nt + 1:] -= zs[0, :nt][::-1]
    rc[0, :nt] = 0.0
    zs[0, :nt + 1] = 0.0
    return rc, zs


def evaluate(b, theta, phi):
    rc, zs = arrays(b)
    nt = (rc.shape[1] - 1) // 2
    nfp = b["n_field_periods"]
    R, Z = np.zeros_like(theta), np.zeros_like(theta)
    for m in range(rc.shape[0]):
        for j, n in enumerate(range(-nt, nt + 1)):
            a = m * theta - n * nfp * phi
            R += rc[m, j] * np.cos(a)
            Z += zs[m, j] * np.sin(a)
    return R, Z


def refit(b, lam=0.1, mpol=20):
    """The same surface with the poloidal angle theta' = theta - lam sin(theta), refitted to m <= mpol."""
    rc0, _ = arrays(b)
    nt, nfp = (rc0.shape[1] - 1) // 2, b["n_field_periods"]
    tp = 2 * np.pi * np.arange(256) / 256
    ph = (2 * np.pi / nfp) * np.arange(4 * nt + 4) / (4 * nt + 4)
    TP, PH = np.meshgrid(tp, ph, indexing="ij")
    R, Z = evaluate(b, TP + lam * np.sin(TP), PH)
    rc, zs = np.zeros((mpol + 1, 2 * nt + 1)), np.zeros((mpol + 1, 2 * nt + 1))
    for m in range(mpol + 1):
        for j, n in enumerate(range(-nt, nt + 1)):
            if m == 0 and n < 0:
                continue
            a = m * TP - n * nfp * PH
            w = 1.0 if (m, n) == (0, 0) else 2.0
            rc[m, j] = w * np.mean(R * np.cos(a))
            if not (m == 0 and n <= 0):
                zs[m, j] = w * np.mean(Z * np.sin(a))
    return boundary(rc, zs, nfp)


def rewrites(b):
    """The same surface written in every other way the format allows, each in constellaration's form."""
    rc, zs = arrays(b)
    nt = (rc.shape[1] - 1) // 2
    m = np.arange(rc.shape[0])[:, None]
    n = np.arange(-nt, nt + 1)[None, :]
    nfp = b["n_field_periods"]
    out = {"theta from the inboard side": boundary(*canonical(rc * (-1.0) ** m, zs * (-1.0) ** m), nfp),
           "theta reversed": boundary(*canonical(rc[:, ::-1], -zs[:, ::-1]), nfp),
           "half a period on": boundary(rc * (-1.0) ** n, zs * (-1.0) ** n, nfp),
           "twice the size": boundary(2 * rc, 2 * zs, nfp),
           "another poloidal angle": refit(b)}
    big_r, big_z = np.zeros((rc.shape[0] + 3, rc.shape[1] + 4)), np.zeros((rc.shape[0] + 3, rc.shape[1] + 4))
    big_r[:rc.shape[0], 2:-2], big_z[:rc.shape[0], 2:-2] = rc, zs
    big_r[-1, 0] = big_z[-1, -1] = big_r[rc.shape[0] + 1, 3] = 1e-14
    out["padded with 1e-14 modes"] = boundary(big_r, big_z, nfp)
    return out


def fewer_periods(b, k):
    """The same surface written with nfp / k periods: mode n becomes n k."""
    rc, zs = arrays(b)
    nt = (rc.shape[1] - 1) // 2
    big_r, big_z = np.zeros((rc.shape[0], 2 * nt * k + 1)), np.zeros((rc.shape[0], 2 * nt * k + 1))
    for j, n in enumerate(range(-nt, nt + 1)):
        big_r[:, nt * k + n * k], big_z[:, nt * k + n * k] = rc[:, j], zs[:, j]
    return boundary(big_r, big_z, b["n_field_periods"] // k)


def mirrored(b):
    rc, zs = arrays(b)
    return boundary(*canonical(rc[:, ::-1], zs[:, ::-1]), b["n_field_periods"])


def small(nt=4, mpol=5, nfp=3):
    rc, zs = np.zeros((mpol, 2 * nt + 1)), np.zeros((mpol, 2 * nt + 1))
    rc[0, nt], rc[1, nt], zs[1, nt] = 1.0, 0.12, 0.12
    rc[0, nt + 1], zs[0, nt + 1], rc[1, nt + 1], zs[1, nt + 1], rc[2, nt + 2] = 0.05, -0.04, 0.03, 0.02, 0.01
    return boundary(rc, zs, nfp)


def test_the_poloidal_angle_does_not_change_the_size():
    a, c = similarity.Shape(RECORD), similarity.Shape(refit(RECORD))
    assert a.minor == pytest.approx(c.minor, abs=1e-12)
    rc, rc2 = arrays(RECORD)[0], arrays(refit(RECORD))[0]
    assert abs(rc[0, 10] - rc2[0, 10]) > 1e-2, "R00 does depend on the angle"


@pytest.mark.parametrize("name", list(rewrites(RECORD)))
def test_every_rewrite_of_a_record_is_the_same_surface(name):
    c = rewrites(RECORD)[name]
    assert similarity.distance(RECORD, c) < 1e-12, name
    idx = similarity.Index()
    idx.add("REC", RECORD)
    assert idx.nearest(c, 1e-9) is not None, name


def test_a_mirror_image_and_fewer_periods_are_found():
    b = small()
    assert similarity.distance(b, mirrored(b)) < 1e-12
    for k in (3,):
        c = fewer_periods(b, k)
        assert c["n_field_periods"] == 1
        assert similarity.distance(b, c) < 1e-12
        idx = similarity.Index()
        idx.add("b", b)
        assert idx.nearest(c, 1e-9)[0] == "b"
    assert similarity.distance(b, {**b, "n_field_periods": 4}) > 0.1, "another number of periods is another surface"


def test_rounding_moves_the_surface_by_about_the_rounding():
    rc, zs = arrays(RECORD)
    for decimals in (9, 7, 6):
        d = similarity.distance(RECORD, boundary(np.round(rc, decimals), np.round(zs, decimals), 3))
        assert 0.0 < d < 50 * 10.0 ** -decimals, decimals


@pytest.mark.parametrize("modes", [((2, 9), (2, -7)), ((1, 8), (1, -8))])
def test_modes_that_meet_at_sixteen_planes_are_still_apart(modes):
    """n and n - 16 agree at 16 planes per period; the grid follows the modes, so they do not hide."""
    rc, zs = arrays(RECORD)
    (m1, n1), (m2, n2) = modes
    for m, n, s in ((m1, n1, 1.0), (m2, n2, -1.0)):
        rc[m, 10 + n] += s * 1e-2
        zs[m, 10 + n] += s * 1e-2
    c = boundary(rc, zs, 3)
    assert similarity.distance(RECORD, c) > 0.07
    idx = similarity.Index()
    idx.add("REC", RECORD)
    assert idx.nearest(c, 1e-3) is None


def test_the_sampled_distance_is_close_to_a_finer_one():
    rc, zs = arrays(RECORD)
    rc[3, 12] += 1e-4
    zs[5, 6] -= 2e-4
    c = boundary(rc, zs, 3)
    coarse = similarity.distance(RECORD, c)
    old_q = similarity.Q
    try:
        similarity.Q = 32
        fine = similarity.distance(RECORD, c)
    finally:
        similarity.Q = old_q
    assert similarity.CAPTURE * fine <= coarse <= fine * (1 + 1e-9)
    assert coarse > 0.95 * fine


def test_with_a_limit_the_answer_agrees_with_the_full_distance():
    rc, zs = arrays(RECORD)
    cases = [RECORD, refit(RECORD), mirrored(small())]
    for by in (1e-9, 1e-6, 1e-4, 1e-2):
        r2 = rc.copy()
        r2[2, 11] += by
        cases.append(boundary(r2, zs, 3))
    for c in cases:
        full = similarity.distance(RECORD, c)
        for limit in (1e-8, 1e-5, 1e-3):
            quick = similarity.distance(RECORD, c, limit=limit)
            assert (quick <= limit) == (full <= limit), (limit, full, quick)


def test_the_index_returns_the_nearest_design_within_the_limit():
    idx = similarity.Index()
    rc, zs = arrays(RECORD)
    far, near = rc.copy(), rc.copy()
    far[2, 11] += 1e-3
    near[2, 11] += 1e-5
    idx.add("far", boundary(far, zs, 3))
    idx.add("near", boundary(near, zs, 3))
    idx.add("other", small())
    key, d = idx.nearest(RECORD, 1e-2)
    assert key == "near" and d == pytest.approx(similarity.distance(RECORD, boundary(near, zs, 3)))
    assert idx.nearest(RECORD, d / 2) is None
    assert idx.nearest({"r_cos": [[0.0]], "z_sin": [[0.0]], "n_field_periods": 3}, 1.0) is None
    assert math.isfinite(idx.nearest(small(), 1e-9)[1])
