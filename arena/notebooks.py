"""Generate a self-contained marimo notebook (explore.py) for every submission.

The notebook embeds the submission and its verified results, and needs only
numpy and matplotlib, so it runs three ways:
  * locally:            uvx marimo edit explore.py
  * in the browser:     molab.marimo.io/github/<org>/<repo>/blob/main/<path>/explore.py/wasm
  * as a plain script:  python explore.py
It cannot re-run VMEC++ in the browser (native code); it shows the verified
metrics and recomputes the geometry live. To re-run the verifier: python -m harness.cs reproduce <id>.

Notebooks written by older templates are rebuilt from the data they embed (`refresh`): the site serves every
notebook that way, and `python -m arena.notebooks refresh <records>` rewrites stale copies in a records clone,
to be committed like any other change.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

from .boards import Board

TEMPLATE = '''# /// script
# requires-python = ">=3.10"
# dependencies = ["marimo", "numpy", "matplotlib"]
# ///
"""Ignition submission __SID__ on __BOARD_TITLE__ - generated explorer notebook."""

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium", app_title="Ignition __SID__")


@app.cell
def _():
    import json

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np
    return json, mo, np, plt


@app.cell(hide_code=True)
def _(json, mo):
    DATA = json.loads(__DATA__)
    if DATA["boundaries"] is None:
        # Large submission: the payload is submission.json next to this notebook in the records repository.
        _loc = mo.notebook_location()
        try:
            _raw = json.loads((_loc / "submission.json").read_text())
        except Exception:
            _url = DATA.get("payload_url") or str(_loc / "submission.json")
            try:
                from pyodide.http import open_url

                _raw = json.load(open_url(_url))
            except ImportError:
                from urllib.request import urlopen

                _raw = json.load(urlopen(_url))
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
    _second = (_rc.get("second_run") or {}).get("match")
    _rows = [("payload sha256", _rc.get("payload_sha256")), ("re-run output", _rc.get("rerun_file")),
             ("results sha256", _rc.get("results_sha256")), ("verifier", _rc.get("verifier")),
             ("run", _rc.get("run_url"))]
    _lines = "\n".join(f"- {k}: `{v}`" for k, v in _rows if v)
    if "second_run" in _rc:
        _lines += f"\n- second run: {'not sampled' if _second is None else 'identical' if _second else 'mismatch'}"
    mo.md(
        f"""
        ### {"Ignition's re-run" if _rc.get("rerun_file") else "Verification receipt"}

        {_lines or "No receipt yet."}

        Re-run the verifier on your machine, from a checkout of the Ignition code:
        `python -m harness.cs reproduce {DATA['submission']['id']}`
        """
    )
    return


if __name__ == "__main__":
    app.run()
'''


# Imports carry the importer's reason, which once named a script that does not exist and a verifier version
# Hugging Face never recorded. A notebook containing either is stale.
IMPORT_REASON = "Imported from the Hugging Face ConStellaration leaderboard, where it was scored."
STALE = ("scripts/reproduce.py", "scored there with constellaration")
_DATA = re.compile(r"^    DATA = json\.loads\((.*)\)$", re.M)


def render(data: dict) -> str:
    blob = json.dumps(data, separators=(",", ":"), default=str)
    return (TEMPLATE.replace("__SID__", str(data["submission"]["id"]))
            .replace("__BOARD_TITLE__", data["board"]["title"]).replace("__DATA__", repr(blob)))


def make_notebook(sub: dict, board: Board, boundaries: list[dict], results: list | None,
                  front: list | None = None) -> str:
    data = {
        "submission": {k: sub.get(k) for k in ("id", "handle", "agent", "model", "status", "reason",
                                               "score", "receipt", "source")},
        "board": {"id": board.id, "title": board.title, "score": board.score_note,
                  "tolerance": board.tolerance,
                  "constraints": [{"name": c.name, "sense": c.sense, "target": c.target}
                                  for c in board.constraints]},
        "boundaries": boundaries if len(json.dumps(boundaries)) < 200_000 else None,
        "results": results or [],
        "front": front,
    }
    if data["submission"].get("source") == "hf":
        data["submission"]["reason"] = IMPORT_REASON
    return render(data)


def data_of(text: str) -> dict | None:
    m = _DATA.search(text)
    try:
        return json.loads(ast.literal_eval(m.group(1))) if m else None
    except (ValueError, SyntaxError):
        return None


def refresh(text: str, payload_url: str | None = None, rerun: dict | None = None) -> str | None:
    """The same notebook from the current template, with an import's reason corrected; None if `text` holds no
    data this module wrote. With `payload_url`, a notebook too large to embed its boundaries reads them there
    when submission.json is not beside it. With `rerun` (the server's _rerun_view), an import carries Ignition's
    re-run results and receipt."""
    data = data_of(text)
    if data is None:
        return None
    if data["submission"].get("source") == "hf":
        data["submission"]["reason"] = IMPORT_REASON
    if rerun:
        rc = rerun["receipt"]
        data["results"] = rerun["results"]
        data["submission"]["receipt"] = {"rerun_file": rc["file"], "results_sha256": rc["sha256"],
                                         "verifier": rc["verifier"], "run_url": rc["run_url"]}
    if payload_url and data.get("boundaries") is None:
        data["payload_url"] = payload_url
    return render(data)


def stale(text: str) -> bool:
    return any(s in text for s in STALE)


def refresh_records(root: Path) -> list[Path]:
    """Rewrite every stale explore.py under root/submissions from the current template; return those changed."""
    changed = []
    for f in sorted(root.glob("submissions/*/*/*/*/explore.py")):
        old = f.read_text()
        new = refresh(old) if stale(old) else None
        if new and new != old:
            f.write_text(new)
            changed.append(f)
    return changed


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "refresh":
        sys.exit("usage: python -m arena.notebooks refresh <records-dir>")
    for f in refresh_records(Path(sys.argv[2])):
        print(f)
