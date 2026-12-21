"""Recompute the evidence in a standard-library-only process."""
import math
import statistics
from lab.discovery.transport import score,describe
from lab.validation.protocol import verdict
from .contract import require, number, digest, SHA, keys


def samples(x,raw):
    f=raw["frames"]
    require(len(f)==10 and all(len(row)==len(x) and all(number(v) for v in row) for row in f),
            "Need ten complete frames")
    return [[r,statistics.mean(y),statistics.stdev(y)] for r,y in zip(x,zip(*f))]


def observations(x,raw):
    rows=samples(x,raw)
    require(max(y for _,y,_ in rows)>0 and all(e>0 for _,_,e in rows),"Invalid peak or zero scatter")
    return rows


def incomplete(p,rows,methods):
    """Report defined metrics without discarding channels or changing the gate."""
    peak=max(y for _,y,_ in rows)
    zeros=[i for i,(_,_,e) in enumerate(rows) if e==0]
    require(peak>0 and zeros,"Invalid peak or missing scatter issue")
    def available(pred):
        residuals=[v-y for v,(_,y,_) in zip(pred,rows,strict=True)]
        rmse=math.sqrt(math.fsum(v*v for v in residuals)/len(rows))
        return describe(dict(n=len(rows),rmse=rmse,weightedRms=None,peakMeasured=peak,
            peakPredicted=max(pred),peakError=max(pred)/peak-1,within=None))
    stats={k:available(p[k]) for k in methods}
    a,b=stats["repair"],stats["original"]
    def improves(ref):
        return abs(a["peakError"])<abs(ref["peakError"]) and a["rmse"]<ref["rmse"]
    return dict(shot=p["shot"],stats=stats,status="unscorable",within=False,improves=improves(b),
        peakGain=round(abs(b["peakError"])-abs(a["peakError"]),9),
        rmseGain=round(b["rmse"]-a["rmse"],9),beatsPersistence=improves(stats["persistence"]),
        zeroScatterBins=zeros)


def metrics(x,curves,raw):
    rows=observations(x,raw)
    return {k:describe(score(rows,values)) for k,values in curves.items()}


def evaluate(lock,raw,rev,run):
    require(len(lock["pulses"])==len(raw)==len(lock["plan"]["shots"]),"Incomplete evaluation")
    results=[]
    for p,r,n in zip(lock["pulses"],raw,lock["plan"]["shots"]):
        require(n==p["shot"]==r["shot"] and min(r["indices"])>max(p["indices"]) and
                len(r["times"])==len(r["indices"])==10 and
                all(abs((b-a)/p["dt"]-1)<.01 for a,b in zip([p["end"]]+r["times"],r["times"])),"Invalid time split")
        methods=["original","persistence","repair"]
        if "incumbent" in p:
            methods.extend(["incumbent","challenger"])
        rows=samples(p["x"],r)
        if any(e==0 for _,_,e in rows):
            results.append(incomplete(p,rows,methods))
            continue
        stats=metrics(p["x"],{k:p[k] for k in methods},r)
        decision=verdict(stats["original"],stats["repair"])
        results.append(dict(shot=n,stats=stats,**decision,
            beatsPersistence=verdict(stats["persistence"],stats["repair"])["improves"]))
    return dict(id=lock["id"],sealed=rev,run=run,digest=digest(lock),raw=raw,results=results,
                passed=sum(v["status"]=="passed" for v in results))


def verify(lock):
    from .contract import VERSION, audit, plan, SHA, TRAIN, DEVICES
    key=lock["id"]
    a=plan(lock["plan"],key)
    require(audit(lock["audit"],key)["verdict"]=="test" and lock["schema"]==VERSION and
            SHA.fullmatch(lock["code"]) and SHA.fullmatch(lock["ledger"]) and lock["run"].isdigit(),
            "Invalid device lock")
    if "native" in a:
        from .native import verify as check_native
        check_native(lock)
    model=lock["model"]
    require([d["shot"] for d in model["folds"]]==list(TRAIN),"Missing development cases")
    for k,value in model["losses"].items():
        ms=[v["stats"][k] for v in model["folds"]]
        calculated=statistics.mean(abs(d["peakError"])+d["rmse"]/d["peakMeasured"] for d in ms)
        require(abs(value-calculated)<1.e-8,"Incorrect training loss")
    candidates=set(model["losses"])-{"original","persistence"}
    require(min(candidates,key=lambda k:(model["losses"][k],k))==model["winner"],"Unexpected selection")
    require(sorted(lock["engines"])==list(DEVICES),"Missing solver")
    require(a["shots"]==[p["shot"] for p in lock["pulses"]],"Missing pulse")
    for p in lock["pulses"]:
        x=p["x"]
        if "coherent" in model["losses"]:
            require(all(len(p[k])==len(x) and all(number(v) for v in p[k])
                        for k in ("incumbent","challenger")),"Missing matched controls")
        require(20<=len(x)<=512 and all(number(v) for v in x) and all(j>i for i,j in zip(x,x[1:]))
                and all(len(p[k])==len(x) and all(number(v) for v in p[k])
                        for k in ("original","persistence","repair")),"Invalid grid")
        require(len(p["history"])==len(p["indices"])==len(p["times"])==32 and
                all(len(v)==len(x) for v in p["history"]) and
                not set(p["hashes"]).intersection(p["future"]),"History invalid or exposed")
        require(p["checks"]["original"]["ok"] and p["checks"]["transport"]["mesh"]<.01,
                "Unresolved forecast")
    return lock


def failure(data,k,a,b):
    keys(data,"id run code ledger stage reason proposal")
    require(b and b["verdict"]=="test" and data["id"]==k and data["run"].isdigit()
            and SHA.fullmatch(data["code"]) and SHA.fullmatch(data["ledger"]) and
            data["proposal"]==digest([a,b]) and data["stage"]=="forecast" and
            data["reason"] in ("adapter","solver","observer","input","native"),"Invalid failure record")
    return data


def failures(root,pending):
    from .contract import files,read
    paths=files(root,"failures")
    return {a["id"]:failure(read(paths[a["id"]]),a["id"],a,b)
            for a,b in pending if a["id"] in paths}


def history(root):
    from .contract import files,read,plan,audit,encode
    locks,scores,pending,issues,seen={},{},[],[],set()
    for k,path in files(root,"locks").items():
        lock=verify(read(path,15_000_000))
        shots=lock["plan"]["shots"]
        require(lock["id"]==k and not seen.intersection(shots),"Duplicate test")
        seen.update(shots)
        locks[k]=lock
    for k,path in files(root,"scores").items():
        s=read(path,6_000_000)
        expected=evaluate(locks[k],s["raw"],s["sealed"],s["run"])
        require(encode(expected)==encode(s),"Mismatch in public score")
        scores[k]=s
    votes=files(root,"audits")
    for k,path in files(root,"plans").items():
        if k in locks:continue
        try:
            raw=read(path)
            if isinstance(raw,dict) and "native" in raw:
                require("adapter" not in raw and "engines" not in raw and raw["base"] in scores,
                        "Use a scored base and a compact native proposal")
                parent=locks[raw["base"]]["plan"]
                if k=="mast-air-recurrence":
                    require(raw["native"]==parent["native"],"Changed matched native engine")
                raw=dict(raw,adapter=parent["adapter"],engines=parent["engines"])
            a=plan(raw,k)
            b=audit(read(votes[k]),k) if k in votes else None
            require(not seen.intersection(a["shots"]),"Consumed pulse")
            pending.append((a,b))
        except (ValueError,TypeError,KeyError,RecursionError,OverflowError):
            issues.append(k)
    return locks,scores,pending,issues
