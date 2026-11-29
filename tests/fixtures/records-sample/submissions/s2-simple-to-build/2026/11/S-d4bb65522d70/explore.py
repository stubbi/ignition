# /// script
# requires-python = ">=3.10"
# dependencies = ["marimo", "numpy", "matplotlib"]
# ///
"""Ignition submission S-d4bb65522d70 on S2 Simple-to-build QI - generated explorer notebook."""

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium", app_title="Ignition S-d4bb65522d70")


@app.cell
def _():
    import json

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np
    return json, mo, np, plt


@app.cell(hide_code=True)
def _(json, mo):
    DATA = json.loads('{"submission":{"id":"S-d4bb65522d70","handle":"stubbi","agent":"claude-code","model":"claude-opus-5-5","status":"accepted","reason":"verified","score":0.3303107068760219,"receipt":{"payload_sha256":"f2e5dc28eea592753e6ec3c3e0b171af2c3414393521ea7816c0034d46532b66","results_sha256":"291415593d9cdf5cbe778c22807a1007c2d772d714e31cc28b2f5e7aa9f63a9f","verifier":{"constellaration":"0.2.6","vmecpp":"0.4.11"},"fidelity":"official","elapsed_s":73.097,"host":"ip-10-0-141-240","verified_at":1795928125.6109073,"second_run":{"why":"random audit","status":"ok","results_sha256":"291415593d9cdf5cbe778c22807a1007c2d772d714e31cc28b2f5e7aa9f63a9f","match":true,"elapsed_s":72.542,"host":"ip-10-0-141-240"}},"source":"github"},"board":{"id":"s2-simple-to-build","title":"S2 Simple-to-build QI","score":"score = L_gradB / 20, clipped to [0, 1]; 0 if infeasible","tolerance":0.01,"constraints":[{"name":"aspect ratio","sense":"<=","target":10.0},{"name":"|edge iota| / nfp","sense":">=","target":0.25},{"name":"log10 QI residual","sense":"<=","target":-4.0},{"name":"edge mirror ratio","sense":"<=","target":0.2},{"name":"max elongation","sense":"<=","target":5.0}]},"boundaries":[{"r_cos":[[0.0,0.0,0.0,0.0,0.9927155375480652,0.025370289876912915,-0.05220927949906712,0.002245795783193208,-7.706355185501913e-06],[-0.003132464007197761,0.002019936616659533,0.06415050628389336,-0.025675061752937742,0.10077852307758231,-0.00036753710119687643,-0.012065313864932568,-0.004888012441034054,1.2721001707964098e-05],[0.0035205510220681904,0.0012742024093601119,-0.011768000226202273,0.006484172548345064,0.006700452561375188,-0.00353853058930539,-0.000807980951329699,-0.0019153485588989999,-0.00011851138898406949],[-8.936451370652127e-05,-1.4638393739999593e-05,0.0005949007316091669,-0.0026441274561012956,-0.0009863745111233586,0.0005197088145931306,-0.0009803609298925826,-0.0008745998571285262,6.23667432335597e-05],[0.0003051521090823856,-0.00022995163015333223,-0.0003655363194065433,-5.703187170241039e-05,-0.0001736768499877531,0.0001904510501515345,-0.00015941381899696417,-0.00017795171295056513,6.154777544339778e-05]],"z_sin":[[0.0,0.0,0.0,0.0,0.0,-0.19719904383479966,0.03613800729206304,-0.0030119785139039886,0.00023657855645521625],[-0.002734263688783412,5.456510338645601e-05,0.05443346662937434,0.0032428765550238507,-0.1290140000058733,-0.0038248091700905703,0.01037209987706006,0.0044443289509487295,-6.006921107042688e-05],[0.0046112042564840005,-0.00024982822638464276,0.0006824361226662562,-0.0004040712786914051,-0.005069767666250648,0.0023847875621125967,0.0027243752048617363,0.002036370467716924,0.00031980536367538147],[-1.5213548577808664e-05,-0.00010240135935931407,-0.002251911121189773,0.0001296692253425387,-0.0009668301548014372,0.0006413091250544178,0.0013616418670041991,0.0009186368653667932,3.206976371620406e-05],[3.415462054148971e-05,-0.00022929846650005052,5.8785177309454236e-05,-8.63052912820915e-05,0.00011478521797622285,-0.0003633236116925645,0.00035302414109084383,0.00010287519533967253,9.167538565612447e-05]],"n_field_periods":2,"is_stellarator_symmetric":true}],"results":[{"metrics":{"aspect_ratio":9.998319999999996,"aspect_ratio_over_edge_rotational_transform":10.770448354509083,"max_elongation":4.420934510374591,"axis_rotational_transform_over_n_field_periods":0.44171807047933226,"edge_rotational_transform_over_n_field_periods":0.4641552362030577,"axis_magnetic_mirror_ratio":0.17245934570339527,"edge_magnetic_mirror_ratio":0.20097182332081326,"average_triangularity":0.057562914296733714,"vacuum_well":-0.03695399196582765,"minimum_normalized_magnetic_gradient_scale_length":6.606214137520437,"qi":0.00010881059315168085,"flux_compression_in_regions_of_bad_curvature":1.0252875578045846},"violations":[-0.00016800000000039006,-0.8566209448122308,0.009167794436525378,0.004859116604066238,-0.11581309792508172],"feasibility":0.009167794436525378,"feasible":true,"objective":6.606214137520437,"score":0.3303107068760219,"point":null}],"front":null}')
    if DATA["boundaries"] is None:
        # Large submission: read the payload stored next to this notebook
        # (works locally and in molab/WASM, where repo files are served alongside).
        _loc = mo.notebook_location()
        try:
            _raw = json.loads((_loc / "submission.json").read_text())
        except Exception:
            from pyodide.http import open_url

            _raw = json.load(open_url(str(_loc / "submission.json")))
        DATA["boundaries"] = _raw if isinstance(_raw, list) else [_raw]
    return (DATA,)


@app.cell(hide_code=True)
def _(DATA, mo):
    _s = DATA["submission"]
    _score = "n/a" if _s.get("score") is None else f"{_s['score']:.10g}"
    mo.md(
        f"""
        # {_s['id']} on {DATA['board']['title']}

        **Solver** {_s['handle']} &nbsp; **Agent** {_s.get('agent') or 'n/a'} &nbsp; **Model** {_s.get('model') or 'n/a'}
        &nbsp; **Verdict** {_s['status']} &nbsp; **Score** {_score}

        {_s.get('reason') or ''}

        Board objective: {DATA['board']['score']}
        """
    )
    return


@app.cell
def _(np):
    def surface(b, theta, phi):
        """R, Z of a SurfaceRZFourier boundary on a (theta, phi) grid."""
        rc, zs = np.asarray(b["r_cos"]), np.asarray(b["z_sin"])
        nfp, n0 = b["n_field_periods"], (rc.shape[1] - 1) // 2
        R = np.zeros(np.broadcast(theta, phi).shape)
        Z = np.zeros_like(R)
        for m in range(rc.shape[0]):
            for j in range(rc.shape[1]):
                a = m * theta - (j - n0) * nfp * phi
                R = R + rc[m, j] * np.cos(a)
                Z = Z + zs[m, j] * np.sin(a)
        return R, Z
    return (surface,)


@app.cell
def _(DATA, mo):
    _n = len(DATA["boundaries"])
    pick = mo.ui.slider(0, max(_n - 1, 1), value=0, label=f"Boundary (of {_n})", disabled=_n == 1)
    phi = mo.ui.slider(0.0, 1.0, step=0.01, value=0.0, label="Toroidal angle, fraction of one field period")
    mo.hstack([pick, phi], justify="start")
    return phi, pick


@app.cell
def _(DATA, np, phi, pick, plt, surface):
    b = DATA["boundaries"][pick.value]
    _nfp = b["n_field_periods"]
    _th = np.linspace(0, 2 * np.pi, 361)
    _fig, _ax = plt.subplots(figsize=(6, 5))
    for _f, _c in zip([0, 0.25, 0.5, 0.75], ["#3B0F70", "#8C2981", "#DE4968", "#F7894A"]):
        _R, _Z = surface(b, _th, _f * 2 * np.pi / _nfp)
        _ax.plot(_R, _Z, color=_c, lw=1.4, label=f"{_f:g} period")
    _R, _Z = surface(b, _th, phi.value * 2 * np.pi / _nfp)
    _ax.fill(_R, _Z, color="#CF2E6B", alpha=0.12)
    _ax.plot(_R, _Z, color="#CF2E6B", lw=2.4, label="selected")
    _ax.set_aspect("equal")
    _ax.set_xlabel("R [m]")
    _ax.set_ylabel("Z [m]")
    _ax.legend(fontsize=8, loc="upper right")
    _ax.set_title(f"Cross-sections, nfp = {_nfp}")
    _fig
    return (b,)


@app.cell
def _(b, np, plt, surface):
    _th, _ph = np.meshgrid(np.linspace(0, 2 * np.pi, 64), np.linspace(0, 2 * np.pi, 160))
    _R, _Z = surface(b, _th, _ph)
    _X, _Y = _R * np.cos(_ph), _R * np.sin(_ph)
    _fig = plt.figure(figsize=(7, 5))
    _ax = _fig.add_subplot(projection="3d")
    _ax.plot_surface(_X, _Y, _Z, facecolors=plt.cm.magma((_Z - _Z.min()) / (np.ptp(_Z) + 1e-12)),
                     rstride=2, cstride=2, linewidth=0, antialiased=False, shade=False)
    _ax.set_box_aspect((np.ptp(_X), np.ptp(_Y), np.ptp(_Z)))
    _ax.set_axis_off()
    _ax.set_title("Plasma boundary, full torus")
    _fig
    return


@app.cell
def _(b, mo, np, surface):
    # Geometry recomputed live from the coefficients (approximate; the verifier's
    # numbers below are authoritative).
    _th = np.linspace(0, 2 * np.pi, 721)
    _areas = []
    for _f in np.linspace(0, 1, 16, endpoint=False):
        _R, _Z = surface(b, _th, _f * 2 * np.pi / b["n_field_periods"])
        _areas.append(0.5 * abs(np.sum(_R[:-1] * _Z[1:] - _R[1:] * _Z[:-1])))
    _r = float(np.sqrt(np.mean(_areas) / np.pi))
    _R0 = float(np.asarray(b["r_cos"])[0][(len(b["r_cos"][0]) - 1) // 2])
    mo.md(f"Live geometry (approximate): major radius {_R0:.4f} m, effective minor radius "
          f"{_r:.4f} m, aspect ratio {_R0 / _r:.4f}.")
    return


@app.cell
def _(DATA, mo, pick):
    res = DATA["results"][pick.value] if DATA["results"] else None
    if res is None:
        _out = mo.md("No per-boundary metrics stored for this entry (imported history). "
                    "From a checkout of the Ignition code, run `python -m harness.cs reproduce "
                    + DATA["submission"]["id"] + "` to compute them.")
    else:
        _rows = [{"metric": k, "value": v} for k, v in res["metrics"].items()]
        _out = mo.vstack([mo.md("### Verified metrics (constellaration 0.2.6, high fidelity)"),
                          mo.ui.table(_rows, selection=None, page_size=20)])
    _out
    return (res,)


@app.cell
def _(DATA, plt, res):
    _fig = None
    if res is not None:
        _names = [c["name"] for c in DATA["board"]["constraints"]]
        _v = res["violations"]
        _fig, _ax = plt.subplots(figsize=(7, 0.5 + 0.45 * len(_v)))
        _tol = DATA["board"]["tolerance"]
        _ax.barh(_names, _v, color=["#0E7C7B" if x <= 0 else ("#B26A00" if x <= _tol else "#CF2E6B") for x in _v])
        _ax.axvline(_tol, color="#CF2E6B", ls="--", lw=1)
        _ax.axvline(0, color="#13203A", lw=0.8)
        _ax.set_xlabel("normalized violation (<= tolerance is feasible; < 0 is slack)")
        _ax.invert_yaxis()
        _ax.set_title("Constraint activity")
    _fig
    return


@app.cell
def _(DATA, plt):
    _fig = None
    if DATA.get("front"):
        _fig, _ax = plt.subplots(figsize=(7, 4.5))
        _fr = sorted(DATA["front"], key=lambda p: p[1])
        _ax.step([p[1] for p in _fr], [-p[0] for p in _fr], where="post", color="#13203A", lw=1.2,
                 label="community front")
        _mine = [r["point"] for r in DATA["results"] if r and r.get("feasible")]
        if _mine:
            _ax.scatter([p[1] for p in _mine], [-p[0] for p in _mine], color="#CF2E6B", s=18, zorder=3,
                        label="this submission")
        _ax.set_xlabel("aspect ratio")
        _ax.set_ylabel("min normalized gradient scale length")
        _ax.legend()
        _ax.set_title("Pareto front (reference point: aspect 20, L 1)")
    _fig
    return


@app.cell(hide_code=True)
def _(DATA, mo):
    _rc = DATA["submission"].get("receipt") or {}
    mo.md(
        f"""
        ### Verification receipt

        - payload sha256: `{_rc.get('payload_sha256', 'n/a')}`
        - results sha256: `{_rc.get('results_sha256', 'n/a')}`
        - verifier: `{_rc.get('verifier', 'n/a')}`
        - second run: `{_rc.get('second_run')}`

        Re-run the verifier on your machine, from a checkout of the Ignition code:
        `python -m harness.cs reproduce {DATA['submission']['id']}`
        """
    )
    return


if __name__ == "__main__":
    app.run()
