"""Rebuild a contestable working graph from the baseline and reviewed amendments."""
from graphlib import TopologicalSorter, CycleError
import re
from . import agenda


def node_id(key):
    return isinstance(key,str) and (key in agenda.NODES or re.fullmatch(r"X[1-9][0-9]{0,4}",key))


def amend(graph, change, slug):
    nodes = {p["id"]:p for p in graph}
    key, to, op = (change[k] for k in ("node","to","action"))
    if to not in nodes or to=="G0" or key=="G6" or to==key:
        raise ValueError("Invalid endpoint")
    parents = nodes[to]["inputs"]
    if op=="add":
        if key in nodes or any(i not in nodes or i=="G6" for i in change["inputs"]):
            raise ValueError("Duplicate node or missing prerequisite")
        nodes[key] = dict(id=key,short=change["name"],inputs=change["inputs"],
                          status="candidate",gate=change["gate"],origin=slug)
    elif key not in nodes:
        raise ValueError("Unknown node")
    if (key in parents) != (op=="unlink"):
        raise ValueError("That edge already exists or cannot be removed")
    inputs = [p for p in parents if p!=key] if op=="unlink" else [*parents,key]
    nodes[to] = dict(nodes[to],inputs=inputs)
    result = list(nodes.values())
    try:
        tuple(TopologicalSorter({k:n["inputs"] for k,n in nodes.items()}).static_order())
    except CycleError as e:
        raise ValueError("This would create a dependency cycle") from e
    if not all(agenda.path(k,"G6",result) for k in ("G0","G1","G2","G3","G4","G5")):
        raise ValueError("This would remove a plant milestone from the route")
    if op!="unlink" and not agenda.path(key,"G6",result):
        raise ValueError("No route from the amendment to commercial operation")
    return result


def build(published):
    graph = agenda.GRAPH
    changes = []
    for doc in sorted(published.values(),key=lambda d:(d["at"],d["id"])):
        idea = doc["idea"]
        if idea["model"]!="roadmap":
            continue
        change = idea["change"]
        state, reason = doc["status"],doc["reason"]
        if state=="endorsed":
            try:
                graph = amend(graph,change,doc["id"])
                state,reason = "active","Included in the working graph after review."
            except ValueError as exc:
                state,reason = "conflict",str(exc)
        changes.append(dict(id=doc["id"],change=change,status=state,reason=reason))
    return graph,changes[::-1]


def project(graph,changes):
    return dict(changes=changes,nodes=[{k:n[k] for k in ("id","short","inputs","origin","gate") if k in n
                                        and (k!="gate" or "origin" in n)} for n in graph])
