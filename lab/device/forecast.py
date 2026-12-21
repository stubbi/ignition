"""Model selection uses exposed pulses only. Every blind shot gets the same rule."""
import numpy as np
from scipy.ndimage import gaussian_filter1d
from lab.discovery import transport
from lab.validation import physics
from .contract import require, execute, TRAIN

N=10
M=32
NAMES=("transport","agent","observer","local","damped","learned","memory","lag16","trend16","assimilation","coherent")


def history(block):
    x=np.array(block["x"])
    t,q=block["time"][-M:],block["flux"][-M:]
    dt=float(np.median(np.diff(t)))
    require(0<dt<.01 and np.max(np.abs(np.diff(t)/dt-1))<.01,"Nonuniform time base")
    return x,t,q,dt


def profiles(x,q):
    # The target radius is NOT an outer-midplane coordinate. Refit both shapes
    # on the surface, centering and rescaling identically from the past alone.
    recent=q[-N:].mean(0)
    center=x[recent.argmax()]
    scale=max(7.5,float(max(abs(x-center)))/52)
    radial=(x-center)/scale
    rows=list(zip(radial,recent,np.ones(len(x))))
    p=transport.fit(rows,"uniform")
    baseline,old=transport.solve(rows,p)
    require(old["ok"],"Original mesh check failed")
    launch=physics.launch(rows)
    law=dict(width=1.,power=1.,spread=1.,drift=0.,parallel=.04,loss=0.)
    coarse,_=physics.forecast(launch,law,2,radial)
    fine,check=physics.forecast(launch,law,4,radial)
    check["mesh"]=float(max(abs(fine-coarse))/max(fine))
    require(check["mesh"]<.01,"Unresolved transport")
    return np.array(baseline),fine,dict(centerMm=float(center),scale=scale,oldFit=p,fit=launch,
                                        original=old,transport=check)


def features(q):
    # Pool histories from different radii without using shot identifiers or future times.
    smooth=lambda a,w:gaussian_filter1d(a,w,mode="nearest")
    ref=q[-N:].mean(0)
    latest=q[-3:].mean(0)
    diff=latest-q[-9:-3].mean(0)
    older=q[-20:-10].mean(0)-q[-30:-20].mean(0)
    amp=max(.02,float(np.max(abs(ref))))
    return np.stack([ref,latest-ref,diff,older,ref-q[-20:-10].mean(0),
                     smooth(ref,1)-ref,smooth(ref,4)-ref,smooth(ref,12)-ref,
                     smooth(diff,2),smooth(diff,8),smooth(older,8),
                     np.gradient(smooth(ref,2)),np.gradient(smooth(ref,7)),
                     np.ones_like(ref)*np.mean(diff),np.ones_like(ref)*np.mean(older)],axis=1)/amp,amp


def examples(q):
    # Sliding development windows end at least ten frames before the end of each run.
    grams=[]
    for i in range(M,len(q)-N+1,4):
        u=q[i-M:i]
        a,amp=features(u)
        target=(q[i:i+N].mean(0)-u[-N:].mean(0))/amp
        grads=np.column_stack([a,target])
        grams.append(np.einsum("ni,nj->ij",grads,grads))
    return np.mean(grams,axis=0)


def weights(grams):
    g=np.mean(grams,axis=0)
    return np.linalg.solve(g[:-1,:-1]+np.eye(len(g)-1)*.025,g[:-1,-1])


def coherent(q,lag,trend,trust,scatter):
    # Fast shape and slower amplitude. A noisy spatial trace cannot establish motion.
    low=lambda u: gaussian_filter1d(u,2)
    amplitude=max(1.e-10,float(max(abs(lag))))
    core=low(lag)/amplitude
    energy=np.linalg.norm(gaussian_filter1d(lag,3))/(np.linalg.norm(lag)+1.e-10)
    moving=lag+.5*trust*trend
    shape=moving+(q[-6:].mean(0)-moving)*energy**4
    ratio=np.clip(max(q[-12:].mean(0))/max(1.e-10,max(shape)),.7,1.3)-1
    # Carry forward only a limited, coherent source change across two windows.
    delta=(max(low(lag))-max(low(q[-32:-16].mean(0))))/amplitude
    velocity=np.clip(delta,-.2,.2)*max(0.,1-2*abs(delta))
    noise=np.sqrt(np.mean(scatter[core>.5]**2))/amplitude if np.any(core>.5) else 1.
    confidence=1/(1+(noise/.25)**4)
    return shape*(1+ratio*energy**4)+velocity*confidence*np.maximum(0,low(lag))


def thermal(h,adaptive,solved):
    """Use the native diffusion response to separate persistent local structure from motion."""
    recent=h[-6:].mean(0)
    lag=h[-16:].mean(0)
    delta=lag-h[:16].mean(0)
    gain=np.sum(delta*lag)/(np.sum(lag**2)+1.e-12)
    footprint=gaussian_filter1d(recent,2.)
    core=np.clip(2*footprint/(max(abs(recent))+1.e-10),0.,1.)
    coherence=np.sum(footprint**2)/(np.sum(recent**2)+1.e-12)
    sharp=recent-solved
    variance=h[-12:].var(0)
    stability=sharp**2/(sharp**2+variance+1.e-12)
    change=.5*np.clip(gain,-.16,.16)*np.exp(-abs(gain)*2)
    rapid=h[-3:].mean(0)
    activity=(solved-gaussian_filter1d(h[-12:-6].mean(0),1))**2
    weight=coherence**2*(1-stability)*(1-core)*activity/(activity+variance+1.e-12)
    fast=h[-4:].mean(0)-h[-12:-4].mean(0)
    evidence=fast**2/(fast**2+variance+1.e-12)
    return (adaptive+.8*weight*(rapid-adaptive)+change*core*np.maximum(recent,0)*coherence
            +coherence*stability*evidence*fast)


def forecast(block,body,beta):
    x,t,q,dt=history(block)
    baseline,prior,checks=profiles(x,q)
    smooth=lambda a:gaussian_filter1d(a,1.15,mode="nearest")
    recent=q[-N:].mean(0)
    # Assimilate the local discrepancy, including signed background offsets.
    # Exponential memory reduces delay without extrapolating unconstrained transients.
    local=np.average(q[-10:],axis=0,weights=np.exp(np.arange(-10,0)/3.2))
    velocity=smooth(q[-4:].mean(0)-q[-10:-4].mean(0))
    spatial=prior+.95*smooth(local-prior)+.05*(local-prior)
    xx,amp=features(q)
    learned=recent+amp*np.sum(xx*beta,axis=1)
    # A finite memory offset relative to the 2D prediction. Reduce the trend
    # where it is small compared with the last 16 frames of fluctuation.
    lag=q[-16:].mean(0)
    trend=gaussian_filter1d(q[-4:].mean(0)-q[-10:-4].mean(0),3)
    scatter=q[-16:].std(0)
    trust=trend**2/(trend**2+scatter**2+1.e-12)
    residual=lag-prior
    gain=1/(1+.08*scatter**2/(residual**2+scatter**2+1.e-12))
    adaptive=coherent(q,lag,trend,trust,scatter)
    additional={}
    if "native" in block:
        response=thermal(q,adaptive,np.asarray(block["native"]))
        additional=dict(thermal=response.tolist(),native=block["native"],nativeTau=block["nativeTau"],adaptive=adaptive.tolist())
    custom=execute(body,dict(radiusMm=x.tolist(),history=q.tolist(),dt=dt,horizon=N,
                             original=baseline.tolist(),transport=prior.tolist(),**additional))
    require(isinstance(custom,list) and len(custom)==len(x) and
            all(type(v) in (float,int) and abs(v)<=10000 for v in custom),"Invalid observer output")
    preds=dict(original=baseline,persistence=recent,transport=prior,agent=np.array(custom),
               observer=spatial,local=local,damped=spatial+.35*velocity,learned=learned,
               memory=.55*learned+.45*spatial,lag16=lag,trend16=lag+.25*trend,
               assimilation=prior+gain*residual+.5*trust*trend,
               coherent=adaptive)
    if "native" in block:
        preds["thermal"]=response
    return {k:v.round(9).tolist() for k,v in preds.items()},checks


def test_data(block):
    return dict(times=block["time"][:N].tolist(),frames=block["flux"][:N].tolist(),
                indices=block["rawRows"][:N].tolist(),hashes=block["hashes"])


def select(blocks,body):
    from .record import metrics
    require(set(blocks)==set(TRAIN),"Changed development cohort")
    grams={n:examples(np.concatenate([left["flux"],right["flux"]])) for n,(left,right) in blocks.items()}
    results=[]
    for n,(left,right) in blocks.items():
        w=weights([g for j,g in grams.items() if j!=n])
        curves,_=forecast(left,body,w)
        results.append(dict(shot=n,stats=metrics(left["x"],curves,test_data(right))))
    def loss(k):
        rows=[z["stats"][k] for z in results]
        return round(float(np.mean([abs(v["peakError"])+v["rmse"]/v["peakMeasured"] for v in rows])),9)
    losses={k:loss(k) for k in results[0]["stats"]}
    labels=NAMES+(("thermal",) if "thermal" in losses else ())
    winner=min(labels,key=lambda k:(losses[k],k))
    return dict(folds=results,losses=losses,winner=winner,coefficients=weights(list(grams.values())).tolist())


def lock_one(block,observer,model):
    _,t,q,dt=history(block)
    curves,checks=forecast(block,observer,np.array(model["coefficients"]))
    return dict(shot=block["shot"],x=block["x"],end=float(t[-1]),dt=dt,times=t.tolist(),
                history=q.tolist(),indices=block["rawRows"][-M:].tolist(),
                checks=checks,metadata=block["metadata"],hashes=block["hashes"],
                layout=block["layout"],future=block["future"],original=curves["original"],
                persistence=curves["persistence"],repair=curves[model["winner"]],
                incumbent=curves["thermal" if block.get("matchedThermal") else "coherent" if "native" in block else "assimilation"],
                challenger=curves["agent"],**({"native":block["native"]} if "native" in block else {}))
