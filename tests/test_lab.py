"""Integration checks for the public research lab."""
import asyncio
import json

import httpx
import pytest

from lab.agent import plan, section_check
from lab.protocol import HERE, catalog, queue, read, validate, graph_check


def sample():
    graph,notes = catalog()
    return dict(schema="ignition.lab/1",problems=graph,notes=notes,queue=queue(graph,notes),
                code="code-rev",records="records-rev",library=[],instructions="/lab.txt")


def test_lab_route_and_protocol():
    d=sample()
    index=graph_check(d["problems"])
    assert "P1" in index["P4"]["inputs"]
    assert "G5" in index["G6"]["inputs"]
    assert all(n["id"] in index for n in d["problems"])
    by_id=validate(d["notes"],d["problems"])
    assert by_id["method-transfer-v1"]["parent"]=="s1-transfer-v1"
    assert by_id["pressure-sensitivity-v1"]["parent"]=="s1-transfer-v1"
    for bad in ({"parent":"missing"},{"parent":"self-loop","id":"self-loop"},
                {"id":"../x"},{"problem":"P100"},{"trace":"   "},{"unexpected":True}):
        with pytest.raises(ValueError):
            validate([dict(by_id["s1-transfer-v1"],**bad)],d["problems"])
    with pytest.raises(ValueError):
        graph_check([dict(x,inputs=["G6"]) if x["id"]=="P1" else x for x in d["problems"]])


def test_challenge_and_inheritance():
    d=sample()
    notes=d["notes"]
    n=dict(notes[0],problem='P1',kind='challenge',id='objection-example',parent='method-transfer-v1')
    child=dict(n,problem="P4",parent=n['id'],id="coil-example")
    notes.extend([n,child])
    validate(notes,d['problems'])
    q=queue(d['problems'],notes)
    assert n['id'] in q['P1'] and child['id'] in q['P4']
    assert "method-transfer-v1" not in q['P1']
    if "pressure-sensitivity-v1" in q["P1"]:
        assert q["P1"].index(n["id"]) < q["P1"].index("pressure-sensitivity-v1")
    follow=dict(child,problem='G0')
    with pytest.raises(ValueError):
        validate(notes[:-1]+[follow],d['problems'])


def test_claims_and_packets():
    d=sample()
    key="method-transfer-v1"
    job=plan(d,[],"P1",["one","two","three"],parent=key)
    slots=job['assignments']
    assert len({x['pr_title'] for x in slots})==3
    assert slots[0]['lineage'][1]['id']=='s1-transfer-v1'
    assert 'P4' in job['downstream']
    prs=[dict(number=i+1,title=x['pr_title']+' WIP') for i,x in enumerate(slots)]
    assert plan(d,prs,"P1",["four"],parent=key)['assignments'][0]['role']=='synthesize'
    with pytest.raises(ValueError):
        plan(d,prs,"P1",["four","five"],parent=key)
    assert "s1-transfer-v1" in [n["id"] for n in plan(d,[],"P4",["coil"])["inherited"]]


def test_lab_mcp():
    from arena import mcp_server
    doc=sample()
    def handler(req):
        assert req.url.path=="/api/lab.json"
        return httpx.Response(200,json=doc)
    async def work():
        async with httpx.AsyncClient(base_url="https://example.org",transport=httpx.MockTransport(handler)) as client:
            server=mcp_server.build(mcp_server.Api("https://example.org",client))
            info=await server.call_tool('get_lab',{'problem_id':'P1'})
            note=await server.call_tool('get_lab_record',{'record_id':'s1-transfer-v1'})
            assert 'P4' in json.loads(info.content[0].text)['downstream']
            assert 'method-transfer-v1' in json.loads(note.content[0].text)['children']
    asyncio.run(work())


def test_published_evidence_matches_display():
    evidence=HERE/'public/evidence'
    screen=read(HERE/'content/transfer.json')
    assert screen==read(evidence/'transfer.json')
    assert len(set(s['hash'] for s in screen['samples']))==len(screen['samples'])==60
    assert screen['passed']==sum(s['mirror']<=.202 for s in screen['samples'])==0
    assert screen['samples'][0]['id']==read(HERE/'content/seeds.json')[0]['submission']
    proof=read(HERE/'content/proof.json')
    assert proof["source"]==(evidence/'NetExport.lean').read_text()
    assert proof["receipt"]==(evidence/'lean-check.txt').read_text()
    assert (HERE/'bundle/lab.js').is_file()


def test_p4_three_agent_handoff():
    d=sample()
    packet=plan(d,[],"P4",["one","two","three"],parent="")
    assert [a["role"] for a in packet["assignments"]]==["section-a","section-b","section-c"]
    for letter, area in zip("ABC",[.02433267,.02907014,.03545472]):
        assert section_check(letter,area)["match"]
        assert not section_check(letter,area+.000002)["match"]
    with pytest.raises(ValueError):
        section_check("A",float("nan"))
    with pytest.raises(ValueError):
        plan(d,[],"P1",["one"],role="section-b")
    challenge=plan(d,[],"P1",["one"],role="challenge",parent="pressure-sensitivity-v1")
    assert challenge["assignments"][0]["pr_title"]=="[lab] P1 challenge pressure-sensitivity-v1"
