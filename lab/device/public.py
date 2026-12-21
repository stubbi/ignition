"""Public projections of complete device trials and screened metadata."""
from statistics import median
import re

HASH=re.compile(r"[0-9a-f]{64}")
from .contract import HERE, TRAIN, CREDIT, LICENCE, VERSION, read, encode, require
from .record import history, observations, failures
from .scout import reserved, SOURCE
from lab.discovery.contract import directory


def candidates(root,locks,pending):
    path=root/"catalog.json" if root else None
    catalog=read(path if path and path.is_file() else HERE/"catalog.json",150000)
    require(catalog["source"]==SOURCE and HASH.fullmatch(catalog["sha256"]),"Unsupported inventory")
    used=reserved(locks,pending)
    return [v for v in catalog["candidates"] if type(v["shot"])==int and 10000<=v["shot"]<=31000
            and HASH.fullmatch(v["metadata"]) and v["shot"] not in used]


def report(lock,s,revision):
    n=len(lock["pulses"])
    entry=dict(id=lock["id"],title=lock["plan"]["title"],total=n,run=lock["run"],
               winner=lock["model"]["winner"],status="sealed")
    if "plugin" in lock:
        entry.update(engine=lock["plan"]["native"]["name"],base=lock["plan"]["base"])
    pulses=[]
    if s:
        rows=s["results"]
        methods=["original","persistence","repair"]
        if "incumbent" in rows[0]["stats"]:
            methods.extend(["incumbent","challenger"])
            from lab.validation.protocol import verdict
            entry["beatPrior"]=sum(verdict(r["stats"]["incumbent"],r["stats"]["repair"])["improves"]
                                   for r in rows)
        stats={k:dict(peak=median(abs(r["stats"][k]["peakError"]) for r in rows),
                      rmse=median(r["stats"][k]["rmse"] for r in rows),
                      scaled=median(r["stats"][k]["weightedRms"] for r in rows))
               for k in methods}
        entry.update(passed=s["passed"],beats=sum(r["beatsPersistence"] for r in rows),
                     within=sum(r["within"] for r in rows),improved=sum(r["improves"] for r in rows),
                     status="passed" if s["passed"]==n else "incomplete",medians=stats)
    for i,p in enumerate(lock["pulses"]):
        pulse={k:p[k] for k in ("x","dt","end","shot","checks","original","repair","persistence")}
        if "incumbent" in p:
            pulse.update(incumbent=p["incumbent"],challenger=p["challenger"])
        if "native" in p:
            pulse["native"]=p["native"]
        if s:
            raw=s["raw"][i]
            pulse.update(rows=observations(p["x"],raw),times=raw["times"],**s["results"][i])
        pulses.append(pulse)
    detail={k:lock[k] for k in ("id","code","plan","audit","engines","model","credit","license")}
    if "plugin" in lock:detail["plugin"]=lock["plugin"]
    detail.update(entry=entry,pulses=pulses,revision=revision,sealed=s["sealed"] if s else revision,
                  scoreRun=s and s["run"])
    return entry,detail


def export(api,ledger,revision):
    root=directory(ledger,"device") if ledger else None
    locks,scores,pending,issues=history(root) if root else ({},{},[],[])
    folder=api/"device"
    folder.mkdir(exist_ok=True)
    (api/"mast-peak.json").write_bytes((HERE/"peak.json").read_bytes())
    records=[]
    for k in sorted(locks,key=lambda k:int(locks[k]["run"]),reverse=True):
        entry,detail=report(locks[k],scores.get(k),revision)
        (folder/(k+".json")).write_text(encode(detail))
        records.append(entry)
    failed=failures(root,pending) if root else {}
    index=dict(diagnosis="/api/mast-peak.json",schema=VERSION,revision=revision,records=records,issues=issues,
               credit=CREDIT,license=LICENCE,development=list(TRAIN),
               protocol="https://github.com/stubbi/ignition/blob/main/lab/device/PROTOCOL.md",
               queue=[dict(id=a["id"],title=a["title"],shots=a["shots"],
                           verdict="failed" if a["id"] in failed else b["verdict"] if b else "review",
                           failure=failed.get(a["id"])) for a,b in pending])
    inventory=candidates(root,locks,pending)
    index["available"]=len(inventory)
    (api/"device.json").write_text(encode(dict(**index,source=SOURCE,candidates=inventory)))
    return index
