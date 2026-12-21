"""Bounded solver trials and a resolution critic. No input is executable."""
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
import math
import json
import subprocess
import sys

HERE=Path(__file__).parent
FIRST=["hf-75bcbb76d892","hf-a109ffc52b37"]
SECOND=["hf-9436ecc7489f","hf-6725f4c5a98c"]


def trials(plan):
    return [dict(id=i,ns=ns,profile=k,beta=plan['beta'],refine=plan['refine'])
            for i,k,ns in product(plan['pair'],(1,2),(21,61))]


def evaluate(spec):
    limit=150
    try:
        job=subprocess.run([sys.executable,'-I',str(HERE/'pressure.py'),json.dumps(spec)],
                           capture_output=True,text=True,timeout=limit,check=False)
    except subprocess.TimeoutExpired:
        return dict(**spec,status='timeout',seconds=limit,attempts=[])
    if job.returncode:
        raise RuntimeError(job.stderr[-1500:])
    result=json.loads(job.stdout.rsplit("OBSERVATION ",1)[-1])
    print(spec["id"],spec["profile"],spec["ns"],result['status'],result['seconds'],flush=True)
    return result


def run(plan,workers=2):
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(evaluate,trials(plan)))


def require(condition,message):
    if not condition:
        raise ValueError(message)


def assess(plan,rows):
    require(len(rows)==8,"incomplete case list")
    missing,sign,drift,observed=[],[],[],[]
    worst={}
    for spec,row in zip(trials(plan),rows):
        require(all(row[k]==v for k,v in spec.items()),"input mismatch")
        if row["status"]!="ok":
            missing.append(f"{row['id']} / {row['profile']} / {row['ns']}: {row.get('reason',row['status'])}")
        if row["status"] in ("timeout","unresolved"):
            continue
        require(row["status"] in ("ok","qi-unavailable"),"unknown status")
        last=row['attempts'][-1]
        require(abs(last['beta']/spec['beta']-1)<=.005 and len(row['attempts'])<=4,'beta')
        require(len(row['surfaces'])==3,'incomplete surfaces')
        for k,r in enumerate(row['surfaces']):
            require(r['s']==.25*(k+1) and abs(r['qi_s']-(.225,.525,.825)[k])<1e-10,'flux locations')
            require(len(r['parts'])==4 and math.isclose(math.fsum(r['parts']),r['mercier'],
                    abs_tol=1e-8,rel_tol=1e-8),'Mercier sum')
            require((r['qi'] is None and row["status"]=="qi-unavailable") or
                    (row["status"]=="ok" and r["qi"] is not None and r["qi"]>=0 and math.isfinite(r["qi"])),"QI")
        if row["status"]=="ok":
            worst[row["id"],row["profile"],row["ns"]]=max(r['qi'] for r in row['surfaces'])
            observed.append(dict(id=row['id'],profile=row['profile'],ns=row['ns'],worst=worst[row["id"],row["profile"],row["ns"]]))
    for lo,hi in zip(rows[::2],rows[1::2]):
        for a,b in zip(lo.get('surfaces',[]),hi.get('surfaces',[])):
            sign.append((a['mercier']>0)!=(b['mercier']>0) or a['mercier']==0 or b['mercier']==0)
            if a['qi'] is not None and b['qi'] is not None:
                drift.append(abs(a['qi']-b['qi'])/max(b['qi'],1e-10))
    reasons=[]
    if missing:
        reasons.append("incomplete QI or solver data")
    if any(sign):
        reasons.append("Mercier sign changes or zero across grids")
    if max(drift,default=0)>.10:
        reasons.append("QI grid drift above 10%")
    leads=[]
    if len(worst)==8:
        for k in (1,2):
            coarse=[worst[i,k,21] for i in plan["pair"]]
            fine=[worst[i,k,61] for i in plan["pair"]]
            change=sum(abs(a-b) for a,b in zip(coarse,fine))
            if abs(fine[0]-fine[1])<=2*change+1e-10 or (coarse[0]-coarse[1])*(fine[0]-fine[1])<=0:
                reasons.append(f"profile {k} ordering below resolution")
            leads.append(plan["pair"][int(fine[0]>fine[1])])
    state="unresolved" if reasons else "reversal" if len(set(leads))==2 else "no resolved reversal"
    return dict(decision=state,reasons=reasons,missing=missing,available=len(worst),
                sampled_sign_changes=sum(sign),max_drift=max(drift,default=None),worst=observed,
                leader_by_profile=leads if not reasons else [])

