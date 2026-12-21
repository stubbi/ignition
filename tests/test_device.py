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


def test_scout_and_public_index_exclude_reserved_shots(tmp_path):
    import json
    from lab.device import public
    api=tmp_path/"api"
    api.mkdir()
    ledger=tmp_path/"ledger"
    root=ledger/"device"
    index=public.export(api,ledger,"a"*40)
    raw=json.loads((api/"device.json").read_text())
    ids=[v["shot"] for v in raw["candidates"]]
    assert len(set(ids))==index["available"]>0
    assert not set(ids)&(set(c.FIRST)|c.EXPOSED)
    run.write(root/"plans",NAME,dict(A,shots=ids[:1]))
    pending=public.export(api,ledger,"b"*40)
    assert pending["available"]==len(ids)-1 and pending["queue"][0]["verdict"]=="review"
    assert not list((api/"device").glob("*.json"))
    run.write(root/"audits",NAME,dict(B,verdict="return"))
    assert public.export(api,ledger,"c"*40)["available"]==len(ids)-1


def test_device_report_preserves_negative_samples_and_sealed_state():
    from lab.device import public
    p=dict(shot=29600,x=list(range(24)),end=31,dt=1,indices=list(range(32)),checks={},
           original=[1.0]*24,repair=[1.5]*24,persistence=[1.55]*24)
    raw=dict(shot=p["shot"],times=list(range(32,42)),indices=list(range(32,42)),
             frames=[[-.5+.1*(-1)**i]+[1.5+.1*(-1)**i]*23 for i in range(10)])
    lock=dict(id=NAME,plan=A,pulses=[p],model=dict(winner="agent"),run="1234",audit=B,
              code="a"*40,engines={},credit=c.CREDIT,license=c.LICENCE)
    entry,doc=public.report(lock,None,"a"*40)
    assert entry["status"]=="sealed" and "rows" not in doc["pulses"][0]
    score=record.evaluate(lock,[raw],"b"*40,"12345")
    entry,doc=public.report(lock,score,"c"*40)
    assert doc["pulses"][0]["rows"][0][1]==-.5
    assert entry["passed"]==0 and entry["status"]!="passed"
    assert entry["medians"]["repair"]["scaled"]>2


def test_scout_rejects_non_metadata_and_duplicate_or_oversized_headers():
    from lab.device import inventory
    catalog=c.read(c.HERE/"catalog.json",150000)
    first=catalog["candidates"][0]
    assert len(inventory.validate(catalog,{first["shot"]})["candidates"])==len(catalog["candidates"])-1
    for bad in ([first,first],[dict(first,chunks=[1000000,1])],[dict(first,q=[4])]):
        with pytest.raises(ValueError):
            inventory.validate(dict(catalog,candidates=bad),set())


def test_followup_includes_locked_incumbent_without_replacing_primary():
    from lab.device import public
    p=dict(shot=29600,x=list(range(24)),end=31,dt=1,indices=list(range(32)),checks={},
           original=[1.0]*24,repair=[1.1]*24,persistence=[1.55]*24,incumbent=[1.5]*24,challenger=[1.5]*24)
    raw=dict(shot=p["shot"],times=list(range(32,42)),indices=list(range(32,42)),
             frames=[[1.5+.1*(-1)**i]*24 for i in range(10)])
    lock=dict(id=NAME,plan=A,pulses=[p],model=dict(winner="coherent"),run="1234",audit=B,
              code="a"*40,engines={},credit=c.CREDIT,license=c.LICENCE)
    score=record.evaluate(lock,[raw],"b"*40,"12345")
    entry,doc=public.report(lock,score,"c"*40)
    assert entry["medians"]["challenger"]["peak"]==0 and entry["beatPrior"]==0
    for name in ("incumbent","challenger"):
        assert doc["pulses"][0][name]==p[name]
    assert entry["passed"]==0


def test_bad_proposal_gets_a_trace_without_stalling_queue(tmp_path,monkeypatch):
    from lab.device import public
    ledger=tmp_path/"ledger"
    root=ledger/"device"
    out=tmp_path/"out"
    api=tmp_path/"api"
    api.mkdir()
    run.write(root/"plans",NAME,A)
    run.write(root/"audits",NAME,B)
    def invalid(*args):
        raise ValueError("Invalid input from a proposal")
    monkeypatch.setattr(run,"train",invalid)
    args=(root,out,"12345","a"*40,"b"*40)
    run.attempt(*args,None,None)
    assert not (out/"locks").exists()
    with pytest.raises(ValueError):
        run.release(root,out,"0000","a"*40,"b"*40,"forecast")
    run.release(*args,"forecast")
    assert run.state(root)[0]=="idle"
    entry=public.export(api,ledger,"b"*40)["queue"][0]
    assert entry["verdict"]=="failed" and entry["failure"]["run"]=="12345"
    other="other-study"
    run.write(root/"plans",other,dict(A,id=other,shots=[29601]))
    run.write(root/"audits",other,dict(B,id=other))
    assert run.state(root)[1][0]["id"]==other
    def transient(*args):
        raise TimeoutError("Offline")
    monkeypatch.setattr(run,"train",transient)
    with pytest.raises(TimeoutError):
        run.attempt(*args,None,None)
    assert run.state(root)[0]=="forecast"


def test_native_solver_reference_and_failure_modes():
    import math
    from lab.device import native
    for name in ("heat-neumann","leak-neumann"):
        leak=.2 if name=="leak-neumann" else 0
        m={"equation":name}
        cases=native.controls()+[([.5,-1.,2.,.5,.4,.3,-1.,2.],1.6)]
        results=[]
        for j,(v,t) in enumerate(cases):
            assert .05<=t<=3
            if 3<=j<6:
                rate=4*math.sin(3*math.pi/(2*len(v)))**2
                y=[x*math.exp(-(rate+leak)*t) for x in v]
            else:
                y=native.exact(v,t,leak)
            results.append(y)
        proof=native.assess(m,cases,results)
        assert proof["balance"]<1e-10
        assert proof["grids"][2]["error"]<.07*proof["grids"][0]["error"]
        for k in (0,1,2,4,6):
            bad=deepcopy(results)
            bad[k][0]+=.001
            with pytest.raises(ValueError):
                native.assess(m,cases,bad)
        with pytest.raises(ValueError):
            native.assess(m,cases,[v for v,t in cases])


def test_native_plan_import_and_engine_isolation(tmp_path):
    from lab.device import native
    m=dict(name="thermal-solver",repo="example/solver",revision="3"*40,language="c",
           files=["src/core.c","include/solver.h"],tau=.4,equation="heat-neumann",
           license="MIT",notice="LICENSE",driver="/* example */"*20)
    assert c.plan(dict(A,base="other-study",native=m),NAME)["native"]==m
    key="mast-air-recurrence"
    fourth=dict(A,id=key,base="mast-air-thermal",native=m,shots=c.FOURTH)
    assert c.plan(fourth,key)==fourth
    for change in (dict(shots=c.THIRD),dict(shots=c.FOURTH[:-1]),dict(base="mast-air-memory")):
        with pytest.raises(ValueError):
            c.plan(dict(fourth,**change),key)
    command=native.command(m,tmp_path,"test")
    assert "--network=none" in command and "--read-only" in command and "--cap-drop=ALL" in command
    assert "--user=65534:65534" in command and native.IMAGE in command
    for change in (dict(revision="main"),dict(files=["../other.c"]),dict(files=["-Ievil.c"]),
                   dict(repo="host/repo/sub"),dict(tau=-.2),dict(language="shell"),
                   dict(notice="../LICENSE"),dict(files=["tmp/a.c","Makefile"]),dict(steps=["extra"])):
        with pytest.raises(ValueError):
            native.manifest(dict(m,**change))
    with pytest.raises(ValueError):
        c.plan(dict(A,id="mast-air-thermal",native=m,base="mast-air-memory"),"mast-air-thermal")


def test_peak_investigation_uses_only_exposed_camera_windows():
    d=c.read(c.HERE/"peak.json",200000)
    assert [r["shot"] for r in d["rows"]]==c.FIRST+c.SECOND+c.THIRD
    for v in d["rows"]:
        assert v["last"]<0<v["start"]<v["end"] and len(v["local"])==13
        assert abs(v["radius"]-998.65)<.01
        for key,j in [("flux",1),("hot",2),("baseline",3)]:
            x=v["local"]
            assert v[key]==pytest.approx(x[6][j]-.5*(x[5][j]+x[7][j]))
        if v["shot"] in c.SECOND:
            assert v["z"]<0<v["otherZ"]
        assert 1<=v["rank"]<=v["channels"]==298
        assert 0<=v["saturated"]<=v["saturationSamples"]
    assert sum(r["hot"]>5 for r in d["rows"][:24])==20
    assert sum(r["fluxPeak"]==124 for r in d["rows"][:24])==9
    assert all(r["study"]=="mast-air-thermal" for r in d["rows"][24:])


def test_constant_channels_are_preserved_without_imputing_a_variance():
    from lab.device import public
    p=dict(shot=29600,x=list(range(24)),end=31,dt=1,indices=list(range(32)),checks={},
           original=[1.0]*24,repair=[1.5]*24,persistence=[1.55]*24,incumbent=[1.5]*24,challenger=[1.5]*24)
    raw=dict(shot=p["shot"],times=list(range(32,42)),indices=list(range(32,42)),
             frames=[[1.5+.1*(-1)**i]*22+[0.,1.5] for i in range(10)])
    lock=dict(id=NAME,plan=A,pulses=[p],model=dict(winner="coherent"),run="1234",audit=B,
              code="a"*40,engines={},credit=c.CREDIT,license=c.LICENCE)
    score=record.evaluate(lock,[raw],"b"*40,"12345")
    entry,doc=public.report(lock,score,"c"*40)
    assert entry["passed"]==0 and entry["unscorable"]==[29600]
    assert entry["medians"]["repair"]["scaled"] is None
    r=score["results"][0]
    assert r["zeroScatterBins"]==[22,23] and r["status"]=="unscorable" and not r["within"]
    assert all(v["weightedRms"] is None and v["n"]==24 for v in r["stats"].values())
    assert r["stats"]["repair"]["rmse"]==pytest.approx(1.5/24**.5)
    assert doc["pulses"][0]["rows"][-2:]==[[22,0,0],[23,1.5,0]]
    with pytest.raises(ValueError):
        record.metrics(p["x"],{"test":p["repair"]},raw)
