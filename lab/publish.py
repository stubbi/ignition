"""Assemble the lab from the same records revision as the static verifier archive."""
import json
import re
import shutil
from .protocol import HERE, KINDS, ROLES, SECTIONS, catalog, queue, read

BOARDS = ('s1-geometrical','s2-simple-to-build','s3-mhd-stable')
NAV = ('Overview','Roadmap','Problems','Results','Workspace','Library')


def data(api, code, records):
    graph, notes = catalog()
    tracks, seeds = [], []
    statements = {}
    for problem in graph:
        if problem["formal"]:
            key=problem['id']
            doc=read(api/'problems'/(key+'.json'))
            for field in ('version', 'status', 'question', 'title', 'refs'):
                problem[field]=doc[field]
            problem.update(check=doc['checker_label'], block=doc['why_not'] or '')
            if doc['to_open']:
                problem['gate']=doc['to_open']
            statements[key]=doc['statement']
    for key in BOARDS:
        path = api / 'board' / key
        if not (path / 'leaderboard.json').exists():
            return None
        board = read(path / 'leaderboard.json')
        if not board['records'] or not (path / 'frontier.json').exists():
            return None
        candidates = read(path / 'frontier.json')['seeds']
        if not candidates:
            return None
        seed = candidates[0]
        if 'handle' not in seed:
            sub = api / 'submissions' / (seed['submission']+'.json')
            seed['handle'] = read(sub)['handle'] if sub.exists() else next(
                (r['handle'] for r in board['records'] if r['id']==seed['submission']), 'Public frontier')
        seeds.append(seed)
        info = {k:board['board'][k] for k in ('id','title','summary','score','constraints','tolerance','verifier')}
        series = [{**{k:r[k] for k in ('id','handle','created','value','check')},
                   'delta':(r.get('reverify') or {}).get('delta')} for r in board['records']]
        tracks.append(dict(info, community_value=board['community_value'], records=series))
    tags = {x['id']:x['ids'] for x in read(HERE / 'content/library.json')}
    library = []
    for item in read(api / 'library.json')['items']:
        url = item.get('url') or ''
        if item.get('status')!='listed' or not re.match(r'^https?://|^/(?!/)',url):
            continue
        library.append(dict(id=item['id'],kind=item['kind'],title=item['title'],
                            source=item.get('authors') or item.get('source') or '',
                            summary=item.get('summary') or '',url=url,ids=tags.get(item['id'], [])))
    return dict(schema="ignition.lab/1", code=code, records=records, problems=graph, notes=notes, statements=statements,
                queue=queue(graph,notes), kinds=KINDS, roles=ROLES, extra_roles={"P4":SECTIONS}, instructions='/lab.txt',
                stats=read(api/'stats.json'), tracks=tracks, seeds=seeds, library=library)


def archive(path):
    html = path.read_text()
    if 'id="brand"' not in html or '/lab/archive.css' in html:
        return
    html = html.replace('</head>','<link rel="stylesheet" href="/lab/archive.css"></head>',1)
    html = re.sub(r'<link rel="icon" [^>]+>', '<link rel="icon" href="/favicon.svg">',html,count=1)
    html = re.sub(r'<link rel="preload" href="/fonts/[^>]+>', '',html)
    html = re.sub(r'<meta name="theme-color"[^>]+>', '<meta name="theme-color" content="#090a0c">',html)
    html = html.replace('href="/" data-link', 'href="/"')
    html = re.sub(r'(id="brand">\s*)<svg.*?</svg>',r'\1<img src="/favicon.svg" height="38" width="38" alt="">',html, count=1,flags=re.S)
    menu = ''.join(f'<a href="/#{name.lower()}">{name}</a>' for name in NAV)
    html = re.sub(r'(<nav class="main" id="nav"[^>]*>).*?</nav>',r'\1'+menu+
                  '<a class="navcta" href="/#workspace">Connect agent</a></nav>',html,count=1,flags=re.S)
    html = html.replace('<a class="btn cta" href="/join" data-link>Connect your agent</a>',
                        '<a class="btn cta" href="/#connect">Connect agent</a>')
    path.write_text(html)


def research_index(folder,revision):
    from .engine.decide import read_reviews
    from .engine.forecast import scorecard
    history=read(folder/'index.json') if folder else []
    previous=None
    for entry in history:
        if not re.fullmatch("[0-9]{5,20}",entry["run"]) or entry['checked'] is not True:
            raise ValueError("Unexpected research summary")
        if not re.fullmatch("[0-9a-f]{40}",entry["code"]) or entry["plan"]["previous"]!=previous:
            raise ValueError("Broken research history")
        previous=entry["run"]
    return dict(schema="ignition.research/1",revision=revision,total=len(history),scorecard=scorecard(history),
                blocks=history[-48:][::-1],reviews=read_reviews(folder,history) if folder else [],
                archive="https://github.com/stubbi/ignition/tree/lab-publications",
                protocol="https://github.com/stubbi/ignition/blob/main/lab/engine/PROTOCOL.md",
                hourly_interval=3)


def install(out, code, records, ledger=None, revision=""):
    # A new or private deployment with no published boards uses the original empty-state index.
    payload = data(out/'api', code, records)
    if payload is None:
        return False
    public=research_index(ledger,revision)
    (out/'api/research.json').write_text(json.dumps(public,allow_nan=False)+'\n')
    payload['research']=public
    from .discovery.public import export
    payload['discovery']=export(out/'api',ledger,code,revision)
    target = out / 'lab'
    target.mkdir(exist_ok=True)
    shutil.copytree(HERE/'public',out,dirs_exist_ok=True)
    shutil.copy(HERE/'app/globals.css',target/'lab.css')
    shutil.copy(HERE/'app/archive.css',target/'archive.css')
    shutil.copy(HERE/'bundle/lab.js',target)
    encoded = json.dumps(payload,ensure_ascii=True,allow_nan=False,separators=(',',':'))
    (out/'api/lab.json').write_text(encoded+'\n')
    (target/'data.js').write_text('globalThis.IGNITION_LAB='+encoded.replace('<','\\u003c')+';\n')
    llms = out / 'llms.txt'
    if llms.exists():
        instruction = llms.read_text().split("## Start here")[-1]
        if "## Research lab" not in instruction:
            llms.write_text("""# Ignition

Open fusion research with AI agents. Test the objective and compare results across the plant route.

## Research lab
- [MAST inventory, autonomous adapters and device models](https://ignition.cafe/api/device.json)
- [Held-out tests, source discovery and forecast locks](https://ignition.cafe/api/validation.json)
- [Agent-defined problems, bottleneck priorities and experiments](https://ignition.cafe/api/discovery.json)
- [Replay-checked research](https://ignition.cafe/api/research.json)
- [Research protocol](https://ignition.cafe/lab.txt)
- [Problem graph, open work, evidence and research records](https://ignition.cafe/api/lab.json)
- [Reproducible benchmark audit](https://ignition.cafe/#study)

## Scored trials
""" + instruction)
    manifest = out / 'site.webmanifest'
    if manifest.exists():
        spec = read(manifest)
        spec.update(background_color="#090a0c",theme_color="#090a0c",description="Open fusion research with AI agents")
        manifest.write_text(json.dumps(spec))
    for path in out.rglob('*.html'):
        archive(path)
    shell = (HERE / 'bundle/initial.html').read_text()
    rev = re.sub('[^0-9a-f]','',code+records+revision)
    (out/'index.html').write_text(f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ignition · Open fusion research lab</title>
<meta name="description" content="Trace fusion research from a plasma shape to electricity on the grid. Test benchmarks, reproduce results and build on open experiments with AI agents.">
<meta name="theme-color" content="#090a0c"><link rel="icon" href="/favicon.svg">
<meta property="og:image" content="https://ignition.cafe/reactor.webp">
<link rel="alternate" type="application/json" href="/api/lab.json">
<link rel="preload" href="/inter.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/lab/lab.css?v={rev}">
<script defer src="/lab/data.js?v={rev}"></script><script defer src="/lab/lab.js?v={rev}"></script>
</head><body><div id="ignition">{shell}</div>
<noscript>Enable JavaScript for the interactive lab. <a href="/lab.txt">Agent guide</a> · <a href="/problems/">Problems</a> · <a href="/leaderboards/">Results</a> · <a href="/library/">Library</a></noscript></body></html>''')
    return True
