"""Transparent opportunity ranking on the current design graph. No readiness probabilities."""
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
LAB=HERE.parent
GRAPH=json.loads((LAB/"bundle/graph.json").read_text())
NODES={r["id"]:r for r in GRAPH}
GATES=("G1","G2","G3","G4","G5","G6")


def downstream(key, graph=GRAPH):
    found={}
    frontier=[key]
    while frontier:
        parent=frontier.pop(0)
        for node in graph:
            if parent in node["inputs"] and node["id"] not in found:
                found[node["id"]]=parent
                frontier.append(node["id"])
    return found


def path(start,end,graph=GRAPH):
    tree=downstream(start,graph)
    if start==end or end not in tree:
        return []
    route=[end]
    while route[-1]!=start:
        route.append(tree[route[-1]])
    return route[::-1]


def rank(results, history, pending=(), graph=GRAPH):
    # Weight a short route to pilot and broad cross-system impact separately.
    recent=results[-24:]
    unresolved={f.get("extends") for f in results if f.get("status") in ("replicated","challenged","refuted")}
    rows=[]
    for p in graph:
        key=p["id"]
        users=downstream(key,graph)
        if "G6" not in users:
            continue
        direct=[k for k,v in users.items() if v==key]
        gates=[g for g in GATES if g in users]
        route=path(key,"G5",graph) or path(key,"G6",graph)
        recent_count=sum(f.get("focus")==key for f in recent)
        active=sum(f.get("focus")==key for f in pending)
        gaps=sum(f.get("focus")==key and f["id"] not in unresolved and f["status"] in
                 ("disputed","challenged","refuted","returned","failed","contested",
                  "miss","poor fit","unresolved","sensitive") for f in recent)
        if key=="P1":
            recent_count+=min(4,len(history))
            gaps+=int(any(b.get("pressure") and b["pressure"].get("decision")=="unresolved"
                          for b in history[-8:]))
        impact=min(24,4*len(direct))+4*len(gates)
        proximity=round(18/(len(route)-1))
        gap=6 if p["status"]=="live" else 14
        challenge=min(20,10*gaps)
        attention=min(30,8*recent_count+15*active)
        score=impact+proximity+gap+challenge-attention
        rows.append(dict(id=key,title=p["short"],score=score,impact=impact,proximity=proximity,
                         gap=gap,challenge=challenge,attention=attention,users=direct,gates=gates,
                         route=route,open=gaps,studies=recent_count,waiting=active))
    return sorted(rows,key=lambda a:(-a["score"],a["id"]))
