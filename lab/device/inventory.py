"""Rebuild the candidate inventory from validated metadata only."""
from pathlib import Path
import json
from .contract import CREDIT, LICENCE, read, require, keys
from .public import HASH
from .scout import SOURCE, reserved
from .record import history
from lab.discovery.contract import directory


def validate(data,used):
    keys(data,"source credit license sha256 candidates")
    require((data["source"],data["credit"],data["license"])==(SOURCE,CREDIT,LICENCE)
            and HASH.fullmatch(data["sha256"]),"Unexpected provenance")
    seen=set()
    rows=[]
    require(0<len(data["candidates"])<=96,"Header inventory outside bounds")
    for item in data["candidates"]:
        keys(item,"shot shape chunks metadata")
        n=item["shot"]
        t,r=item["shape"]
        ct,cr=item["chunks"]
        require(type(n)==int and 10000<=n<=31000 and n not in seen and HASH.fullmatch(item["metadata"])
                and all(type(v)==int and 0<v<=4096 for v in (t,r,ct,cr)) and
                32<=ct<=t-10 and t<=ct*2 and 20<=r<=512 and cr*4>=r,"Invalid AIR header")
        seen.add(n)
        if n not in used:
            rows.append(item)
    require(rows,"Inventory empty")
    return dict(data,candidates=rows)


def publish(folder,ledger):
    root=directory(ledger,"device")
    locks,_,pending,_=history(root)
    cleaned=validate(read(folder/"catalog.json",150000),reserved(locks,pending))
    root.mkdir(exist_ok=True,parents=True)
    file=root/"catalog.json"
    require(not file.is_symlink(),"Invalid filename")
    file.write_text(json.dumps(cleaned,indent=2)+"\n")


if __name__=="__main__":
    import sys
    publish(Path(sys.argv[1]),Path(sys.argv[2]))
