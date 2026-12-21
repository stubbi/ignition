"""End-to-end tests for isolated, agent-authored numerical research."""
import json
import pytest

from lab.discovery import agenda, contract, runner, release

SHA="1"*40
NAME="paired-meter-check"


def pair():
    a=dict(id=NAME,focus="G1",consumer="G5",extends="",title="Can the export requirement survive a load spike?",
           bottleneck="An export shortfall prevents the specified pilot test.",
           question="Does net power remain above the test target?",
           hypothesis="Every synthetic case supplies positive net power.",
           decision="Reject the operating point if a case is below zero.",
           method="Subtract the load from gross power in MW. Equal power gives zero.",
           limits="No operating data underlie the test.",source="https://doi.org/10.17226/25991",
           model="scenario",metric="Export",unit="MW",rule=">",threshold=0,
           cases=[dict(label=str(i),x=dict(gross=10,load=i)) for i in [3,5,8]],
           control=dict(x=dict(gross=4,load=4),expected=0),code="return x.gross - x.load;")
    b=dict(id=NAME,verdict="test",stress=dict(label="High load",x=dict(gross=10,load=12)),
           objection="A single interval can conceal a period of net import.",
           next="Use time series for the auxiliary loads.",code="const deficit=x.load-x.gross; return -deficit;")
    return a,b


def test_new_problem_to_publication(tmp_path):
    root=tmp_path/"ledger"
    root.mkdir()
    (root/"index.json").write_text("[]")
    a,b=pair()
    original=agenda.rank([],[])
    assert agenda.path("G1","G5")==["G1","G5"]
    assert not agenda.path("G5","P1")
    assert all(x["route"][-1] in ("G5","G6") for x in original)
    for folder,item in [("ideas",a),("checks",b)]:
        (root/folder).mkdir()
        (root/folder/(NAME+".json")).write_text(json.dumps(item))
        if folder=="ideas":
            runner.process(root,tmp_path/"pending","12345",SHA,SHA)
            assert not (tmp_path/"pending/finding.json").exists()
            assert contract.read(tmp_path/"pending/frontier.json")["waiting"][0]["state"]=="needs review"
    out=tmp_path/"out"
    runner.process(root,out,"12345",SHA,SHA)
    report=contract.read(out/"finding.json")
    assert report["status"]=="challenged" and report["rows"][-1]["reviewer"]==-2
    assert len(report["traces"])==4
    (out/"finding.json").write_text(json.dumps(dict(report,status="replicated")))
    with pytest.raises(ValueError):
        release.publish(root,out,"12345",SHA,SHA)
    assert not (root/"findings").exists()
    (out/"finding.json").write_text(json.dumps(report))
    release.publish(root,out,"12345",SHA,SHA)
    with pytest.raises(ValueError):
        release.publish(root,out,"12345",SHA,SHA)
    board=contract.read(root/"frontier.json")
    assert board["total"]==1 and board["ranking"]!=original
    assert board["recent"][0]["status"]=="challenged"
    runner.process(root,tmp_path/"same","12346",SHA,SHA)
    assert not (tmp_path/"same").exists()


def test_no_host_and_bounded_guest():
    assert runner.execute("return designs.length;",[{}])==[{"v":192}]
    assert runner.execute("return typeof process === 'undefined' && typeof fetch === 'undefined' && "
                          "typeof Date === 'undefined' && typeof Math.random === 'undefined' ? 1:0;",[{}])==[{"v":1}]
    for code in ("return 0/0;", "return '3';", "return 1/0;", "throw 9;", "while(true){}"):
        assert "error" in runner.execute(code,[{}])[0]


def test_numerical_gates():
    a,b=pair()
    t=[[dict(v=n) for n in [0,7,5,2,1]] for _ in range(4)]
    assert runner.assess(a,b,t)[0]=="replicated"
    t[0][2]["v"]+=1
    assert runner.assess(a,b,t)[0]=="disputed"
    t[1][2]["v"]+=1
    assert runner.assess(a,b,t)[0]=="disputed"
    for r in t:
        r[2]["v"]=-2
    assert runner.assess(a,b,t)[0]=="refuted"
    for r in t:
        r[0]["v"]=1
    assert runner.assess(a,b,t)[0]=="disputed"
    assert runner.assess(a,b,[[dict(error="Program error")]]*4)[0]=="failed"
    back=contract.check(dict(b,code="",stress=None,verdict="return"),a)
    assert runner.assess(a,back,[])[0]=="returned"


def test_reject_invalid_contracts_and_identical_code():
    a,b=pair()
    for changed in [dict(consumer="P1"),dict(source="javascript:void(0)"),dict(threshold=float('nan')),
                    dict(cases=a["cases"]*2),dict(model="certified"),dict(id="../test")]:
        with pytest.raises(ValueError):
            contract.idea(dict(a,**changed),NAME)
    for changed in [dict(stress=a["cases"][1]),dict(code=a["code"]),dict(verdict="approve")]:
        with pytest.raises(ValueError):
            contract.check(dict(b,**changed),a)


def test_public_problem_api_and_mcp(tmp_path):
    import asyncio
    import httpx
    from lab.discovery.public import export
    from arena import mcp_server
    a,b=pair()
    folder=tmp_path/"ledger"
    folder.mkdir()
    (folder/"index.json").write_text("[]")
    (folder/"ideas").mkdir()
    (folder/"ideas"/(NAME+".json")).write_text(json.dumps(a))
    first=export(tmp_path,folder,SHA,SHA)
    assert first["waiting"]==1 and first["studies"][0]["route"]==["G1","G5"]
    assert first["latest"][0]["status"]=="needs review"
    (folder/"checks").mkdir()
    (folder/"checks"/(NAME+".json")).write_text(json.dumps(b))
    (folder/"ideas/broken-idea.json").write_text('{"title":"Test","title":"Again"}')
    assert export(tmp_path,folder,SHA,SHA)["issues"][0]["part"]=="idea"
    assert (tmp_path/"discovery.json").exists()
    def handler(req):
        return httpx.Response(200,json=contract.read(tmp_path/req.url.path.removeprefix("/api/")))
    async def work():
        async with httpx.AsyncClient(base_url="https://example.org",transport=httpx.MockTransport(handler)) as client:
            server=mcp_server.build(mcp_server.Api("https://example.org",client))
            info=await server.call_tool('get_discovery',{'limit':2})
            assert len(json.loads(info.content[0].text)["ranking"])==2
            detail=await server.call_tool('get_discovery',{'study_id':NAME})
            assert json.loads(detail.content[0].text)["check"]==b
    asyncio.run(work())
