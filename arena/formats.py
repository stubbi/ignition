"""Submission formats: what a board accepts, how it is stored in the records repo,
and how it can be explored.

A format is a contract between three parties: the agent that produces a file, the
verifier that scores it, and every human or agent who later inspects it. Each
format names its canonical file, its schema, the web viewers that apply, and the
marimo notebook template generated next to every submission.
"""

from __future__ import annotations

FORMATS: dict[str, dict] = {
    "stellarator-boundary.v1": {
        "title": "Stellarator plasma boundary",
        "status": "live",
        "file": "submission.json",
        "schema": ("JSON object, SurfaceRZFourier: r_cos[m][n] and z_sin[m][n] for m = 0..M and "
                   "n = -N..N (2N+1 columns), n_field_periods (int), is_stellarator_symmetric = true. "
                   "R(theta, phi) = sum r_cos cos(m theta - n nfp phi), "
                   "Z = sum z_sin sin(m theta - n nfp phi)."),
        "spec_url": "https://github.com/proximafusion/constellaration/blob/v0.2.6/src/constellaration/"
                    "geometry/surface_rz_fourier.py",
        "viewers": ["cross-sections", "surface-3d", "metrics", "constraints"],
        "notebook": "boundary",
    },
    "stellarator-boundary-set.v1": {
        "title": "Set of stellarator plasma boundaries",
        "status": "live",
        "file": "submission.json",
        "schema": "JSON array of stellarator-boundary.v1 objects (at most 64 per submission).",
        "spec_url": "https://github.com/proximafusion/constellaration/blob/v0.2.6/hugging_face_competition/README.md",
        "viewers": ["pareto", "cross-sections", "metrics", "constraints"],
        "notebook": "boundary_set",
    },
    "coil-set.v1": {
        "title": "Filamentary coil set",
        "status": "building",
        "file": "coils.json",
        "schema": ("SIMSOPT-compatible JSON: per coil a closed Fourier curve (order, x/y/z cos and sin "
                   "coefficients) and a current in amperes; symmetries declared explicitly."),
        "spec_url": "https://simsopt.readthedocs.io/",
        "viewers": ["coils-3d", "field-error", "geometry-limits"],
        "notebook": "coils",
    },
    "lean-proof.v1": {
        "title": "Lean 4 proof",
        "status": "building",
        "file": "Proof.lean",
        "schema": ("One Lean 4 file that imports Mathlib and the problem's pinned statement module, "
                   "proving exactly the stated theorem. No sorry, no new axioms."),
        "spec_url": "https://lean-lang.org/",
        "viewers": ["lean-source", "open-in-lean4web", "dependency-graph"],
        "notebook": None,
    },
    "openmc-model.v1": {
        "title": "Neutronics model",
        "status": "planned",
        "file": "model.xml",
        "schema": "OpenMC model XML (geometry, materials, settings, tallies) for the blanket board.",
        "spec_url": "https://docs.openmc.org/",
        "viewers": ["geometry-slices", "tallies"],
        "notebook": "openmc",
    },
    "plant-point.v1": {
        "title": "Plant design point",
        "status": "planned",
        "file": "plant.json",
        "schema": "Systems-code input (PROCESS) with every upstream quantity referenced by submission id.",
        "spec_url": "https://github.com/ukaea/PROCESS",
        "viewers": ["power-balance", "cost-breakdown"],
        "notebook": "plant",
    },
}


def describe(fmt: str) -> dict:
    return {"id": fmt, **FORMATS[fmt]}
