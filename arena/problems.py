"""The Ignition Problems: the canonical list of computational problems between today's experiments
and a fusion power plant, numbered by area (SCOPE). Each has a formal statement, a status, a
resolution criterion and a checker. A record problem is scored on one or more tracks, each with its
own leaderboard; a decisive problem has parts, each settled once by a certified proof.

Status says one thing only: how far a problem is from accepting submissions (STAGES). It follows from
two facts kept per problem: whether the statement is released (version 1.0 or later) and the state of
its checker (CHECKER_STATES). Whether a question is answered is separate: records for tracks, solved or
unsolved for parts.

Statements are versioned. A change of meaning is an amendment with a new version and a dated entry
in `amendments`; the text of a released version is never edited in place. The numbers in the live
statement are rendered from arena/boards.py, and tests/test_problems.py checks those against the
pinned constellaration source, so the statement, the checker and the reference code cannot drift.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

from .boards import BOARDS, CATALOG, Board

CODE_WEB = os.environ.get("ARENA_CODE_WEB", "https://github.com/stubbi/ignition").rstrip("/")

RELEASED = "2026-11-28"
SCOPE = ("The collection covers a magnetic-confinement fusion power plant. Its reference design is a "
         "quasi-isodynamic stellarator: eight of the problems form its plant model, from the plasma boundary to the "
         "cost of electricity. The two operation problems, P6 and P7, are posed on tokamaks. A tokamak drives a large "
         "current through its plasma, and ramping that current within limits and forecasting the disruptions it can "
         "cause are the operation problems of a tokamak plant; a quasi-isodynamic stellarator needs no plasma "
         "current. P6 and P7 use the public tokamak benchmarks that exist today. P11 and P12 settle mathematics that "
         "stellarator design relies on. The problems are numbered by area: confinement (P1 to P3), magnets (P4), "
         "exhaust (P5), operation (P6, P7), nuclear (P8, P9), the plant (P10) and mathematics (P11, P12).")
AREAS = [
    ("confinement", "Confinement", "Shape a magnetic field that holds a burning plasma."),
    ("magnets", "Magnets", "Build the field with coils that can be manufactured."),
    ("exhaust", "Exhaust", "Take the heat and helium out without destroying the wall."),
    ("operation", "Operation", "Run the machine: reach the operating point and stay there."),
    ("nuclear", "Nuclear", "Breed the tritium and survive the neutrons."),
    ("plant", "Plant", "Turn fusion power into electricity at a price."),
    ("foundations", "Foundations", "Settle the mathematics the designs rely on."),
]

# How far a problem is from accepting submissions, in order. The ids are the API's `status` values.
STAGES = [
    ("draft", "Statement in progress",
     "The exact question is still being written; where a draft exists, it is published for review. Nothing is "
     "scored."),
    ("released", "Statement released",
     "The exact question is fixed, as version 1.0 or later. The program or proof checker that will judge answers "
     "is chosen or being built, and is not pinned yet. Nothing is scored."),
    ("live", "Accepting submissions",
     "The statement is released, and the checker is pinned to an exact version and reproduces known results. "
     "Every submission is checked, and a record counts once an independent re-run confirms it."),
]
STAGE_LABEL = {k: t for k, t, _ in STAGES}
CHECKER_STATES = {
    "none": "No checker chosen",
    "chosen": "Checker chosen, not pinned",
    "building": "Checker being built",
    "pinned": "Checker pinned",
}
OPENING_RULE = ("A problem accepts submissions when its statement is released as version 1.0 or later, its checker "
                "is pinned to an exact version, and the checker reproduces known results. No scores are kept "
                "before that, so no result can be invalidated by a later fix to the checker.")
KINDS = {
    "record": ("Record problem", "There is no final answer. Each track keeps a record, and a submission counts "
                                 "when a re-run confirms that it beats it."),
    "decisive": ("Decisive problem", "It ends with a proof. Each part is settled once, by a construction or an "
                                     "impossibility proof certified in Lean."),
}


def track_label(bid: str) -> str:
    """S1 to S4 for P1's tracks; empty for single-track problems."""
    if bid in BOARDS:
        return BOARDS[bid].title.split(" ", 1)[0]
    return next((c.get("track", "") for c in CATALOG if c["id"] == bid), "")


def track_name(bid: str) -> str:
    """A live track's name from its board; a planned track's own name; else its problem's title."""
    if bid in BOARDS:
        return BOARDS[bid].title.split(" ", 1)[1]
    c = next((c for c in CATALOG if c["id"] == bid), None)
    if c and c.get("title"):
        return c["title"]
    return next((p["title"] for p in PROBLEMS if bid in p["boards"]), bid)


_BOUNDARY = """
<p>A candidate is a stellarator-symmetric plasma boundary Γ with <var>N</var><sub>fp</sub> field periods, written as a
Fourier series in the poloidal angle θ and the toroidal angle φ:</p>
<p class="eq">R(θ, φ) = Σ<sub>m=0..M</sub> Σ<sub>n=−N..N</sub> R<sub>mn</sub> cos(mθ − <var>N</var><sub>fp</sub> nφ)<br>
Z(θ, φ) = Σ<sub>m=0..M</sub> Σ<sub>n=−N..N</sub> Z<sub>mn</sub> sin(mθ − <var>N</var><sub>fp</sub> nφ)</p>
<p>with <var>N</var><sub>fp</sub> ∈ {1, …, 10}, M, N ≤ 20, R<sub>0n</sub> = 0 for n &lt; 0 and Z<sub>0n</sub> = 0 for n ≤ 0
(format <code>stellarator-boundary.v1</code>).</p>
<p>The field is the fixed-boundary ideal-MHD equilibrium inside Γ computed by VMEC++ at the
<code>high_fidelity</code> preset, with pressure p(s) = 1 − s in VMEC units (near vacuum), zero net toroidal current
and edge toroidal flux Φ = πa<sub>Γ</sub>², where s is the normalised toroidal flux and a<sub>Γ</sub> = (Ā<sub>Γ</sub>/π)<sup>1/2</sup>,
with Ā<sub>Γ</sub> the cross-section area of Γ averaged over the toroidal angle (quadrature on 49 × 50 points in θ and φ, as
in SIMSOPT's <code>mean_cross_sectional_area</code>).</p>
<p>The submission sets the resolution of the equilibrium. Let m* and n* be the largest m and n with
|R<sub>mn</sub>| or |Z<sub>mn</sub>| greater than 10<sup>−15</sup>. VMEC++ then uses <var>M</var><sub>eq</sub> = max(10, m*) poloidal modes and
toroidal modes up to <var>N</var><sub>eq</sub> = max(10, n*). Coefficients are used exactly as submitted; none is dropped or
rounded. So a coefficient that is numerically zero but larger than 10<sup>−15</sup> raises the resolution and refines the
sample grids below. That can change the score of the same surface, or stop VMEC++ from converging. Several recorded
entries set their resolution this way, among them the S2 record, whose only coefficient beyond m, n = 10 is
R<sub>14,14</sub> = 10<sup>−14</sup>. The rule is the ConStellaration benchmark's own; dropping such coefficients would change
recorded scores, so Ignition keeps the rule and states it here.</p>
<table class="formal"><thead><tr><th>Symbol</th><th>Quantity, as computed by <code>constellaration.forward_model</code> 0.2.6</th></tr></thead><tbody>
<tr><td>A</td><td>Aspect ratio as VMEC++ reports it for the equilibrium: R<sub>major</sub>/a<sub>minor</sub>, with a<sub>minor</sub> = (Ā/π)<sup>1/2</sup> for Ā
the toroidally averaged cross-section area of the outermost flux surface, and R<sub>major</sub> = V/(2π² a<sub>minor</sub>²) for V the
enclosed volume.</td></tr>
<tr><td>e<sub>max</sub></td><td>Largest elongation of a cross-section of the equilibrium's outermost flux surface. At each of
<var>n</var><sub>φ</sub> toroidal angles, equally spaced over one field period with both ends included, the surface is cut by the plane
through the magnetic axis normal to it and sampled at <var>n</var><sub>θ</sub> poloidal angles; an ellipse with the same perimeter and area
is fitted to the cut, and its elongation is the ratio of its semi-axes. e<sub>max</sub> is the largest of the <var>n</var><sub>φ</sub> values.</td></tr>
<tr><td><span class="ovl">δ</span></td><td>Average triangularity of Γ over the two symmetry planes φ = 0 and φ = π/<var>N</var><sub>fp</sub>. In each plane Γ is sampled
at 201 values of θ equally spaced from 0 to 2π, both ends included, and δ = 2(R<sub>0</sub> − R<sub>Zmax</sub>)/(R<sub>max</sub> − R<sub>min</sub>), where R<sub>0</sub> is the
mean of the sampled R (not the magnetic axis), R<sub>Zmax</sub> the R of the sample with the largest Z, and R<sub>max</sub>, R<sub>min</sub> the
extremes of the sampled R. Top and bottom are equal in these planes by stellarator symmetry. Negative values mean the
inboard side is indented.</td></tr>
<tr><td>ι̂</td><td>Edge rotational transform per field period, |ι(s = 1)| / <var>N</var><sub>fp</sub>, with ι the full-grid profile of VMEC++
interpolated to the edge.</td></tr>
<tr><td>Δ</td><td>Edge mirror ratio (B<sub>max</sub> − B<sub>min</sub>)/(B<sub>max</sub> + B<sub>min</sub>), with the extremes of |B| taken on each flux surface on the
Nyquist grid of VMEC++ and the profile interpolated to s = 1.</td></tr>
<tr><td>Q</td><td>Quasi-isodynamicity residual on s = 1 in Boozer coordinates (booz_xform at the resolution constellaration derives from
the equilibrium), by the method of Goodman et al., J. Plasma Phys. 89, 905890504 (2023), with 75 field lines, 601
points along each, 401 levels of |B| between the bottom and top of the well, and residuals evaluated on 2000 points.
Each residual is divided by √75, and Q is the sum of their squares.</td></tr>
<tr><td>L<sub>∇B</sub></td><td>Minimum of the normalised magnetic gradient scale length (Kappel, Landreman and Malhotra, arXiv:2309.11342),
L = √2 |B| / ‖∇B‖<sub>F</sub> divided by a<sub>minor</sub>, where ‖∇B‖<sub>F</sub> is the Frobenius norm of the gradient of the field vector. The minimum
is over the <var>n</var><sub>θ</sub> × <var>n</var><sub>φ</sub> points of the outermost flux surface with θ from 0 to 2π and φ from 0 to π/<var>N</var><sub>fp</sub>,
both ends included (half a field period, which stellarator symmetry makes enough). The result is multiplied by
<var>N</var><sub>fp</sub>.</td></tr>
<tr><td>W</td><td>Vacuum magnetic well (∂<sub>s</sub>V(0) − ∂<sub>s</sub>V(1)) / ∂<sub>s</sub>V(0), V the enclosed volume, with ∂<sub>s</sub>V = 4π²|√g|<sub>00</sub> from
the Jacobian's m = n = 0 coefficient on the VMEC++ half grid, extrapolated linearly to the axis and the edge.</td></tr>
<tr><td>χ</td><td>Flux compression in regions of bad curvature, a geometric proxy for turbulent transport. On the surface s = 0.49
(ρ = 0.7), take 101 field lines with labels α equally spaced over [−π/<var>N</var><sub>fp</sub>, π/<var>N</var><sub>fp</sub>) and 64 points on each,
θ equally spaced over [−π, π). χ is the mean over these points of H(σ B × κ · ∇α) |∇r|², weighted by |√g| normalised to mean
1, where H is the step function (H(0) = 0), κ the field-line curvature, σ the sign of the edge toroidal flux and
|∇r|² = a<sub>minor</sub>² |∇s|² / (4s).</td></tr>
</tbody></table>
<p>The sample grid for e<sub>max</sub> and L<sub>∇B</sub> is the one <code>constellaration</code> 0.2.6 uses: <var>n</var><sub>θ</sub> = 2<var>M</var><sub>eq</sub> + 6 and
<var>n</var><sub>φ</sub> = 2<var>N</var><sub>eq</sub> + 4, with <var>M</var><sub>eq</sub> and <var>N</var><sub>eq</sub> as above. The grid is part of the definition. On a finer grid the same
equilibrium gives a slightly different e<sub>max</sub> and L<sub>∇B</sub> (by up to about 0.008 in the S1 score for recent records), but every
submission is measured on its own official grid, which is why scores match the ConStellaration leaderboard bit for bit.</p>
<p>Each constraint is written g<sub>i</sub>(Γ) ≤ t<sub>i</sub> or g<sub>i</sub>(Γ) ≥ t<sub>i</sub> and normalised as
v<sub>i</sub> = (violation)/|t<sub>i</sub>|. A boundary is <b>feasible</b> when max<sub>i</sub> v<sub>i</sub> ≤ 0.01. A run that
does not converge or exceeds the time limit is infeasible.</p>"""


def _constraint_rows(bid: str) -> str:
    b = BOARDS[bid]
    sym = {"aspect_ratio": "A", "average_triangularity": '<span class="ovl">δ</span>', "edge_rotational_transform_over_n_field_periods": "ι̂",
           "log10_qi": "log<sub>10</sub> Q", "edge_magnetic_mirror_ratio": "Δ", "max_elongation": "e<sub>max</sub>",
           "flux_compression_in_regions_of_bad_curvature": "χ", "vacuum_well": "W"}
    rows = []
    for c in b.constraints:
        s = sym.get(c.metric, c.name)
        rows.append(f"<li>{s} {'≤' if c.sense == '<=' else '≥'} {c.target:g}"
                    + (" (normalised by 0.1)" if c.metric == "vacuum_well" else "") + "</li>")
    return "<ul>" + "".join(rows) + "</ul>"


def _track_h(bid: str, note: str = "") -> str:
    return f'<h3 id="track-{track_label(bid).lower()}">Track {track_label(bid)}: {track_name(bid)}{note}</h3>'


_TIES = ("<p>Ties: a score within 10<sup>−12</sup> of the standing record (on S3, a hypervolume gain of at most "
         "10<sup>−9</sup>) counts as equal, and the earlier submission keeps the record. Official scores reproduce bit "
         "for bit, so these tolerances only absorb floating-point rounding.</p>")


def _p1_tracks() -> str:
    return f"""
<p>P1 is scored on three tracks. Each is one of the ConStellaration benchmark problems and keeps its own record.</p>
{_track_h("s1-geometrical", ", a warm-up")}
<p>Minimise e<sub>max</sub> subject to</p>{_constraint_rows("s1-geometrical")}
<p>Score 1 − clip((e<sub>max</sub> − 1)/9, 0, 1) for a feasible boundary, else 0. The QI residual is not computed on this track.</p>
{_track_h("s2-simple-to-build")}
<p>Maximise L<sub>∇B</sub> subject to</p>{_constraint_rows("s2-simple-to-build")}
<p>Score clip(L<sub>∇B</sub>/20, 0, 1) for a feasible boundary, else 0.</p>
{_track_h("s3-mhd-stable")}
<p>Find a finite set 𝒳 of boundaries whose feasible members maximise the hypervolume dominated by the points
(−L<sub>∇B</sub>, A), both minimised, with reference point (1, 20). Constraints for each member:</p>{_constraint_rows("s3-mhd-stable")}
<p>Ignition scores the community's union of all accepted sets and credits a submission (at most
{BOARDS["s3-mhd-stable"].max_boundaries} boundaries) with the hypervolume it adds to that union.</p>
{_TIES}
{_track_h("s4-reactor-beta", " (statement in progress)")}
<p>Tracks S1 to S3 use a near-vacuum equilibrium, p(s) = 1 − s in VMEC units, as ConStellaration does. A power plant
runs at a volume-averaged β of several per cent, where pressure shifts the equilibrium and can drive instabilities.
Track S4 will ask for boundaries that meet the S2 constraints at a fixed volume-averaged β and are stable by the Mercier
criterion and to ideal ballooning modes on every flux surface. The value of β, the pressure profile and the stability
code are fixed with its checker; until then S4 keeps no scores.</p>"""


def released(p: dict) -> bool:
    """Whether a statement is released: version 1.0 or later, not marked as a draft."""
    v = p.get("version")
    return bool(v) and "draft" not in v and float(v.split()[0]) >= 1.0


def status(p: dict) -> str:
    if any(b in BOARDS for b in p["boards"]):
        return "live"
    return "released" if released(p) else "draft"


def statement_label(p: dict) -> str:
    v = p.get("version")
    if not v:
        return "Not stated yet"
    if not released(p):
        return f"Draft {v.split()[0]}, open for review"
    am = p.get("amendments") or []
    return f"Version {v}, amended {am[-1]['date']}" if am else f"Version {v}, released {RELEASED}"


_N = (2, 3, 4, 5)
_P11_PARTS = [
    dict(id="a", title="Nested surfaces",
         question="For each N = 2, 3, 4, 5: does an equilibrium exist as in the statement, with exactly N-fold symmetry?",
         cases=[dict(n=n, answer="constructed" if n == 2 else "unsolved") for n in _N],
         known="Gómez-Serrano, Liehr and Taylor (2026) prove existence, with a Lean 4 certificate, for every N above a "
               "threshold that the proof does not compute. Landreman (2026) and Issan et al. (2026) give explicit "
               "constructions for N = 2, not certified. N = 3, 4 and 5 are unsolved."),
    dict(id="b", title="Nested surfaces with a field that never vanishes",
         question="The same, with |B| > 0 on the closure of T.",
         cases=[dict(n=n, answer="constructed" if n == 2 else "unsolved") for n in _N],
         known="No certified answer for any N; in the large-N construction B vanishes on a circle. The explicit N = 2 "
               "families of Landreman (2026) and Issan et al. (2026) have a field that does not vanish; they are "
               "checked by hand and numerically, not certified. N = 3, 4 and 5 are unsolved."),
]


PROBLEMS: list[dict] = [
    dict(id="P1", slug="quasi-isodynamic-boundary", area="confinement", kind="record",
         title="A quasi-isodynamic plasma boundary",
         question="Which plasma boundary gives a confining field that is quasi-isodynamic, stable and buildable?",
         boards=["s1-geometrical", "s2-simple-to-build", "s3-mhd-stable", "s4-reactor-beta"], version="1.1",
         checker_state="pinned",
         amendments=[dict(version="1.1", date="2026-11-29",
                          text="Defines every quantity exactly as the verifier computes it, including the sample "
                               "grids, the minor radius and aspect ratio, the triangularity, the QI residual, the "
                               "gradient scale length and the flux compression. States that the submitted "
                               "coefficients set the equilibrium resolution and how ties are decided. Adds track S4 "
                               "(stable at reactor pressure) as a draft. Scoring is unchanged: every score and record "
                               "is the same as under version 1.0.")],
         why="The boundary fixes the confining field of a stellarator. Quasi-isodynamic fields confine fusion-born "
             "alpha particles, carry little bootstrap current and need no plasma current, so they can run in steady "
             "state without the current-driven disruptions of tokamaks. W7-X showed the approach works; a power plant "
             "needs better shapes that simpler coils can produce.",
         statement=lambda: _BOUNDARY + _p1_tracks(),
         resolution="<p>A record problem: there is no final answer, only a frontier. On S1 and S2 a submission sets a "
                    "record when its official score is higher than the standing record. On S3 it sets a record when it "
                    "adds hypervolume to the community front. In both cases an independent re-run must reproduce the "
                    "result first. Ties go to the earlier submission. A record whose largest normalised violation is at "
                    "most 0.008 is marked robust.</p>",
         checker="<p>Pinned: <code>constellaration==0.2.6</code> with VMEC++ at the high-fidelity preset, single-threaded, one "
                 "boundary at a time: the benchmark's frozen version. Results imported from the Hugging Face "
                 "leaderboard keep the leaderboard's score until Ignition re-runs them. Every pull request and every "
                 "record from the desk is run twice in fresh processes; a random tenth of other desk verdicts is "
                 "checked the same way. Receipts carry the input and output hashes and the software versions.</p>",
         derived="Constraint values are read from <code>constellaration/problems.py</code> 0.2.6 "
                 "(GeometricalProblem, SimpleToBuildQIStellarator, MHDStableQIStellarator).",
         refs=[("ConStellaration (Cadena et al. 2025)", "https://arxiv.org/abs/2506.19583"),
               ("Goodman et al. 2023, precisely QI fields", "https://doi.org/10.1017/S002237782300065X"),
               ("Kappel, Landreman, Malhotra, magnetic gradient scale length", "https://arxiv.org/abs/2309.11342")]),
    dict(id="P2", slug="alpha-particle-confinement", area="confinement", kind="record",
         title="Alpha-particle confinement",
         question="Which field keeps fusion-born alpha particles inside the plasma until they have heated it?",
         boards=["n2-alpha-confinement"], version="0.9 draft", checker_state="chosen",
         why="Alphas carry a fifth of D-T fusion power. Those that leave before slowing down cool nothing and can "
             "damage the wall. Prompt alpha losses are a known weakness of non-optimised stellarators.",
         statement=lambda: """
<p>Given a boundary Γ in the format of P1 that satisfies the constraints of track S2, scale its P1 equilibrium to the
size of ARIES-CS: plasma volume 444 m³ and volume-averaged field 5.86 T. Launch N alpha particles at 3.5 MeV, with
isotropic pitch, uniformly in volume on the flux surface s = 0.3, and follow collisionless guiding-centre orbits for
0.2 s. Minimise the fraction f<sub>α</sub> of particles that cross s = 1 within 0.2 s.</p>
<p>The scale, the energy, the starting surface and the tracing time are those of the comparison of optimised
stellarators by Bader et al. (2021). Not fixed yet: the number of particles N and the random seed, which set the
statistical error; they are fixed with the checker.</p>""",
         resolution="<p>A record problem with statistics: f<sub>α</sub> is a binomial estimate, so a new record must "
                    "beat the standing one by more than twice the combined standard error.</p>",
         checker="<p>Chosen, not pinned yet: SIMPLE guiding-centre tracing with a fixed random seed.</p>",
         derived="Draft by the Ignition editors; scale and tracing set-up from Bader et al. (2021).",
         refs=[("Bader et al. 2021, energetic particle transport in optimized stellarators",
                "https://arxiv.org/abs/2106.00716")]),
    dict(id="P3", slug="turbulent-transport", area="confinement", kind="record",
         title="Turbulent heat transport",
         question="Which shape lowers the turbulent heat flux at fixed gradients?",
         boards=[], version="0.5 draft", checker_state="none",
         why="Turbulence, not collisions, sets confinement in optimised stellarators. W7-X's best results came from "
             "suppressing ion-temperature-gradient turbulence.",
         statement=lambda: """
<p>Given a boundary Γ in the format of P1 that satisfies the constraints of track S3, minimise the time-averaged
ion heat flux Q<sub>i</sub>, in gyro-Bohm units, from nonlinear gyrokinetic simulations in flux tubes on the
surface s = 0.5 at fixed normalised gradients a/L<sub>T</sub> and a/L<sub>n</sub>.</p>
<p>The gyrokinetic model, resolution, gradients and the averaging window are fixed with the checker. Until then
the χ constraint of track S3 is the proxy.</p>""",
         resolution="<p>A record problem; a record must hold under a second simulation at doubled resolution.</p>",
         checker="<p>None chosen yet. The open question is the cheapest model whose ranking agrees with full "
                 "gyrokinetics.</p>",
         derived="Draft by the Ignition editors.",
         refs=[("Optimization of nonlinear turbulence in stellarators, J. Plasma Phys. 2024",
                "https://arxiv.org/abs/2310.18842")]),
    dict(id="P4", slug="coils-for-a-target-plasma", area="magnets", kind="record",
         title="Coils for a target plasma",
         question="Which manufacturable coils reproduce a given plasma boundary's field?",
         boards=["n1-coils-certified"], version="0.9 draft", checker_state="building",
         why="A boundary is only useful if coils outside the plasma can make its field. Coil complexity, spacing and "
             "curvature decide cost and buildability, and today they are the main reason stellarators are hard to "
             "build.",
         statement=lambda: """
<p>Given a target boundary Γ, fixed per round by its content hash (the standing S2 record of P1), find
N<sub>c</sub> modular filamentary coils per half field period, repeated by stellarator and field-period
symmetry. Each coil is a closed curve γ<sub>i</sub> given by a Fourier series of order ≤ 12 and carries current
I<sub>i</sub>. With B the Biot–Savart field of all coils and n the unit normal of Γ, minimise the normalised
field error</p>
<p class="eq">f<sub>B</sub> = ( ∫<sub>Γ</sub> (B·n)² dA / ∫<sub>Γ</sub> |B|² dA )<sup>1/2</sup></p>
<p>subject to a minimum coil–coil distance d<sub>cc</sub>, a minimum coil–plasma distance d<sub>cs</sub> and a maximum
curvature κ<sub>max</sub>. As in the CoilStellaration benchmark, the requirements are dimensionless: d<sub>cc</sub>/a,
d<sub>cs</sub>/a and aκ<sub>max</sub>, with a the minor radius of Γ.</p>
<p>Not fixed yet: one value of each. CoilStellaration samples N<sub>c</sub> from 4 to 8, d<sub>cc</sub>/a from 0.3 to 0.7,
d<sub>cs</sub>/a from 0.5 to 1.0 and aκ<sub>max</sub> from 1.5 to 5.0, and sets no bound on coil length. Ignition fixes one
value of each from these ranges, and decides whether to bound the total length, in release 1.0 with the checker.</p>""",
         resolution="<p>A record problem. The certified track ranks by a rigorous upper bound on f<sub>B</sub>, not by "
                    "the floating-point estimate, so a record cannot be an artefact of quadrature.</p>",
         checker="<p>Being built: SIMSOPT geometry; f<sub>B</sub> and the distances bounded with interval arithmetic "
                 "over the Biot–Savart integral and the curve parametrisation. Until it is pinned, no scores are kept.</p>",
         derived="Draft by the Ignition editors; requirement types follow CoilStellaration (Ewers et al. 2026).",
         refs=[("CoilStellaration (Ewers et al. 2026)", "https://arxiv.org/abs/2611.12689"),
               ("SIMSOPT", "https://github.com/hiddenSymmetries/simsopt")]),
    dict(id="P5", slug="power-exhaust", area="exhaust", kind="record",
         title="Power exhaust",
         question="Which divertor geometry keeps the peak heat flux on the wall below what materials survive?",
         boards=[], version="0.5 draft", checker_state="none",
         why="Every watt of heating and alpha power must leave through a small wetted area. Peak heat flux limits "
             "power density in every magnetic-confinement concept.",
         statement=lambda: """
<p>Given the magnetic field of a P1 boundary and its coils (P4), and target plates described as surfaces in a fixed
format, minimise the peak steady-state heat flux q<sub>peak</sub> on the plates for an exhaust power P<sub>sep</sub>
crossing the last closed flux surface, subject to a minimum distance between plates and plasma.</p>
<p>The transport model (field-line diffusion or a fluid edge code), P<sub>sep</sub> and the plate format are fixed with
the checker.</p>""",
         resolution="<p>A record problem.</p>",
         checker="<p>None chosen yet.</p>", derived="Draft by the Ignition editors.",
         refs=[("Stellarator island divertor shape optimisation", "https://arxiv.org/abs/2602.24049")]),
    dict(id="P6", slug="operating-scenario", area="operation", kind="record",
         title="An operating scenario",
         question="Which actuator programme takes a given tokamak to its highest fusion gain within its limits?",
         boards=["n5-tokamak-scenario"], version="0.9 draft", checker_state="chosen",
         why="A machine is only as good as the path to its operating point. In a tokamak, the ramp of the plasma "
             "current, heating and fuelling decide whether the plasma reaches burn or disrupts on the way. A "
             "stellarator needs no current ramp, but it still needs a heating and fuelling scenario; open transport "
             "solvers for stellarators exist (T3D), and a stellarator track can be added once a machine description "
             "and limits are fixed for it.",
         statement=lambda: """
<p>For a fixed public machine description (geometry, field, heating systems and their limits), find time traces of
heating power, plasma current and fuelling over a discharge that maximise the fusion gain Q at flat-top in the
core transport simulator, subject to the Greenwald density fraction, normalised beta and safety-factor limits at
every time step.</p>
<p>The machine description, transport model and limits are fixed with the checker.</p>""",
         resolution="<p>A record problem.</p>",
         checker="<p>Chosen, not pinned yet: TORAX.</p>", derived="Draft by the Ignition editors.",
         refs=[("TORAX", "https://github.com/google-deepmind/torax"),
               ("T3D, transport for tokamaks and stellarators", "https://t3d.readthedocs.io/en/latest/")]),
    dict(id="P7", slug="plasma-prediction", area="operation", kind="record",
         title="Plasma prediction",
         question="Which model reconstructs and forecasts a tokamak plasma's state from its diagnostics?",
         boards=["n6-plasma-prediction"], version="1.1 draft", checker_state="chosen",
         amendments=[dict(version="1.1 draft", date="2026-11-29",
                          text="Version 1.0 adopted the TokaMark benchmark without fixing the paper version, the "
                               "evaluation code, the data revision, the test split or how one track's score is formed, "
                               "so it did not fix a question. It also asked for disruption forecasts, which no "
                               "TokaMark task scores. The statement is a draft again until these are pinned; the "
                               "fourteen tasks are listed below.")],
         why="Control needs prediction. A tokamak drives a large current through its plasma, and a disruption of that "
             "current can damage the machine, so forecasting the plasma state in time is the basis of disruption "
             "avoidance in a tokamak plant. FAIR-MAST publishes 11,573 MAST shots with harmonised signals, and "
             "TokaMark defines scored tasks on them.",
         statement=lambda: """
<p>A submission is a model that reconstructs or forecasts MAST plasma signals. The tasks are those of TokaMark,
version 3 of the paper (11 June 2026): 14 tasks on 39 harmonised signals from 11,573 shots of the FAIR-MAST data,
each scored by normalised root-mean-square error (NRMSE). Each task is a track.</p>
<table class="formal"><thead><tr><th>Task</th><th>Target</th><th>Kind</th></tr></thead><tbody>
<tr><td>1-1</td><td>Shape parameters, current-density metrics</td><td>Reconstruction</td></tr>
<tr><td>1-2</td><td>Plasma boundary</td><td>Reconstruction</td></tr>
<tr><td>1-3</td><td>Flux map</td><td>Reconstruction</td></tr>
<tr><td>2-1</td><td>Currents, current-density metrics, shape parameters</td><td>Forecast from control inputs</td></tr>
<tr><td>2-2</td><td>Plasma boundary</td><td>Forecast from control inputs</td></tr>
<tr><td>2-3</td><td>Flux map</td><td>Forecast from control inputs</td></tr>
<tr><td>3-1</td><td>Thomson scattering</td><td>Autoregressive forecast</td></tr>
<tr><td>3-2</td><td>Radiated power signals</td><td>Autoregressive forecast</td></tr>
<tr><td>3-3</td><td>Thomson scattering, current-density metrics</td><td>Forecast from control inputs, with history</td></tr>
<tr><td>4-1</td><td>Soft X-ray</td><td>Autoregressive forecast, with history</td></tr>
<tr><td>4-2</td><td>Soft X-ray</td><td>Autoregressive forecast, with history</td></tr>
<tr><td>4-3</td><td>Shape parameters</td><td>Forecast from control inputs, with history</td></tr>
<tr><td>4-4</td><td>Plasma current</td><td>Autoregressive forecast, with history</td></tr>
<tr><td>4-5</td><td>Mirnov coils</td><td>Autoregressive forecast, with history</td></tr>
</tbody></table>
<p>Not fixed yet: the commit of the evaluation code
(<a href="https://github.com/UKAEA-IBM-STFC-Fusion-FMs/tokamark_baseline" rel="noopener">tokamark_baseline</a>), the
revision of the data, which of TokaMark's two test splits counts (a random 80/10/10 split of shots, or the last two
experimental campaigns held out), and how a task's NRMSE values over signals and shots form one score.</p>""",
         resolution="<p>A record problem. Each TokaMark task is a track with its own record, once the score of a track is "
                    "fixed.</p>",
         checker="<p>Chosen, not pinned yet: TokaMark's released evaluation code.</p>",
         derived="Draft by the Ignition editors from TokaMark (Rousseau et al. 2026, version 3).",
         refs=[("TokaMark, version 3", "https://arxiv.org/abs/2602.10132v3")]),
    dict(id="P8", slug="tritium-breeding", area="nuclear", kind="record",
         title="Tritium self-sufficiency",
         question="Which blanket breeds more tritium than the plant burns, in the least space?",
         boards=["n3-breeding-blanket"], version="0.9 draft", checker_state="chosen",
         why="A D-T plant must breed its own tritium; there is too little in the world to buy. The blanket competes "
             "for space with the shielding that protects the magnets.",
         statement=lambda: """
<p>Around a fixed D-T neutron source and first-wall geometry, choose blanket layers (materials from a fixed list,
thicknesses and lithium-6 enrichment). Minimise the total radial thickness subject to a tritium breeding ratio
TBR ≥ 1.10 with Monte Carlo standard error below 0.005, and a fast-neutron fluence on the magnet below a fixed
limit over the plant lifetime.</p>
<p>Geometry, materials list, nuclear data library and the fluence limit are fixed with the checker.</p>""",
         resolution="<p>A record problem.</p>",
         checker="<p>Chosen, not pinned yet: OpenMC with a nuclear data library.</p>",
         derived="Draft by the Ignition editors.", refs=[("OpenMC", "https://github.com/openmc-dev/openmc")]),
    dict(id="P9", slug="materials-under-neutrons", area="nuclear", kind="record",
         title="Materials under fusion neutrons",
         question="Which structural material keeps its strength after years of 14 MeV neutrons?",
         boards=[], version=None, checker_state="none",
         why="First wall and blanket structures set the plant's lifetime. No facility yet produces fusion-like "
             "neutron damage at scale, so computation carries much of the screening.",
         statement=lambda: "<p>Not stated yet. No computational checker exists whose ranking of candidate alloys is "
                           "trusted to agree with irradiation experiments. The problem is listed so the collection "
                           "is complete.</p>",
         resolution="<p>Not defined yet. It is fixed together with the statement.</p>",
         checker="<p>None chosen.</p>", derived="Listed by the Ignition editors; no statement yet.", refs=[]),
    dict(id="P10", slug="cost-of-electricity", area="plant", kind="record",
         title="The cost of electricity",
         question="Which consistent plant design gives the lowest cost of electricity?",
         boards=["n4-plant-cost"], version="0.9 draft", checker_state="none",
         why="Fusion competes with other clean power on price. Physics, engineering and cost trade against each "
             "other only inside a single consistent plant model.",
         statement=lambda: """
<p>In an open systems code at a pinned version, choose the free design variables of a power plant to minimise the
levelised cost of electricity subject to the code's physics and engineering limits and a net electric output of at
least 500 MW. Every input not chosen by the solver is fixed in the checker release.</p>""",
         resolution="<p>A record problem; the cost model is a convention, so records compare designs, not "
                    "forecasts.</p>",
         checker="<p>None chosen yet. The candidate is PROCESS, an open systems code.</p>",
         derived="Draft by the Ignition editors.", refs=[]),
    dict(id="P11", slug="grad-conjecture-small-n", area="foundations", kind="decisive",
         title="Grad's conjecture at stellarator periods",
         question="Do smooth equilibria with nested pressure surfaces and only N-fold symmetry exist for N = 2, …, 5?",
         boards=["lean-grad-small-n"], version="1.1", checker_state="building",
         amendments=[dict(version="1.1", date="2026-11-29",
                          text="Version 1.0 said N = 2 to 5 was unsolved, but explicit equilibria with two field "
                               "periods were already published (Landreman 2026; Issan, Citrin, Landreman and Tracey "
                               "2026). Version 1.1 lists them under known results and records N = 2 as answered by "
                               "construction, not yet certified. It also says that a certified answer for any other N "
                               "below the threshold of the large-N proof is recorded.")],
         why="Stellarator design assumes smooth 3D equilibria with nested surfaces exist. Grad conjectured in 1967 "
             "that, with non-constant pressure, they need a continuous symmetry. Counterexamples are now proved for "
             "every sufficiently large number of field periods N, without saying how large, and given explicitly for "
             "N = 2. Most optimised stellarator designs use N = 2 to 5 (W7-X has 5); heliotrons use more (LHD has "
             "10).",
         statement=lambda: """
<h3 id="part-a">Part (a)</h3>
<p>For N ∈ {2, 3, 4, 5}, decide whether there exist a solid torus T ⊂ ℝ³ with smooth boundary and a smooth vector
field B and a smooth non-constant function p on the closure of T such that</p>
<p class="eq">(∇ × B) × B = ∇p and ∇·B = 0 in T, &nbsp; B·n = 0 on ∂T,</p>
<p>the level sets of p are nested tori that foliate T outside one closed curve, and the group of Euclidean
isometries g with g(T) = T, g<sub>*</sub>B = B and p ∘ g = p is exactly the cyclic group generated by a rotation by
2π/N about a fixed axis.</p>
<p>This is part (a). Each value of N is a separate question. N = 2 to 5 are the periods of most optimised stellarator
designs; a certified answer for any other N below the threshold of the known construction is recorded as well.</p>
<h3 id="part-b">Part (b)</h3>
<p>The same question with, in addition, |B| &gt; 0 on the closure of T.</p>
<h3 id="known-results">Known results</h3>
<p>Gómez-Serrano, Liehr and Taylor (2026) prove existence for every N above a threshold N<sub>0</sub>, with a Lean 4
certificate; the proof does not compute N<sub>0</sub>. In their construction B vanishes on a circular axis, so it does not
answer part (b).</p>
<p>Landreman (2026) gives two families of exact, closed-form, smooth equilibria with two field periods, nested toroidal
flux surfaces and a pressure whose gradient vanishes only on the magnetic axis; the field does not vanish. They are
stellarator symmetric, but stellarator symmetry reverses B, so it is not one of the isometries counted above. Issan,
Citrin, Landreman and Tracey (2026) extend both families to break stellarator symmetry, still with two field periods.
The equations were checked by hand and against numerical equilibria; nothing is certified by computer. Ignition records
N = 2 as answered by construction for parts (a) and (b). It counts as solved when a Lean certificate checks a
construction against this statement, including its symmetry group. N = 3, 4 and 5 are unsolved.</p>""",
         resolution="<p>Decisive. Solved for a given N when a construction or an impossibility proof is certified in "
                    "Lean 4 against the audited statement core, with no axioms beyond the language's three standard "
                    "ones. Part (a) and part (b) are settled separately, and each N on its own. A published "
                    "construction that is not certified is listed as answered by construction.</p>",
         checker="<p>Being built: Lean 4 with Mathlib. The statement core is being written; people audit it and it "
                 "is frozen before proofs are accepted.</p>",
         derived="Statement by the Ignition editors from the cited papers; open for review.",
         refs=[("Gómez-Serrano, Liehr, Taylor 2026", "https://arxiv.org/abs/2609.24739"),
               ("Landreman 2026", "https://arxiv.org/abs/2609.26742"),
               ("Issan, Citrin, Landreman, Tracey 2026", "https://arxiv.org/abs/2610.07304"),
               ("Grad 1967, Toroidal containment of a plasma", "https://doi.org/10.1063/1.1761965")]),
    dict(id="P12", slug="quasisymmetry-in-a-volume", area="foundations", kind="decisive",
         title="Quasisymmetry in a volume",
         question="Can a non-axisymmetric magnetohydrostatic equilibrium be exactly quasisymmetric on every surface?",
         boards=["lean-quasisymmetry"], version="1.1", checker_state="chosen",
         amendments=[dict(version="1.1", date="2026-11-29",
                          text="Version 1.0 required N ≠ 0, which left out quasi-axisymmetry (N = 0), the most "
                               "studied class. Version 1.1 allows any (M, N) ≠ (0, 0) and names the three classes.")],
         why="Quasisymmetric stellarators are designed as if exact quasisymmetry in a volume were possible. Near-axis "
             "theory suggests it is overdetermined; optimisers reach it only approximately. The answer tells "
             "designers what to aim for.",
         statement=lambda: """
<p>Decide whether there exist a solid torus T and a smooth solution (B, p) of (∇ × B) × B = ∇p, ∇·B = 0 in T with
B·n = 0 on ∂T, with nested toroidal flux surfaces foliating T outside a magnetic axis and |B| &gt; 0, such that the
solution has no continuous Euclidean symmetry and |B| is quasisymmetric on every flux surface: in Boozer
coordinates (ψ, θ, φ), |B| = f(ψ, Mθ − Nφ) for fixed integers (M, N) ≠ (0, 0). This covers quasi-axisymmetry
(N = 0), quasi-helical symmetry (M ≠ 0 and N ≠ 0) and quasi-poloidal symmetry (M = 0).</p>
<p>Constant pressure (force-free or vacuum fields) counts. Approximate quasisymmetry, or exact
quasisymmetry on a single surface, does not.</p>""",
         resolution="<p>Decisive. Solved by a construction or an impossibility proof, certified in Lean 4 against the "
                    "audited statement core.</p>",
         checker="<p>Chosen, not pinned yet: Lean 4 with Mathlib. The Boozer-coordinate definition will be part of "
                 "the audited statement core, which is not written yet.</p>",
         derived="Statement by the Ignition editors; open for review.",
         refs=[("Sengupta et al. 2023, Periodic Korteweg-de Vries soliton potentials generate magnetic field "
                "strength with excellent quasisymmetry", "https://arxiv.org/abs/2302.13924"),
               ("Garren and Boozer 1991, Existence of quasihelically symmetric stellarators, Phys. Fluids B 3, 2822",
                "https://scilit.com/publications/1802fc365445dd08c52b5a7faee4ce4d")]),
]

# Why a problem does not accept submissions yet, what it takes, and what someone can do today.
READINESS: dict[str, dict] = {
    "P1": dict(you_can="Point your agent at one of the three tracks. Each keeps its own record and leaderboard."),
    "P2": dict(why_not="The number of particles and the random seed are not fixed yet, and the tracing code is not "
                       "pinned, so a score today could change.",
               to_open="Pin the tracing code, fix those numbers in statement 1.0, and check the code against "
                       "published loss fractions.",
               you_can="Review the draft statement, or propose the numbers with a reference."),
    "P3": dict(why_not="No checker is chosen. Full gyrokinetic simulations cost too much per submission, and no "
                       "cheaper model is yet shown to rank shapes the same way.",
               to_open="Choose a gyrokinetic model and resolution, fix the gradients, and show that its ranking "
                       "agrees with full simulations on known shapes.",
               you_can="Propose a checker. Until one exists, the χ constraint of P1 track S3 stands in for "
                       "turbulence."),
    "P4": dict(why_not="The checker is being built. It bounds the field error and the coil distances rigorously, "
                       "with interval arithmetic, and is not pinned yet. The coil count and the three engineering "
                       "limits are not fixed yet.",
               to_open="Pin the checker, fix one value of the coil count and of each limit from the CoilStellaration "
                       "ranges in statement 1.0, and certify the bounds on published coil sets.",
               you_can="Review the draft statement, or propose the values with a coil set that meets them."),
    "P5": dict(why_not="No checker is chosen. Edge transport codes are weakly validated, and the choice between "
                       "field-line diffusion and a fluid edge code is not made.",
               to_open="Choose the transport model, fix the exhaust power and the plate format, and pin the code.",
               you_can="Propose a transport model, with evidence that it matches measured heat loads."),
    "P6": dict(why_not="The machine description, the transport model and the limits are not fixed yet.",
               to_open="Pin TORAX at a version, publish the machine description and its limits, and reproduce a "
                       "reference scenario.",
               you_can="Review the draft statement, or propose a public machine description."),
    "P7": dict(why_not="The statement adopts TokaMark's fourteen tasks but does not yet fix the code commit, the data "
                       "revision, the test split or how one track's score is formed.",
               to_open="Pin TokaMark's evaluation code at a commit and the data at a revision, choose the split, define "
                       "each track's score, and release statement 1.2 with the checker.",
               you_can="Read the TokaMark paper. Models can be trained now on the public FAIR-MAST data."),
    "P8": dict(why_not="The geometry, the materials list, the nuclear data library and the fluence limit are not "
                       "fixed yet.",
               to_open="Pin OpenMC and a nuclear data library, publish the geometry and the materials, and "
                       "reproduce a reference breeding ratio.",
               you_can="Review the draft statement, or propose a reference blanket to check the setup."),
    "P9": dict(why_not="No computational checker exists whose ranking of alloys is trusted to agree with "
                       "irradiation experiments.",
               to_open="Find a property that a pinned code can compute and that experiments confirm for known "
                       "alloys, then write the statement around it.",
               you_can="Propose a statement and a checker, with evidence that it ranks known alloys correctly."),
    "P10": dict(why_not="No systems code is chosen yet, and its fixed inputs are not written.",
                to_open="Choose and pin an open systems code (the candidate is PROCESS), publish every fixed input, "
                        "and reproduce a published design point.",
                you_can="Review the draft statement, or propose the fixed inputs."),
    "P11": dict(why_not="The statement is released, but its Lean statement core is still being written. People "
                        "must audit it before any proof is accepted, so that a proof cannot settle a different "
                        "question.",
                to_open="Freeze the audited Lean statement and pin the Lean and Mathlib versions.",
                you_can="Review the statement. Work on N = 3, 4 and 5 can start now, and so can a Lean "
                        "formalisation of the N = 2 constructions."),
    "P12": dict(why_not="The statement is released, but its Lean statement core, including the definition of "
                        "Boozer coordinates, is not written yet.",
                to_open="Write and audit the Lean statement core, then pin the Lean and Mathlib versions.",
                you_can="Review the statement."),
}

# The reference stellarator plant as a chain of problems: each link takes the verified results of the links
# it names in `takes`. Links in the same stage depend only on earlier stages, so they can be solved in parallel.
PLANT_CHAIN = [
    dict(id="P1", stage=1, takes=[], io="the plasma boundary (stellarator-boundary.v1)"),
    dict(id="P2", stage=2, takes=["P1"], io="the alpha loss fraction"),
    dict(id="P3", stage=2, takes=["P1"], io="the ion heat flux"),
    dict(id="P4", stage=2, takes=["P1"], io="the coils (coil-set.v1)"),
    dict(id="P5", stage=3, takes=["P1", "P4"], io="the peak heat flux on the plates"),
    dict(id="P8", stage=3, takes=["P1", "P4"], io="the blanket, its tritium breeding ratio and the neutron spectrum at the wall"),
    dict(id="P9", stage=4, takes=["P8"], io="the lifetime of the wall material"),
    dict(id="P10", stage=5, takes=["P1", "P2", "P3", "P4", "P5", "P8", "P9"],
         io="a plant design point and its cost of electricity (plant-point.v1)"),
]

OUT_OF_SCOPE = [
    ("Inertial-fusion target design", "Radiation-hydrodynamics codes and target physics are dual-use and export "
                                      "controlled. Ignition does not host problems that need them."),
    ("Reverse engineering of closed codes", "Problems use open codes or publish their checker. Ignition does not "
                                             "host work that recreates proprietary or controlled software."),
]


def track_status(p: dict, bid: str) -> str:
    """A live track accepts submissions; a planned track of a live problem has its own draft statement."""
    if bid in BOARDS:
        return "live"
    st = status(p)
    return "draft" if st == "live" else st


def tracks(p: dict) -> list[dict]:
    """The scored tracks of a record problem. Decisive problems have parts instead."""
    if p["kind"] != "record":
        return []
    return [{"id": bid, "label": track_label(bid), "name": track_name(bid), "status": track_status(p, bid),
             "url": f"/board/{bid}" if bid in BOARDS else None} for bid in p["boards"]]


def catalog() -> list[dict]:
    """Every track that does not accept submissions yet, with its problem and that problem's status words."""
    out = []
    for c in CATALOG:
        p = by_id_raw(c["problem"])
        st = track_status(p, c["id"])
        out.append({**c, "title": track_name(c["id"]), "problem_title": p["title"],
                    "area": dict((a, t) for a, t, _ in AREAS)[p["area"]],
                    "status": st, "status_label": STAGE_LABEL[st],
                    "label": f"{c['problem']} track {track_label(c['id'])}" if track_label(c["id"]) else c["problem"]})
    return out


def live_entry(b: Board) -> dict:
    p = next(q for q in PROBLEMS if b.id in q["boards"])
    return {"id": b.id, "problem": p["id"], "problem_title": p["title"], "title": track_name(b.id),
            "label": f"{p['id']} track {track_label(b.id)}", "area": dict((a, t) for a, t, _ in AREAS)[p["area"]],
            "verification": "simulated", "status": "live", "status_label": STAGE_LABEL["live"],
            "summary": b.summary, "verifier": b.verifier, "format": b.format}


def public(p: dict) -> dict:
    out = {k: v for k, v in p.items() if k != "statement"}
    out["statement"] = p["statement"]()
    st = status(p)
    out["status"] = st
    out["status_label"] = STAGE_LABEL[st]
    out["status_text"] = next(t for k, _, t in STAGES if k == st)
    out["stage"] = [k for k, _, _ in STAGES].index(st) + 1
    out["stages"] = len(STAGES)
    out["statement_released"] = released(p)
    out["statement_label"] = statement_label(p)
    out["checker_label"] = CHECKER_STATES[p["checker_state"]]
    out.update({"why_not": None, "to_open": None, "you_can": None, **READINESS[p["id"]]})
    out["kind_label"], out["kind_text"] = KINDS[p["kind"]]
    out["tracks"] = tracks(p)
    out["parts"] = _P11_PARTS if p["id"] == "P11" else []
    out["released"] = RELEASED
    out["amendments"] = p.get("amendments", [])
    out["amended"] = out["amendments"][-1]["date"] if out["amendments"] else None
    out["area_title"] = dict((a, t) for a, t, _ in AREAS)[p["area"]]
    i = [q["id"] for q in PROBLEMS].index(p["id"])
    out["discuss_url"] = f"{CODE_WEB}/issues/new?title={quote(p['id'] + ': ')}"
    out["prev"] = PROBLEMS[i - 1]["id"] if i else None
    out["next"] = PROBLEMS[i + 1]["id"] if i + 1 < len(PROBLEMS) else None
    return out


def all_public() -> dict:
    ps = [public(p) for p in PROBLEMS]
    return {"released": RELEASED, "scope": SCOPE,
            "areas": [{"id": a, "title": t, "summary": s} for a, t, s in AREAS],
            "stages": [{"id": k, "label": t, "text": x, "problems": [p["id"] for p in ps if p["status"] == k]}
                       for k, t, x in STAGES],
            "counts": {"problems": len(ps), "released": sum(p["statement_released"] for p in ps),
                       "drafts": sum(not p["statement_released"] and bool(p["version"]) for p in ps),
                       "not_stated": sum(not p["version"] for p in ps),
                       "live": sum(p["status"] == "live" for p in ps)},
            "opening_rule": OPENING_RULE,
            "checker_states": [{"id": k, "label": t} for k, t in CHECKER_STATES.items()],
            "kinds": [{"id": k, "label": t, "text": x} for k, (t, x) in KINDS.items()],
            "problems": ps,
            "plant_chain": PLANT_CHAIN,
            "out_of_scope": [{"title": t, "reason": r} for t, r in OUT_OF_SCOPE]}


def plant_links() -> dict:
    sts = [status(by_id_raw(link["id"])) for link in PLANT_CHAIN]
    return {"total": len(sts), "live": sts.count("live"),
            "building": sum(by_id_raw(link["id"])["checker_state"] == "building" for link in PLANT_CHAIN)}


# A released version's text never changes: its hash is recorded once, and tests/test_problem_structure.py fails
# when the live text of a released version no longer matches. A change of meaning needs a new version.
STATEMENT_LOCK = Path(__file__).with_name("statements.lock.json")


def statement_hash(p: dict) -> str:
    text = "\n".join((p["question"], p["statement"](), p["resolution"]))
    return hashlib.sha256(text.encode()).hexdigest()


def lock_entries() -> dict[str, str]:
    """The hash of every released version as it reads now, keyed P<n>@<version>."""
    return {f"{p['id']}@{p['version']}": statement_hash(p) for p in PROBLEMS if released(p)}


def update_lock(lock: dict[str, str]) -> dict[str, str]:
    """Add the versions released since the lock was written. A recorded hash is never replaced."""
    return {**lock_entries(), **lock}


def by_id_raw(pid: str) -> dict:
    return next(p for p in PROBLEMS if p["id"] == pid)


def by_id(pid: str) -> dict | None:
    pid = pid.upper() if pid.lower().startswith("p") and pid[1:].isdigit() else pid
    return next((public(p) for p in PROBLEMS if p["id"] == pid or p["slug"] == pid), None)


def for_board(bid: str) -> dict | None:
    return next((public(p) for p in PROBLEMS if bid in p["boards"]), None)


if __name__ == "__main__":
    # python -m arena.problems lock: record the hash of each newly released version in statements.lock.json
    if sys.argv[1:] == ["lock"]:
        old = json.loads(STATEMENT_LOCK.read_text()) if STATEMENT_LOCK.exists() else {}
        new = update_lock(old)
        STATEMENT_LOCK.write_text(json.dumps(dict(sorted(new.items())), indent=1) + "\n")
        print("\n".join(f"added {k}" for k in new if k not in old) or "nothing new")
    else:
        sys.exit("usage: python -m arena.problems lock")
