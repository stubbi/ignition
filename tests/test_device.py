"""The production study is external. No live measurements in CI."""
from copy import deepcopy
import pytest
from lab.device import contract as c, engines, mast, record, run

NAME="new-study"
TEXT="The isolated control checks the new result."
BODY="return {value:x.a,reference:x.b};"
A=dict(id=NAME,title=TEXT,hypothesis=TEXT,limitations=TEXT,source="https://ukaea.github.io/fair-mast/",
       shots=[29600],adapter=dict(layout=BODY,decode=BODY),observer="return x.original;",
       engines=[dict(name=k,quantity=TEXT,unit="MW",configure=BODY,reduce=BODY) for k in c.DEVICES])
B=dict(id=NAME,source=A["source"],verdict="test",objection=TEXT,next=TEXT)


def test_require_review_and_preserve_cohort(tmp_path):
    a=deepcopy(A)
    assert c.plan(a,NAME)==a
    run.write(tmp_path/"plans",NAME,a)
    assert run.state(tmp_path)[0]=="idle"
    run.write(tmp_path/"audits",NAME,B)
    assert run.state(tmp_path)[0]=="forecast"
    for ids in ([29552],[25893],[29600,29600],[29601,29600],[29550.1],[]):
        with pytest.raises(ValueError):
            c.plan(dict(a,shots=ids),NAME)
    with pytest.raises(ValueError):
        c.plan(dict(a,id="mast-air-transfer"),"mast-air-transfer")
    with pytest.raises(ValueError):
        c.plan(dict(a,adapter=dict(a["adapter"],path="test")),NAME)
    with pytest.raises(ValueError):
        c.plan(dict(a,engines=a["engines"][:1]),NAME)


def test_program_replay_and_adapter_authority():
    assert c.execute("return x.q.filter(Number.isFinite);",dict(q=[None,-.5,2.4]))==[-.5,2.4]
    assert engines.extract(BODY,dict(a=3,b=3),dict(netMW=(3,3)))["value"]==3
    with pytest.raises(ValueError):
        engines.extract(BODY,dict(a=3,b=3),dict(netMW=(3,4)))
    with pytest.raises(ValueError):
        c.execute("return process.env;",{})
    with pytest.raises(ValueError):
        mast.read_block(29561,{},None,1)
    with pytest.raises(ValueError):
        run.development(29561,{},None)


def test_temporal_scoring_on_all_points_and_no_overlap():
    shot=29600
    p=dict(shot=shot,x=list(range(24)),end=31,dt=1,indices=list(range(32)),
           original=[1.0]*24,repair=[1.5]*24,persistence=[1.55]*24)
    raw=dict(shot=shot,times=list(range(32,42)),indices=list(range(32,42)),
             frames=[[1.5+.1*(-1)**i]*24 for i in range(10)])
    lock=dict(id=NAME,plan=A,pulses=[p])
    def score(data):
        return record.evaluate(lock,[data],"a"*40,"12345")
    result=score(raw)
    assert result["passed"]==1 and result["results"][0]["beatsPersistence"]
    assert result["results"][0]["stats"]["repair"]["n"]==24
    for changes in (dict(indices=list(range(30,40))),dict(times=list(range(33,43))),
                    dict(frames=raw["frames"][:-1]),dict(frames=[[0.]*24]*10)):
        with pytest.raises(ValueError):
            score(dict(raw,**changes))
