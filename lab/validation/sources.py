"""Read metadata first. Never fetch target contents during discovery or fitting."""
import csv
import hashlib
import io
import json
import os
import re
import urllib.request
from urllib.parse import urlparse
from lab.discovery.contract import require, read, files, string, reference, SHA

ROOT = "SPCData/TCV-X23"
PAPER = "https://doi.org/10.1088/1361-6587/ae6a69"
REV = "6c09ebb2663220d90a2f3f01e31db5d782e4e6cf"
CREDIT = "D. Mancini et al., SPCData, TCV-X23 experimental dataset (2026)."
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}/[A-Za-z0-9][A-Za-z0-9_.-]{0,90}")
CSV = re.compile(r"(?:[a-zA-Z0-9][a-zA-Z0-9_-]{0,64}/){0,6}[a-zA-Z0-9][a-zA-Z0-9_.-]{0,80}\.(?:csv|tsv)")
PAIR = re.compile(r"experimental_data/TCVX23_(FWD|REV)_([A-Z0-9_]{2,36})/dataset\.mat")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError("Unexpected data redirect")


def fetch(url, limit=2_000_000):
    require(urlparse(url).hostname in ("api.github.com","raw.githubusercontent.com") and
            url.startswith("https://"), "Unapproved data host")
    headers={"User-Agent":"Ignition-open-lab"}
    if url.startswith("https://api.github.com/repos/") and os.environ.get("CATALOG_READ_TOKEN"):
        headers["Authorization"]="Bearer "+os.environ["CATALOG_READ_TOKEN"]
    req=urllib.request.Request(url,headers=headers)
    with urllib.request.build_opener(NoRedirect).open(req,timeout=25) as response:
        raw=response.read(limit+1)
    require(0<len(raw)<=limit,"Unexpected source size")
    return raw


def api(repo, suffix=""):
    require(REPO.fullmatch(repo),"Invalid repository")
    return json.loads(fetch("https://api.github.com/repos/"+repo+suffix))


def tree(repo, ref):
    require(SHA.fullmatch(ref) or ref=="main","Need a pinned revision")
    d=api(repo,"/git/trees/"+ref+"?recursive=1")
    require(not d.get("truncated") and SHA.fullmatch(d["sha"]),"Incomplete source tree")
    return d["sha"],{f["path"]:f["sha"] for f in d["tree"] if f["type"]=="blob" and
                     f.get("mode")=="100644" and 0<f["size"]<=1_000_000 and SHA.fullmatch(f["sha"])}


def profile_ref(repo,rev,path,blob):
    return dict(url=f"https://raw.githubusercontent.com/{repo}/{rev}/{path}",blob=blob)


def discover(ref="main"):
    require(api(ROOT)["license"]["spdx_id"]=="CC-BY-4.0","Check the dataset license")
    rev, paths=tree(ROOT,ref)
    groups={}
    for path,blob in paths.items():
        match=PAIR.fullmatch(path)
        if match:
            direction,case=match.groups()
            groups.setdefault(case,{})[direction]=profile_ref(ROOT,rev,path,blob)
    result={}
    for case,g in groups.items():
        if set(g)!={"FWD","REV"}:
            continue
        key="tcvx23-"+case.lower().replace("_","-")
        result[key]=dict(id=key,repo=ROOT,revision=rev,source=PAPER,credit=CREDIT,license=LICENSE,
                         format="tcv-mat",train=g["FWD"],test=g["REV"])
    return result


def mapping(d):
    m=d.get("columns")
    if "columns" not in d:
        return ["Rsep_omp_mm","q_parallel_MW_m2","error_MW_m2"],1.,1.
    require(isinstance(m,dict) and set(m)=={"radius","flux","error","radiusUnit","fluxUnit"},
            "Invalid measurement mapping")
    names=[string(m,k,1,80) for k in ("radius","flux","error")]
    require(len(set(names))==3,"Repeated column")
    return names,{"m":1000.,"cm":10.,"mm":1.}[m["radiusUnit"]],{
        "MW/m^2":1.,"kW/m^2":1e-3,"W/m^2":1e-6}[m["fluxUnit"]]


def nominated(d,key,*,pins=None):
    require(isinstance(d,dict) and set(d)-{"columns"}==set("id repo revision train test source credit license".split())
            and d["id"]==key and not key.startswith("tcvx23-") and REPO.fullmatch(d["repo"])
            and SHA.fullmatch(d["revision"]),"Invalid nominated source")
    mapping(d)
    for f in ("train","test"):
        require(CSV.fullmatch(d[f]),"Expected a relative CSV path")
    require(d["train"]!=d["test"] and d["license"]=="CC-BY-4.0","Check split and license")
    reference(d)
    string(d,"credit",8,260)
    repo,rev=d["repo"],d["revision"]
    if pins is None:
        require(api(repo)["license"]["spdx_id"]=="CC-BY-4.0","Unconfirmed license")
        _,paths=tree(repo,rev)
    else:
        paths={d[k]:pins[k]["blob"] for k in ("train","test")}
        require(all(SHA.fullmatch(x) for x in paths.values()),"Invalid frozen blobs")
    entry=dict(d,format="paired-csv",license=LICENSE)
    for k in ("train","test"):
        entry[k]=profile_ref(repo,rev,d[k],paths[d[k]])
    require(entry["train"]["blob"]!=entry["test"]["blob"],"Identical profiles")
    return entry


def scan(root):
    available=discover()
    issues=[]
    for key,p in list(files(root,"sources").items())[:12]:
        try:
            available[key]=nominated(read(p),key)
        except (ValueError,TypeError,KeyError,OSError,RecursionError):
            issues.append(key)
    return dict(schema="ignition.catalog/1",pairs=available,issues=issues)


def unpack(entry,side,raw):
    from scipy.io import loadmat
    import numpy as np
    # Git blob identity is checked before invoking a decoder.
    digest=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()
    require(digest==entry[side]["blob"],"Source does not match the catalog blob")
    if entry["format"]=="tcv-mat":
        require(entry["repo"]==ROOT,"Unapproved MAT source")
        v=loadmat(io.BytesIO(raw),simplify_cells=True,variable_names=["exp_dataset"])["exp_dataset"]["LFS_IR"]["observables"]["q_parallel"]
        require(v["units"]=="W/m^2" and v["Ru_units"]=="cm" and v["name"]=="Parallel heat flux","Unexpected measurement units")
        x,q,e=[np.asarray(v[k],dtype=float) for k in ("Ru","values","errors")]
        require(x.ndim==1 and x.shape==q.shape==e.shape,"Unpaired measurements")
        table=np.column_stack([x*10,q/1e6,e/1e6])
    else:
        require(entry["format"]=="paired-csv","Unknown input format")
        delim="\t" if entry[side]["url"].endswith(".tsv") else ","
        records=csv.reader(io.StringIO(raw.decode("utf-8-sig")),delimiter=delim,strict=True)
        names,rscale,qscale=mapping(entry)
        header=next(records,[])
        require(all(header.count(name)==1 for name in names),"Missing or ambiguous units")
        cols=[header.index(name) for name in names]
        subset=[]
        for row in records:
            require(len(subset)<2000 and len(row)==len(header),"Inconsistent data columns")
            subset.append([row[c] for c in cols])
        table=np.asarray(subset,dtype=float)*[rscale,qscale,qscale]
    require(table.ndim==2 and table.shape[1]==3 and 20<=len(table)<=2000,"Invalid dimensions")
    valid=np.isfinite(table).all(axis=1)&(table[:,2]>0)
    rows=table[valid]
    idx=np.flatnonzero(valid)
    order=np.argsort(rows[:,0])
    rows=rows[order]
    require(len(rows)>=20 and np.all(np.diff(rows[:,0])>0) and -60<=rows[0,0]<0<rows[-1,0]<=80
            and 0<rows[:,1].max()<1e4 and rows[:,1].min()>=0 and np.all((rows[:,2]>1e-10)&(rows[:,2]<1e5)),
            "Incomplete, nonphysical or out-of-domain profile")
    return dict(sha256=hashlib.sha256(raw).hexdigest(),rows=rows.tolist(),indices=idx[order].tolist(),
                omitted=np.flatnonzero(~valid).tolist())


def acquire(entry,side):
    return unpack(entry,side,fetch(entry[side]["url"],1_000_000))
