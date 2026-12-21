"""Run two independently filed numerical implementations and preserve the decision trail."""
import datetime
import json
import operator
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from lab.discovery import agenda, contract
from lab.discovery.contract import require, number

OPS = {">=":operator.ge, "<=":operator.le, ">":operator.gt, "<":operator.lt}
BAD = (OSError,ValueError,TypeError,KeyError,RecursionError,OverflowError)
ERRORS = ("Time limit exceeded", "Program error", "Expected a number", "Invalid number", "Worker limit")


def execute(code, inputs):
    # No shell, working tree, credentials, workflow files or environment passed to the guest.
    node=shutil.which("node")
    require(node, "Install Node first")
    with tempfile.TemporaryDirectory() as work:
        try:
            job=subprocess.run([node, "--max-old-space-size=160", str(agenda.HERE/"guest.mjs")],
                cwd=work, env={},input=json.dumps(dict(code=code,cases=inputs),allow_nan=False),
                text=True,capture_output=True,timeout=22,check=False)
        except subprocess.TimeoutExpired:
            return [{"error":"Worker limit"}]
    if job.returncode:
        return [{"error":"Worker limit"}]
    return json.loads(job.stdout)


def match(a,b):
    return abs(a-b) <= 1e-8 + 1e-7*max(abs(a),abs(b))


def assess(a, b, results):
    if b["verdict"]=="return":
        require(not results, "Unexpected traces for a returned proposal")
        return "returned", "The reviewer requested a revision before execution.", []
    n=len(a["cases"])+2
    require(len(results)==4,"Incomplete replay")
    failed=None
    for j,series in enumerate(results):
        require(isinstance(series,list) and 1<=len(series)<=n,"Invalid trace size")
        for i,r in enumerate(series):
            require(isinstance(r,dict), "Invalid trace type")
            if set(r)=={"error"}:
                require(r["error"] in ERRORS and i==len(series)-1,"Unexpected error record")
                role="Scientist" if j<2 else "Reviewer"
                failed=f'{role}, case {i} (control is 0) · {r["error"]}.'
            else:
                require(set(r)=={"v"} and number(r["v"]),"Invalid scalar")
        require(len(series)==n or "error" in series[-1],"Truncated trace")
    if failed:
        return "failed", failed, []
    if results[0]!=results[1] or results[2]!=results[3]:
        return "disputed","An implementation changed on replay.",[]
    rows=[]
    for i,(l,r) in enumerate(zip(results[0],results[2])):
        x,y=l["v"],r["v"]
        agrees=match(x,y)
        passes=None
        if not i:
            target=a["control"]["expected"]
            agrees=agrees and match(x,target) and match(y,target)
        else:
            op=OPS[a["rule"]]
            passes=op(x,a["threshold"])
            agrees=agrees and passes==op(y,a["threshold"])
        rows.append(dict(scientist=x,reviewer=y,agrees=agrees,passes=passes if agrees else None))
    if not rows[0]["agrees"]:
        return "disputed","The control failed. Check the expected value and both programs.",rows
    if not all(r["agrees"] for r in rows):
        return "disputed","The two implementations disagree on a value or a threshold crossing.",rows
    if not all(r["passes"] for r in rows[1:-1]):
        return "refuted","The calculation reproduced. At least one proposed case contradicts the hypothesis.",rows
    if not rows[-1]["passes"]:
        return "challenged","The declared cases passed. The reviewer's additional case breaks the proposed rule.",rows
    return "replicated","Both programs agreed and the rule held on all tested inputs, including the reviewer's case.",rows


def verify(report):
    name=report["id"]
    a=contract.idea(report["idea"], name)
    b=contract.check(report["check"],a)
    require(report["schema"]=="ignition.finding/1" and contract.SHA.fullmatch(report["code"])
            and contract.SHA.fullmatch(report["revision"]) and re.fullmatch("[0-9]{5,20}",report["run"]),
            "Unexpected finding version")
    datetime.datetime.fromisoformat(report["at"])
    state,note,table=assess(a,b,report["traces"])
    require((state,note,table)==(report["status"],report["reason"],report["rows"]),"Finding disagrees with traces")
    return report


def run_trial(a,b,run,code,revision):
    traces=[]
    if b["verdict"]=="test":
        params=[c["x"] for c in [a["control"],*a["cases"],b["stress"]]]
        traces=[execute(p["code"],params) for p in (a,a,b,b)]
    state,note,table=assess(a,b,traces)
    return verify(dict(schema="ignition.finding/1",id=a["id"],idea=a,check=b,status=state,
                 reason=note,rows=table,traces=traces,code=code,revision=revision,run=run,
                 at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")))


def summary(report):
    a=report["idea"]
    return dict(id=a["id"],title=a["title"],focus=a["focus"],consumer=a["consumer"],
                extends=a["extends"],status=report["status"],at=report["at"],
                reason=report["reason"],next=report["check"]["next"])


def load(root):
    issues=[]
    published={}
    waiting=[]
    def issue(name,role,exc):
        label=str(exc) if type(exc)==ValueError else "Invalid or incomplete JSON"
        issues.append(dict(id=name,part=role,reason=label[:170]))
    for slug,file in contract.files(root,"findings").items():
        try:
            report=verify(contract.read(file,130000))
            require(report["id"]==slug, "Filename mismatch")
            published[slug]=report
        except BAD as e:
            issue(slug,"finding",e)
    checks=contract.files(root,"checks")
    for slug,file in contract.files(root,"ideas").items():
        if slug in published:
            continue
        try:
            a=contract.idea(contract.read(file),slug)
            require(not a["extends"] or a["extends"] in published,"Parent finding unavailable")
        except BAD as e:
            issue(slug,"idea",e)
            continue
        b=None
        if slug in checks:
            try:
                b=contract.check(contract.read(checks[slug]),a)
            except BAD as e:
                issue(slug,"check",e)
                continue
        waiting.append(dict(idea=a,check=b))
    return published,waiting,issues


def frontier(root,code,published,waiting,issues):
    history=contract.read(root/"index.json",100_000_000)
    reports=sorted((summary(r) for r in published.values()),key=lambda r:(r["at"],r["id"]))
    todo=[dict(id=r["idea"]["id"],focus=r["idea"]["focus"],title=r["idea"]["title"],
               state="queued" if r["check"] else "needs review") for r in waiting]
    return dict(schema="ignition.frontier/1",runner=code,ranking=agenda.rank(reports,history,todo),
                total=len(reports),recent=reports[-24:][::-1],waiting=todo[:40],issues=issues[-24:])


def encode(data):
    return json.dumps(data,ensure_ascii=True,separators=(",",":"),allow_nan=False)+"\n"


def process(root,dest,run,code,revision):
    require(contract.SHA.fullmatch(revision) and contract.SHA.fullmatch(code) and
            re.fullmatch("[0-9]{5,20}",run), "Missing pins")
    published,waiting,issues=load(root)
    pending=[r for r in waiting if r["check"]]
    priorities={r["id"]:r["score"] for r in frontier(root,code,published,waiting,issues)["ranking"]}
    if pending:
        # A broken dependency must fail the workflow, never masquerade as an experimental result.
        require(execute("return 2*x.a;",[{"a":3}])==[{"v":6}],"QuickJS health check failed")
        selected=max(pending,key=lambda r:priorities.get(r["idea"]["focus"],0))
        report=run_trial(selected["idea"],selected["check"],run,code,revision)
        require(not (root/"findings"/(report["id"]+".json")).exists(),"Finding already exists")
        published[report["id"]]=report
        waiting.remove(selected)
        dest.mkdir(exist_ok=True,parents=True)
        (dest/"finding.json").write_text(encode(report))
        print("Computed",report["id"],report["status"],"with",len(report["rows"]),"rows")
    board=frontier(root,code,published,waiting,issues)
    previous=root/"frontier.json"
    if pending or not previous.exists() or contract.read(previous,1_000_000)!=board:
        dest.mkdir(exist_ok=True,parents=True)
        (dest/"frontier.json").write_text(encode(board))
    print("Completed",len(published),"waiting",len(waiting),"schema issues",len(issues))


if __name__=="__main__":
    process(Path(sys.argv[1]),Path(sys.argv[2]),*sys.argv[3:])
