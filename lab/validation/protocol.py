"""Public verification of the committed grid, diagnostic scores and experiment lineage."""
import hashlib
import json
import math
import re
from pathlib import Path
from lab.discovery import transport
from lab.discovery.contract import require, string, reference, number, read, files, ID, SHA

ROOT = Path(__file__).parent
MODEL = "field-balance/1"
PREVIOUS = "tcv-field-transfer"
HISTORY = read(ROOT/"development.json",250000)
TRAINING = "tcvx23-lowdens"
DEVELOP = "development-only"
RULE = "Lower absolute peak error and RMSE. Also require peak error ≤20% and scaled RMS ≤2 to pass."
KEYS = ["width","power","drift","spread","parallel","loss"]
BOUNDS = [(.35,1.6),(.55,1.65),(-3,3),(.75,1.6),(.015,.3),(0,.6)]


def encode(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(",",":"),allow_nan=False)+"\n"


def digest(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def recipe(d,key):
    require(isinstance(d,dict) and set(d)-{"fieldCode"}==set("id parent pair title mechanism limits code".split())
            and key==d["id"] and all(ID.fullmatch(d[k]) for k in ("id","parent","pair")),"Invalid repair fields")
    string(d,"title",8,100)
    for k in ("mechanism","limits"):
        string(d,k,30,1300)
    string(d,"code",10,4000)
    if "fieldCode" in d:
        string(d,"fieldCode",10,4000)
    require(d["pair"]!=TRAINING and d["parent"]!=key,"Invalid test or parent")
    return d


def audit(d,key):
    require(isinstance(d,dict) and set(d)==set("id verdict objection next source".split())
            and key==d["id"] and d["verdict"] in ("test","return"),"Invalid audit fields")
    for k in ("objection","next"):
        string(d,k,20,1300)
    reference(d)
    return d


def check_law(values):
    require(len(values)==len(BOUNDS) and all(number(v) and lo<=v<=hi
            for v,(lo,hi) in zip(values,BOUNDS)),"Invalid transport coefficients")
    return dict(zip(KEYS,values))


def sample(curve,x):
    require(-60<=x<=80,"Outside forecast grid")
    z=(x+60)*10
    i=min(1399,math.floor(z))
    return curve[i]+(z-i)*(curve[i+1]-curve[i])


def check_lock(lock):
    k=lock["id"]
    recipe(lock["recipe"],k)
    require(audit(lock["audit"],k)["verdict"]=="test","Unreviewed repair")
    require(lock["schema"]==MODEL and lock["pair"]["id"]==lock["recipe"]["pair"]
            and lock["rule"]==RULE and SHA.fullmatch(lock["code"]) and SHA.fullmatch(lock["ledger"])
            and re.fullmatch(r"[0-9]{5,20}",lock["run"]),"Missing lock pins")
    check_law([lock["law"][k] for k in KEYS])
    if "field" in lock["law"]:
        table=lock["law"]["field"]
        require(lock["winner"]=="agent" and "fieldCode" in lock["recipe"] and len(table)==45 and
                all(len(r)==4 and all(number(x) for x in r) for r in table),"Invalid spatial law")
    require(lock["winner"]==min(lock["trials"], key=lambda t:(t["loss"],t["name"]))["name"],"Selection mismatch")
    for name in ("before","after"):
        curve=lock[name]
        require(len(curve)==1401 and all(number(x) and 0<=x<1e5 for x in curve),"Bad forecast")
    chk=lock["checks"]
    require(0<=chk["mesh"]<.01 and 0<=chk["balance"]<1e-8 and 0<=chk["residual"]<1e-8,
            "Numerics outside limits")
    return lock


def verdict(b,a):
    better_peak=abs(a["peakError"])<abs(b["peakError"])
    better_profile=a["rmse"]<b["rmse"]
    improves=better_peak and better_profile
    within=abs(a["peakError"])<=.20 and a["weightedRms"]<=2
    state=("passed" if within else "improved") if improves else (
        "mixed" if better_peak or better_profile else "no gain")
    return dict(status=state,improves=improves,within=within,
                peakGain=round(abs(b["peakError"])-abs(a["peakError"]),9),
                rmseGain=round(b["rmse"]-a["rmse"],9))


def compare(lock,test,commit,run):
    check_lock(lock)
    require(SHA.fullmatch(commit) and re.fullmatch("[0-9]{5,20}",run),"Bad publication pin")
    rows=test["rows"]
    require(20<=len(rows)<=2000 and all(len(r)==3 and all(number(v) for v in r)
            and r[2]>0 and r[1]>=0 for r in rows) and max(y for _,y,_ in rows)>0 and
            all(a[0]<b[0] for a,b in zip(rows,rows[1:])),"Invalid measurement table")
    require(test["sha256"]!=lock["input"]["sha256"] and test["rows"]!=lock["input"]["rows"],
            "Test duplicates a calibration profile")
    metrics={}
    for name in ("before","after"):
        metrics[name]=transport.describe(transport.score(rows,[sample(lock[name],x) for x,_,_ in rows]))
    return dict(id=lock["id"],lock=commit,lockDigest=digest(lock),run=run,test=test,
                **metrics,**verdict(metrics["before"],metrics["after"]))


def history(base):
    locks={}
    scores={}
    for key,p in files(base,"locks").items():
        lock=check_lock(read(p,600000))
        require(lock["id"]==key,"Incorrect lock filename")
        locks[key]=lock
    for key,p in files(base,"scores").items():
        report=read(p,600000)
        independent(report["test"],locks,scores)
        expected=compare(locks[key],report["test"],report["lock"],report["run"])
        require(encode(report)==encode(expected),"Stored score differs from frozen predictions")
        scores[key]=report
    return locks,scores


def eligible(entry,locks):
    seen={HISTORY["pair"][s]["blob"] for s in ("train","test")}
    seen.update(d["pair"][s]["blob"] for d in locks.values() for s in ("train","test"))
    return (entry["id"]!=TRAINING and entry["test"]["blob"] not in seen and
            entry["test"]["blob"]!=entry["train"]["blob"] and
            all(v["pair"]["id"]!=entry["id"] for v in locks.values()))


def queue(base,catalog,locks,scores):
    pending=[]
    issues=[]
    votes=files(base,"audits")
    existing=developments(base)
    returned=files(base,"returns")
    used={d["parent"] for d in existing.values()}
    for key,path in files(base,"recipes").items():
        if key in locks or key in existing or key in returned:
            continue
        try:
            a=recipe(read(path),key)
            b=audit(read(votes[key]),key) if key in votes else None
            require(a["parent"]==PREVIOUS or a["parent"] in scores,"Unknown predecessor")
            if a["pair"]==DEVELOP:
                require(a["parent"] not in used and a["parent"] in scores and
                        scores[a["parent"]]["status"]!="passed","No eligible failure")
                pending.append((a,b))
                continue
            pair=catalog["pairs"].get(a["pair"])
            require(pair and eligible(pair,locks),"Unknown or already consumed test")
            pending.append((a,b))
        except (ValueError,TypeError,KeyError,RecursionError,OverflowError):
            issues.append(key)
    return pending,issues


def independent(test,locks,scores):
    known=[HISTORY["train"],HISTORY["test"],*(v["input"] for v in locks.values()),
           *(v["test"] for v in scores.values()), *transport.measurements()["fields"].values()]
    require(all(v.get("sha256")!=test["sha256"] and v["rows"]!=test["rows"] for v in known),
            "Reused development measurements")


def check_development(item):
    key=item["id"]
    a=recipe(item["recipe"],key)
    require(item["schema"]=="ignition.development/1" and a["pair"]==DEVELOP and
            audit(item["audit"],key)["verdict"]=="test" and a["parent"]==item["parent"] and
            SHA.fullmatch(item["code"]) and SHA.fullmatch(item["ledger"]) and
            re.fullmatch(r"[0-9]{5,20}",item["run"]),"Invalid development record")
    folds=item["folds"]
    names={f["pair"] for f in folds}
    require(3<=len(folds)<=9 and len(names)==len(folds) and item["parent"] in names,
            "Missing diagnostic profile")
    labels={"agent","conduction","directional","partial","dissipative","original"}
    require(set(item["losses"])==labels,"Missing model")
    for f in folds:
        require(names-{f["pair"]}==set(f["fit"]) and set(f["methods"])==labels,
                "Excluded profile leaked into calibration")
    for label in labels:
        loss=[]
        for f in folds:
            d=f["methods"][label]
            require(all(number(d[k]) for k in ("peakError","rmse","peakMeasured","weightedRms")) and
                    d["peakMeasured"]>0 and d["rmse"]>=0,"Nonphysical metrics")
            if label!="original":
                checks=d["checks"]
                require(0<=checks["mesh"]<.01 and 0<=checks["balance"]<1e-8 and
                        0<=checks["residual"]<1e-8,"Unresolved development result")
            loss.append(abs(d["peakError"])+d["rmse"]/d["peakMeasured"])
        require(abs(item["losses"][label]-math.fsum(loss)/len(loss))<1e-8,"Incorrect diagnostic loss")
    require(min(item["losses"],key=lambda k:(item["losses"][k],k))==item["winner"],"Invalid ranking")
    return item


def developments(base):
    results={}
    for key,path in files(base,"development").items():
        doc=check_development(read(path,200000))
        require(doc["id"]==key,"Incorrect diagnostic name")
        results[key]=doc
    return results
