"""One-way native solver interfaces. Guests never receive OS or package handles."""
import contextlib
import hashlib
import io
import math
import os
import tempfile
import warnings
from pathlib import Path
from .contract import require, execute, keys, number

FREEGS="5b41fe5565ff8077bf8139051c80c69416fc9b86"
PROCESS="649b844f09b164eedbab4230195de2399168a644"
DECK="b8cd4915e02a5f61266221c0774c773cd78c9e5dbe16705fd891e46e83fe6c48"


def equilibrium(n,rtol):
    import freegs
    import numpy as np
    # Public reference from FreeGS 03-mast.py, with a tighter stopping rule.
    eq=freegs.Equilibrium(tokamak=freegs.machine.MAST(),Rmin=.1,Rmax=2.,Zmin=-2.,Zmax=2.,nx=n,ny=n)
    profile=freegs.jtor.ConstrainPaxisIp(eq,3000.,700000.,.4)
    constraint=freegs.control.constrain(xpoints=[(.7,z) for z in (-1.1,1.1)],gamma=1e-12,
        isoflux=[(.7,z,1.45,0.) for z in (-1.1,1.1)])
    constraint(eq)
    _,rel=freegs.solve(eq,profile,constraint,show=False,convergenceInfo=True,rtol=rtol)
    flux=eq.psi()
    require(np.isfinite(flux).all() and rel[-1]<rtol and abs(eq.plasmaCurrent()/700000-1)<1e-4,
            "FreeGS did not converge")
    return dict(mesh=n,volumeM3=float(eq.plasmaVolume()),betaP=float(eq.poloidalBeta()),
                currentA=float(eq.plasmaCurrent()),relativeChange=float(rel[-1]),iterations=len(rel),
                axis=float(eq.psi_axis),edge=float(eq.psi_bndry),flux=flux.round(8).tolist())


def plant(path):
    raw=Path(path).read_bytes()
    require(hashlib.sha256(raw).hexdigest()==DECK,"PROCESS reference input changed")
    prev=os.getcwd()
    with tempfile.TemporaryDirectory() as work, warnings.catch_warnings(record=True) as caught:
        try:
            os.chdir(work)
            from process.main import SingleRun
            dat=Path(work)/"IN.DAT"
            dat.write_bytes(raw)
            run=SingleRun(str(dat))
            with contextlib.redirect_stdout(io.StringIO()):
                run.run()
            d=run.data
            h=d.heat_transport
            result=dict(grossMW=float(h.p_plant_electric_gross_mw),netMW=float(h.p_plant_electric_net_mw),
                        recircMW=float(h.p_plant_electric_recirc_mw),fusionMW=float(d.physics.p_fusion_total_mw),
                        separatrixMW=float(d.physics.p_plasma_separatrix_mw),
                        divertorMW=float(d.power.p_div_heat_deposited_mw))
            require(all(number(v) for v in result.values()) and result["grossMW"]>0,
                    "Nonfinite PROCESS outputs")
            log=Path("process.log").read_text().splitlines()
            messages=sorted(set(l[:400] for l in log if " - ERROR - " in l or " - WARNING - " in l))
            numeric=sorted(set(str(w.message)[:160] for w in caught if issubclass(w.category,RuntimeWarning)))
            return result,dict(messages=messages[:30],numeric=numeric[:20],
                               errors=sum(" - ERROR - " in l for l in log))
        finally:
            os.chdir(prev)


def extract(program,data,pairs):
    values=execute(program,data)
    keys(values,"value reference")
    def matches(v):
        return all(number(values[k]) and math.isclose(values[k],w,abs_tol=1e-9,rel_tol=1e-7)
                   for k,w in zip(("value","reference"),v))
    name=next((k for k in pairs if matches(pairs[k])),None)
    require(name,"Binding does not reproduce an accepted native observable")
    return dict(**values,observable=name)


def run(engines,deck):
    result={}
    for binding in engines:
        name=binding["name"]
        if name=="freegs":
            cfg=execute(binding["configure"],dict(meshes=[33,65,129]))
            keys(cfg,"coarse fine rtol")
            require((cfg["coarse"],cfg["fine"]) in ((33,65),(65,129)) and
                    number(cfg["rtol"]) and .00005<=cfg["rtol"]<=.0005,"Invalid equilibrium setup")
            native={k:equilibrium(cfg[k],cfg["rtol"]) for k in ("coarse","fine")}
            grid=native["fine"].pop("flux")
            native["coarse"].pop("flux")
            delta=abs(native["fine"]["volumeM3"]/native["coarse"]["volumeM3"]-1)
            require(delta<.03,"Volume mesh dependence exceeds 3 percent")
            value=extract(binding["reduce"],native,
                          {k:(native["fine"][k],native["coarse"][k]) for k in ("volumeM3","betaP")})
            result[name]=dict(config=cfg,revision=FREEGS,native=native,diagnostics=dict(volumeChange=delta),
                              value=value,grid=grid)
        elif name=="process":
            cfg=execute(binding["configure"],dict(cases=["large_tokamak_eval"]))
            require(cfg=={"case":"large_tokamak_eval"},"Unknown native deck")
            data,diagnostics=plant(deck)
            gross,net,recirc=[data[k+"MW"] for k in ("gross","net","recirc")]
            require(abs(gross-net-recirc)<.001,"Electric accounting does not close")
            value=extract(binding["reduce"],data,dict(netMW=(net,gross-recirc),
                          fraction=(recirc/gross,1-net/gross)))
            result[name]=dict(config=cfg,revision=PROCESS,native=data,diagnostics=diagnostics,
                              value=value,deck=DECK)
    return result
