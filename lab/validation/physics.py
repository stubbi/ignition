"""Conservative reduced x/parallel transport. No observations of the test direction here."""
import numpy as np
from scipy import sparse
from scipy.optimize import least_squares
from scipy.special import erfc
from scipy.sparse.linalg import spsolve
from lab.discovery import transport

# Solve all models on the same measurement-independent grid before unsealing.
GRID = np.arange(-60.,80.001,.1).round(2)


def kernel(x, decay, spread):
    b = spread/(2*decay)
    return 0.5*np.exp(b*b-x/decay)*erfc(b-x/spread)


def launch(rows):
    """Infer the incident narrow and broad contributions from the forward profile."""
    x,y,e = np.array(rows).T
    mx = y.max()
    def residual(p):
        width, spread, center, peak, halo, floor = p
        r = x-center
        return (floor + peak*kernel(r,width,spread) + halo*kernel(r,60,10) - y)/mx
    def trial(width):
        return least_squares(residual,[width,2,0,mx,.15*mx,.05*mx],
            bounds=([1,.8,-6,0,0,0],[24,7,6,6*mx,2*mx,mx]),max_nfev=300,
            ftol=1e-10,xtol=1e-10,gtol=1e-10)
    fitted=min([trial(4),trial(12)],key=lambda p:p.cost)
    if not fitted.success:
        raise ValueError("Forward inversion did not converge")
    return fitted.x.round(5).tolist()


def flux(n,h,d,v):
    """Outward divergence of exponentially fitted face fluxes. Reflecting endpoints."""
    z = v*h/d
    a = v/(-np.expm1(-z)) if v else d/h
    b = a-v
    diag = np.full(n,a+b)
    diag[0],diag[-1] = a,b
    return sparse.diags([-a,diag,-b],[-1,0,1],shape=(n,n),format='csc')/h


def march(width, spread, drift, parallel, loss, resolution, table=None):
    """Steady 2D advection, parallel conduction, perpendicular diffusion and volumetric sink.

    In normalized parallel coordinate s, integral inlet flux is supplied at s=0,
    outlet flux is u at s=1. The finite radial domain extends beyond the readout.
    """
    h,nz = .4/resolution,12*resolution
    nx = round(240/h)
    edges = np.arange(nx+1)*h-80
    x = edges[:-1]+h/2
    source = -width*np.diff(np.exp(-np.maximum(edges,0)/width))/h
    if table is not None:
        from .fields import operator as spatial
        operator,loss=spatial(table,x,width,spread,h,nz)
    else:
        ax = flux(nx,h,spread**2/4,drift)
        az = flux(nz,1/nz,parallel,1.)
        az[-1,-1] += nz
        operator = sparse.kronsum(ax,az,format="csc")
        if loss:
            operator += sparse.eye(nx*nz,format="csc")*loss
    rhs = np.zeros(nx*nz)
    rhs[:nx] = source*nz
    u = spsolve(operator,rhs,permc_spec="COLAMD")
    pred = u[-nx:]
    balance = abs((pred.sum()+(loss*u).sum()/nz)/source.sum()-1)
    residual = np.max(abs(operator@u-rhs))/np.max(rhs)
    if (not np.isfinite(u).all() or u.min() < -1e-9 or balance>1e-8 or residual>1e-8):
        raise ValueError("Heat balance, non-negativity or residual check failed")
    return x,pred,dict(balance=float(balance),residual=float(residual),cells=int(nx*nz))


def forecast(p,law,resolution=1,grid=GRID):
    width,spread,center,peak,halo,floor=p
    r=grid-center
    fraction=law.get("fraction",1.)
    ratio=1+fraction*(law["width"]-1)
    shift=law["drift"]*fraction
    amp=peak*(1+fraction*(law["power"]-1))/ratio
    x,u,tests=march(width*ratio,spread*law.get("spread",1),shift,
                    law["parallel"],law["loss"]*fraction,resolution,law.get("field"))
    # The slowly varying contribution uses the analytic pure-diffusion limit.
    return floor+halo*kernel(r,60,10)+amp*np.interp(r,x,u),tests


def previous(rows,grid=GRID):
    p=transport.fit(rows,"uniform")
    vals,tests=transport.solve([(float(x),0.,1.) for x in grid],p)
    if not tests["ok"]:
        raise ValueError("Baseline failed its numerical check")
    return np.array(vals),p
