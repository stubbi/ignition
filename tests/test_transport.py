"""Experimental transfer, numerical verification and working-graph publication."""
from copy import deepcopy
import json
import pytest
from lab.discovery import agenda, contract, public, release, roadmap, runner, transport

SHA = "a"*40
SOURCE = "https://arxiv.org/abs/2109.01618"


def pair(change=None):
    idea = dict(id="map-prerequisite" if change else "transfer-footprint",focus="P5",consumer="G5",
                extends="", title="A transfer check before predicting peak loads",
                bottleneck="The reference design has a dependency on heat exhaust.",
                question="Does the plan transfer across field directions?",
                hypothesis="The profile stays inside both limits.",decision="Defer use if it misses.",
                method="Hold calibration fixed and reverse the field.",
                limits="Cannot transfer to another device.",source=SOURCE)
    check = dict(id=idea["id"],objection="Alignment changes the comparison.",
                 next="Use a different profile.",source=SOURCE)
    if change:
        return dict(idea,model="roadmap",change=change), dict(check,verdict="adopt")
    return (dict(idea,model=transport.MODEL,plan=dict(train="forward",fit="uniform",shiftMm=0,
                 decayRatio=1,spreadRatio=1)), dict(check,verdict="test",stressMm=1))


def stage(root,idea,check):
    root.mkdir(exist_ok=True)
    (root/"index.json").write_text("[]")
    for folder,item in [("ideas",idea),("checks",check)]:
        (root/folder).mkdir(exist_ok=True)
        (root/folder/(idea["id"]+".json")).write_text(json.dumps(item))


ADD = dict(action="add",node="X1",to="P5",inputs=["P1"],name="Measurement transfer",
           gate="Freeze and compare against a second instrument.")


def test_integrity_and_fitted_lengths_match_published_table():
    d=transport.measurements()
    for field,n,decay,spread in [("forward",95,5.5,1.8),("reversed",104,4.,1.8)]:
        rows=d["fields"][field]["rows"]
        assert len(rows)==n and all(e>0 for _,_,e in rows)
        p=transport.fit(rows,"uniform")
        assert p["decayMm"]==pytest.approx(decay,abs=.05)
        assert p["spreadMm"]==pytest.approx(spread,abs=.05)


def test_transport_verification_and_split(monkeypatch):
    a,b=pair()
    original=transport.evaluate(a["plan"],b["stressMm"])
    assert transport.decide(original)[0]=="miss"
    assert original["prediction"]["metrics"]["peakError"]==pytest.approx(-.37243,abs=.0001)
    assert original["baseline"]==original["prediction"]
    assert original["stress"]["values"]!=original["prediction"]["values"]
    d=deepcopy(transport.measurements())
    for row in d["fields"]["reversed"]["rows"]:
        row[1]*=2
    monkeypatch.setattr(transport,"measurements",lambda:d)
    altered=transport.evaluate(a["plan"],b["stressMm"])
    assert altered["calibration"]==original["calibration"]
    assert altered["prediction"]["values"]==original["prediction"]["values"]
    assert altered["prediction"]["metrics"]!=original["prediction"]["metrics"]
    original["prediction"]["checks"]["ok"]=False
    assert transport.decide(original)[0]=="unresolved"


def test_characterize_extremes():
    for field in ("forward","reversed"):
        e=transport.evaluate(dict(train=field,fit="uncertainty",decayRatio=.75,spreadRatio=1.5,shiftMm=-3),-2)
        assert e["prediction"]["checks"]["ok"]
        assert e["calibration"]["metrics"]["n"]!=e["prediction"]["metrics"]["n"]


def test_run_reverify_and_publish(tmp_path):
    root,out=tmp_path/"ledger",tmp_path/"output"
    a,b=pair()
    stage(root,a,b)
    runner.process(root,out,"23456",SHA,SHA)
    f=out/"finding.json"
    r=contract.read(f)
    bad=deepcopy(r)
    bad["evidence"]["prediction"]["values"][0]=123
    f.write_text(json.dumps(bad))
    with pytest.raises(ValueError,match="replay"):
        release.publish(root,out,"23456",SHA,SHA)
    f.write_text(json.dumps(r))
    release.publish(root,out,"23456",SHA,SHA)
    d=public.export(tmp_path,root,SHA,SHA)
    assert d["total"]==1 and d["latest"]==[r] and d["profileSha"]==r["evidence"]["sha256"]
    assert (tmp_path/"tcv-profiles.json").read_bytes()==transport.DATA.read_bytes()
    assert runner.run_trial(a,dict(b,verdict="return",stressMm=None),"23456",SHA,SHA)["evidence"] is None


def test_amendment_to_work_queue(tmp_path):
    root,out=tmp_path/"ledger",tmp_path/"output"
    a,b=pair(ADD)
    stage(root,a,b)
    runner.process(root,out,"23456",SHA,SHA)
    release.publish(root,out,"23456",SHA,SHA)
    d=public.export(tmp_path,root,SHA,SHA)
    assert len(d["ranking"])==len(d["baseline"])+1
    assert d["roadmap"]["changes"][0]["status"]=="active"
    assert next(r for r in d["ranking"] if r["id"]=="X1")["route"][:2]==["X1","P5"]
    assert "X1" not in agenda.NODES
    assert "X1" not in agenda.NODES["P5"]["inputs"]
    nxt=dict(a,id="link-next-phase",focus="X1",change=dict(ADD,action="link",to="E3",inputs=[],name=""))
    stage(root,nxt,dict(b,id=nxt["id"],verdict="contest"))
    pub,waiting,issues=runner.load(root)
    assert not issues and len(waiting)==1
    r=runner.run_trial(nxt,waiting[0]["check"],"23457",SHA,SHA)
    graph,log=roadmap.build({**pub,nxt["id"]:r})
    assert any(item["status"]=="contested" for item in log)
    assert "X1" not in next(n for n in graph if n["id"]=="E3")["inputs"]


def test_graph_rejects_cycles_duplicates_and_broken_milestones():
    base=agenda.GRAPH
    for change in (dict(ADD,inputs=["G1"]),dict(ADD,node="P5"),dict(ADD,action="unlink",node="G5",to="G6"),
                   dict(ADD,action="link",node="P1"),dict(ADD,to="P12"),dict(ADD,to="X2")):
        with pytest.raises(ValueError):
            roadmap.amend(base,change,"sample")
    graph=roadmap.amend(base,dict(ADD,action="link",node="P7",to="G5"),"sample")
    assert agenda.path("P7","G6",graph)
    graph=roadmap.amend(graph,dict(ADD,action="unlink",node="P7",to="G5"),"other")
    assert graph==base


def test_contract_blocks_spoofing():
    a,b=pair()
    for patch in (dict(code="return 0"),dict(focus="P8"),dict(plan=dict(a["plan"],train="sim")),
                  dict(plan=dict(a["plan"],spreadRatio=True)),dict(plan=dict(a["plan"],shiftMm=4))):
        with pytest.raises(ValueError):
            contract.idea(dict(a,**patch),a["id"])
    for patch in (dict(stressMm=0),dict(stressMm=True),dict(verdict="adopt"),dict(source="javascript:void(0)")):
        with pytest.raises(ValueError):
            contract.check(dict(b,**patch),a)


def test_paired_agent_code_can_use_measured_profiles_without_host_access():
    from tests.test_discovery import pair as scalar_pair
    a,b=scalar_pair()
    a.update(model="tcv-analysis",code="return x.load===4 ? 0 : Math.max(...tcv.reversed.map(r=>r[1]));")
    b.update(code="if(x.load===4) return 0; let v=0; for(const [x,y,e] of tcv.reversed) v=Math.max(v,y); return v;")
    result=runner.run_trial(a,b,"23541",SHA,SHA)
    assert result["rows"][1]["scientist"]==pytest.approx(5.56886,abs=.00001)
    assert result["profileSha"]==transport.SHA
    assert runner.execute("return typeof tcv==='undefined' ? 1:0;",[{}])==[{"v":1}]
    with pytest.raises(ValueError):
        runner.verify(dict(result,profileSha="untrusted"))
