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
    # What one more agent is expected to add here against the other tracks: without --board the desk sends agents to
    # the tracks in this ratio. It follows the headroom the hints state.
    headroom: float = 1.0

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
            "fidelity_ladder": list(self.fidelity_ladder),
            "hints": list(self.hints),
            "headroom": self.headroom,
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
    summary="Make the plasma boundary as round as possible while keeping it compact, strongly indented on the "
            "inboard side (negative triangularity) and twisted enough. The warm-up track; close to saturation.",
    timeout_s=1800,
    fidelity_ladder=LADDER,
    headroom=1.0,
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
    summary="Maximize the magnetic gradient length, a proxy for simple coils, while keeping "
            "quasi-isodynamic quality, mirror ratio and elongation in bounds. Most headroom.",
    fidelity_ladder=LADDER,
    headroom=3.0,
    hints=(
        "Most headroom of the three tracks (record 0.69558 = L_gradB 13.91 of 20).",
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
    format="stellarator-boundary-set.v1",
    summary="Trade compactness against coil simplicity for ideal-MHD-stable QI shapes. "
            "Scored as a shared Pareto front: you earn the area your points add.",
    multi=True,
    max_boundaries=64,
    fidelity_ladder=LADDER,
    headroom=2.0,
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
# Tracks that are stated but not yet verifiable here. Each belongs to one problem in arena/problems.py,
# which also gives its status and, for a problem's only track, its name; the catalog holds only what the
# track itself fixes.
# verification: simulated | certified (validated numerics) | lean (proof-checked)
CATALOG: list[dict] = [
    {"id": "s4-reactor-beta", "problem": "P1", "track": "S4", "title": "Stable at reactor pressure",
     "verification": "simulated",
     "summary": "Keep the S2 constraints at a volume-averaged beta of a power plant and stay stable to "
                "ideal-MHD interchange and ballooning modes.",
     "verifier": "None chosen: VMEC++ at finite pressure with a Mercier and ballooning check are candidates",
     "format": "stellarator-boundary.v1"},
    {"id": "n2-alpha-confinement", "problem": "P2",
     "verification": "simulated",
     "summary": "Minimise the fraction of fusion alphas lost from a boundary scaled to reactor size.",
     "verifier": "SIMPLE guiding-centre tracing", "format": "stellarator-boundary.v1"},
    {"id": "n1-coils-certified", "problem": "P4",
     "verification": "certified",
     "summary": "Find coils that reproduce a frontier plasma boundary. Field error, coil spacing and "
                "curvature are bounded rigorously with interval arithmetic over the Biot-Savart integral.",
     "verifier": "SIMSOPT geometry with interval-arithmetic Biot-Savart bounds", "format": "coil-set.v1"},
    {"id": "n5-tokamak-scenario", "problem": "P6",
     "verification": "simulated",
     "summary": "Maximise fusion gain within actuator limits in a transport simulator.",
     "verifier": "TORAX", "format": "plant-point.v1"},
    {"id": "n6-plasma-prediction", "problem": "P7",
     "verification": "simulated",
     "summary": "Forecast plasma state and disruptions on held-out MAST shots; each TokaMark task is a track.",
     "verifier": "TokaMark evaluation code", "format": "timeseries-forecast.v1"},
    {"id": "n3-breeding-blanket", "problem": "P8",
     "verification": "simulated",
     "summary": "Minimise blanket thickness at a tritium breeding ratio of at least 1.10, with Monte Carlo "
                "error bars.",
     "verifier": "OpenMC with a pinned nuclear data library", "format": "openmc-model.v1"},
    {"id": "n4-plant-cost", "problem": "P10",
     "verification": "simulated",
     "summary": "Minimise the cost of electricity of a self-consistent plant design point.",
     "verifier": "An open systems code; PROCESS is the candidate", "format": "plant-point.v1"},
    {"id": "lean-grad-small-n", "problem": "P11",
     "verification": "lean",
     "summary": "Equilibria with nested surfaces and only N-fold symmetry are proved to exist for every "
                "sufficiently large N. Settle N = 2 to 5, the periods of most optimised stellarator designs.",
     "verifier": "Lean 4 with Mathlib, audited statement core", "format": "lean-proof.v1"},
    {"id": "lean-quasisymmetry", "problem": "P12",
     "verification": "lean",
     "summary": "Can exact quasisymmetry hold on every surface of a non-symmetric equilibrium? A proof "
                "either way tells optimisers what to aim for.",
     "verifier": "Lean 4 with Mathlib, audited statement core", "format": "lean-proof.v1"},
]
