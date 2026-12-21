"""Compile a reviewed, pinned numerical engine in a disposable offline guest."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import math
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request
import uuid

from lab.validation.sources import NoRedirect
from .contract import require, keys, number, SHA, string, ID, digest

IMAGE="gcc@sha256:a689e29bc3adf4663ef9a141d23081252764d1319c63f591a027bd6fd676f4c1"
COMPILERS={"c":("gcc","-std=c11",".c"),"cpp":("g++","-std=c++17",".cpp")}
LICENSES={"MIT":"MIT License","BSD-2-Clause":"Redistribution and use",
          "BSD-3-Clause":"Redistribution and use","Apache-2.0":"Apache License"}
HASH=re.compile("[a-f0-9]{64}")


def path_ok(k):
    return isinstance(k,str) and len(k)<180 and all(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*",s)
                                                    for s in k.split("/"))


def manifest(m):
    keys(m,"name repo revision license notice language files equation tau driver")
    require(ID.fullmatch(m["name"]) and SHA.fullmatch(m["revision"]) and
            path_ok(m["repo"]) and m["repo"].count("/")==1,"Pin public repository and commit")
    require(m["license"] in LICENSES and path_ok(m["notice"]),"Invalid license")
    require(m["language"] in COMPILERS and m["equation"] in ("heat-neumann","leak-neumann")
            and number(m["tau"]) and .05<=m["tau"]<=3,"Unsupported solver interface")
    files=m["files"]
    require(isinstance(files,list) and 1<=len(files)<=80 and
            all(path_ok(s) and s.endswith((".c",".cpp",".cc",".cxx",".h",".hh",".hpp",".inc"))
                for s in files) and len(set(files))==len(files) and m["notice"] not in files and
            any(s.endswith((".c",".cpp",".cc",".cxx")) for s in files),"List sources and includes")
    string(m,"driver",200,12000)
    return m


def download(m,path):
    url="https://raw.githubusercontent.com/"+m["repo"]+"/"+m["revision"]+"/"+path
    req=urllib.request.Request(url,headers={"User-Agent":"Ignition-cafe-native/1"})
    with urllib.request.build_opener(NoRedirect).open(req,timeout=35) as f:
        blob=f.read(750001)
    require(0<len(blob)<=750000 and b"\0" not in blob,"Not a bounded source file")
    blob.decode("utf8")
    return blob


def source(m):
    manifest(m)
    paths=m["files"]+[m["notice"]]
    with ThreadPoolExecutor(5) as pool:
        parts=dict(zip(paths,pool.map(lambda k:download(m,k),paths)))
    require(sum(map(len,parts.values()))<=3000000,"Native source too large")
    notice=parts[m["notice"]].decode("utf8")
    require(LICENSES[m["license"]].lower() in notice.lower(),"Upstream license mismatch")
    subprocess.run(["docker","pull",IMAGE],check=True,capture_output=True,timeout=240)
    return parts


def command(m,folder,name):
    cc,std,ext=COMPILERS[m["language"]]
    inputs=["/src/tree/"+k for k in m["files"]]
    dirs=sorted({str(Path(k).parent) for k in inputs}|{"/src/tree"})
    # No proposal-supplied scripts, build options, shell fragments or host environment.
    return ["docker","run","--rm","--pull=never","--name",name,"-i","--network=none",
        "--cap-drop=ALL","--security-opt=no-new-privileges","--read-only","--user=65534:65534",
        "--cpus=1","--memory=768m","--memory-swap=768m","--pids-limit=64","--ulimit","cpu=35:35",
        "--ulimit","fsize=33554432:33554432","--log-driver=none",
        "--tmpfs","/tmp:rw,exec,nosuid,nodev,size=160m,mode=1777","-w","/tmp",
        "--mount","type=bind,src="+str(folder)+",dst=/src,readonly",IMAGE,
        "sh","-ec",'"$@" -lm -o /tmp/model </dev/null >/dev/null && /tmp/model 2>/tmp/diagnostics && test ! -s /tmp/diagnostics',
        "build",cc,std,"-O2","-DNDEBUG","-D_DEFAULT_SOURCE",*["-I"+k for k in dirs],
        "/src/bind"+ext,*[k for k in inputs if k.endswith((".c",".cpp",".cc",".cxx"))]]


def guest(m,parts,cases):
    message="".join(f"{len(v)} {t:.17g} "+" ".join(format(u,".17g") for u in v)+"\n" for v,t in cases)
    with tempfile.TemporaryDirectory() as work:
        folder=Path(work).resolve()
        folder.chmod(0o755)
        for path,blob in parts.items():
            dest=folder/"tree"/path
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(blob)
            dest.chmod(0o444)
        driver=folder/("bind"+COMPILERS[m["language"]][2])
        driver.write_text(m["driver"])
        driver.chmod(0o444)
        name="ignition-"+uuid.uuid4().hex
        # The guest's writable filesystems never leave the container.
        with tempfile.TemporaryFile() as inputs:
            inputs.write(message.encode("ascii"))
            inputs.seek(0)
            import threading
            proc=subprocess.Popen(command(m,folder,name),stdin=inputs,stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
            timer=threading.Timer(75,proc.kill)
            timer.start()
            try:
                payload=proc.stdout.read(500001)
                require(len(payload)<=500000,"Excessive native output")
                if proc.wait()==125:
                    raise OSError("Container runtime unavailable")
                require(proc.returncode==0,"Native compile or execution failed")
            finally:
                timer.cancel()
                if proc.poll() is None:proc.kill()
                proc.wait()
                proc.stdout.close()
                subprocess.run(["docker","rm","-f",name],timeout=20,capture_output=True)
            rows=payload.decode("ascii").splitlines()
    require(len(rows)==len(cases),"Unexpected case count")
    result=[]
    for row,(v,t) in zip(rows,cases):
        values=list(map(float,row.split()))
        require(len(values)==len(v) and all(number(x) for x in values),"Bad native result")
        result.append(values)
    return result


def exact(u,tau,leak):
    # exp(tau * Laplacian) as a Poisson mixture of reflecting random walk steps.
    term=list(map(float,u))
    z=[0.]*len(u)
    weight=math.exp(-(2+leak)*tau)
    for k in range(64):
        z=[v+weight*x for v,x in zip(z,term)]
        term=[.5*(a+b) for a,b in zip([term[0]]+term[:-1],term[1:]+[term[-1]])]
        weight*=2*tau/(k+1)
    return z


# Fix the continuum time while respecting every driver call's 0.05 to 3.0 range.
GRID_TIME=.0006
MODE=3


def controls():
    return [([2.5]*8,.3),([(-1.)**i for i in range(31)],2.1),
            ([1.]+[0.]*47,1.3)]+[([math.cos(MODE*math.pi*(i+.5)/n) for i in range(n)],GRID_TIME*n*n)
                                    for n in (16,32,64)]


def assess(m,cases,values):
    require(len(cases)==len(values),"Lost a native prediction")
    leak=.2 if m["equation"]=="leak-neumann" else 0.
    worst=balance=0.
    grids=[]
    for j,((v,tau),y) in enumerate(zip(cases,values)):
        require(len(y)==len(v) and all(number(u) for u in y),"Bad native profile")
        if 3<=j<6:
            rate=4*math.sin(MODE*math.pi/(2*len(v)))**2
            target=[x*math.exp(-(rate+leak)*tau) for x in v]
            error=max(abs(w-x*math.exp(-(MODE*math.pi)**2*GRID_TIME-leak*tau)) for x,w in zip(v,y))
            grids.append(dict(n=len(v),error=error))
        else:
            target=exact(v,tau,leak)
        scale=max(1.,max(map(abs,v)))
        worst=max(worst,max(abs(w-u) for w,u in zip(y,target))/scale)
        balance=max(balance,abs(math.fsum(y)-math.exp(-leak*tau)*math.fsum(v))/(len(v)*scale))
    require(worst<=2e-6 and balance<=2e-7,"Native solution disagrees with reference")
    require(len(grids)==3 and grids[0]["error"]<.002 and
            all(b["error"]<=.31*a["error"]+1.e-8 for a,b in zip(grids,grids[1:])),"No mesh convergence")
    return dict(maxError=worst,balance=balance,grids=grids)


def average(rows):
    return [math.fsum(v)/6 for v in zip(*rows[-6:])]


def batch(m,parts,blocks):
    cases=controls()+[(average(b["flux"]),m["tau"]) for b in blocks]
    rows=guest(m,parts,cases)
    require(rows==guest(m,parts,cases),"Native replay mismatch")
    stats=assess(m,cases,rows)
    for block,values in zip(blocks,rows[6:]):
        block["native"]=values
        block["nativeTau"]=m["tau"]
    return dict(**stats,replayed=True,count=len(blocks),controls=rows[:6],
                output=digest(rows[6:]))


def verify(lock):
    m=manifest(lock["plan"]["native"])
    doc=lock["plugin"]
    require(doc["image"]==IMAGE and doc["manifest"]==digest(m) and
            set(doc["files"])==set(m["files"]+[m["notice"]]) and
            all(HASH.fullmatch(h) for h in doc["files"].values()),"Missing native provenance")
    for group,n in (("development",len(lock["model"]["folds"])),("forecast",len(lock["pulses"]))):
        stage=doc[group]
        require(stage["replayed"] is True and stage["count"]==n and stage["maxError"]<=2e-6 and
                stage["balance"]<=2e-7 and HASH.fullmatch(stage["output"]),"Missing solver diagnostics")
        assess(m,controls(),stage["controls"])
    values=[p["native"] for p in lock["pulses"]]
    require(digest(values)==doc["forecast"]["output"],"Changed native output")
    inputs=[(average(p["history"]),m["tau"]) for p in lock["pulses"]]
    assess(m,controls()+inputs,doc["forecast"]["controls"]+values)
    return lock


def provenance(m,parts,training,prediction):
    return dict(image=IMAGE,manifest=digest(m),files={k:sha256(v).hexdigest() for k,v in parts.items()},
                development=training,forecast=prediction)
