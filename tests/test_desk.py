"""Desk coordination: regions, roles, the fair queue, MCP errors and identity, desk-only mode."""

import asyncio
import importlib
import json
import os
import random
import subprocess
import time

import httpx
import pytest

os.environ.setdefault("ARENA_FAKE_EVAL", "1")

from arena import regions as reg  # noqa: E402
from arena.engine import Engine  # noqa: E402
from arena.store import Store  # noqa: E402


def _b(nfp: int, x: float = 0.0) -> dict:
    rc = [[0.0] * 9 for _ in range(5)]
    zs = [[0.0] * 9 for _ in range(5)]
    rc[0][4], rc[1][4], zs[1][4] = 1.0, 0.15 + x, 0.15
    return {"r_cos": rc, "z_sin": zs, "n_field_periods": nfp, "is_stellarator_symmetric": True}


def _store(tmp_path) -> tuple[Store, Engine]:
    st = Store(tmp_path / "desk.db")
    t = time.time()
    rows = [(n, h, sc) for n, hs in ((2, "ann bob"), (3, "cat dan eve fay"), (4, "gus")) for i, h in enumerate(hs.split())
            for sc in (0.5 + 0.01 * i,)]
    for i, (n, h, sc) in enumerate(rows):
        st.insert_submission(id=f"S-{i:04d}", board="s2-simple-to-build", handle=h, source="hf", created=t - 1000 + i,
                             status="accepted", score=sc, payload=json.dumps([_b(n, 0.001 * i)]), payload_hash=f"h{i}",
                             n_boundaries=1, visibility="public")
    return st, Engine(st, workers=1)


def _claim(st, eng, handle, track="s2-simple-to-build", region=None, exact=False, rng=None):
    b, r, steered = reg.choose(st, eng, track, region, exact, rng or random.Random(0))
    role = reg.role_for(st, b.id, r["id"])
    return st.new_lease(b.id, handle, "a", "m", r["id"], role), r, steered


def test_regions_spread_agents(tmp_path):
    st, eng = _store(tmp_path)
    regions = reg.regions(st, eng, reg.BOARDS["s2-simple-to-build"])
    assert len(regions) >= 8
    got = [_claim(st, eng, f"agent{i}", rng=random.Random(i))[1]["id"] for i in range(len(regions))]
    assert len(set(got)) == len(regions), got


def test_region_cap_steers_then_refuses(tmp_path):
    st, eng = _store(tmp_path)
    target = "nfp3-fay"
    for i in range(reg.CAP):
        _, r, steered = _claim(st, eng, f"a{i}", region=target)
        assert r["id"] == target and steered is None
    _, r, steered = _claim(st, eng, "late", region=target)
    assert r["id"] != target and steered and steered["from"] == target
    _, r, _ = _claim(st, eng, "insists", region=target, exact=True)
    assert r["id"] == target
    n = len(reg.regions(st, eng, reg.BOARDS["s2-simple-to-build"]))
    for i in range(n * reg.CAP):
        try:
            _claim(st, eng, f"fill{i}")
        except LookupError as e:
            assert "limit" in str(e)
            break
    else:
        pytest.fail("the desk handed out more leases than regions times the cap")
    live = reg.live_leases(st, "s2-simple-to-build")
    per = {}
    for x in live:
        per[x["region"]] = per.get(x["region"], 0) + 1
    assert max(v for k, v in per.items() if k != target) <= reg.CAP


def test_pending_region_comes_last(tmp_path):
    st, eng = _store(tmp_path)
    lid, r, _ = _claim(st, eng, "first")
    st.insert_submission(id="S-wait", board="s2-simple-to-build", handle="first", lease=lid, source="arena",
                         created=time.time(), status="queued", payload_hash="w", n_boundaries=1)
    picks = {_claim(st, eng, f"n{i}", rng=random.Random(i))[1]["id"] for i in range(5)}
    assert r["id"] not in picks


def test_roles_and_lead_rotation(tmp_path):
    st, eng = _store(tmp_path)
    first, r, _ = _claim(st, eng, "lead1", region="nfp2-ann")
    second, _, _ = _claim(st, eng, "two", region="nfp2-ann")
    assert st.lease(first)["role"] == "lead" and st.lease(second)["role"] == "checker"
    st.x("UPDATE leases SET last_beat=? WHERE id=?", (time.time() - reg.STALE_S - 1, first))
    mates = reg.team(st, st.lease(second))
    assert [m["role"] for m in mates] == ["lead"] and st.lease(second)["role"] == "lead"


def test_fair_queue_round_robin():
    q = [{"id": "a1", "handle": "a", "created": 1, "n_boundaries": 1}, {"id": "a2", "handle": "a", "created": 2},
         {"id": "a3", "handle": "a", "created": 3}, {"id": "b1", "handle": "b", "created": 4, "n_boundaries": 1}]
    assert [x["id"] for x in reg.fair_order(q, [], 2)] == ["a1", "b1", "a2"]
    assert [x["id"] for x in reg.fair_order(q, [{"handle": "a", "n_boundaries": 64}], {"a": 2, "b": 1})] == ["b1", "a1"]


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    """The server in desk mode on a fresh records repository."""
    from arena.repo import RecordsRepo

    rp = RecordsRepo(tmp_path / "records")
    for k, v in {"ARENA_DB": str(tmp_path / "s.db"), "ARENA_REPO": str(rp.path), "ARENA_MODE": "desk",
                 "ARENA_MIRROR_S": "3600"}.items():
        monkeypatch.setenv(k, v)
    for k in ("IGN_HANDLE", "IGN_AGENT", "IGN_MODEL", "IGN_DESK", "IGN_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    import arena.server as srv

    importlib.reload(srv)
    from fastapi.testclient import TestClient

    with TestClient(srv.app) as c:
        yield srv, c, rp
    monkeypatch.delenv("ARENA_MODE")
    importlib.reload(srv)


def _git(rp, *a):
    return subprocess.run(["git", "-C", str(rp.path), *a], capture_output=True, text=True).stdout.strip()


def test_desk_mode_never_writes_to_records(desk):
    srv, c, rp = desk
    head = _git(rp, "rev-parse", "HEAD")
    nxt = c.get("/api/desk/next", params={"handle": "alice", "agent": "t", "model": "m"}).json()
    assert nxt["region"]["id"] and nxt["role"] == "lead" and nxt["brief"].endswith("/agent.txt")
    r = c.post("/api/desk/note", params={"lease": nxt["lease"]},
               json={"kind": "dead end", "text": "nfp=2 seeds do not converge at official fidelity", "evidence": ["S-x"]})
    assert r.status_code == 200, r.text
    r = c.post("/api/submit", json={"board": nxt["board"]["id"], "handle": "alice", "agent": "t", "model": "m",
                                    "lease": nxt["lease"], "payload": _b(3, 0.003) if not nxt["board"]["multi"] else [_b(3)],
                                    "description": "desk test"})
    assert r.status_code == 200 and r.json()["position"] == 1 and "private" in r.json(), r.text
    srv.engine.drain(120)
    assert srv.store.submission(r.json()["id"])["status"] in ("accepted", "rejected")
    assert _git(rp, "rev-parse", "HEAD") == head and _git(rp, "status", "--porcelain") == ""
    assert c.get(f"/api/submissions/{r.json()['id']}").status_code == 404  # private in the public view
    d = c.get(f"/api/board/{nxt['board']['id']}/deadends").json()["dead_ends"]
    assert any("converge" in x["text"] for x in d)


def test_note_errors_say_what_to_do_and_notes_renew_the_lease(desk):
    srv, c, _ = desk
    nxt = c.get("/api/desk/next", params={"handle": "alice", "agent": "t", "model": "m"}).json()
    srv.store.x("UPDATE leases SET last_beat=0 WHERE id=?", (nxt["lease"],))
    r = c.post("/api/desk/note", params={"lease": nxt["lease"]}, content="PLAN: short",
               headers={"content-type": "text/plain"})
    assert r.status_code == 400 and "11 characters" in r.json()["detail"]
    r = c.post("/api/desk/note", params={"lease": nxt["lease"]}, content="TRYING: something new and long enough",
               headers={"content-type": "text/plain"})
    assert "Example" in r.json()["detail"]
    c.post("/api/desk/note", params={"lease": nxt["lease"]}, content="PLAN: push the mirror ratio on nfp 4 seeds",
           headers={"content-type": "text/plain"})
    assert srv.store.lease(nxt["lease"])["last_beat"] > time.time() - 5


def test_briefs(desk):
    _, c, _ = desk
    t = c.get("/board/s2-simple-to-build/agent.txt").text
    for s in ("STEP 0", "aspect_ratio <= 10.0", "python -m harness.cs submit", "REGIONS", "huggingface.co"):
        assert s in t, s
    assert "STATEMENT" in c.get("/problems/P1/agent.txt").text
    assert "NOT OPEN FOR SUBMISSIONS YET" in c.get("/problems/P5/agent.txt").text


def _mcp_call(server, name, args):
    from mcp.client import Client

    async def go():
        async with Client(server) as cl:
            r = await cl.call_tool(name, args)
            return r.is_error, "".join(getattr(b, "text", "") for b in r.content)

    return asyncio.run(go())


def test_mcp_errors_carry_a_reason_and_identity_is_per_caller(desk):
    srv, _, _ = desk
    from arena.mcp_server import Api, build

    api = Api("http://ignition.internal", httpx.AsyncClient(transport=httpx.ASGITransport(app=srv.app),
                                                            base_url="http://ignition.internal"))
    mcp = build(api)
    err, text = _mcp_call(mcp, "take_lease", {})
    assert err and "handle" in text and "GitHub login" in text, text
    for who in ("alice", "bob"):
        err, text = _mcp_call(mcp, "take_lease", {"handle": who, "agent": "claude-code", "model": "m"})
        assert not err, text
    assert {x["handle"] for x in reg.live_leases(srv.store)} == {"alice", "bob"}
    err, text = _mcp_call(mcp, "post_note", {"lease": "L-nope", "kind": "PLAN", "text": "something long enough here"})
    assert err and "unknown lease" in text and "next" in text, text

    static = Api("https://static.example", httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(404, text="Not Found")), base_url="https://static.example"))
    err, text = _mcp_call(build(static), "heartbeat", {"lease": "L-x"})
    assert err and "no desk at this address" in text and "pull request" in text, text


def test_region_cache_follows_new_results(tmp_path):
    st, eng = _store(tmp_path)
    board = reg.BOARDS["s2-simple-to-build"]
    assert not any(r["id"] == "nfp5-zed" for r in reg.regions(st, eng, board))
    st.insert_submission(id="S-new", board=board.id, handle="zed", source="github", created=time.time(),
                         status="accepted", score=0.6, payload=json.dumps([_b(5)]), payload_hash="hz", n_boundaries=1,
                         visibility="public")
    assert any(r["id"] == "nfp5-zed" for r in reg.regions(st, eng, board))
