"""One replay-checked publication. Called from the project checkout, isolated from data."""
import argparse
import datetime
import importlib.metadata
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from lab.engine import decide,experiment,transfer,forecast,influence
from lab.engine.experiment import require

REGISTRATION="30d1f09fa9c8880d12e68d61ec0d98078534c577"


def read(f):
    return json.loads(f.read_text())


def strip_times(rows):
    return [{k:v for k,v in x.items() if k!='seconds'} for x in rows]


def compare_pressure(plan,first,repeat):
    report=experiment.assess(plan,first)
    second=experiment.assess(plan,repeat)
    require(report==second and strip_times(first)==strip_times(repeat),"Pressure replay disagreement")
    require(any(r["status"] in ("ok","qi-unavailable") for r in first),"No measurable equilibrium")
    return report


def check_policies(result):
    # Recount success independently of the optimizer and bootstrap code.
    source,pool=transfer.pools()
    for name in ('primary','critic'):
        test=result[name]
        expected=[r for r in pool if name=='primary' or r['who']!=result['omitted_author']]
        require(test["pool"]==[r["id"] for r in expected],"candidate pool changed")
        require(not ({r["who"] for r in source}&{r["who"] for r in expected}),"author leakage")
        axis=result['axis']
        sign=1 if axis=='gradient' else -1
        hits=[int(r["feasible"] and sign*r[axis]>=sign*result['threshold']) for r in expected]
        require(hits==test["truth"],"labels mismatch")
        require(len(test['traces'])==24,"lost replicate")
        for entry in test['traces']:
            require(set(entry)==set(transfer.POLICIES),"missing baseline")
            for ids in entry.values():
                require(len(ids)==len(set(ids))==16 and min(ids)>=0 and max(ids)<len(hits),"query budget")
                require(ids[:2]==entry['uniform'][:2],"unpaired initial sample")
        for policy in transfer.POLICIES:
            for n in (4,8,16):
                count=sum(hits[j] for tr in test["traces"] for j in tr[policy][:n])
                require(round(count/24,4)==test['scores'][policy]['hits'][str(n)],"score mismatch")


def summarize(result):
    primary=result['primary']
    stress=result['critic']
    return dict(axis=result["axis"],threshold=result["threshold"],decision=result['decision'],
                size=primary["size"],eligible=sum(primary["truth"]),removed=primary["size"]-stress["size"],
                cold=primary['differences']['cold'],stress=stress['differences']['cold'],
                outcomes={k:dict(hits=v['hits'],misses=v['misses'],authors=v['authors']) for k,v in primary['scores'].items()})


def run(ledger,run_id,code,dest):
    require(re.fullmatch(r"[0-9]{5,20}",run_id) and re.fullmatch(r"[0-9a-f]{40}",code),"invalid run")
    history=read(ledger/'index.json')
    require(not any(d["run"]==run_id for d in history),"Run already published")
    reviews=decide.read_reviews(ledger,history)
    selection=decide.plan(history,int(run_id),reviews)
    selection["influence_parent"]=influence.select(history,reviews)
    axis=selection["axis"]
    guess=forecast.predict(history,axis,transfer.draw(int(run_id),axis),transfer.BANDS[axis])
    selection["forecast"]=guess
    # Emit before transfer.run loads any held-back responses.
    print("Selected",selection,flush=True)
    env={pkg:importlib.metadata.version(pkg) for pkg in ('constellaration','vmecpp','numpy','booz-xform','scipy')}
    require(env['constellaration']=='0.2.6' and env['vmecpp']=='0.4.11',"unapproved solver version")
    start=time.monotonic()
    t=transfer.run(int(run_id),selection['axis'])
    check_policies(t)
    # Fresh interpreter, no learner state, same held-out task.
    output=subprocess.check_output([sys.executable,'-I',__file__,'--repeat',run_id,selection['axis']],timeout=60)
    require(json.loads(output)==t,"query-by-query replay disagreement")
    summary=summarize(t)
    score=forecast.evaluate(guess,summary)
    # Replay the forecasts from the last published records in a clean process.
    prediction=subprocess.check_output([sys.executable,'-I',__file__,'--predict',str(ledger),run_id,axis],timeout=60)
    require(json.loads(prediction)==guess,"prospective forecast mismatch")
    transfer_seconds=round(time.monotonic()-start,3)
    print("Transfer verified",summarize(t),flush=True)
    pressure=None
    evidence={}
    challenge=None
    parent=selection['influence_parent']
    if parent:
        review=influence.analyze(next(r for r in history if r["run"]==parent))
        counterpart=subprocess.check_output([sys.executable,'-I',__file__,'--exclude',str(ledger),parent],timeout=180)
        require(review==json.loads(counterpart),"all-author replay mismatch")
        challenge=review["summary"]
        evidence["author_exclusions"]=review["exclusions"]
        print("All-author challenge",challenge,flush=True)
    if selection['pressure']:
        p=selection['pressure']
        first=experiment.run(p)
        repeat=experiment.run(p)
        pressure=compare_pressure(p,first,repeat)
        evidence.update(observations=first,replay=repeat)
        print("Resolution review",pressure,flush=True)
    stamp=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
    info=dict(run=run_id,code=code,at=stamp,plan=selection,transfer=summary,pressure=pressure,forecast_score=score,influence=challenge,
              seconds=round(time.monotonic()-start,3),checked=True)
    full=dict(schema="ignition.cycle/1",registration=REGISTRATION,summary=info,
              versions=env,transfer=t,transfer_seconds=transfer_seconds,**evidence)
    dest.mkdir(exist_ok=True,parents=True)
    (dest/'report.json').write_text(json.dumps(full,allow_nan=False,separators=(',',':'))+'\n')


if __name__=="__main__":
    if len(sys.argv)==5 and sys.argv[1]=='--predict':
        ledger=Path(sys.argv[2])
        axis=sys.argv[4]
        print(json.dumps(forecast.predict(read(ledger/'index.json'),axis,transfer.draw(int(sys.argv[3]),axis),transfer.BANDS[axis]),allow_nan=False))
    elif len(sys.argv)==4 and sys.argv[1]=='--exclude':
        rows=read(Path(sys.argv[2])/'index.json')
        print(json.dumps(influence.analyze(next(d for d in rows if d["run"]==sys.argv[3])),allow_nan=False))
    elif len(sys.argv)==4 and sys.argv[1]=='--repeat':
        print(json.dumps(transfer.run(int(sys.argv[2]),sys.argv[3]),allow_nan=False))
    else:
        ap=argparse.ArgumentParser()
        ap.add_argument("ledger",type=Path)
        ap.add_argument("run_id")
        ap.add_argument("code")
        ap.add_argument("dest",type=Path)
        args=ap.parse_args()
        run(args.ledger,args.run_id,args.code,args.dest)
