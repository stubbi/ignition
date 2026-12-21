"""Look for new AIR measurements without opening any signal chunks."""
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import urllib.request

from .contract import BASE, CREDIT, LICENCE, EXPOSED, FIRST, require
from lab.discovery.contract import directory
from lab.validation.sources import NoRedirect
from .record import history

SOURCE="https://s3.echo.stfc.ac.uk/mast/fairmast-meta/l1_sources.parquet"


def get(url,limit):
    with urllib.request.build_opener(NoRedirect).open(url,timeout=18) as r:
        raw=r.read(limit+1)
        require(len(raw)<=limit,"Metadata too large")
        return raw


def compatible(n):
    try:
        raw=get(BASE+str(n)+".zarr/air/.zmetadata",250000)
        z=json.loads(raw)["metadata"]
        a=z["qprofile_osp/.zarray"]
        m=z["qprofile_osp/.zattrs"]
        t,r=a["shape"]
        ct,cr=a["chunks"]
        if (m["shot_id"]==n and m["uda_name"]=="AIR_QPROFILE_OSP" and m["units"]=="MW / m ** 2"
                and m["_ARRAY_DIMENSIONS"]==["time","dim_0"] and 32<=ct<=t-10 and t<=ct*2
                and 20<=r<=512 and cr*4>=r and a["dtype"]=="<f4" and a["compressor"]["id"]=="blosc"
                and z["time/.zarray"]["shape"]==[t] and z["dim_0/.zarray"]["shape"]==[r]):
            return dict(shot=n,shape=[t,r],chunks=[ct,cr],metadata=hashlib.sha256(raw).hexdigest())
    except (OSError,ValueError,TypeError,KeyError):
        return None


def reserved(locks,pending):
    return EXPOSED|set(FIRST)|{n for a in [v["plan"] for v in locks.values()]+[p for p,b in pending]
                               for n in a["shots"]}


def refresh(root,out):
    import pyarrow.parquet as pq
    locks,_,pending,_=history(root)
    used=reserved(locks,pending)
    raw=get(SOURCE,30_000_000)
    table=pq.read_table(io.BytesIO(raw),columns=["name","shot_id"],filters=[("name","=","air")])
    ids=sorted({n for n in table["shot_id"].to_pylist() if type(n)==int and 10000<=n<=31000}-used,
               key=lambda n:(n<=FIRST[-1],n))
    with ThreadPoolExecutor(4) as pool:
        results=[v for v in pool.map(compatible,ids[:96]) if v]
    require(results,"No compatible headers found")
    catalog=dict(source=SOURCE,sha256=hashlib.sha256(raw).hexdigest(),credit=CREDIT,license=LICENCE,
                 candidates=results)
    out.write_text(json.dumps(catalog,indent=2)+"\n")
    print(len(results),"unreserved metadata candidates")


if __name__=="__main__":
    import sys
    refresh(directory(Path(sys.argv[1]),"device"),Path(sys.argv[2]))
