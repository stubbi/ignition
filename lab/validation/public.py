"""Publish measured rows, predictions and provenance, with no numerical runtime on Pages."""
from lab.discovery.contract import read, directory, reference, require
from . import protocol as p


def export(api,ledger,revision):
    root=directory(ledger,"validation") if ledger else None
    catalog=dict(pairs={},issues=[])
    locks,scores,pending,issues={},{},[],[]
    if root and (root/"catalog.json").is_file():
        catalog=read(root/"catalog.json",500000)
        locks,scores=p.history(root)
        pending,issues=p.queue(root,catalog,locks,scores)
    folder=api/"validation"
    folder.mkdir(exist_ok=True)
    returns=[]
    for key,path in (p.files(root,"returns").items() if root else ()):
        d=read(path)
        returns.append(dict(id=key,reason=p.string(d,"reason",8,144)))
    records=[]
    learning=p.developments(root) if root else {}
    for key,trial in learning.items():
        (folder/(key+".json")).write_text(p.encode(trial))
    experiments=[dict(id=k,parent=d["parent"],title=d["recipe"]["title"],winner=d["winner"],
                      run=d["run"],losses=d["losses"]) for k,d in learning.items()]
    for key in sorted(locks,key=lambda k:int(locks[k]["run"]),reverse=True):
        lock=locks[key]
        s=scores.get(key)
        reference(lock["pair"])
        require(lock["pair"]["license"]=="https://creativecommons.org/licenses/by/4.0/","Invalid attribution")
        detail=dict(lock=lock,score=s,revision=revision,development=[d for d in learning.values() if d["parent"]==key])
        (folder/(key+".json")).write_text(p.encode(detail))
        records.append(dict(id=key,pair=lock["pair"]["id"],parent=lock["recipe"]["parent"],
                            title=lock["recipe"]["title"],status=s["status"] if s else "sealed",
                            before=s and s["before"],after=s and s["after"],run=lock["run"]))
    datasets=[]
    for key,pair in catalog["pairs"].items():
        reference(pair)
        state="development" if key==p.TRAINING else "available" if p.eligible(pair,locks) else "reserved"
        for k,v in locks.items():
            if v["pair"]["id"]==key:
                state="scored" if k in scores else "sealed"
        datasets.append(dict(id=key,state=state,source=pair["source"],credit=pair["credit"],
                             revision=pair["revision"],format=pair["format"]))
    result=dict(schema="ignition.validation/1",revision=revision,rule=p.RULE,records=records,
                datasets=datasets,development=experiments,returns=returns,issues=issues+catalog["issues"],
                queue=[dict(recipe=a,audit=b) for a,b in pending],
                protocol="https://github.com/stubbi/ignition/blob/main/lab/validation/PROTOCOL.md")
    (api/"validation.json").write_text(p.encode(result))
    return result
