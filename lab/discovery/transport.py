"""One-dimensional transport of parallel heat flux on the TCV outer-midplane coordinate."""
from functools import lru_cache
import hashlib
import json
from math import erfc, exp, floor, fsum, sqrt
from pathlib import Path

DATA = Path(__file__).with_name("tcv") / "profiles.json"
SHA = "a330901fbdf8a14f6da8947247b9424831986a8f2a82f98deb205e7e4727ad53"
MODEL = "tcv-ir-v1"


@lru_cache(maxsize=1)
def measurements():
    raw = DATA.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("Unrecognized TCV profile revision")
    return json.loads(raw)


def green(x, decay, spread):
    """Infinite-domain convolution of a one-sided exponential with a heat kernel."""
    half = spread / (2 * decay)
    return 0.5 * exp(half**2 - x / decay) * erfc(half - x / spread)


def fit(rows, weighting):
    """Variable projection. The fitter accepts only the calibration profile."""
    points = [(x,y,1/e**2 if weighting == "uncertainty" else 1.) for x,y,e in rows]
    sw = fsum(w for _,_,w in points)
    sy = fsum(y*w for _,y,w in points)

    def loss(shape):
        decay, spread, center = shape
        if not (1 <= decay <= 12 and 0.8 <= spread <= 6 and -6 <= center <= 6):
            return float("inf"), 0., 0.
        f = [green(x-center, decay, spread) for x,_,_ in points]
        sf = fsum(w*z for z,(_,_,w) in zip(f,points))
        sfy = fsum(w*z*y for z,(_,y,w) in zip(f,points))
        sff = fsum(w*z*z for z,(_,_,w) in zip(f,points))
        scale = max(0., (sfy-sf*sy/sw)/(sff-sf*sf/sw))
        bg = (sy-scale*sf)/sw
        if bg < 0:
            bg, scale = 0., max(0.,sfy/sff)
        return fsum(w*(bg+scale*z-y)**2 for z,(_,y,w) in zip(f,points)),scale,bg

    params = min(((d,s,c) for d in (2,4,6,8,10) for s in (1,2,4,6)
                  for c in (-4,-2,0,2,4)),key=loss)
    best = loss(params)
    for i in range(14):
        for _ in range(32):
            prior = best
            for j in range(3):
                for sign in (-1,1):
                    alt = list(params)
                    alt[j] += sign * 2.**(-i)
                    trial = loss(alt)
                    if trial < best:
                        params, best = alt, trial
            if best == prior:
                break
    return dict(decayMm=params[0], spreadMm=params[1], centerMm=params[2],
                amplitude=round(best[1],10), background=round(best[2],10))


@lru_cache(maxsize=48)
def evolve(decay, spread, dx, steps):
    """Cell averages, Neumann ends. Two implicit half steps smooth the launch discontinuity."""
    n = round(180/dx)
    origin = round(80/dx)
    u = [0.]*origin + [decay/dx*(exp(-j*dx/decay)-exp(-(j+1)*dx/decay))
                       for j in range(n-origin)]
    mass = fsum(u)
    # Interior diffusion operator D=S²/4, one unit of parallel transit time.
    r = spread**2 / (8 * steps * dx**2)
    inv = [1/(1+r)]
    for j in range(1,n):
        inv.append(1/((1+r if j==n-1 else 1+2*r) - r*r*inv[-1]))
    v = [0.]*n
    for step in range(steps+1):
        alpha = 0 if step < 2 else r
        v[0] = (u[0]+alpha*(u[1]-u[0]))*inv[0]
        for j in range(1,n-1):
            v[j] = (u[j]+alpha*(u[j-1]-2*u[j]+u[j+1])+r*v[j-1])*inv[j]
        v[-1] = (u[-1]+alpha*(u[-2]-u[-1])+r*v[-2])*inv[-1]
        for j in range(n-2,-1,-1):
            v[j] += r*inv[j]*v[j+1]
        u,v = v,u
    return tuple(u),abs(fsum(u)/mass-1),min(u)


def solve(rows, p):
    def on_mesh(h,steps):
        cells,drift,low = evolve(p["decayMm"],p["spreadMm"],h,steps)
        def sample(x):
            z = (x-p["centerMm"]+80)/h-0.5
            i = floor(z)
            return p["background"]+p["amplitude"]*(cells[i]+(z-i)*(cells[i+1]-cells[i]))
        return [sample(x) for x,_,_ in rows],drift,low

    coarse,m1,l1 = on_mesh(.10,60)
    fine,m2,l2 = on_mesh(.05,120)
    exact = [p["background"]+p["amplitude"]*green(x-p["centerMm"],p["decayMm"],
                                                  p["spreadMm"]) for x,_,_ in rows]
    peak = max(exact)
    diff = lambda a,b: max(abs(x-y) for x,y in zip(a,b))/peak
    checks = dict(gridDelta=diff(coarse,fine), kernelDelta=diff(fine,exact),
                  massDrift=max(m1,m2), minimum=min(l1,l2))
    checks["ok"] = (checks["gridDelta"] < .005 and checks["kernelDelta"] < .002 and
                    checks["massDrift"] < 1e-8 and checks["minimum"] >= -1e-10)
    return fine,checks


def score(rows, pred):
    residuals = [q-y for q,(_,y,_) in zip(pred,rows,strict=True)]
    z = [v/e for v,(_,_,e) in zip(residuals,rows)]
    peak = max(y for _,y,_ in rows)
    rms = lambda xs: sqrt(fsum(v*v for v in xs)/len(xs))
    return dict(n=len(rows),rmse=rms(residuals),weightedRms=rms(z),peakMeasured=peak,
                peakPredicted=max(pred),peakError=max(pred)/peak-1,
                within=sum(abs(v)<=1 for v in z))


def describe(v):
    # Quantize numerical output below measurement precision for cross-host replay.
    if isinstance(v,float):
        return round(v,9)
    if isinstance(v,dict):
        return {k:describe(x) for k,x in v.items()}
    if isinstance(v,list):
        return [describe(x) for x in v]
    return v


def evaluate(plan, perturb):
    data = measurements()["fields"]
    train = plan["train"]
    test = "reversed" if train=="forward" else "forward"
    calibration = data[train]["rows"]
    p = fit(calibration,plan["fit"])
    target = data[test]["rows"]
    q = dict(p, spreadMm=p["spreadMm"]*plan["spreadRatio"],
             decayMm=p["decayMm"]*plan["decayRatio"], centerMm=p["centerMm"]+plan["shiftMm"],
             amplitude=p["amplitude"] / plan["decayRatio"])
    out = {}
    for name,rows,params in (("calibration",calibration,p),("baseline",target,p),
                             ("prediction",target,q),("stress",target,dict(q,centerMm=q["centerMm"]+perturb))):
        y,checks = solve(rows,params)
        out[name] = dict(params=params,checks=checks,values=y,metrics=score(rows,y))
    return describe(dict(schema="ignition.tcv/1",sha256=SHA,train=train,test=test,**out))


def decide(result):
    if not all(result[key]["checks"]["ok"] for key in ("calibration","baseline","prediction","stress")):
        return "unresolved","Numerical checks failed. Withhold the experimental decision."
    def within(key):
        m = result[key]["metrics"]
        return m["weightedRms"]<=2 and abs(m["peakError"])<=.20
    if not within("calibration"):
        return "poor fit","The simulation misses the calibration profile. A transfer claim is unsupported."
    if not within("prediction"):
        return "miss","The simulation passed numerical checks but missed the other field direction."
    if not within("stress"):
        return "sensitive","The comparison met both limits only before the reviewer’s shift."
    return "within","Both comparisons met the declared error limits on these public profiles."
