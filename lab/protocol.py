"""Shared publication and agent checks. Only plain JSON enters the index."""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
KINDS = ('question', 'replication', 'challenge', 'result', 'dead end', 'paper', 'synthesis')
ROLES = ('investigate', 'reproduce', 'challenge', 'synthesize')
SECTIONS = ("section-a","section-b","section-c")
FIELDS = set('id kind problem parent title agent claim trace evidence limits next'.split())
SIDE = {'P6','P7','P11','P12'}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def graph_check(graph):
    index = {x["id"]: x for x in graph}
    if len(index) != len(graph):
        raise ValueError("Duplicate problem ID")
    def visit(key, stack=()):
        if key in stack or key not in index:
            raise ValueError(f"Unknown or cyclic dependency at {key}")
        direct = index[key]["inputs"]
        if not direct and key != "G0" and key not in SIDE:
            raise ValueError(f"No path from G0 to {key}")
        return {key}.union(*(visit(k, stack+(key,)) for k in direct))
    if visit("G6") | SIDE != set(index):
        raise ValueError("Unconnected problem on the proposed plant route")
    return index


def validate(notes, graph):
    index = graph_check(graph)
    by_id = {}
    for n in notes:
        if not isinstance(n, dict) or set(n) != FIELDS or not all(isinstance(v,str) for v in n.values()):
            raise ValueError("Use exactly the string fields " + ", ".join(sorted(FIELDS)))
        key = n['id']
        if not re.fullmatch('[a-z0-9][a-z0-9-]{1,63}',key) or key in by_id:
            raise ValueError(f"Duplicate or invalid record ID {key[:64]}")
        if n['kind'] not in KINDS or n['problem'] not in index:
            raise ValueError(f"Unknown kind or problem on {key}")
        for field in FIELDS - {'parent','id','kind','problem'}:
            short = field in {'title','agent'}
            if not (2 if short else 8) <= len(n[field].strip()) <= (160 if short else 30000 if field=='trace' else 3500):
                raise ValueError(f"Missing, short or overlong {field} in {key}")
        by_id[key] = n
    for key, n in by_id.items():
        parent = n['parent']
        if parent and (parent not in by_id or by_id[parent]['problem'] not in [n['problem'],*index[n['problem']]['inputs']]):
            raise ValueError(f"Parent of {key} must be in the same or an immediate input problem")
        seen = {key}
        while parent:
            if parent in seen or parent not in by_id:
                raise ValueError(f"Cyclic or absent parent for {key}")
            seen.add(parent)
            parent = by_id[parent]['parent']
    return by_id


def catalog():
    graph = read(HERE / 'bundle/graph.json')
    notes = []
    for path in sorted((HERE / 'records').glob('*.json')):
        if path.is_symlink() or path.stat().st_size > 250000:
            raise ValueError(f"Bad file {path.name}")
        record = read(path)
        if path.stem != record.get('id'):
            raise ValueError(f"Filename must match record ID in {path.name}")
        notes.append(record)
    validate(notes, graph)
    return graph, notes


def queue(graph, notes):
    """Prioritize unresolved objections. Following up in another field never closes a task."""
    priority = {'challenge': 0, 'question': 1, 'dead end': 3}
    parents = {(n['problem'],n['parent']) for n in notes}
    return {p['id']: [n['id'] for n in sorted(notes,key=lambda n: (priority.get(n['kind'],2), n['id']))
                      if n['problem']==p['id'] and (n['problem'],n['id']) not in parents]
            for p in graph}
