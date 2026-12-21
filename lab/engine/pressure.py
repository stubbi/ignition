"""One isolated fixed-boundary test. The parent enforces a wall-clock budget."""
import json
import math
import sys
import time
from pathlib import Path


def simulate(spec, attempts):
    import numpy as np
    from constellaration.geometry.surface_rz_fourier import SurfaceRZFourier
    from constellaration.mhd import ideal_mhd_parameters as par, vmec_settings, vmec_utils
    from constellaration.boozer import boozer
    from constellaration.omnigeneity import qi

    item=next(b for b in json.loads(Path(__file__).with_name("cohort.json").read_text()) if b["id"]==spec["id"])
    b=SurfaceRZFourier.model_validate(item["boundary"])
    p=par.boundary_to_ideal_mhd_parameters(b)
    settings=vmec_settings.vmec_settings_low_fidelity_fixed_boundary(b)
    ns=spec["ns"]
    if spec["refine"]:
        settings.n_poloidal_modes+=2
        settings.max_toroidal_mode+=2
        settings.n_poloidal_grid_points+=8
        settings.n_toroidal_grid_points+=8
    settings.multigrid_steps=[vmec_settings.VmecMultiGridStep(
        n_flux_surfaces=21,force_tolerance=1e-10,n_max_iterations=6000)]
    if ns==61:
        settings.multigrid_steps.append(vmec_settings.VmecMultiGridStep(
            n_flux_surfaces=61,force_tolerance=1e-12,n_max_iterations=8000))
    beta=spec["beta"]
    degree=spec["profile"]
    coeff=np.array([1.,-1.] if degree==1 else [1.,-2.,1.])
    amp=beta*(degree+1)/(8*math.pi*1e-7)
    for _ in range(4):
        p.pressure.coefficients=(amp*coeff).tolist()
        receipt={"amplitude":amp}
        attempts.append(receipt)
        w=vmec_utils.run_vmec(b,p,settings)
        if w.ier_flag or w.ns!=ns or not (math.isfinite(w.betatotal) and w.betatotal>0):
            raise ArithmeticError("invalid equilibrium")
        receipt.update(beta=float(w.betatotal),residuals=[float(w.fsqr),float(w.fsqz),float(w.fsql)])
        if abs(w.betatotal/beta-1)<=.005:
            break
        amp*=beta/w.betatotal
    else:
        raise ArithmeticError("beta calibration failed")
    requested=[.225,.525,.825]
    z=boozer.run_boozer(w,boozer.boozer_settings_from_equilibrium_resolution(w,requested))
    if not np.allclose(z.boozer_normalized_toroidal_flux,requested,rtol=0,atol=1e-10):
        raise ArithmeticError("mismatched Boozer grid")
    sampling=[33,241,161,512] if spec["refine"] else [17,121,81,256]
    cfg=qi.QISettings(n_field_lines=sampling[0],n_toroidal_points=sampling[1],
                      n_field_contours=sampling[2],n_output_toroidal_points=sampling[3])
    outcome={"status":"ok"}
    try:
        q=qi.quasi_isodynamicity_residual(z,cfg)
        residual=np.sum(q.residuals**2,axis=(1,2))
        if not np.all(np.isfinite(residual)):
            raise ValueError("Nonfinite QI")
    except ValueError as err:
        if str(err) not in ("Minimum of B is at the boundary.","Not enough crossings found.","Nonfinite QI"):
            raise
        residual=[None]*3
        outcome=dict(status="qi-unavailable",error="ValueError",reason=str(err))
    surfaces=[]
    for j,s in enumerate([.25,.5,.75]):
        k=int((ns-1)*s)
        parts=[float(v[k]) for v in (w.DShear,w.DWell,w.DCurr,w.DGeod)]
        surfaces.append(dict(s=s,mercier=float(w.DMerc[k]),parts=parts,
                             qi_s=float(z.boozer_normalized_toroidal_flux[j]),qi=None if residual[j] is None else float(residual[j])))
    return dict(**outcome,surfaces=surfaces,flux=float(p.boundary_toroidal_flux),
                modes=[int(w.mpol),int(w.ntor)],sampling=sampling)


if __name__=="__main__":
    spec=json.loads(sys.argv[1])
    start=time.monotonic()
    attempts=[]
    try:
        result=simulate(spec,attempts)
        json.dumps(result,allow_nan=False)
    except (RuntimeError,ArithmeticError,ValueError) as error:
        # Distinguish invalid scientific observations from missing libraries or software failures.
        result=dict(status="unresolved",error=type(error).__name__,reason=str(error).splitlines()[0][:200])
        attempts=[a for a in attempts if all(math.isfinite(x) for x in [a['amplitude'],a.get('beta',0),*a.get('residuals',[])])]
    print("OBSERVATION "+json.dumps(dict(**spec,**result,attempts=attempts,seconds=round(time.monotonic()-start,3)),allow_nan=False))

