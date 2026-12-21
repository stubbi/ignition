import asyncio
from copy import deepcopy
import json

import httpx
import pytest

from lab.engine import decide, experiment, transfer
from lab.engine.cycle import check_policies,compare_pressure,summarize
from lab.engine.release import append
from lab.publish import research_index


def pilot():
    return json.loads((experiment.HERE.parent/"public/evidence/pressure-pilot.json").read_text())


def test_calibrated_replay_and_refusal():
    d=pilot()
    assert compare_pressure(d["plan"],d["observations"],d["replay"])==d['assessment']
    assert d['assessment']['decision']=='unresolved'
    assert d['assessment']['available']==6
    for field in ("mercier","s","qi_s","qi"):
        changed=deepcopy(d["replay"])
        changed[0]["surfaces"][0][field]+=1.
        with pytest.raises(ValueError):
            compare_pressure(d["plan"],d["observations"],changed)
    changed=deepcopy(d["replay"])
    changed[0]["attempts"][-1]["beta"]=0
    with pytest.raises(ValueError,match="beta"):
        experiment.assess(d["plan"],changed)


def test_all_transfer_policies_and_critic():
    for axis in decide.AXES:
        t=transfer.run(12345,axis)
        check_policies(t)
        assert t==transfer.run(12345,axis)
        assert t['critic']['size']<t['primary']['size']
    t["primary"]["scores"]["transfer"]["hits"]["16"]+=1
    with pytest.raises(ValueError,match="score mismatch"):
        check_policies(t)
    t["primary"]["traces"][0]["cold"][1]=-1
    with pytest.raises(ValueError):
        check_policies(t)


def test_publication_history_and_review(tmp_path):
    history=tmp_path/"index.json"
    history.write_text("[]")
    report=tmp_path/"result.json"
    plan=decide.plan([],12345,[])
    rec=dict(run='12345',code='a'*40,plan=plan,checked=True,pressure=pilot()['assessment'],
             transfer=summarize(transfer.run(12345,plan['axis'])))
    report.write_text(json.dumps(dict(schema="ignition.cycle/1",summary=rec)))
    with pytest.raises(ValueError):
        append(tmp_path,report,'99999',rec['code'])
    assert json.loads(history.read_text())==[]
    append(tmp_path,report,rec['run'],rec['code'])
    with pytest.raises(ValueError):
        append(tmp_path,report,rec['run'],rec['code'])
    reviews=tmp_path/"reviews"
    reviews.mkdir()
    (reviews/"12345-critic.json").write_text(json.dumps(dict(run="12345",role="critic",observation="a finding",
        objection="a caveat here",test="check a control",source="reference evidence",priority="elongation")))
    (reviews/"12345-investigator.json").write_text("invalid")
    d=research_index(tmp_path,'b'*40)
    assert d['blocks']==[rec] and len(d['reviews'])==1
    other=decide.plan(d['blocks'],12346,d['reviews'])
    assert other["reviews"]==["12345-critic"] and not other['pressure']
    assert other["previous"]==rec["run"]
    assert other["axis"]=="elongation"
    request=[dict(d["reviews"][0],priority="pressure")]
    assert not decide.plan([rec],12346,request)["reviews"]
    settled=dict(rec,pressure=dict(rec['pressure'],decision="no resolved reversal"))
    assert not decide.plan([settled]*4,12347,[])['pressure']['refine']
    assert decide.plan([settled]*4,12347,request)['pressure']['refine']
    assert decide.plan([rec]*4,12347,[])['pressure']['refine']


def test_research_mcp():
    from arena import mcp_server
    doc=dict(revision='x',blocks=[dict(run="1"),dict(run="2")],reviews=[dict(run="2")],protocol='protocol',archive='ledger')
    def handler(req):
        assert req.url.path=="/api/research.json"
        return httpx.Response(200,json=doc)
    async def work():
        async with httpx.AsyncClient(base_url="https://example.org",transport=httpx.MockTransport(handler)) as client:
            server=mcp_server.build(mcp_server.Api("https://example.org",client))
            info=await server.call_tool('get_research',{'limit':1})
            data=json.loads(info.content[0].text)
            assert len(data['blocks'])==1 and not data['reviews']
    asyncio.run(work())
