"""Board registry.

A *board* = frozen decision space + objective + constraints + verifier + credit
rule (see docs/DESIGN.md, "How to formulate a problem as a board").

The three ConStellaration boards mirror `constellaration==0.2.6`, the version
the Hugging Face leaderboard uses. Constants are duplicated here ONLY so the
server can render specs and pre-check payloads without importing the physics
stack; the verdict always comes from the pinned package (arena/eval_worker.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

CreditRule = Literal["record_delta", "marginal_hypervolume"]


@dataclass(frozen=True)
class Constraint:
    name: str
    metric: str
    sense: Literal["<=", ">="]
    target: float
    note: str = ""


@dataclass(frozen=True)
class Board:
    id: str
    title: str
    hf_problem_type: str
    plant_term: str
    objective_metric: str
    objective_sense: Literal["min", "max"]
    score_note: str
    constraints: tuple[Constraint, ...]
    credit: CreditRule
    multi: bool = False
    # verifier
    verifier: str = "constellaration==0.2.6 (high-fidelity VMEC++, single-threaded)"
    timeout_s: int = 3600
    tolerance: float = 1e-2  # normalized violation accepted as feasible (official)
    robust_margin: float = 8e-3  # 'robust' badge if max violation <= this
    max_boundaries: int = 1
    max_mode: int = 20  # |m|, |n| cap for the cheap schema gate
    fidelity_ladder: tuple[str, ...] = field(default_factory=tuple)
    hints: tuple[str, ...] = field(default_factory=tuple)
    summary: str = ""
    format: str = "stellarator-boundary.v1"
    # Smallest gain over the standing record that sets a new record, in score units (S3: hypervolume).
    # Smaller gains are verified and credited but leave the record where it is.
    record_min_gain: float = 0.0

    def spec(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "summary": self.summary,
            "format": self.format,
            "hf_problem_type": self.hf_problem_type,
            "plant_term": self.plant_term,
            "objective": {"metric": self.objective_metric, "sense": self.objective_sense},
            "score": self.score_note,
            "constraints": [c.__dict__ for c in self.constraints],
            "tolerance": self.tolerance,
            "robust_margin": self.robust_margin,
            "credit": self.credit,
            "multi": self.multi,
            "verifier": self.verifier,
            "timeout_s": self.timeout_s,
            "max_boundaries": self.max_boundaries,
            "record_min_gain": self.record_min_gain,
            "fidelity_ladder": list(self.fidelity_ladder),
            "hints": list(self.hints),
        }


LADDER = (
    "T0 agent-side low-fidelity VMEC++ screen (free, unlimited)",
    "T1 official scorer = board verdict (constellaration==0.2.6 high fidelity)",
    "T2 frontier entries: DESC re-solve + higher radial resolution (planned)",
    "T3 weekly top-5: coils (SIMSOPT) + alpha losses (SIMPLE) (planned)",
)

S1 = Board(
    id="s1-geometrical",
    title="S1 Geometrical",
    hf_problem_type="geometrical",
    plant_term="compact, simple shapes (proxy)",
    objective_metric="max_elongation",
    objective_sense="min",
    score_note="score = 1 - (max_elongation - 1) / 9, clipped to [0, 1]; 0 if infeasible",
    constraints=(
        Constraint("aspect ratio", "aspect_ratio", "<=", 4.0),
        Constraint("average triangularity", "average_triangularity", "<=", -0.5),
        Constraint("|edge iota| / nfp", "edge_rotational_transform_over_n_field_periods", ">=", 0.3,
                   "absolute value since 0.2.6"),
    ),
    credit="record_delta",
    record_min_gain=1e-3,  # see analysis/record_threshold.py: the official grid resolves steps to ~2e-4..3e-3
    summary="Make the plasma boundary as round as possible while keeping it compact, "
            "D-shaped and twisted enough. The warm-up board; close to saturation.",
    timeout_s=1800,
    fidelity_ladder=LADDER,
    hints=(
        "Near saturation on HF (record 0.98078). Expect gains < 1e-3; low priority.",
        "All top entries use nfp=3; try nfp=2/4 only with a strong prior.",
        "Score ignores QI: skip Boozer/QI in your local screen (default_high_fidelity_skip_qi).",
    ),
)

S2 = Board(
    id="s2-simple-to-build",
    title="S2 Simple-to-build QI",
    hf_problem_type="simple_to_build",
    plant_term="coil simplicity at fixed QI quality",
    objective_metric="minimum_normalized_magnetic_gradient_scale_length",
    objective_sense="max",
    score_note="score = L_gradB / 20, clipped to [0, 1]; 0 if infeasible",
    constraints=(
        Constraint("aspect ratio", "aspect_ratio", "<=", 10.0),
        Constraint("|edge iota| / nfp", "edge_rotational_transform_over_n_field_periods", ">=", 0.25),
        Constraint("log10 QI residual", "log10_qi", "<=", -4.0),
        Constraint("edge mirror ratio", "edge_magnetic_mirror_ratio", "<=", 0.2),
        Constraint("max elongation", "max_elongation", "<=", 5.0),
    ),
    credit="record_delta",
    record_min_gain=1e-3,  # see analysis/record_threshold.py: the official grid resolves steps to ~2e-4..3e-3
    summary="Maximize the magnetic gradient length, a proxy for simple coils, while keeping "
            "quasi-isodynamic quality, mirror ratio and elongation in bounds. Most headroom.",
    fidelity_ladder=LADDER,
    hints=(
        "Most headroom of the three boards (record 0.69558 = L_gradB 13.91 of 20).",
        "The QI residual is usually the binding constraint; screen it first.",
        "Top entries use nfp=3 and 7..15 poloidal modes; continuation in mode count helps.",
    ),
)

S3 = Board(
    id="s3-mhd-stable",
    title="S3 MHD-stable QI (multi-objective)",
    hf_problem_type="mhd_stable",
    plant_term="compactness vs coil simplicity trade-off, ideal-MHD stable",
    objective_metric="(-L_gradB, aspect_ratio)",
    objective_sense="min",
    score_note="HF score = hypervolume of feasible set, ref point (1, 20). "
    "Arena credit = MARGINAL hypervolume added to the community front.",
    constraints=(
        Constraint("|edge iota| / nfp", "edge_rotational_transform_over_n_field_periods", ">=", 0.25),
        Constraint("log10 QI residual", "log10_qi", "<=", -3.5),
        Constraint("edge mirror ratio", "edge_magnetic_mirror_ratio", "<=", 0.25),
        Constraint("flux compression in bad curvature", "flux_compression_in_regions_of_bad_curvature",
                   "<=", 0.9, "VMEC Jacobian in 0.2.6 (changed in 0.3.0!)"),
        Constraint("vacuum well", "vacuum_well", ">=", 0.0, "normalized by max(0.1, bound)"),
    ),
    credit="marginal_hypervolume",
    record_min_gain=0.1,  # the S2 step in L∇B (0.02) over an aspect-ratio interval of 5
    format="stellarator-boundary-set.v1",
    summary="Trade compactness against coil simplicity for ideal-MHD-stable QI shapes. "
            "Scored as a shared Pareto front: you earn the area your points add.",
    multi=True,
    max_boundaries=64,
    fidelity_ladder=LADDER,
    hints=(
        "Submit only NEW front points (<= 64 per submission). Already-verified points earn 0.",
        "Use GET /api/board/s3-mhd-stable/gaps to see where on the front area is missing.",
        "Area = integral of (1 + L_gradB) d(aspect): raising L at high aspect ratio and "
        "extending the front below aspect ~5.7 are the biggest levers.",
        "To push to HF: export the union of the community front with your points "
        "(scripts/export_for_hf.py) - mind attribution.",
    ),
)

BOARDS: dict[str, Board] = {b.id: b for b in (S1, S2, S3)}
BY_HF_TYPE: dict[str, Board] = {b.hf_problem_type: b for b in BOARDS.values()}


def normalized_violations(board: Board, m: dict) -> list[float]:
    """Mirror of constellaration 0.2.6 `_normalized_constraint_violations`."""
    import math

    out = []
    for c in board.constraints:
        if c.metric == "log10_qi":
            v = math.log10(m["qi"]) if m.get("qi") else float("inf")
        elif c.metric == "edge_rotational_transform_over_n_field_periods":
            v = abs(m[c.metric])
        else:
            v = m[c.metric]
        denom = abs(c.target)
        if c.metric == "vacuum_well":
            denom = max(0.1, c.target)
        viol = (v - c.target) if c.sense == "<=" else (c.target - v)
        out.append(viol / denom)
    return out


# ----------------------------------------------------------------------------- catalog
# Boards that are designed but not yet verifiable here. Shown on the site so solvers
# see where the program is going; each opens the day its pinned checker exists.
# verification: simulated | certified (validated numerics) | lean (proof-checked)
TIE = 1e-12  # scores closer than this are equal


def single_verdict(board: Board, record: float, best: float, score: float) -> tuple[bool, float]:
    """(is_record, credit) for a feasible score on a single-objective track.

    `record` is the standing record and `best` the best verified score so far; the rule keeps
    best - record below record_min_gain. Any gain over `best` is credited, so credits add up to the
    frontier's movement; a record needs at least record_min_gain over the standing record.
    """
    credit = score - best if score > best + TIE else 0.0
    return credit > 0 and score >= record + board.record_min_gain - TIE, credit


def multi_verdict(board: Board, gain: float) -> bool:
    """Whether hypervolume `gain` added to the community front sets a record (the gain is credited anyway)."""
    return gain > 1e-9 and gain >= board.record_min_gain - TIE


CATALOG: list[dict] = [
    {"id": "n1-coils-certified", "title": "Coils, certified", "area": "Stellarator engineering",
     "verification": "certified", "status": "building",
     "summary": "Find coils that reproduce a frontier plasma surface. Field error, coil spacing and "
                "curvature are bounded rigorously with interval arithmetic over the explicit "
                "Biot-Savart integral - no PDE in the loop.",
     "verifier": "SIMSOPT geometry + interval-arithmetic Biot-Savart bounds", "format": "coil-set.v1",
     "plant_link": "coils"},
    {"id": "lean-grad-small-n", "title": "Grad's conjecture at small N", "area": "Theory",
     "verification": "lean", "status": "building",
     "summary": "Counterexamples to Grad's conjecture exist for every sufficiently large number of "
                "field periods. Settle N = 2 to 5, the range real stellarators use.",
     "verifier": "Lean 4 + Mathlib, audited statement core", "format": "lean-proof.v1", "plant_link": "theory"},
    {"id": "lean-quasisymmetry", "title": "Quasisymmetry in a volume", "area": "Theory",
     "verification": "lean", "status": "planned",
     "summary": "Can exact quasisymmetry hold in a whole toroidal volume under force balance? "
                "A proof either way changes what optimizers should aim for.",
     "verifier": "Lean 4 + Mathlib, audited statement core", "format": "lean-proof.v1", "plant_link": "theory"},
    {"id": "n2-alpha-confinement", "title": "Alpha confinement", "area": "Plasma core",
     "verification": "simulated", "status": "planned",
     "summary": "Minimize fusion-alpha loss fraction of frontier shapes at reactor scale.",
     "verifier": "SIMPLE guiding-centre Monte Carlo", "format": "stellarator-boundary.v1",
     "plant_link": "alphas"},
    {"id": "n3-breeding-blanket", "title": "Breeding blanket", "area": "Fuel cycle",
     "verification": "simulated", "status": "planned",
     "summary": "Maximize tritium breeding ratio at fixed shielding and thickness; scored with "
                "Monte Carlo error bars.",
     "verifier": "OpenMC", "format": "openmc-model.v1", "plant_link": "blanket"},
    {"id": "n4-plant-cost", "title": "Plant cost", "area": "Economics",
     "verification": "simulated", "status": "planned",
     "summary": "Minimize cost of electricity of a self-consistent plant design point.",
     "verifier": "PROCESS systems code", "format": "plant-point.v1", "plant_link": "plant"},
    {"id": "n5-tokamak-scenario", "title": "Tokamak scenario", "area": "Plasma core",
     "verification": "simulated", "status": "planned",
     "summary": "Maximize fusion gain within actuator limits in a transport simulator.",
     "verifier": "TORAX", "format": "plant-point.v1", "plant_link": "scenario"},
    {"id": "n6-plasma-prediction", "title": "Plasma prediction", "area": "Operations",
     "verification": "simulated", "status": "planned",
     "summary": "Forecast disruptions and plasma state on held-out MAST shots.",
     "verifier": "TokaMark, private test split", "format": "timeseries-forecast.v1",
     "plant_link": "operations"},
]
