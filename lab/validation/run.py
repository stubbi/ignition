"""One reviewed test per cycle, in two processes with a remote Git commit in between."""
import csv
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from lab.validation import protocol as p, sources
from lab.discovery.contract import read, files, require, directory


def write(folder, name, data):
    folder.mkdir(exist_ok=True,parents=True)
    file=folder/(name+".json")
    require(not file.is_symlink() and not file.exists(),"Cannot replace a publication")
    file.write_text(p.encode(data),encoding="utf-8")


def pinned(root,pair):
    key=pair["id"]
    if pair["format"]=="tcv-mat":
        # No moving metadata or second API request. Authenticate the exact bytes
        # against the Git blob recorded by the independent discovery job.
        rev=pair["revision"]
        require(p.SHA.fullmatch(rev) and pair["repo"]==sources.ROOT and
                pair["license"]==sources.LICENSE and pair["source"]==sources.PAPER,
                "Invalid source pin")
        for side,direction in (("train","FWD"),("test","REV")):
            item=pair[side]
            prefix=f"https://raw.githubusercontent.com/{sources.ROOT}/{rev}/"
            match=sources.PAIR.fullmatch(item["url"].removeprefix(prefix))
            require(item["url"].startswith(prefix) and p.SHA.fullmatch(item["blob"]) and match
                    and match[1]==direction and "tcvx23-"+match[2].lower().replace("_","-")==key,
                    "Unexpected measurement path")
        expected=read(root/"catalog.json",500000)["pairs"][key]
    else:
        expected=sources.nominated(read(files(root,"sources")[key]),key,pins=pair)
    require(expected==pair,"Dataset changed after selection")


def sealed(root,key,revision,lock):
    # The score job has a fresh remote checkout. Never read a local draft as a forecast.
    blob=subprocess.check_output(["git","-C",str(root.parent),"show",
                                  revision+":validation/locks/"+key+".json"])
    require(blob==p.encode(lock).encode(),"No matching public lock at this revision")
    require(subprocess.check_output(["git","-C",str(root.parent),"rev-parse","HEAD"],
                                    text=True).strip()==revision,"Stale data checkout")


def forecast(root,out,run,code,revision):
    locks,scores=p.history(root)
    if locks.keys()-scores.keys():
        return True
    catalog=sources.scan(root)
    current=root/"catalog.json"
    if not current.exists() or read(current,500000)!=catalog:
        write(out,"catalog",catalog)
    pending,issues=p.queue(root,catalog,locks,scores)
    print("Paired experiments",len(catalog["pairs"]),"ineligible submissions",issues)
    for a,b in pending:
        if not b or b["verdict"]!="test":
            continue
        from lab.validation.learn import prepare,develop
        try:
            if a["pair"]==p.DEVELOP:
                result=develop(a,b,locks,scores,run,code,revision)
                write(out/"development",a["id"],result)
                print("Exploratory comparison only",a["id"],result["losses"])
                return False
            pair=catalog["pairs"][a["pair"]]
            inp=sources.acquire(pair,"train")
            lock=prepare(a,b,pair,inp,locks,scores,run,code,revision)
            write(out/"locks",a["id"],lock)
            print("Freeze",a["id"],lock["winner"],lock["checks"])
            return True
        except (ValueError,ArithmeticError,csv.Error) as err:
            # Only deterministic pre-forecast failures are returned. Network errors
            # retry, and a committed forecast must never be replaced after exposure.
            reasons=("Invalid transport coefficients","Constitutive law failed replay",
                     "Spatial transport program failed replay","Invalid coefficient field",
                     "Heat balance, non-negativity or residual check failed",
                     "Numerics outside limits","Unresolved spatial model",
                     "Forward inversion did not converge","Baseline failed its numerical check",
                     "Incomplete, nonphysical or out-of-domain profile","Missing or ambiguous units",
                     "Inconsistent data columns","Bad forecast")
            reason=str(err) if str(err) in reasons else "Input or solver failed pre-forecast validation"
            write(out/"returns",a["id"],dict(id=a["id"],recipe=a,audit=b,reason=reason,
                  run=run,code=code,ledger=revision))
            print("Returned before sealing",a["id"],reason)
            return False
    return False


def score(root,out,run,code,revision):
    locks,scores=p.history(root)
    key,=locks.keys()-scores.keys()
    lock=locks[key]
    sealed(root,key,revision,lock)
    pinned(root,lock["pair"])
    test=sources.acquire(lock["pair"],"test")
    report=p.compare(lock,test,revision,run)
    p.independent(test,locks,scores)
    write(out/"scores",key,report)
    print("Held-out comparison",key,report["status"],report["before"],report["after"])


def release(root,incoming,run,code,revision,stage):
    locks,scores=p.history(root)
    if stage=="forecast":
        catalog=read((incoming if (incoming/"catalog.json").exists() else root)/"catalog.json",500000)
        require(catalog["schema"]=="ignition.catalog/1" and isinstance(catalog["pairs"],dict),"Bad catalog")
        pending,_=p.queue(root,catalog,locks,scores)
        drafts=files(incoming,"locks")
        exploratory=files(incoming,"development")
        returned=files(incoming,"returns")
        require(len(drafts)+len(exploratory)+len(returned)<=1 and locks.keys()==scores.keys(),"Score previous forecasts first")
        for key,path in returned.items():
            doc=read(path,50000)
            p.string(doc,"reason",8,144)
            require(key==doc["id"] and (doc["recipe"],doc["audit"]) in pending and
                    (doc["run"],doc["code"],doc["ledger"])==(run,code,revision),"Return mismatch")
            write(directory(root,"returns"),key,doc)
        for key,path in exploratory.items():
            doc=p.check_development(read(path,200000))
            require(key==doc["id"] and (doc["recipe"],doc["audit"]) in pending and
                    (doc["run"],doc["code"],doc["ledger"])==(run,code,revision),"Development mismatch")
            write(directory(root,"development"),key,doc)
        for key,path in drafts.items():
            lock=p.check_lock(read(path,600000))
            require(key==lock["id"] and (lock["recipe"],lock["audit"]) in pending and
                    lock["pair"]==catalog["pairs"][lock["recipe"]["pair"]] and
                    (lock["run"],lock["code"],lock["ledger"])==(run,code,revision),"Forecast mismatch")
            write(directory(root,"locks"),key,lock)
        target=root/"catalog.json"
        require(not target.is_symlink(),"Unsafe catalog")
        if (incoming/"catalog.json").exists():
            target.write_text(json.dumps(catalog,indent=2,sort_keys=True,allow_nan=False)+"\n")
    else:
        require(stage=="score","Unknown stage")
        key,=locks.keys()-scores.keys()
        s=read(files(incoming,"scores")[key],600000)
        p.independent(s["test"],locks,scores)
        require(p.encode(s)==p.encode(p.compare(locks[key],s["test"],revision,run)),"Score mismatch")
        write(directory(root,"scores"),key,s)


if __name__=="__main__":
    stage,ledger,work,run,code,rev=sys.argv[1:]
    args=directory(Path(ledger),"validation"),Path(work),run,code,rev
    if stage=="forecast":
        if forecast(*args):
            print("Ready for evaluation")
    elif stage=="score":
        score(*args)
    else:
        release(*args,stage.removeprefix("publish-"))
