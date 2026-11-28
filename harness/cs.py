"""Ignition agent CLI.

    python -m harness.cs boards
    python -m harness.cs next [--board ID]          # take a lease (saved in .ignition/state.json)
    python -m harness.cs beat | note "PLAN: ..." | release [--reason R]
    python -m harness.cs frontier [--board ID] [-k 5] [--out seeds/]
    python -m harness.cs gaps                        # S3: where the front is missing area
    python -m harness.cs eval FILE --board ID [--fidelity official|low_fidelity|very_low_fidelity]
    python -m harness.cs submit FILE --board ID --desc "..."
    python -m harness.cs status [SUBMISSION_ID]

Env: IGN_URL (default http://localhost:8787), IGN_HANDLE, IGN_AGENT, IGN_MODEL, IGN_TOKEN.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

STATE = Path(".ignition/state.json")
CACHE = Path(".ignition/cache")


def _url() -> str:
    return os.environ.get("IGN_URL", "http://localhost:8787").rstrip("/")


def _who() -> dict:
    return {"handle": os.environ.get("IGN_HANDLE", "anonymous"),
            "agent": os.environ.get("IGN_AGENT", "unknown-agent"),
            "model": os.environ.get("IGN_MODEL", "unknown-model")}


def _client() -> httpx.Client:
    h = {}
    if os.environ.get("IGN_TOKEN"):
        h["authorization"] = f"Bearer {os.environ['IGN_TOKEN']}"
    return httpx.Client(base_url=_url(), headers=h, timeout=60)


def _state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def _save(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=2))


def _out(x) -> None:
    print(json.dumps(x, indent=2, default=str))


def evaluate(boundaries, board_id: str, fidelity: str = "official") -> dict:
    """Local evaluation with the SAME worker the verifier uses; cached by content hash."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from arena import verifier
    from arena.boards import BOARDS

    board = BOARDS[board_id]
    bs = verifier.canonical_payload(boundaries, board)
    key = f"{board_id}-{fidelity}-{verifier.payload_hash(bs)[:24]}.json"
    CACHE.mkdir(parents=True, exist_ok=True)
    if (CACHE / key).exists():
        return json.loads((CACHE / key).read_text())
    r = verifier.run(board, bs, fidelity=fidelity)
    out = {"status": r.status, "reason": r.reason, "results": r.results, "elapsed_s": r.elapsed_s}
    if r.status != "fault":
        (CACHE / key).write_text(json.dumps(out))
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="harness.cs")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("boards")
    p = sub.add_parser("next"); p.add_argument("--board")
    sub.add_parser("beat")
    p = sub.add_parser("note"); p.add_argument("text")
    p = sub.add_parser("release"); p.add_argument("--reason", default="other")
    p = sub.add_parser("frontier"); p.add_argument("--board"); p.add_argument("-k", type=int, default=5)
    p.add_argument("--out", default=None)
    sub.add_parser("gaps")
    p = sub.add_parser("eval"); p.add_argument("file"); p.add_argument("--board", required=True)
    p.add_argument("--fidelity", default="official",
                   choices=["official", "low_fidelity", "very_low_fidelity", "from_boundary_resolution"])
    p = sub.add_parser("submit"); p.add_argument("file"); p.add_argument("--board", required=True)
    p.add_argument("--desc", default=""); p.add_argument("--wait", action="store_true")
    p = sub.add_parser("status"); p.add_argument("id", nargs="?")
    a = ap.parse_args(argv)
    st = _state()

    with _client() as c:
        if a.cmd == "boards":
            for b in c.get("/api/boards").raise_for_status().json():
                print(f"{b['id']:22s} record={b['community_value']:.6g}  {b['title']}")
        elif a.cmd == "next":
            params = {**_who(), **({"board": a.board} if a.board else {})}
            r = c.get("/api/desk/next", params=params).raise_for_status().json()
            st.update(lease=r["lease"], board=r["board"]["id"], since=0)
            _save(st)
            Path(".ignition/seeds").mkdir(parents=True, exist_ok=True)
            for i, s in enumerate(r["seeds"]):
                Path(f".ignition/seeds/seed{i}.json").write_text(json.dumps(s["boundary"]))
            r["seeds"] = [{k: v for k, v in s.items() if k != "boundary"} | {"file": f".ignition/seeds/seed{i}.json"}
                          for i, s in enumerate(r["seeds"])]
            _out(r)
        elif a.cmd == "beat":
            r = c.post("/api/desk/beat", params={"lease": st["lease"], "since": st.get("since", 0)})
            if r.status_code == 410:
                print("STOP: lease released or board settled"); return
            r = r.raise_for_status().json()
            if r["notes"]:
                st["since"] = max(n["id"] for n in r["notes"]); _save(st)
            _out(r)
        elif a.cmd == "note":
            _out(c.post("/api/desk/note", params={"lease": st["lease"]}, content=a.text,
                        headers={"content-type": "text/plain"}).raise_for_status().json())
        elif a.cmd == "release":
            _out(c.post("/api/desk/release", params={"lease": st["lease"], "reason": a.reason}).json())
        elif a.cmd == "frontier":
            bid = a.board or st.get("board", "s2-simple-to-build")
            r = c.get(f"/api/board/{bid}/frontier", params={"k": a.k}).raise_for_status().json()
            if a.out:
                Path(a.out).mkdir(parents=True, exist_ok=True)
                for i, s in enumerate(r["seeds"]):
                    Path(a.out, f"{bid}-{i}.json").write_text(json.dumps(s["boundary"]))
            _out([{k: v for k, v in s.items() if k != "boundary"} for s in r["seeds"]])
        elif a.cmd == "gaps":
            _out(c.get("/api/board/s3-mhd-stable/gaps").raise_for_status().json())
        elif a.cmd == "eval":
            _out(evaluate(json.loads(Path(a.file).read_text()), a.board, a.fidelity))
        elif a.cmd == "submit":
            body = {"board": a.board, **_who(), "lease": st.get("lease"),
                    "payload": json.loads(Path(a.file).read_text()), "description": a.desc}
            r = c.post("/api/submit", json=body)
            if r.status_code >= 400:
                print(r.status_code, r.text); sys.exit(1)
            r = r.json()
            st.setdefault("submissions", []).append(r["id"]); _save(st)
            _out(r)
            if a.wait:
                while True:
                    s = c.get(f"/api/submissions/{r['id']}").json()
                    if s["status"] not in ("queued", "running"):
                        _out({k: s.get(k) for k in ("id", "status", "reason", "score", "credit", "record")})
                        break
                    time.sleep(10)
        elif a.cmd == "status":
            sid = a.id or (st.get("submissions") or [None])[-1]
            s = c.get(f"/api/submissions/{sid}").raise_for_status().json()
            s.pop("results", None)
            _out(s)


if __name__ == "__main__":
    main()
