"""Fit trial models on exposed measurements and issue predictions before acquiring test data."""
import numpy as np
from lab.discovery import transport, runner
from . import physics as phys
from .protocol import (HISTORY, MODEL, RULE, KEYS, audit, recipe, check_lock, check_law, require, eligible)


def training(locks,scores):
    observed=transport.measurements()["fields"]
    pairs=[("tcv-x21",observed["forward"]["rows"],observed["reversed"]["rows"]),
           (HISTORY["pair"]["id"],HISTORY["train"]["rows"],HISTORY["test"]["rows"])]
    for key in sorted(scores,key=lambda k:int(scores[k]["run"]))[-6:]:
        pairs.append((key,locks[key]["input"]["rows"],scores[key]["test"]["rows"]))
    return pairs


def calibrate(data):
    examples=[]
    for name,forward,other in data:
        p=phys.launch(forward)
        q=phys.launch(other)
        features=(q[0]/p[0], q[0]*q[3]/(p[0]*p[3]), q[2]-p[2], q[1]/p[1])
        examples.append((name,p,forward,other,features))
    averages=np.mean([v[-1] for v in examples],axis=0).round(6).tolist()
    return examples,dict(zip(("meanWidth","meanPower","meanDrift","meanSpread"),averages))


def custom(code,params,averages):
    x=dict(zip(("width","spread","center","peak","halo","floor"),params))
    inputs=[dict(x,**averages,term=i) for i in range(len(KEYS))]
    a,b=(runner.execute(code,inputs) for _ in range(2))
    require(a==b and len(a)==6 and all("v" in r for r in a),"Constitutive law failed replay")
    return check_law([r["v"] for r in a])


def models(recipe,params,averages):
    w,p,v,s=averages.values()
    candidates={"agent":custom(recipe["code"],params,averages)}
    # The extent to which the learned reversal transfers is a tested assumption.
    for name,strength,parallel,loss in (("conduction",0.,.04,0.),("partial",.5,.06,.03),
                                        ("directional",1.,.04,.02),("dissipative",1.,.14,.12)):
        def bound(z,lo,hi):
            return min(hi,max(lo,z))
        candidates[name]=check_law([bound(1+strength*(w-1),.35,1.6),bound(1+strength*(p-1),.55,1.65),
                      bound(strength*v,-3,3),bound(1+strength*(s-1),.75,1.6),parallel,loss])
    return candidates


def metric(rows,v):
    return transport.describe(transport.score(rows,v.tolist()))


def prepare(a,b,pair,inp,locks,scores,run,code,ledger):
    key=a["id"]
    recipe(a,key)
    require(audit(b,key)["verdict"]=="test" and eligible(pair,locks),"Pair unavailable")
    examples,means=calibrate(training(locks,scores))
    trials={}
    old=[]
    for name,p,forward,other,_ in examples:
        xs=np.array(other)[:,0]
        old.append(dict(pair=name,**metric(other,phys.previous(forward,xs)[0])))
        for label,law in models(a,p,means).items():
            pred,_=phys.forecast(p,law,2,xs)
            trials.setdefault(label,[]).append(dict(pair=name,**metric(other,pred)))
    def loss(stats):
        return round(float(np.mean([abs(m["peakError"])+m["rmse"]/m["peakMeasured"] for m in stats])),9)
    rankings=sorted([dict(name=k,loss=loss(ms),development=ms) for k,ms in trials.items()],
                    key=lambda r:(r["loss"],r["name"]))
    winner=rankings[0]["name"]
    # No test input has been requested. The predictor receives the paired forward side only.
    params=phys.launch(inp["rows"])
    law=models(a,params,means)[winner]
    before,fit=phys.previous(inp["rows"])
    coarse,c1=phys.forecast(params,law,2)
    after,c2=phys.forecast(params,law,4)
    checks=dict(mesh=float(max(abs(coarse-after))/max(after)),coarseCells=c1["cells"],cells=c2["cells"],
                balance=max(c1["balance"],c2["balance"]),residual=max(c1["residual"],c2["residual"]))
    return check_lock(dict(schema=MODEL,id=key,recipe=a,audit=b,run=run,code=code,ledger=ledger,
           pair=pair,input=inp,rule=RULE,means=means,trials=rankings,old=old,oldLoss=loss(old),winner=winner,
           law=law,launch=params,fit=fit,grid=dict(start=-60,step=.1,count=1401),
           before=before.round(9).tolist(),after=after.round(9).tolist(),checks=checks))
