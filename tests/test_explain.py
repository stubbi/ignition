"""The generated explanation must state only what the data says."""

import os

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import explain as ex  # noqa: E402
from arena.boards import BOARDS  # noqa: E402

S1, S2, S3 = BOARDS["s1-geometrical"], BOARDS["s2-simple-to-build"], BOARDS["s3-mhd-stable"]


def _boundary(nfp=3, m_used=4, n_used=4):
    rc = [[0.0] * 9 for _ in range(5)]
    zs = [[0.0] * 9 for _ in range(5)]
    rc[0][4], rc[1][4], zs[1][4] = 1.0, 0.12, 0.12
    rc[m_used][4 + n_used] = 0.001
    return {"r_cos": rc, "z_sin": zs, "n_field_periods": nfp, "is_stellarator_symmetric": True}


def _imported_s1(**kw):
    s = {"id": "hf-06fd34619f76", "board": S1.id, "handle": "hf:scadena-pf", "source": "hf", "status": "accepted",
         "created": 1751439579.0, "score": 0.9694573991433482, "objective": 1.2748834077098663,
         "feasibility": 0.0001722869358491049, "credit": 0.9694573991433482, "record": 1, "prev_record": None,
         "robust": 1, "n_boundaries": 1, "payload": [_boundary()], "results": None, "receipt": None}
    s.update(kw)
    return s


def test_first_imported_s1_record():
    s = _imported_s1()
    e = ex.explain(s, S1, {"record_today": {"id": "hf-ace439211aa4", "handle": "hf:CreativeEngineer",
                                            "value": 0.9807808821691355}})
    assert e["headline"] == "First S1 record: max elongation 1.2749"
    text = " ".join(e["summary"])
    assert "3 field periods" in text and "m = 4, n = 4" in text
    assert "maximum elongation is 1.2749" in text and "score of 0.9695" in text
    assert "0.00017" in text and "up to 0.01 is allowed" in text
    assert "first feasible entry on S1" in text
    assert "record today is 0.9808 (CreativeEngineer), 0.0113 above" in text
    assert "not been re-run here yet" in text and e["evidence"]["state"] == "imported"
    assert "Verified here" not in text


def test_imported_infeasible_entry_says_it_scores_zero():
    s = {"id": "hf-a20f219c2752", "board": S2.id, "handle": "hf:x", "source": "hf", "status": "accepted",
         "created": 1.7e9, "score": 0.0, "objective": 5.316181656529991, "feasibility": 1.699268932205801,
         "credit": 0.0, "record": 0, "prev_record": None, "n_boundaries": 1, "payload": None}
    e = ex.explain(s, S2, {"record_before": {"id": "a", "handle": "hf:y", "value": 0.5}})
    assert e["headline"] == "S2 entry, not feasible: largest violation 1.6993"
    text = " ".join(e["summary"])
    assert "largest normalised violation is 1.6993" in text and "scores 0" in text
    assert "Its magnetic gradient length L∇B is 5.3162." in text and "score = L∇B / 20" not in text
    assert ex.state(s, S2) == "infeasible"
    assert "did not set a record" not in text  # an infeasible entry is not a near miss


def test_s2_record_names_the_previous_holder():
    s = {"id": "hf-ce3dcfd9032e", "board": S2.id, "handle": "hf:TennysonM", "source": "hf",
         "status": "accepted", "created": 1794605932.9, "score": 0.6955790210928834,
         "objective": 13.911580421857668, "feasibility": 0.008000009402904773, "credit": 0.012655310329680147,
         "record": 1, "prev_record": 0.6829237107632032, "robust": 0, "n_boundaries": 1}
    ctx = {"record_before": {"id": "hf-9d1cb2b95bdd", "handle": "hf:TennysonM", "value": 0.6829237107632032},
           "record_today": {"id": "hf-ce3dcfd9032e", "handle": "hf:TennysonM", "value": 0.6955790210928834}}
    e = ex.explain(s, S2, ctx)
    assert e["headline"] == "New S2 record: L∇B 13.9116"
    text = " ".join(e["summary"])
    assert "L∇B is 13.9116" in text and "score = L∇B / 20" in text
    assert "0.0127 above the previous record of 0.6829 (TennysonM)" in text
    assert "It is still the record." in text
    assert "would still pass" not in text  # not robust


def test_s3_set_summary():
    s = {"id": "hf-85e0e233336b", "board": S3.id, "handle": "hf:mart1401", "source": "hf", "status": "accepted",
         "created": 1794321626.9, "score": 233.74386338283165, "objective": 0.0,
         "feasibility": 0.17879022909069792, "credit": 0.02258663731811339, "record": 1,
         "prev_record": 285.24828924887805, "n_boundaries": 100}
    e = ex.explain(s, S3, {"n_feasible": 97, "points_on_front_now": 3})
    assert e["headline"] == "S3 set of 100 boundaries; added 0.0226 to the front"
    text = " ".join(e["summary"])
    assert "A set of 100 boundaries, 97 within tolerance." in text
    assert "hypervolume of 233.74" in text
    assert "added 0.0226 of new area to the community front, which grew from 285.25 to 285.27" in text
    assert "3 of its points are on the community front today" in text
    assert e["checks"] == []


def test_s3_set_without_new_area():
    s = {"id": "hf-x", "board": S3.id, "handle": "hf:a", "source": "hf", "status": "accepted", "created": 1.0,
         "score": 50.0, "credit": 0.0, "record": 0, "prev_record": None, "n_boundaries": 1}
    e = ex.explain(s, S3, {"n_feasible": 1, "points_on_front_now": 0})
    assert e["headline"] == "S3 set of 1 boundary; added no new area"
    text = " ".join(e["summary"])
    assert "A set of 1 boundary, all within tolerance." in text and "added no new area" in text
    assert "None of its points" in text


def test_verified_entry_has_checks_and_binding_constraint():
    from arena.eval_worker import _fake_metrics, _pack
    from arena.boards import normalized_violations

    b = _boundary()
    m = _fake_metrics(b)
    viol = normalized_violations(S1, m)
    r = _pack(S1.id, m, viol, max(viol))
    s = {"id": "S-0123456789ab", "board": S1.id, "handle": "alice", "agent": "claude-code",
         "model": "claude-opus-5-5", "source": "github", "status": "accepted", "created": 1.8e9,
         "score": r["score"], "objective": r["objective"], "feasibility": max(viol), "credit": 0.0, "record": 0,
         "prev_record": None, "payload": [b], "results": [r],
         "receipt": {"results_sha256": "ab" * 32, "second_run": {"match": True}}}
    e = ex.explain(s, S1, {"record_before": {"id": "hf-z", "handle": "hf:z", "value": 0.99}})
    assert len(e["checks"]) == 3
    for c in e["checks"]:
        assert c["sentence"].startswith(c["label"][0].upper())
        assert ("at most" in c["sentence"]) == (c["sense"] == "<=")
        assert c["state"] == ("holds" if c["violation"] <= 0 else "within tolerance" if c["violation"] <= 0.01
                              else "broken")
    worst = max(e["checks"], key=lambda c: c["violation"])
    assert e["binding"] == worst["label"]
    text = " ".join(e["summary"])
    assert "Verified here by the pinned verifier, run twice with identical results." in text
    if s["feasibility"] <= 0.01:
        assert f"closest to its bound is {worst['label']}" in text
    cite = e["citation"]
    assert "S-0123456789ab" in cite["bibtex"] and "ab" * 32 in cite["bibtex"]
    assert cite["text"].startswith("alice with claude-code (claude-opus-5-5) (2027).")
    assert cite["text"].count("claude-opus-5-5") == 1


def test_rejected_and_pending():
    s = {"id": "S-1", "board": S1.id, "handle": "a", "source": "github", "status": "rejected", "created": 1.0,
         "reason": "forward model failed: RuntimeError: VMEC++ did not converge"}
    assert ex.headline(s, S1) == "Rejected on S1: VMEC++ did not converge"
    assert ex.summary(s, S1)[0] == "Not counted: VMEC++ did not converge."
    assert ex.headline({**s, "status": "queued"}, S1) == "Waiting for the verifier on S1"


def test_reverify_states_replace_the_imported_sentence():
    s = _imported_s1(reverify={"state": "matched"})
    assert ex.evidence(s)["state"] == "reran-matched"
    s = _imported_s1(reverify={"state": "differed", "detail": "score 0.9601 here"})
    assert "differ: score 0.9601 here" in ex.evidence(s)["text"]


def test_method_sections_and_template_comments():
    skeleton = "# Method\n\n## What changed from the parent\n<!-- fill -->\n\n## Approach\nGradient descent on m<=4.\n"
    m = ex.method_sections(skeleton)
    assert m["structured"] is True
    assert "Approach" not in m["missing"] and "What changed from the parent" in m["missing"]
    assert all("<!--" not in s["text"] for s in m["sections"])
    assert ex.method_sections("Hugging Face submission x.json")["structured"] is False


def test_trace_summary_v1():
    tsv = ("step\ttime\tfidelity\tobjective\tscore\tmax_violation\tstatus\tnote\n"
           "1\t2026-11-29T01:00:00Z\tlow_fidelity\t12.1\t0.605\t0.002\tfeasible\tstart\n"
           "2\t2026-11-29T01:30:00Z\tofficial\t\t\t\tcrash\t\n"
           "3\t2026-11-29T02:10:00Z\tofficial\t12.5\t0.625\t0.001\tfeasible\tmore modes\n"
           "4\t2026-11-29T03:12:00Z\tofficial\t12.4\t0.620\t0.0\tfeasible\t\n")
    t = ex.trace_summary(tsv)
    assert t["v1"] and t["n"] == 4 and t["crashes"] == 1 and t["duration_s"] == 2 * 3600 + 12 * 60
    assert [i["value"] for i in t["improvements"]] == [0.605, 0.625]
    assert t["sentence"] == ("4 evaluations over 2 h 12 min: 3 at the verifier's fidelity, 1 at low fidelity. "
                             "The best score improved 1 time, from 0.605 to 0.625. 1 run crashed.")


def test_num_never_uses_an_exponent():
    assert ex.num(1.9373857237381387e-06) == "0.0000019"
    assert ex.num(285.24828924887805) == "285.25"
    assert ex.num(-0.5) == "−0.5"
    assert ex.num(None) == "unknown"


def test_a_gain_below_the_record_step_is_not_called_a_record():
    import copy

    b1, b3 = copy.copy(S1), copy.copy(S3)
    object.__setattr__(b1, "record_min_gain", 0.001)
    object.__setattr__(b3, "record_min_gain", 0.1)
    s = {"id": "S-a", "board": S1.id, "handle": "alice", "source": "github", "status": "accepted", "created": 2.0,
         "score": 0.9810, "objective": 1.171, "feasibility": 0.0, "credit": 0.0002, "record": 0,
         "prev_record": None}
    text = " ".join(ex.summary(s, b1, {"record_before": {"id": "r", "handle": "hf:x", "value": 0.9808}}))
    assert "beat the record of 0.9808 by 0.0002, less than the 0.001 a new record needs" in text
    assert "set a record" not in text and ex.headline(s, b1) == "S1 entry: max elongation 1.171"
    s3 = {"id": "S-b", "board": S3.id, "handle": "alice", "source": "github", "status": "accepted", "created": 2.0,
          "score": 200.0, "credit": 0.04, "record": 0, "prev_record": 285.0, "n_boundaries": 3}
    text = " ".join(ex.summary(s3, b3, {"n_feasible": 3}))
    assert "added 0.04 of new area" in text and "a record needs at least 0.1 of new area" in text


def test_one_sentence_when_the_record_did_not_change():
    s = {"id": "S-c", "board": S1.id, "handle": "alice", "source": "github", "status": "accepted", "created": 2.0,
         "score": 0.8384, "objective": 2.4544, "feasibility": 0.0, "credit": 0.0, "record": 0, "prev_record": None}
    r = {"id": "hf-ace439211aa4", "handle": "hf:CreativeEngineer", "value": 0.9808}
    text = " ".join(ex.summary(s, S1, {"record_before": r, "record_today": r}))
    assert "the record, 0.9808 (CreativeEngineer), is 0.1424 higher; it was already the record" in text
    assert "record today" not in text
