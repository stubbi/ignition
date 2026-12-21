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


def custom(code,params,averages,field=None):
    x=dict(zip(("width","spread","center","peak","halo","floor"),params))
    inputs=[dict(x,**averages,term=i) for i in range(len(KEYS))]
    a,b=(runner.execute(code,inputs,isolated=True) for _ in range(2))
    require(a==b and len(a)==6 and all("v" in r for r in a),"Constitutive law failed replay")
    law=check_law([r["v"] for r in a])
    if field:
        from .fields import construct
        law["field"]=construct(field,dict(x,**averages),law)
    return law


def models(recipe,params,averages):
    w,p,v,s=averages.values()
    candidates={"agent":custom(recipe["code"],params,averages,recipe.get("fieldCode"))}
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


def diagnose(lock,score):
    """Residuals at scored locations, separate from the locked validation decision."""
    from .protocol import sample
    x,y,e=np.array(score["test"]["rows"]).T
    def profile(k):
        q=np.array([sample(lock[k],r) for r in x])
        # Line integral in the diagnostic coordinate. No area mapping to a plate.
        def integral(a):
            return float(np.sum((a[1:]+a[:-1])*np.diff(x)/2))
        return dict(peakOffsetMm=float(x[np.argmax(q)]-x[np.argmax(y)]),
                    bias=float(np.mean(q-y)),integralRatio=integral(q)/integral(y),
                    meanAbsolute=float(np.mean(np.abs(q-y))))
    return {k:profile(k) for k in ("before","after")}


def develop(a,b,locks,scores,run,code,ledger):
    from .protocol import check_development,DEVELOP
    key=a["id"]
    recipe(a,key)
    require(audit(b,key)["verdict"]=="test" and a["pair"]==DEVELOP,"Unreviewed development model")
    parent=a["parent"]
    require(parent in scores and scores[parent]["status"]!="passed","Missing prior failure")
    data=training(locks,scores)
    if parent not in {d[0] for d in data}:
        data.append((parent,locks[parent]["input"]["rows"],scores[parent]["test"]["rows"]))
    examples,means=calibrate(data)
    scores_by_name={}
    folds=[]
    for index,(name,p,forward,other,_) in enumerate(examples):
        # Exclude this entire pair before estimating any direction-dependent ratio.
        rest=[d for j,d in enumerate(examples) if index!=j]
        mu=dict(zip(means,np.mean([d[-1] for d in rest],axis=0).round(6).tolist()))
        xs=np.array(other)[:,0]
        baseline=metric(other,phys.previous(forward,xs)[0])
        methods={"original":baseline}
        for label,law in models(a,p,mu).items():
            coarse,_=phys.forecast(p,law,2)
            fine,checks=phys.forecast(p,law,4)
            mesh=float(np.max(abs(fine-coarse))/np.max(fine))
            require(mesh<.01,"Unresolved spatial model")
            m=metric(other,np.interp(xs,phys.GRID,fine))
            methods[label]=dict(**m,checks=dict(**checks,mesh=mesh))
        for label,m in methods.items():
            scores_by_name.setdefault(label,[]).append(abs(m["peakError"])+m["rmse"]/m["peakMeasured"])
        folds.append(dict(pair=name,fit=[d[0] for d in rest],means=mu,methods=methods))
    losses={label:round(float(np.mean(values)),9) for label,values in scores_by_name.items()}
    return check_development(dict(id=key,recipe=a,audit=b,run=run,code=code,ledger=ledger,
        schema="ignition.development/1",parent=parent,diagnosis=diagnose(locks[parent],scores[parent]),
        folds=folds,refit=means,losses=losses,winner=min(losses,key=lambda k:(losses[k],k))))
