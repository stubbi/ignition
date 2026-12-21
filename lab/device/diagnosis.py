"""Reopen only the three already scored cohorts for a post-score camera check."""
import hashlib
import itertools
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json
import numpy as np
from numcodecs import blosc
from .contract import FIRST,SECOND,THIRD,BASE,LICENCE,CREDIT,encode,require
from .mast import fetch

BIN=124
DATES={"mast-air-transfer":FIRST,"mast-air-memory":SECOND,"mast-air-thermal":THIRD}


def observations(n,raw,lock,cache):
    require(n in FIRST+SECOND+THIRD and n==raw["shot"]==lock["shot"],"Only exposed study shots")
    hashes={}
    def get(group,name):
        key=f"{n}.zarr/{group}/"+name
        buf=fetch(key,cache)
        hashes[key]=hashlib.sha256(buf).hexdigest()
        return buf
    z=json.loads(get("air",".zmetadata"))["metadata"]
    require(hashes[f"{n}.zarr/air/.zmetadata"]==lock["metadata"],"Header changed")
    def array(name,g="air"):
        meta=z if g=="air" else json.loads(get(g,".zmetadata"))["metadata"]
        d=meta[name+"/.zarray"]
        shape=d["shape"]
        ch=d["chunks"]
        require(d["dtype"]=="<f4" and d["order"]=="C" and not d["filters"] and
                shape in ([],[300],z["time/.zarray"]["shape"],z["qprofile_osp/.zarray"]["shape"]),
                "Unexpected camera layout")
        data=np.empty(shape,dtype="<f4")
        for tup in itertools.product(*[range(-(-s//v))for s,v in zip(shape,ch)]):
            key=".".join(map(str,tup)) or "0"
            b=get(g,name+"/"+key)
            if d["compressor"]:
                require(d["compressor"]["id"]=="blosc" and int.from_bytes(b[4:8],"little")==4*np.prod(ch),
                        "Unexpected compression")
                b=blosc.decompress(b)
            chunk=np.frombuffer(b,dtype="<f4").reshape(ch)
            sl=tuple(slice(i*m,(i+1)*m) for i,m in zip(tup,ch))
            data[sl]=chunk[tuple(slice(0,m) for m in data[sl].shape)]
        return data.astype(float)
    j=raw["indices"]
    r=array("rcoord_osp")*1000
    q=np.array(raw["frames"])
    times=array("time")
    t=array("tprofile_osp")
    sat=array("satpixels_osp")
    np.testing.assert_array_equal(times[j],raw["times"])
    np.testing.assert_allclose(r,lock["x"],atol=.001,rtol=0.)
    pre=np.flatnonzero((times<0)&np.isfinite(t).all(1))[:32]
    require(len(pre)==32 and np.isfinite(t[j]).all() and z["tprofile_osp/.zattrs"]["units"]=="°C",
            "Missing baseline or temperature")
    baseline=t[pre].mean(0)
    hot=t[j].mean(0)
    y=q.mean(0)
    def contrast(x):
        return float(x[BIN]-.5*(x[BIN-1]+x[BIN+1]))
    def position(a):
        return int(np.argmax(a))
    in_window=(times>=times[j[0]])&(times<=times[j[-1]])&np.isfinite(sat)
    sat_count=int(in_window.sum())
    contrasts=hot[1:-1]-.5*(hot[:-2]+hot[2:])
    rank=1+int(np.sum(contrasts>contrast(hot)))
    item=dict(shot=n,rank=rank,channels=len(contrasts),radius=float(r[BIN]),temperaturePeak=position(hot),fluxPeak=position(y),
              peakRadius=float(r[position(y)]),first=float(times[pre[0]]),last=float(times[pre[-1]]),
              start=raw["times"][0],end=raw["times"][-1],baseline=contrast(baseline),hot=contrast(hot),
              flux=contrast(y),saturationSamples=sat_count,
              saturated=int(np.sum(sat[in_window]>0)),view=int(array("camera_view_osp")),
              z=float(array("z_start_osp")),hashes=hashes,
              local=[[float(r[i]),float(y[i]),float(hot[i]),float(baseline[i])]
                     for i in range(BIN-6,BIN+7)])
    if n in SECOND:
        item.update(otherView=int(array("camera_view_osp","ait")),otherZ=float(array("z_start_osp","ait")))
    return item


def report(root,cache):
    studies=[]
    from .record import history
    locks,scores,_,_=history(root)
    for k,ids in DATES.items():
        lock=locks[k]
        score=scores[k]
        require(ids==lock["plan"]["shots"],"Wrong diagnostic cohort")
        with ThreadPoolExecutor(4) as pool:
            jobs=[pool.submit(observations,n,r,p,cache) for n,r,p in zip(ids,score["raw"],lock["pulses"])]
            studies.extend(dict(study=k,**job.result()) for job in jobs)
    return dict(bin=BIN,credit=CREDIT,license=LICENCE,source=BASE,
                reference="https://scientific-publications.ukaea.uk/wp-content/uploads/Preprints/CCFE-PR1553.pdf#page=5",
                rows=studies)


if __name__=="__main__":
    import sys
    root,cache,out=map(Path,sys.argv[1:])
    out.write_text(encode(report(root,cache)))
