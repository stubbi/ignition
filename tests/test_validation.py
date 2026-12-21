"""The offline test uses a renamed development fixture and synthetic observations only."""
from copy import deepcopy
import subprocess
import pytest
from lab.validation import sources, learn, physics, run, protocol as p

RUN, SHA = "123456", "a"*40
KEY = "probe-profile"
TEXT = "Run a test of the protocol in isolation."
PAIR = dict(deepcopy(p.HISTORY["pair"]),id="synthetic-pair", train=dict(blob="a"*40),test=dict(blob="b"*40))
A = dict(id=KEY,parent=p.PREVIOUS,pair=PAIR["id"],title=TEXT,mechanism=TEXT,limits=TEXT,
         code="return [x.meanWidth,1,1,1,0.06,0.03][x.term];")
B = dict(id=KEY,verdict="test",objection=TEXT,next=TEXT,source=sources.PAPER)


def test_scanner_requires_two_fields_and_approved_origin(monkeypatch):
    monkeypatch.setattr(sources,"api",lambda repo:dict(license=dict(spdx_id="CC-BY-4.0")))
    paths={"experimental_data/TCVX23_"+direction+"/dataset.mat":SHA
           for direction in ("REV_NEW","FWD_NEW","FWD_ONLY")}
    monkeypatch.setattr(sources,"tree",lambda *a:(SHA,paths))
    assert set(sources.discover())=={"tcvx23-new"}
    with pytest.raises(ValueError):
        sources.unpack(PAIR,"test",b"modified")
    with pytest.raises(ValueError):
        sources.fetch("https://example.com/data")
    assert not p.eligible(p.HISTORY["pair"],{})
    assert not p.eligible(dict(PAIR,test=p.HISTORY["pair"]["train"]),{})


def test_decision_is_conjunctive():
    before=dict(peakError=-.37,rmse=1.)
    def status(peak,rmse,z):
        return p.verdict(before,dict(peakError=peak,rmse=rmse,weightedRms=z))["status"]
    assert status(.1,.8,2)=="passed"
    assert status(.1,.8,2.1)=="improved"
    assert status(.25,.8,1)=="improved"
    assert status(.1,1.,1)=="mixed"
    assert status(.38,1.1,1)=="no gain"
    with pytest.raises(ValueError):
        p.check_law([1,1,0,1,0.,0.])
    with pytest.raises(ValueError):
        p.independent(p.HISTORY["test"],{},{})


def test_numerical_balance_and_positive_solution():
    import numpy as np
    x,q,tests=physics.march(5,2,.8,.06,.03,1)
    assert np.min(q)>=0 and 4.7<np.sum(q)*(x[1]-x[0])<5
    assert max(tests["balance"],tests["residual"])<1e-8


def test_observation_requires_committed_forecast(tmp_path,monkeypatch):
    base=tmp_path/"validation"
    def git(*args):
        return subprocess.check_output(["git","-C",str(tmp_path),*args],text=True).strip()
    git("init","-q")
    run.write(base/"recipes",KEY,A)
    catalog=dict(schema="ignition.catalog/1",pairs={PAIR["id"]:PAIR},issues=[])
    monkeypatch.setattr(sources,"scan",lambda root:catalog)
    calls=[]
    def mock(pair,side):
        calls.append(side)
        if side=="train":
            return p.HISTORY["train"]
        return dict(rows=[[i/2,(i+25)*.1,.2] for i in range(-10,30)],sha256="e"*64)
    monkeypatch.setattr(sources,"acquire",mock)
    assert not run.forecast(base,tmp_path/"pending",RUN,SHA,SHA)
    assert not calls
    run.write(base/"audits",KEY,B)
    draft=tmp_path/"draft"
    assert run.forecast(base,draft,RUN,SHA,SHA)
    assert calls==["train"]
    run.release(base,draft,RUN,SHA,SHA,"forecast")
    out=tmp_path/"result"
    with pytest.raises(subprocess.CalledProcessError):
        run.score(base,out,RUN,SHA,SHA)
    assert calls==["train"]
    git("add","validation")
    git("-c","user.name=test","-c","user.email=test@example.com","commit","-qm","seal")
    revision=git("rev-parse","HEAD")
    monkeypatch.setattr(run,"pinned",lambda *a:None)
    assert run.forecast(base,tmp_path/"retry",RUN,SHA,revision)
    run.score(base,out,RUN,SHA,revision)
    assert calls==["train","test"]
    run.release(base,out,RUN,SHA,revision,"score")
    locks,scores=p.history(base)
    assert scores[KEY]["after"]["n"]==40 and not p.eligible(PAIR,locks)
    assert learn.training(locks,scores)[-1][-1]==scores[KEY]["test"]["rows"]
    assert not run.forecast(base,draft,RUN,SHA,revision)
    forged=dict(scores[KEY],status="impossible")
    (base/"scores"/(KEY+".json")).write_text(p.encode(forged))
    with pytest.raises(ValueError):
        p.history(base)


def test_spatial_plugin_reproduces_uniform_limit_and_conserves_heat():
    import numpy as np
    from lab.validation import fields
    static="return [1,x.bulkDrift,x.bulkParallel,x.bulkLoss][x.term];"
    law=dict(drift=.9,parallel=.06,loss=.03)
    table=fields.construct(static,{},law)
    args=(4.,2.,.9,.06,.03,1)
    original=physics.march(*args)
    assert np.allclose(original[1],physics.march(*args,table)[1],rtol=1e-10,atol=1e-11)
    gradient="return [1+.4*x.s,x.bulkDrift/(1+x.r*x.r),.06,.02+.12*x.s][x.term];"
    modified=fields.construct(gradient,{},law)
    x,pred,stats=physics.march(*args,modified)
    assert max(abs(original[1]-pred))>.005 and pred.min()>=0 and stats["balance"]<1e-9
    with pytest.raises(ValueError):
        fields.verify([[1,0,1.5,1.]]*45)


def test_agent_source_mapping_and_units():
    import hashlib
    raw=("test\tx\te\tq\n"+"".join(f"0\t{i/10}\t50000\t2000000\n" for i in range(-10,10))).encode()
    digest=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()
    d=dict(format="paired-csv",train=dict(blob=digest,url="example.tsv"),
           columns=dict(radius="x",flux="q",error="e",radiusUnit="cm",fluxUnit="W/m^2"))
    rows=sources.unpack(d,"train",raw)["rows"]
    assert rows[-1]==pytest.approx([9.,2.,.05])
    d["columns"]["error"]="q"
    with pytest.raises(ValueError):
        sources.unpack(d,"train",raw)


def test_development_is_separate_and_excludes_each_profile(tmp_path,monkeypatch):
    from lab.validation import public
    base=tmp_path/"validation"
    a=dict(A,id="variable-fit",pair=p.DEVELOP,parent=KEY,
           fieldCode="return [1+x.s/3,x.bulkDrift,x.bulkParallel,x.bulkLoss][x.term];")
    b=dict(B,id=a["id"])
    run.write(base/"recipes",a["id"],a)
    run.write(base/"audits",a["id"],b)
    inp=p.HISTORY["train"]
    lock=dict(input=inp,before=[1.]*1401,after=[1.2]*1401)
    report=dict(run=RUN,status="mixed",test=p.HISTORY["test"])
    cat=dict(schema="ignition.catalog/1",pairs={},issues=[])
    run.write(base,"catalog",cat)
    monkeypatch.setattr(p,"history",lambda root:({KEY:lock},{KEY:report}))
    monkeypatch.setattr(sources,"scan",lambda root:cat)
    monkeypatch.setattr(sources,"acquire",lambda *a:pytest.fail("Never open new data for development"))
    out=tmp_path/"draft"
    assert not run.forecast(base,out,RUN,SHA,SHA)
    run.release(base,out,RUN,SHA,SHA,"forecast")
    result=p.developments(base)[a["id"]]
    assert len(result["folds"])==3 and "agent" in result["losses"]
    assert not (base/"scores").exists() and not (base/"locks").exists()
    assert not run.forecast(base,out,RUN,SHA,SHA)
    bad=deepcopy(result)
    bad["folds"][0]["fit"].append(bad["folds"][0]["pair"])
    with pytest.raises(ValueError):
        p.check_development(bad)


def test_invalid_law_returns_without_claiming_pair(tmp_path,monkeypatch):
    base=tmp_path/"validation"
    run.write(base/"recipes",KEY,dict(A,code="return 999999;"))
    run.write(base/"audits",KEY,B)
    catalog=dict(schema="ignition.catalog/1",pairs={PAIR["id"]:PAIR},issues=[])
    monkeypatch.setattr(sources,"scan",lambda root:catalog)
    calls=[]
    def mock(pair,side):
        calls.append(side)
        return p.HISTORY["train"]
    monkeypatch.setattr(sources,"acquire",mock)
    out=tmp_path/"draft"
    assert not run.forecast(base,out,RUN,SHA,SHA)
    run.release(base,out,RUN,SHA,SHA,"forecast")
    assert p.read(base/"returns"/(KEY+".json"))["reason"]=="Invalid transport coefficients"
    assert p.history(base)==({},{})
    assert not run.forecast(base,tmp_path/"next",RUN,SHA,SHA)
    assert calls==["train"]
