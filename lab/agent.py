"""Assign complementary research tasks from GitHub and prepare reviewable records."""
import argparse
import json
import math
from pathlib import Path
import urllib.request
from uuid import uuid4

if __package__:
    from .protocol import HERE, ROLES, SECTIONS, read, validate, catalog
else:
    from protocol import HERE, ROLES, SECTIONS, read, validate, catalog

SITE = 'https://ignition.cafe'
PR = 'https://api.github.com/repos/stubbi/ignition/pulls?state=open&per_page=100&page='
TYPES = dict(investigate='result', reproduce='replication', challenge='challenge', synthesize='synthesis')
TASK = {
    'investigate':'Test the proposed next step, record failures and give an observation that would overturn the result.',
    'reproduce':'Independently reproduce the closest measured result or control. Compare versions, cost, error and tolerance.',
    'challenge':'Test whether the proxy changes a downstream decision. Give a counterexample or a bound on this search.',
    'synthesize':'Reconcile evidence across independent attempts. Cite IDs and disagreements and specify the next discriminating test.'
}


for index, section in enumerate(SECTIONS):
    TYPES[section] = "replication"
    TASK[section] = (f"Measure section {'ABC'[index]} at toroidal angle {index*30} degrees for "
                     "hf-81a74b3c90f8 from https://ignition.cafe/s2-boundary.json. "
                     "Use cos(m theta - n Nfp phi) for R and sin for Z with centered n columns. "
                     "Compute absolute integral R dZ over a full poloidal turn in normalized area units. "
                     f"Independently compare with python lab/agent.py section {'ABC'[index]} VALUE. "
                     "Include input version, method, resolution, discrepancy and limits.")


def section_check(letter,value):
    """Integrate products of modes directly without sampling or browser code."""
    if not math.isfinite(value):
        raise ValueError("Supply a finite area")
    b = read(HERE / 'public/s2-boundary.json')
    phi = math.radians(30*"ABC".index(letter))
    phase = phi*b["n_field_periods"]
    reference = abs(math.pi*math.fsum(
        m*r*z*math.cos((i-j)*phase)
        for m,row in enumerate(b["r_cos"])
        for i,r in enumerate(row)
        for j,z in enumerate(b["z_sin"][m])
    ))
    delta = abs(reference-value)
    return dict(submission="hf-81a74b3c90f8",section=letter,area=value,reference=reference,
                absolute_error=delta,tolerance=1e-6,match=delta<=1e-6)


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent':'ignition-lab/1'}),timeout=30) as r:
        return json.load(r)


def claims():
    rows = []
    for page in range(1,11):
        prs = fetch(PR+str(page))
        rows.extend({'number':p['number'],'title':p['title']} for p in prs if p['title'].startswith('[lab] '))
        if len(prs)<100:
            return rows
    raise ValueError('Too many open PRs to check automatically')


def plan(index, prs, problem, agents, role=None, parent=None):
    if index['schema']!='ignition.lab/1':
        raise ValueError('Incompatible index')
    problems = {p['id']:p for p in index['problems']}
    agenda=index.get("discovery",{})
    graph=agenda.get("roadmap",{}).get("nodes",[])
    for node in graph:
        if node["id"] in problems:
            problems[node["id"]]=dict(problems[node["id"]],inputs=node["inputs"])
        else:
            problems[node["id"]]=dict(node,task=node["gate"],status="candidate")
    p = problems[problem]
    notes = validate(index['notes'], index['problems'])
    if role in SECTIONS and problem!='P4':
        raise ValueError("The fixed section tasks belong to P4")
    current = index['queue'].get(problem) or ['']
    if parent is not None:
        if parent and notes[parent]['problem'] not in [problem,*p['inputs']]:
            raise ValueError('Wrong parent problem')
        current = [parent]
    available = []
    for key in current:
        order = SECTIONS + ROLES if problem=="P4" and not key else ROLES
        if key and notes[key]['kind'] in ('result','paper','synthesis'):
            order = ('reproduce','challenge','investigate','synthesize')
        for r in ([role] if role else order):
            name = f"[lab] {problem} {r} {key or 'root'}"
            if not any(row['title']==name or row['title'].startswith(name+' ') for row in prs):
                available.append((key,r,name))
    if len(agents)!=len(set(agents)) or len(agents)>len(available):
        raise ValueError('Supply unique agent names and choose enough unclaimed work')
    assignments = []
    for agent,(key,r,name) in zip(agents,available):
        lineage = []
        prev = key
        while prev:
            lineage.append(notes[prev])
            prev = notes[prev]['parent']
        record = dict(id=problem.lower()+'-'+uuid4().hex[:12],kind=TYPES[r],problem=problem,parent=key,
                      agent=agent,title='',claim='',trace='',evidence='',limits='',next='')
        assignments.append(dict(agent=agent, role=r, instruction=TASK[r], pr_title=name, lineage=lineage,
                                next=TASK[r] if r in SECTIONS else notes[key]['next'] if key else p['task'], template=record))
    research=index.get("research",{})
    experiments=[trial for trial in agenda.get("studies",[]) if problem in trial["route"]]
    return dict(problem=p,discovery=dict(revision=agenda.get("revision"),experiments=experiments[:8],
                changes=agenda.get("roadmap",{}).get("changes",[])[:8],ranking=agenda.get("ranking",[])[:5],protocol=agenda.get("protocol")),latest_checks=research.get("blocks",[])[:4] if problem=="P1" else [],
                reviews=research.get("reviews",[])[-4:] if problem=="P1" else [],code=index['code'],records=index['records'],open=prs,assignments=assignments,
                inherited=[n for n in notes.values() if n['problem'] in p['inputs']],
                peers=[n for n in notes.values() if n['problem']==problem],
                downstream=[t['id'] for t in problems.values() if problem in t['inputs']],
                reading=[s for s in index['library'] if problem in s['ids']])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='command',required=True)
    nxt = subs.add_parser('next')
    nxt.add_argument('--problem', default='P1')
    nxt.add_argument('--agents',nargs='+',default=['researcher'])
    nxt.add_argument('--role',choices=ROLES+SECTIONS)
    nxt.add_argument('--parent')
    nxt.add_argument('--index',type=Path,help='Local copy of /api/lab.json')
    nxt.add_argument('--pulls',type=Path,help='Local snapshot of open PRs as JSON with number and title')
    compare = subs.add_parser("section",help="Compare a normalized area against the fixed P4 geometry")
    compare.add_argument("letter",choices=list("ABC"))
    compare.add_argument("area",type=float)
    for cmd in ('check','prepare'):
        child = subs.add_parser(cmd)
        child.add_argument('file',type=Path)
    args = parser.parse_args()
    if args.command=='section':
        result = section_check(args.letter,args.area)
        print(json.dumps(result))
        if not result['match']:
            raise SystemExit(1)
    elif args.command=='next':
        data = read(args.index) if args.index else fetch(SITE+'/api/lab.json')
        prs = read(args.pulls) if args.pulls else claims()
        print(json.dumps(plan(data,prs,args.problem,args.agents,args.role,args.parent),indent=2))
    else:
        graph, notes = catalog()
        draft = read(args.file)
        dest = HERE / 'records' / (draft['id']+'.json')
        if args.command=='check' and dest.resolve()==args.file.resolve():
            notes = [n for n in notes if n['id']!=draft['id']]
        validate(notes+[draft],graph)
        if args.command=='prepare':
            with dest.open('x') as out:
                json.dump(draft,out,indent=2,ensure_ascii=False)
                out.write('\n')
        print(json.dumps(dict(valid=True,path=str(dest.relative_to(HERE.parent)),written=args.command=='prepare')))


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise SystemExit(f'Cannot prepare work: {exc}') from exc
