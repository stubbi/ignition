"""Public contract for the device lab. No scientific runtime required on Pages."""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from lab.discovery.contract import require, string, ID, files, reference, read, SHA, number
from lab.validation.protocol import encode, digest

HERE=Path(__file__).parent
TRAIN=(29550,29552,29554,29556,29557,29558,29559,29560)
EXPOSED=set(TRAIN)|{25893,25898,28416,28584}
FIRST=list(range(29561,29577))
SECOND=[29578,29580,29581,29582,29583,29584,29585,29586]
THIRD=[29593,29609,29610,29615,29616,29617,29619,29625]
FOURTH=[29628,29633,29637,29638,29639,29640,29641,29642]
DEVICES=("freegs","process")
BASE="https://s3.echo.stfc.ac.uk/mast/level1/shots/"
CREDIT="UKAEA FAIR-MAST, Level 1 AIR analysed outer strike point heat flux. Adapted by Ignition."
LICENCE="https://creativecommons.org/licenses/by-sa/4.0/"
VERSION="mast-air/1"
def keys(obj,s):
    require(isinstance(obj,dict) and set(obj)==set(s.split()),"Check exact fields: "+s)


def plan(a,key):
    native=isinstance(a,dict) and "native" in a
    keys(a,"id title hypothesis limitations source shots adapter engines observer"+(" base native" if native else ""))
    if native:
        from .native import manifest
        require(ID.fullmatch(a["base"]) and a["base"]!=key,"Invalid parent")
        manifest(a["native"])
    require(ID.fullmatch(key) and a["id"]==key,"Incorrect identifier")
    reference(a)
    for k in ("hypothesis","limitations"):
        string(a,k,30,1600)
    string(a,"title",8,100)
    string(a,"observer",10,4500)
    shots=a["shots"]
    require(isinstance(shots,list) and 1<=len(shots)<=16 and
            all(type(n)==int and 10000<=n<=31000 and n not in EXPOSED for n in shots)
            and shots==sorted(set(shots)),"Exposed or invalid pulses")
    require(key!="mast-air-transfer" or shots==FIRST,"Changed initial cohort")
    require(key!="mast-air-memory" or shots==SECOND,"Changed follow-up cohort")
    require(key!="mast-air-thermal" or native and shots==THIRD and a["base"]=="mast-air-memory","Changed third cohort")
    require(key!="mast-air-recurrence" or native and shots==FOURTH and a["base"]=="mast-air-thermal","Changed fourth cohort")
    keys(a["adapter"],"layout decode")
    for k in ("layout","decode"):
        string(a["adapter"],k,10,4500)
    require(isinstance(a["engines"],list) and len(a["engines"])==2,"Need both bindings")
    for engine in a["engines"]:
        keys(engine,"name configure reduce quantity unit")
        for k in ("configure","reduce"):
            string(engine,k,10,4500)
        for k in ("quantity","unit"):
            string(engine,k,1,800)
    require(sorted(d["name"] for d in a["engines"])==list(DEVICES),"Unknown engine")
    return a


def audit(b,key):
    keys(b,"id verdict objection next source")
    require(b["id"]==key and b["verdict"] in ("test","return"),"Invalid review")
    for k in ("objection","next"):
        string(b,k,20,1500)
    reference(b)
    return b


def execute(body,x):
    payload=encode(dict(body=body,input=x))
    require(len(payload)<=12_000_000,"Guest input too large")
    program=[shutil.which("node"),"--max-old-space-size=200",str(HERE/"guest.mjs")]
    def once():
        with tempfile.TemporaryDirectory() as work:
            proc=subprocess.run(program,cwd=work,input=payload,text=True,capture_output=True,
                                timeout=12,env={},check=False)
        require(not proc.returncode,"Adapter or binding execution failed")
        return proc.stdout
    a,b=once(),once()
    require(a==b,"Non-deterministic adapter")
    return json.loads(a)
