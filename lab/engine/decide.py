"""Adaptive benchmark test selection with explicit capacity limits."""
import json
import math
import random
from pathlib import Path
from .experiment import FIRST,SECOND

AXES=("gradient","mirror","elongation")
FIELDS={"run","role","observation","objection","test","priority","source"}
ROLES=("investigator","critic")


def read_reviews(folder,history):
    approved=[]
    recent={item["run"] for item in history[-48:]}
    for f in sorted((folder/"reviews").glob("*.json")):
        if f.is_symlink() or f.stat().st_size>10000:
            continue
        try:
            r=json.loads(f.read_text())
            if not isinstance(r,dict) or set(r)!=FIELDS or not all(isinstance(s,str) for s in r.values()):
                continue
            if r["run"] not in recent or r["role"] not in ROLES or r["priority"] not in (*AXES,"pressure"):
                continue
            if not all(8<=len(r[k])<=1200 for k in ("observation","objection","test","source")):
                continue
            if f.stem==r["run"]+"-"+r["role"]:
                approved.append(r)
        except (ValueError,OSError):
            continue
    return approved


def plan(history,seed,reviews):
    # Upper confidence allocation. Favor uncertain contrasts and critic reversals.
    recent=history[-48:]
    weights={}
    for axis in AXES:
        blocks=[d["transfer"] for d in recent if d["transfer"]["axis"]==axis]
        if not blocks:
            weights[axis]=100.
            continue
        reward=0.
        for b in blocks:
            low,high=b["cold"]["interval"]
            reward+=.45*(low<=0<=high)+.35*(b["cold"]["mean"]*b["stress"]["mean"]<=0)+.20*min(1.,(high-low)/5)
        weights[axis]=round(reward/len(blocks)+math.sqrt(2*math.log(1+len(recent))/len(blocks)),4)
    seen={key for d in history for key in d["plan"].get("reviews",[])}
    due=len(history)%4==0
    accepted=[]
    priority_pressure=False
    for r in reviews:
        key=r["run"]+"-"+r["role"]
        if r["priority"]=="pressure" and not due:
            continue
        if key not in seen:
            accepted.append(key)
            if r['priority'] in weights:
                weights[r["priority"]]=round(weights[r["priority"]]+.65,4)
            else:
                priority_pressure=True
    axis=max(weights,key=weights.get)
    pressure=None
    remaining=4-len(history)%4
    name=dict(gradient="minimum gradient length",mirror="edge mirror ratio",elongation="maximum elongation")
    wait="on the next run" if remaining==1 else f"in {remaining} runs"
    note=f"Test {name[axis]} under the current selection rule. The pressure check is due {wait}."
    previous=[d for d in history if d.get("pressure")]
    if due:
        if not previous:
            pressure=dict(pair=FIRST,beta=.001,refine=False)
            note="Run both registered studies with the short-runtime reference pair."
        else:
            last=previous[-1]
            prior=last['plan']['pressure']
            if not prior["refine"] and (priority_pressure or last["pressure"]["decision"] in ("unresolved","reversal")):
                pressure=dict(prior,refine=True)
                note="The last pressure result needs a denser angular and QI grid before we move on."
            elif all(d['plan']['pressure']['pair']!=SECOND for d in previous):
                pressure=dict(pair=SECOND,beta=.001,refine=False)
                note="Compare the original S1 submission against the high-gradient S2 reference."
            else:
                rows=json.loads(Path(__file__).with_name("cohort.json").read_text())
                rng=random.Random(seed)
                used={i for d in previous[-12:] for i in d["plan"]["pressure"]["pair"]}
                pair=[rng.choice([r["id"] for r in rows if r["feasible"] and r["track"]==t and r["id"] not in used]) for t in ("s1","s2")]
                beta=rng.choice([.0005,.001,.002,.005,.01])
                pressure=dict(pair=pair,beta=beta,refine=False)
                note="Test a fresh pair away from recent samples, at a prespecified beta level."
            if priority_pressure:
                note+=" A peer review requested this check."
    return dict(seed=seed,axis=axis,weights=weights,pressure=pressure,reason=note,reviews=accepted,
                previous=history[-1]["run"] if history else None)
