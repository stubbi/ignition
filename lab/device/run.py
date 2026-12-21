"""Private execution of native solvers, followed by two independent Git publications."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from lab.discovery.contract import directory, files, read, require
from lab.validation.run import write
from lab.device.contract import TRAIN, VERSION, CREDIT, LICENCE, encode
from lab.device import record


def state(root):
    locks,scores,pending,_=record.history(root)
    open_keys=locks.keys()-scores.keys()
    if open_keys:
        key,=open_keys
        return "score",locks[key]
    failed=record.failures(root,pending)
    for a,b in pending:
        if b and b["verdict"]=="test" and a["id"] not in failed:
            return "forecast",(a,b)
    return "idle",None


def development(n,adapter,cache):
    from lab.device import mast,forecast
    from lab.device.contract import require
    require(n in TRAIN,"No test acquisition in development")
    a=mast.read_block(n,adapter,cache,0)
    _,t,_,dt=forecast.history(a)
    b=mast.read_block(n,adapter,cache,1,dict(a,end=t[-1],dt=dt))
    return a,b


def train(root,out,run,code,revision,cache,deck):
    from lab.device import engines,mast,forecast
    mode,job=state(root)
    require(mode=="forecast","No approved experiment")
    a,b=job
    adapter=a["adapter"]
    print("Running checked device bindings",flush=True)
    native=engines.run(a["engines"],deck)
    extra={}
    if "native" in a:
        from lab.device import native as plugin
        m=a["native"]
        parts=plugin.source(m)
        print("Fetched pinned numerical sources",flush=True)
    print("Reading development blocks",flush=True)
    with ThreadPoolExecutor(6) as pool:
        exposed=dict(zip(TRAIN,pool.map(lambda n:development(n,adapter,cache),TRAIN)))
        if "native" in a:
            training=plugin.batch(m,parts,[v[0] for v in exposed.values()])
            print("Passed native development checks",training["maxError"],flush=True)
        model=forecast.select(exposed,a["observer"])
        print("Development selection",model["winner"],model["losses"],flush=True)
        for row,(first,second) in zip(model["folds"],exposed.values()):
            row["source"]=dict(metadata=first["metadata"],hashes=first["hashes"]|second["hashes"])
        blocks=list(pool.map(lambda n:mast.read_block(n,adapter,cache,0),a["shots"]))
        if "native" in a:
            prediction=plugin.batch(m,parts,blocks)
            if a["id"]=="mast-air-recurrence":
                for block in blocks:block["matchedThermal"]=True
            extra["plugin"]=plugin.provenance(m,parts,training,prediction)
        pulses=[forecast.lock_one(block,a["observer"],model) for block in blocks]
    lock=record.verify(dict(id=a["id"],plan=a,audit=b,run=run,code=code,ledger=revision,
                    schema=VERSION,model=model,engines=native,pulses=pulses,credit=CREDIT,license=LICENCE,**extra))
    write(out/"locks",a["id"],lock)
    print("Predictions",len(pulses),"No measurements from the test blocks acquired.")


def attempt(root,out,run,code,rev,cache,deck):
    mode,job=state(root)
    require(mode=="forecast","Missing reviewed experiment")
    a,b=job
    try:
        train(root,out,run,code,rev,cache,deck)
    except (ValueError,TypeError,KeyError,OverflowError,IndexError,ZeroDivisionError) as exc:
        # Only record data/program/solver rejections before a forecast is sealed.
        # Service interruptions and job errors propagate and may retry. The full
        # traceback stays in the hosted record, never in the published data.
        import traceback
        trace=traceback.extract_tb(exc.__traceback__)
        frames={Path(v.filename).stem for v in trace}
        reason=("native" if "native" in frames else "solver" if "engines" in frames else "adapter" if "mast" in frames else
                "observer" if "forecast" in frames else "input")
        traceback.print_exc()
        doc=dict(id=a["id"],stage="forecast",reason=reason,run=run,code=code,ledger=rev,
                 proposal=record.digest([a,b]))
        write(out/"failures",a["id"],doc)
        print("Rejected before sealing",a["id"],reason,flush=True)


def score(root,out,run,code,revision,cache):
    from lab.device import mast,forecast
    mode,lock=state(root)
    require(mode=="score","No sealed comparison")
    key=lock["id"]
    # Fresh checkout on the independent job. Refuse any working-tree-only prediction.
    def git(*args):
        return subprocess.check_output(["git","-C",str(root.parent),*args])
    require(git("rev-parse","HEAD").decode().strip()==revision and
            git("show",revision+":device/locks/"+key+".json")==encode(lock).encode(),"No public forecast")
    def acquire(p):
        block=mast.read_block(p["shot"],lock["plan"]["adapter"],cache,1,p)
        return dict(shot=p["shot"],**forecast.test_data(block))
    with ThreadPoolExecutor(6) as pool:
        raw=list(pool.map(acquire,lock["pulses"]))
    s=record.evaluate(lock,raw,revision,run)
    write(out/"scores",key,s)
    print("Pass count",s["passed"],"of",len(raw))


def release(root,incoming,run,code,rev,stage):
    mode,work=state(root)
    require(mode==stage,"Ledger changed since evaluation")
    if mode=="forecast":
        a,b=work
        key=a["id"]
        failed=files(incoming,"failures")
        if key in failed:
            require(not files(incoming,"locks"),"Conflicting forecast outputs")
            doc=record.failure(read(failed[key]),key,a,b)
            require((doc["run"],doc["code"],doc["ledger"])==(run,code,rev),"Stale failure")
            write(directory(root,"failures"),key,doc)
            return
        lock=record.verify(read(files(incoming,"locks")[key],15_000_000))
        require((lock["run"],lock["code"],lock["ledger"])==(run,code,rev) and
                (lock["plan"],lock["audit"])==(a,b),"Stale forecast")
        write(directory(root,"locks"),key,lock)
    else:
        key=work["id"]
        s=read(files(incoming,"scores")[key],6_000_000)
        require(encode(record.evaluate(work,s["raw"],rev,run))==encode(s),"Stale or changed result")
        write(directory(root,"scores"),key,s)


if __name__=="__main__":
    stage,base,folder,run,code,revision=sys.argv[1:]
    args=directory(Path(base),"device"),Path(folder),run,code,revision
    if stage=="state":
        print(state(args[0])[0])
    elif stage=="forecast":
        attempt(*args,Path("measurements"),Path("process-src/examples/data/large_tokamak_eval_IN.DAT"))
    elif stage=="score":
        score(*args,Path("measurements"))
    else:
        release(*args,stage.removeprefix("publish-"))
