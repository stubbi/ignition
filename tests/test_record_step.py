"""A record needs the track's record step over the standing record; smaller gains are credited only."""

import random

from arena import problems, repo
from arena.boards import BOARDS, multi_verdict, single_verdict

S1 = BOARDS["s1-geometrical"]


def test_small_gain_is_credited_but_not_a_record():
    step = S1.record_min_gain
    assert step > 0
    is_rec, credit = single_verdict(S1, record=0.98, best=0.98, score=0.98 + step / 2)
    assert not is_rec and credit > 0
    is_rec, credit = single_verdict(S1, record=0.98, best=0.98 + step / 2, score=0.98 + step)
    assert is_rec and abs(credit - step / 2) < 1e-15


def test_credits_add_up_and_the_record_stays_within_one_step_of_the_best():
    rnd = random.Random(7)
    record = best = 0.0
    total = 0.0
    for _ in range(2000):
        score = best + rnd.uniform(-2, 1) * S1.record_min_gain
        if score <= 0:
            continue
        is_rec, credit = single_verdict(S1, record, best, score)
        total += credit
        if credit > 0:
            best = score
        if is_rec:
            record = score
        assert 0 <= best - record < S1.record_min_gain + 1e-15
    assert abs(total - best) < 1e-9


def test_multi_track_record_needs_the_step():
    s3 = BOARDS["s3-mhd-stable"]
    assert not multi_verdict(s3, s3.record_min_gain / 2)
    assert multi_verdict(s3, s3.record_min_gain)


def test_replay_applies_the_step():
    step = S1.record_min_gain
    scores = [0.97, 0.97 + step / 3, 0.97 + 2 * step / 3, 0.97 + step, 0.97 + 2.5 * step]
    entries = [{"meta": {"board": S1.id}, "receipt": {"status": "accepted", "score": s}, "objectives": None}
               for s in scores]
    repo.replay(entries)
    der = [e["derived"] for e in entries]
    assert [d["record"] for d in der] == [1, 0, 0, 1, 1]
    assert abs(sum(d["credit"] for d in der) - scores[-1]) < 1e-12
    assert der[3]["prev_record"] == scores[0]


def test_statement_and_spec_state_every_step():
    st = problems.by_id("P1")["statement"]
    for bid in ("s1-geometrical", "s2-simple-to-build", "s3-mhd-stable"):
        b = BOARDS[bid]
        assert b.spec()["record_min_gain"] == b.record_min_gain > 0
        assert f"Record step {b.record_min_gain:g}" in st
    p1 = problems.by_id("P1")
    assert p1["version"] == "1.1" and p1["amendments"][-1]["version"] == "1.1"
