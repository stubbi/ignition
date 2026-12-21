"""Paired archive replay. Policies see features and revealed outcomes only."""
from collections import Counter
import json
from pathlib import Path
import numpy as np

CORPUS=Path(__file__).with_name("cohort.json")
BANDS={"elongation":(4.78,5.04),"mirror":(.198,.2019),"gradient":(10.,14.4)}
POLICIES=("transfer","cold","uniform","shuffled")
BUDGET=16
REPEATS=24


def draw(seed,axis):
    return round(float(np.random.default_rng(seed).uniform(*BANDS[axis])),7)


def pools():
    rows=json.loads(CORPUS.read_text())
    source=[r for r in rows if r["track"]=="s1"]
    authors={r["who"] for r in source}
    target=[r for r in rows if r['track']=="s2" and r["who"] not in authors]
    return source,target


def kernel(source,target):
    # The unlabelled target geometry is public. Normalize using feature statistics only.
    x=np.array([r['features'] for r in source+target],dtype=float)
    x=x/np.maximum(np.std(x,axis=0),.05)
    d2=np.sum((x[:,None,:]-x[None,:,:])**2,axis=-1)
    k=np.exp(-d2/40.)
    m=len(source)
    # Kernel ridge projection of S1 elongation preference into the target pool.
    project=np.linalg.solve(k[:m,:m]+.1*np.eye(m),k[:m,m:]).T
    return project,k[m:,m:]


def policy(k,prior,order,oracle,random=False):
    """Gaussian process upper confidence search with an observation noise floor."""
    ids=[]
    values=[]
    for i in range(BUDGET):
        if i<2 or random:
            take=order[i]
        else:
            c=k[:,ids]
            alpha=np.linalg.solve(c[ids,:]+.15*np.eye(i),c.T)
            mean=prior+np.einsum('i,ij->j',np.array(values)-prior[ids],alpha)
            sigma=np.sqrt(np.clip(1.-np.sum(c*alpha.T,axis=1),0.,1.))
            score=mean+.55*sigma
            if not np.all(np.isfinite(score)):
                raise ArithmeticError('nonfinite acquisition')
            score[ids]=-np.inf
            take=int(np.argmax(np.round(score,10)))
        ids.append(int(take))
        values.append(oracle(int(take)))
    return ids


def delta(candidate,baseline,bootstrap):
    paired=np.subtract(candidate,baseline)
    means=np.mean(paired[bootstrap],axis=1)
    return dict(mean=round(float(np.mean(paired)),4),
                interval=np.round(np.percentile(means,[2.5,97.5]),4).tolist())


def replay(source,target,seed,axis,limit):
    project,k=kernel(source,target)
    labels=np.array([r['elongation'] for r in source])
    labels=(labels.mean()-labels)/max(labels.std(),1e-8)
    def predict(y):
        scores=np.einsum('ij,j->i',project,y)
        return .5+.18*np.clip((scores-scores.mean())/max(scores.std(),1e-8),-2,2)
    truth=np.array([int(r["feasible"] and (r[axis]>=limit if axis=="gradient" else r[axis]<=limit)) for r in target])
    traces=[]
    for n in range(REPEATS):
        rng=np.random.default_rng([seed,n])
        order=rng.permutation(len(target))
        cold=np.full(len(target),.5)
        priors=dict(transfer=predict(labels),cold=cold,uniform=cold,shuffled=predict(rng.permutation(labels)))
        traces.append({name:policy(k,priors[name],order,lambda j: truth[j],name=="uniform") for name in POLICIES})
    scores={}
    counts={}
    for name in POLICIES:
        ids=np.array([t[name] for t in traces])
        hits=truth[ids]
        counts[name]=hits.sum(axis=1)
        first=[next((j+1 for j,v in enumerate(row) if v),None) for row in hits]
        scores[name]=dict(hits={str(m):round(float(hits[:,:m].sum(axis=1).mean()),4) for m in (4,8,16)},
            misses=first.count(None),first=first,authors=round(float(np.mean([
                len({target[i]["who"] for i in row if truth[i]}) for row in ids])),4))
    bootstrap=np.random.default_rng([seed,99]).integers(0,REPEATS,(4096,REPEATS))
    differences={n:delta(counts['transfer'],counts[n],bootstrap) for n in POLICIES[1:]}
    return dict(size=len(target),pool=[r['id'] for r in target],truth=truth.tolist(),traces=traces,
                scores=scores,differences=differences,advantage=all(v["interval"][0]>0 for v in differences.values()))


def run(seed,axis):
    source,target=pools()
    limit=draw(seed,axis)
    drop=Counter(r["who"] for r in target).most_common(1)[0][0]
    primary=replay(source,target,seed,axis,limit)
    stress=replay(source,[r for r in target if r['who']!=drop],seed,axis,limit)
    decision="provisional advantage" if primary['advantage'] and stress['advantage'] else (
        "advantage challenged" if primary['advantage'] else "no robust advantage")
    return dict(axis=axis,threshold=limit,seed=seed,source_count=len(source),primary=primary,
                critic=stress,omitted_author=drop,decision=decision)
