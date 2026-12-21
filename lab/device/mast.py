"""Read single time blocks of the FAIR-MAST Zarr archive. Never download the adjacent block."""
import hashlib
import itertools
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from lab.validation.sources import NoRedirect
from .contract import BASE, execute, keys, require

def fetch(path,cache,head=False):
    local=cache/path
    if local.exists() and not head:
        return local.read_bytes()
    req=urllib.request.Request(BASE+path,method="HEAD" if head else "GET",
        headers={"User-Agent":"Ignition-cafe-research/1"})
    for i in range(3):
        try:
            with urllib.request.build_opener(NoRedirect).open(req,timeout=22) as r:
                if head:
                    return r.headers["ETag"].strip('"')
                raw=r.read(8_000_001)
                require(0<len(raw)<=8_000_000,"Wrong object size")
                local.parent.mkdir(exist_ok=True,parents=True)
                local.write_bytes(raw)
                return raw
        except OSError:
            if i>=2:raise
            time.sleep(i+1)


def inspect(n,adapter,cache):
    prefix=f"{n}.zarr/air/"
    raw=fetch(prefix+".zmetadata",cache)
    z=json.loads(raw)["metadata"]
    signals=[]
    for p,d in z.items():
        if p.endswith("/.zarray"):
            key=p.split("/")[0]
            m=z[key+"/.zattrs"]
            signals.append(dict(name=key,description=m.get("description",""),units=m.get("units",""),
                                shape=d["shape"],chunks=d["chunks"],dimensions=m["_ARRAY_DIMENSIONS"]))
    layout=execute(adapter["layout"],dict(signals=signals))
    keys(layout,"flux radius time")
    for name in layout.values():
        require(isinstance(name,str) and name.isidentifier() and name.isascii(),"Invalid signal identifier")
    m=z[layout["flux"]+"/.zattrs"]
    require(m["uda_name"]=="AIR_QPROFILE_OSP" and m["units"]=="MW / m ** 2" and
            m["_ARRAY_DIMENSIONS"]==[layout["time"],layout["radius"]] and
            z[layout["time"]+"/.zattrs"]["units"]=="s" and m["shot_id"]==n,"Changed observable")
    for name in layout.values():
        spec=z[name+"/.zarray"]
        require(spec["dtype"]=="<f4" and spec["order"]=="C" and spec["compressor"]["id"]=="blosc"
                and not spec["filters"] and len(spec["chunks"]) in (1,2)
                and all(type(v)==int and 0<v<=4096 for v in spec["shape"]+spec["chunks"])
                and np.prod(spec["chunks"])<=400000,"Unrecognized Zarr layout")
    array=z[layout["flux"]+"/.zarray"]
    t,r=array["shape"]
    ct,cr=array["chunks"]
    require(32<=ct<t<=ct*2 and 20<=r<=512 and cr*4>=r and
            z[layout["radius"]+"/.zarray"]["shape"]==[r] and
            z[layout["time"]+"/.zarray"]["shape"]==[t],"Need two disjoint time chunks")
    return prefix,z,layout,hashlib.sha256(raw).hexdigest()


def read_block(n,adapter,cache,side,prior=None):
    require(side in (0,1) and (side==0 or prior and prior["shot"]==n),"No forecast lock")
    prefix,z,names,meta=inspect(n,adapter,cache)
    spec=z[names["flux"]+"/.zarray"]
    ct,cr=spec["chunks"]
    def future(j):
        return prefix+names["flux"]+"/1."+str(j)
    count=(spec["shape"][1]+cr-1)//cr
    pins={future(j):fetch(future(j),cache,True) for j in range(count)}
    if side:
        require(prior["future"]==pins and prior["metadata"]==meta,"Source changed after seal")
    hashes={}
    def read(name):
        from numcodecs import blosc
        s=z[name+"/.zarray"]
        chunk=s["chunks"]
        shape=s["shape"]
        matrix=len(chunk)==2
        if matrix:
            shape=[min(ct,shape[0]-side*ct),shape[1]]
        result=np.empty(shape,dtype=np.float32)
        for tup in itertools.product(*[range(-(-s//v)) for s,v in zip(shape,chunk)]):
            index=(side,tup[1]) if matrix else tup
            path=prefix+name+"/"+'.'.join(map(str,index))
            chunkbytes=fetch(path,cache)
            hashes[path]=hashlib.sha256(chunkbytes).hexdigest()
            if matrix and side:
                require(hashlib.md5(chunkbytes,usedforsecurity=False).hexdigest()==pins[path],
                        "Object differs from archived ETag")
            size=int(np.prod(chunk))*4
            require(int.from_bytes(chunkbytes[4:8],"little")==size,"Unexpected chunk size")
            out=np.empty(chunk,dtype='<f4')
            blosc.decompress(chunkbytes,out)
            sl=tuple(slice(i*m,(i+1)*m) for i,m in zip(tup,chunk))
            result[sl]=out[tuple(slice(0,m) for m in result[sl].shape)]
        return result.astype(float)
    radius=read(names["radius"])
    times=read(names["time"])[side*ct:(side+1)*ct]
    values=read(names["flux"])
    def serial(a):
        return np.where(np.isfinite(a),a,None).tolist()
    parsed=execute(adapter["decode"],dict(radius=serial(radius),time=serial(times),flux=serial(values)))
    keys(parsed,"radiusMm time flux")
    r=np.isfinite(values).any(axis=1)
    c=np.isfinite(values).any(axis=0)
    q=values[r][:,c]
    x=radius[c]*1000
    t=times[r]
    require(len(t)>=(10 if side else 32) and 20<=len(x)<=512 and
            np.isfinite(q).all() and np.all(np.diff(x)>0) and np.all(np.diff(t)>0) and
            500<x[0]<x[-1]<2000 and np.abs(q).max()<1e4,"Missing samples, invalid radius or nonfinite readings")
    for actual,expected in [(parsed["time"],t),(parsed["radiusMm"],x),(parsed["flux"],q)]:
        require(np.array_equal(np.asarray(actual),expected),"Adapter changed raw coordinates or measurements")
    if side:
        require(prior["x"]==x.tolist() and abs(t[0]-prior["end"]-prior["dt"])<=.01*prior["dt"],
                "Noncontiguous or inconsistent test input")
    return dict(shot=n,metadata=meta,layout=names,hashes=hashes,future=pins,
                x=x.tolist(),time=t,flux=q,rawRows=np.flatnonzero(r)+side*ct)
