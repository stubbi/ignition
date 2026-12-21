"""Variable-coefficient conservative transport for spatially resolved agent closures."""
import numpy as np
from scipy import sparse
from scipy.interpolate import RegularGridInterpolator
from .protocol import require, number

RADIUS=(-4.,-2.,-1.,0.,.5,1.,2.,4.,8.)
DISTANCE=(0.,.25,.5,.75,1.)
LIMITS=((.25,4.),(-3.,3.),(.015,.3),(0.,.6))


def verify(table):
    require(len(table)==len(RADIUS)*len(DISTANCE) and
            all(len(row)==4 and all(number(x) and lo<=x<=hi
                for x,(lo,hi) in zip(row,LIMITS)) for row in table),"Invalid coefficient field")
    return table


def construct(code,inputs,law):
    from lab.discovery.runner import execute
    cases=[dict(inputs,**{"r":r,"s":s,"term":i,"bulkDrift":law["drift"],
                "bulkLoss":law["loss"],"bulkParallel":law["parallel"]})
           for s in DISTANCE for r in RADIUS for i in range(4)]
    first,second=(execute(code,cases,isolated=True) for _ in range(2))
    require(first==second and len(first)==len(cases) and all("v" in z for z in first),
            "Spatial transport program failed replay")
    return verify(np.array([z["v"] for z in first]).reshape(-1,4).tolist())


def face(a,b,d,v,h,n):
    # A single shared flux enters adjacent control volumes with opposite signs.
    t=v*h/d
    f=np.divide(v,-np.expm1(-t),out=d/h,where=t!=0)/h
    g=f-v/h
    return sparse.coo_matrix((np.concatenate([f,-f,-g,g]),
            (np.concatenate([a,b,a,b]),np.concatenate([a,a,b,b]))),shape=(n,n)).tocsc()


def operator(table,x,width,spread,h,nz):
    nx,n=len(x),len(x)*nz
    interp=RegularGridInterpolator((DISTANCE,RADIUS),np.array(verify(table)).reshape(len(DISTANCE),len(RADIUS),4))
    radial=np.clip(x/width,RADIUS[0],RADIUS[-1])
    s=(np.arange(nz)+.5)/nz
    diff,drift,parallel,loss=interp(np.stack(np.meshgrid(s,radial,indexing="ij"),axis=-1)).transpose(2,0,1)
    def harmonic(a,b):
        return 2*a*b/(a+b)
    grid=np.arange(n).reshape(nz,nx)
    i=grid[:,:-1].ravel()
    j=grid[:-1].ravel()
    radial=face(i,i+1,harmonic(diff[:,1:],diff[:,:-1]).ravel()*spread**2/4,
                ((drift[:,1:]+drift[:,:-1])/2).ravel(),h,n)
    along=face(j,j+nx,harmonic(parallel[1:],parallel[:-1]).ravel(),np.ones(len(j)),1/nz,n)
    diagonal=loss.ravel().copy()
    diagonal[-nx:]+=nz
    return radial+along+sparse.diags(diagonal,format="csc"),loss.ravel()
