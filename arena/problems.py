"""The Ignition Problems: the canonical list of computational problems between today's experiments
and a fusion power plant, numbered by area (SCOPE). Each has a formal statement, a status, a
resolution criterion and a checker. A record problem is scored on one or more tracks, each with its
own leaderboard; a decisive problem has parts, each settled once by a certified proof.

Status says one thing only: how far a problem is from accepting submissions (STAGES). It follows from
two facts kept per problem: whether the statement is released (it has a `version`, 1.0 or later; a draft
has only a `draft` date) and the state of its checker (CHECKER_STATES). Whether a question is answered is separate: records for tracks, solved or
unsolved for parts.

Statements are versioned. A change of meaning is a new version, released on a date with a change note in
`amendments`. Since the lock (LOCKED_SINCE), the text of a released version is never edited in place; version_rule()
names the texts edited before it. Superseded texts are kept in
statement_history.json and every released text is hashed in statements.lock.json. The numbers in the live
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
     "The exact question is fixed and has a version number, 1.0 or later; drafts have only a date. The program or "
     "proof checker that will judge answers is chosen or being built, and is not pinned yet. Nothing is scored."),
    ("live", "Accepting submissions",
     "The statement is released and the checker is pinned: Ignition runs it at an exact version, and a fresh run "
     "gave the recorded scores of known results. Every submission is checked, and a record counts once an "
     "independent re-run confirms it."),
]
# One word for each idea, used the same way on every problem.
TERMS = [
    ("fixed", "A part of the question is fixed when the statement or its draft states it exactly. It changes only "
              "with a new draft or a new version."),
    ("pinned", "A checker is pinned when Ignition runs it at an exact version with fixed settings, and a fresh run "
               "gave the recorded results of known cases. Naming a code and its version chooses the checker; it "
               "does not pin it."),
]
STAGE_LABEL = {k: t for k, t, _ in STAGES}
CHECKER_STATES = {
    "none": "No checker chosen",
    "chosen": "Checker chosen, not pinned",
    "building": "Checker being built",
    "pinned": "Checker pinned",
}
OPENING_RULE = ("A problem accepts submissions when its statement is released with a version number and its checker "
                "is pinned: it runs at an exact version, and a fresh run gave the recorded scores of known results. "
                "No scores are kept before that, so no result can be invalidated by a later fix to the checker.")
KINDS = {
    "record": ("Record problem", "There is no final answer. The best confirmed result is the record, and a "
                                 "submission counts when a re-run confirms that it beats it. A problem with several "
                                 "tracks keeps one record per track."),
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
<p>The submission sets the resolution of the equilibrium, and VMEC++ receives a truncation of Γ. Let m* be the
largest m, and n* the largest n as a signed number, among the coefficients with |R<sub>mn</sub>| or |Z<sub>mn</sub>| greater
than 10<sup>−15</sup>. VMEC++ uses the poloidal modes m = 0, …, <var>M</var><sub>eq</sub> − 1 with <var>M</var><sub>eq</sub> = max(10, m*),
and the toroidal modes with |n| ≤ <var>N</var><sub>eq</sub>, where <var>N</var><sub>eq</sub> = max(10, n*). The equilibrium boundary
Γ<sub>eq</sub> is Γ without the coefficients outside these ranges. So when m* ≥ 10 the coefficients with m = m* never reach
VMEC++, whatever their size, and a coefficient with n &lt; −<var>N</var><sub>eq</sub> is dropped too. They still raise the
resolution and refine the sample grids below, which can change the score of the same Γ<sub>eq</sub> or stop VMEC++ from
converging. As of 29 November 2026, 1,341 of 25,199 recorded boundaries have coefficients that VMEC++ never receives,
the largest 5.3 × 10<sup>−6</sup>; the S2 record's only coefficient beyond m = 10 is R<sub>14,14</sub> = 10<sup>−14</sup>, which sets
<var>M</var><sub>eq</sub> = <var>N</var><sub>eq</sub> = 14 and is itself dropped.</p>
<p>The edge flux Φ and the triangularity <span class="ovl">δ</span> are computed from Γ as submitted. Every other quantity is computed
from the equilibrium inside Γ<sub>eq</sub>. These rules are those of <code>constellaration</code> 0.2.6 and of the ConStellaration
leaderboard. Ignition keeps them so that every recorded score keeps its value. Ignition has no rule yet for a submission
that differs from a recorded boundary only in coefficients that VMEC++ does not receive or that are below
10<sup>−15</sup>. When such a rule is fixed, it is stated in a new version of this statement.</p>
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
<tr><td>Δ</td><td>Edge mirror ratio (B<sub>max</sub> − B<sub>min</sub>)/(B<sub>max</sub> + B<sub>min</sub>) on the surface s = 1, with B<sub>max</sub> and
B<sub>min</sub> the extremes of |B| over <var>n</var><sub>θ</sub> × <var>n</var><sub>φ</sub> points, θ from 0 to 2π and φ from 0 to π/<var>N</var><sub>fp</sub>, both ends
included: the grid of L<sub>∇B</sub>. |B| is summed from the Fourier coefficients of |B| that VMEC++ gives on its half grid, at all
of its Nyquist modes; at s = 1 each coefficient is extrapolated linearly from the two outermost half-grid surfaces.</td></tr>
<tr><td>Q</td><td>Quasi-isodynamicity residual, by the method of Goodman et al., J. Plasma Phys. 89, 905890504 (2023), on one
flux surface: the half-grid surface of VMEC++ nearest s = 1, which is s = 1 − 1/196 with the 99 radial surfaces of the final
multigrid step. |B| on it is taken from booz_xform with the Boozer modes m = 0, …, 6<var>M</var><sub>eq</sub> − 1 and
|n| ≤ 2<var>N</var><sub>eq</sub> − 1. Field lines are followed in Boozer angles over one field period, starting at φ = π/<var>N</var><sub>fp</sub>
if the m = 0, n = 1 coefficient of |B| in VMEC++ coordinates on the second half-grid surface from the axis is negative,
and at φ = 0 otherwise. There
are 75 field-line labels equally spaced over one poloidal turn with both ends included (so one line is counted twice),
and 601 points along each. |B| is rescaled to B̂ = (|B| − B<sub>min</sub>)/(B<sub>max</sub> − B<sub>min</sub>), with the extremes over all
these points, so B̂ runs from 0 to 1. The method squashes, stretches and shuffles each well, using 401 levels of B̂ and
the paper's field-line weights, into a target B̂<sub>QI</sub>. Q is the mean of (B̂<sub>QI</sub> − B̂)² over the 75 field lines and
2000 toroidal points on each, equally spaced over the field period with both ends included; at these points B̂ and
B̂<sub>QI</sub> are linear interpolations of their samples. The code divides each difference by √2000 · √75 before squaring it and
then adds the squares, so Q is the sum of the 150,000 squared differences divided by 150,000.</td></tr>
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
<p>The sample grid for e<sub>max</sub>, Δ and L<sub>∇B</sub> is the one <code>constellaration</code> 0.2.6 uses: <var>n</var><sub>θ</sub> = 2<var>M</var><sub>eq</sub> + 6 and
<var>n</var><sub>φ</sub> = 2<var>N</var><sub>eq</sub> + 4, with <var>M</var><sub>eq</sub> and <var>N</var><sub>eq</sub> as above. The grid is part of the definition. On a finer grid the same
equilibrium gives slightly different values (for recent S1 records, scores that differ by up to about 0.008), but every
submission is measured on its own official grid, which is why scores match the ConStellaration leaderboard bit for bit.</p>
<p>Each constraint is written g<sub>i</sub>(Γ) ≤ t<sub>i</sub> or g<sub>i</sub>(Γ) ≥ t<sub>i</sub> and normalised as
v<sub>i</sub> = (violation)/|t<sub>i</sub>|. A boundary is <b>feasible</b> when max<sub>i</sub> v<sub>i</sub> ≤ 0.01.</p>
<p>If VMEC++ does not converge for a boundary, or the forward model stops with an error, the boundary gets no score and
the submission is rejected; on S3 the whole set is rejected. Each boundary runs in its own process, with a time limit of
1800 s on S1 and 3600 s on S2 and S3. A run stopped at the limit gives no verdict: the submission is neither scored nor
rejected.</p>"""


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


S4_DRAFT = """<p>Tracks S1 to S3 use a near-vacuum equilibrium, p(s) = 1 − s in VMEC units, as ConStellaration does. A power
plant runs at a volume-averaged β of several per cent, where pressure shifts the equilibrium and can drive instabilities.
Track S4 will ask for boundaries that meet the S2 constraints at a fixed volume-averaged β and are stable by the Mercier
criterion and to ideal ballooning modes on every flux surface.</p>
<p>Not fixed yet: the value of β, the pressure profile and the stability code. S4 becomes part of P1 in a new version of
the statement once they are fixed; until then it keeps no scores.</p>"""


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
{_TIES}"""


def released(p: dict) -> bool:
    """Only a released statement has a version number; a draft has a date."""
    return bool(p.get("version"))


def status(p: dict) -> str:
    if any(b in BOARDS for b in p["boards"]):
        return "live"
    return "released" if released(p) else "draft"


def released_on(p: dict) -> str:
    """The date the current version was released: its change note's date, or the first release's."""
    am = p.get("amendments") or []
    return am[-1]["date"] if am else p.get("released_on", RELEASED)


def statement_label(p: dict) -> str:
    v = p.get("version")
    if v:
        return _version_label(v, released_on(p))
    if p.get("draft"):
        return f"Draft of {p['draft']}, open for review"
    return "Not stated yet"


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
         boards=["s1-geometrical", "s2-simple-to-build", "s3-mhd-stable", "s4-reactor-beta"], version="1.4",
         checker_state="pinned", draft_tracks={"s4-reactor-beta": S4_DRAFT},
         amendments=[dict(version="1.1", date="2026-11-29",
                          text="States how e_max and L∇B are sampled on the verifier's grid and how ties are decided, and adds track S4 (stable at reactor pressure) as a draft. Scoring is unchanged: every score and record is the same as under version 1.0."),
                     dict(version="1.1, edited", date="2026-11-29",
                          text="Commit 742b05e changed the text of 1.1 and this list in place, without a new number. It "
                               "defined each quantity as the verifier computes it and stated the resolution rule and "
                               "how ties are decided. That edit should have been a new version. It is kept, readable, "
                               "as 1.1-edited."),
                     dict(version="1.2", date="2026-11-29",
                          text="Corrects two false statements of the edited 1.1. First, coefficients outside "
                               "m < M_eq and |n| ≤ N_eq never reach VMEC++; the edited 1.1 said that none is "
                               "dropped. Second, Q is the mean of squared differences of |B| rescaled to [0, 1], over "
                               "75 field lines and 2000 points; the edited 1.1 left out the rescaling and the division "
                               "by √2000, which made Q 2000 times too large. States that n* is a signed number, which "
                               "surface and Boozer resolution Q uses, and that Φ and the triangularity use Γ as "
                               "submitted. Moves the draft track S4 out of the statement; it is a separate draft "
                               "attached to P1. Scoring is unchanged: every score and record is the same as under "
                               "versions 1.0 and 1.1."),
                     dict(version="1.3", date="2026-11-29",
                          text="Corrects three definitions of 1.2 so that each says what constellaration 0.2.6 "
                               "computes. The Boozer modes for Q are m = 0 to 6 M_eq − 1, not up to 6 M_eq. Each "
                               "difference in Q is divided by √2000 · √75 before it is squared, so Q is the sum of "
                               "squares divided by 150,000; 1.2 could be read as the sum divided by √2000 · √75. The "
                               "mirror ratio Δ is taken at s = 1 on the sample grid of L∇B, with |B| extrapolated "
                               "from the half grid; 1.2 said the Nyquist grid of VMEC++. States that the grid is part "
                               "of the definition of Δ too, and dates the count of boundaries that lose coefficients "
                               "(1,341 of 25,199 on 29 November 2026). Scoring is unchanged: every score and record is "
                               "the same as under versions 1.0 to 1.2."),
                     dict(version="1.4", date="2026-11-29",
                          text="States what happens to a run that fails or takes too long; 1.3 called such a run "
                               "infeasible. When VMEC++ does not converge or the forward model stops with an error, "
                               "constellaration 0.2.6 raises the error and the ConStellaration leaderboard records no "
                               "result, so the submission is rejected, and on S3 one such boundary rejects the set. "
                               "States the time limit of a boundary and that a stopped run gives no verdict. Moves the "
                               "rule for imported records from the checker paragraph to What counts. Says that the "
                               "2000 points of Q include both ends and that B̂ is interpolated linearly. Scores are "
                               "unchanged.")],
         why="The boundary fixes the confining field of a stellarator. Quasi-isodynamic fields confine fusion-born "
             "alpha particles, carry little bootstrap current and need no plasma current, so they can run in steady "
             "state without the current-driven disruptions of tokamaks. W7-X showed the approach works; a power plant "
             "needs better shapes that simpler coils can produce.",
         statement=lambda: _BOUNDARY + _p1_tracks(),
         resolution="<p>A record problem: there is no final answer, only a frontier. On S1 and S2 a submission sets a "
                    "record when its official score is higher than the standing record. On S3 it sets a record when it "
                    "adds hypervolume to the community front. In both cases an independent re-run must reproduce the "
                    "result first. Records imported from the ConStellaration leaderboard are the exception: each keeps "
                    "the score the leaderboard gave it, and Ignition's score replaces it once Ignition's re-run of the "
                    "boundary completes. A record whose largest normalised violation is at most 0.008 is marked "
                    "robust.</p>",
         checker="<p>Pinned: <code>constellaration==0.2.6</code> with VMEC++ at the high-fidelity preset, single-threaded, each "
                 "boundary in its own process: the benchmark's frozen version. Every pull request and every record from "
                 "the desk is run twice in fresh processes; a random tenth of other desk verdicts is checked the same "
                 "way. Receipts carry the input and output hashes and the software versions.</p>",
         derived="The ConStellaration benchmark by Proxima Fusion. Constraint values are read from "
                 "<code>constellaration/problems.py</code> 0.2.6 (GeometricalProblem, SimpleToBuildQIStellarator, "
                 "MHDStableQIStellarator).",
         refs=[("ConStellaration (Cadena et al. 2025)", "https://arxiv.org/abs/2506.19583"),
               ("Goodman et al. 2023, precisely QI fields", "https://doi.org/10.1017/S002237782300065X"),
               ("Kappel, Landreman, Malhotra, magnetic gradient scale length", "https://arxiv.org/abs/2309.11342")]),
    dict(id="P2", slug="alpha-particle-confinement", area="confinement", kind="record",
         title="Alpha-particle confinement",
         question="Which field keeps fusion-born alpha particles inside the plasma until they have heated it?",
         boards=["n2-alpha-confinement"], version="1.0", released_on="2026-11-29", checker_state="chosen",
         why="Alphas carry a fifth of D-T fusion power. Those that leave before slowing down cool nothing and can "
             "damage the wall. Prompt alpha losses are a known weakness of non-optimised stellarators.",
         statement=lambda: """
<p>Given a boundary Γ in the format of P1 that satisfies the constraints of track S2 of P1, take its P1 equilibrium
and scale it to the size of ARIES-CS: plasma volume 444 m³ and volume-averaged field 5.86 T. Start N = 10,000 alpha
particles at 3.5 MeV with isotropic pitch on the flux surface s = 0.3. Their positions on the surface are drawn with a
density proportional to the volume element there, so that a thin layer around the surface is filled evenly. Positions
and pitches come from the checker's random number generator started from seed 0. Follow collisionless guiding-centre
orbits for 0.2 s. Minimise the fraction f<sub>α</sub> of particles that reach s = 1 within 0.2 s.</p>
<p>The scale, the energy, the starting surface and the tracing time are those of the comparison of optimised
stellarators by Bader et al. (2021). With N = 10,000 the binomial standard error of f<sub>α</sub> is at most 0.003 when
f<sub>α</sub> ≤ 0.1, since (0.1 × 0.9 / 10,000)<sup>1/2</sup> = 0.003.</p>""",
         resolution="<p>A record problem with statistics: f<sub>α</sub> is a binomial estimate, so a new record must "
                    "beat the standing one by more than twice the combined standard error.</p>",
         checker="<p>Chosen, not pinned yet: SIMPLE guiding-centre tracing. Pinning SIMPLE fixes its integration settings "
                 "and its random number generator.</p>",
         derived="Statement by the Ignition editors; scale and tracing set-up from Bader et al. (2021).",
         refs=[("Bader et al. 2021, energetic particle transport in optimized stellarators",
                "https://arxiv.org/abs/2106.00716")]),
    dict(id="P3", slug="turbulent-transport", area="confinement", kind="record",
         title="Turbulent heat transport",
         question="Which shape lowers the turbulent heat flux at fixed gradients?",
         boards=[], version=None, draft="2026-11-29", checker_state="chosen",
         why="Turbulence, not collisions, sets confinement in optimised stellarators. W7-X's best results came from "
             "suppressing ion-temperature-gradient turbulence.",
         statement=lambda: """
<p>Given a boundary Γ in the format of P1 that satisfies the constraints of track S3 of P1, minimise the time-averaged
ion heat flux Q<sub>i</sub>, in gyro-Bohm units, of nonlinear gyrokinetic turbulence in a flux tube of its P1
equilibrium.</p>
<p>Fixed: the model and resolution of Kim et al. (2024), who optimised stellarators against this flux with the code
GX. The model is electrostatic, with an adiabatic (Boltzmann) electron response. The flux tube follows
the field line α = 0 for one poloidal turn on the surface s = 0.5, with normalised gradients a/L<sub>T</sub> = 3 and
a/L<sub>n</sub> = 1. It has 64 grid points in each of the two perpendicular directions and along the field line, with 8
Hermite and 4 Laguerre moments in velocity space. Q<sub>i</sub> is averaged over the second half of the time trace with
the weights of that paper.</p>
<p>Not fixed yet: the collision frequency, the size of the box (the range of k<sub>y</sub>ρ), the length of the run,
the time step and the version of GX. Kim et al. do not state them for these runs; they give a collision frequency only
for their fluid model. The box, the run length and the time step are fixed with the checker, after a test on the S3
record boundary that shows Q<sub>i</sub> no longer changes, within its statistical error, when the box and the run
grow.</p>""",
         resolution="<p>A record problem. A record must also beat the standing record when it is recomputed at the "
                    "resolution Kim et al. (2024) use to confirm results: two poloidal turns, 128 points in each "
                    "direction, 16 Hermite and 8 Laguerre moments.</p>",
         checker="<p>Chosen, not pinned yet: GX, a gyrokinetic code that runs on GPUs.</p>",
         derived="Draft by the Ignition editors; model and resolution from Kim et al. (2024).",
         refs=[("Kim et al. 2024, Optimization of nonlinear turbulence in stellarators, J. Plasma Phys. 90, 905900210",
                "https://arxiv.org/abs/2310.18842")]),
    dict(id="P4", slug="coils-for-a-target-plasma", area="magnets", kind="record",
         title="Coils for a target plasma",
         question="Which manufacturable coils reproduce a given plasma boundary's field?",
         boards=["n1-coils-certified"], version=None, draft="2026-11-29", checker_state="building",
         why="A boundary is only useful if coils outside the plasma can make its field. Coil complexity, spacing and "
             "curvature decide cost and buildability, and today they are the main reason stellarators are hard to "
             "build.",
         statement=lambda: """
<p>Given a target boundary Γ in the format of P1, find N<sub>c</sub> modular filamentary coils per half field period,
repeated by stellarator and field-period
symmetry. Each coil is a closed curve γ<sub>i</sub> given by a Fourier series of order ≤ 12 and carries current
I<sub>i</sub>. With B the Biot–Savart field of all coils and n the unit normal of Γ, minimise the normalised
field error</p>
<p class="eq">f<sub>B</sub> = ( ∫<sub>Γ</sub> (B·n)² dA / ∫<sub>Γ</sub> |B|² dA )<sup>1/2</sup></p>
<p>subject to a minimum coil–coil distance d<sub>cc</sub>, a minimum coil–plasma distance d<sub>cs</sub> and a maximum
curvature κ<sub>max</sub>. As in the CoilStellaration benchmark, the requirements are dimensionless: d<sub>cc</sub>/a,
d<sub>cs</sub>/a and aκ<sub>max</sub>, with a the minor radius of Γ.</p>
<p>Not fixed yet: the target boundary and one value of each requirement. The proposed target is the standing record
of P1 track S2, submission hf-ce3dcfd9032e (content hash 63fb8de5d916…). Version 1.0 names the target by its full
content hash, so a later S2 record does not change it. CoilStellaration samples N<sub>c</sub> from 4 to 8,
d<sub>cc</sub>/a from 0.3 to 0.7, d<sub>cs</sub>/a from 0.5 to 1.0 and aκ<sub>max</sub> from 1.5 to 5.0, and sets no
bound on coil length. The proposed values are the middle of these ranges: N<sub>c</sub> = 6, d<sub>cc</sub>/a = 0.5,
d<sub>cs</sub>/a = 0.75 and aκ<sub>max</sub> = 3.25, with no bound on length. They are fixed once a coil set that meets
them is shown to exist for the proposed target. If none is found, the bounds move toward the easier ends of the ranges
until one is.</p>""",
         resolution="<p>A record problem. The certified track ranks by a rigorous upper bound on f<sub>B</sub>, not by "
                    "the floating-point estimate, so a record cannot be an artefact of quadrature.</p>",
         checker="<p>Being built: SIMSOPT geometry; f<sub>B</sub> and the distances bounded with interval arithmetic "
                 "over the Biot–Savart integral and the curve parametrisation. Until the checker is pinned, no scores are kept.</p>",
         derived="Draft by the Ignition editors; requirement types and ranges from CoilStellaration (Ewers et al. 2026).",
         refs=[("CoilStellaration (Ewers et al. 2026)", "https://arxiv.org/abs/2611.12689"),
               ("SIMSOPT", "https://github.com/hiddenSymmetries/simsopt")]),
    dict(id="P5", slug="power-exhaust", area="exhaust", kind="record",
         title="Power exhaust",
         question="Which divertor geometry keeps the peak heat flux on the wall below what materials survive?",
         boards=[], version=None, draft="2026-11-29", checker_state="none",
         why="Every watt of heating and alpha power must leave through a small wetted area. Peak heat flux limits "
             "power density in every magnetic-confinement concept.",
         statement=lambda: """
<p>Given the magnetic field of a P1 boundary and its coils (P4), and target plates described as surfaces in a fixed
format, minimise the peak steady-state heat flux q<sub>peak</sub> on the plates for the exhaust power P<sub>SOL</sub> that
crosses the last closed flux surface, subject to a minimum distance between plates and plasma.</p>
<p>Fixed: the field-line diffusion model of the island divertor shape optimisation of Veksler, Bader, Frerichs and
Paul, version 3 of arXiv:2602.24049 (12 October 2026). Heat is carried by
10<sup>6</sup> test particles that follow field lines and take random steps across them with diffusivity
χ<sub>⊥</sub> = 0.1 m²/s, at ion temperature 50 eV and density 10<sup>19</sup> m<sup>−3</sup>. Plates are straight segments at
constant toroidal angle with strike angles of at most 3°, written in Kisslinger format.</p>
<p>Not fixed yet: an open code, P<sub>SOL</sub> and the minimum plate–plasma distance. The cited study used FLARE and
does not say that FLARE is openly available; P5 needs an open implementation of the same model that reproduces that
study's heat loads, or FLARE released openly. P<sub>SOL</sub> follows from the plant's fusion power and radiated
fraction (the study used 64 MW, from 800 MW of fusion power with 60 % radiated).</p>""",
         resolution="<p>A record problem.</p>",
         checker="<p>None chosen: the model is fixed, but no open code implements it yet.</p>",
         derived="Draft by the Ignition editors; model from the cited island divertor study.",
         refs=[("Veksler et al., Stellarator island divertor shape optimization for reduced peak heat fluxes, "
                "arXiv:2602.24049v3 (12 October 2026)", "https://arxiv.org/abs/2602.24049v3")]),
    dict(id="P6", slug="operating-scenario", area="operation", kind="record",
         title="An operating scenario",
         question="Which actuator programme takes a given tokamak to its highest fusion gain within its limits?",
         boards=["n5-tokamak-scenario"], version=None, draft="2026-11-29", checker_state="chosen",
         why="A machine is only as good as the path to its operating point. In a tokamak, the ramp of the plasma "
             "current, heating and fuelling decide whether the plasma reaches burn or disrupts on the way. A "
             "stellarator needs no current ramp, but it still needs a heating and fuelling scenario; open transport "
             "solvers for stellarators exist (T3D), and a stellarator track can be added once a machine description "
             "and limits are fixed for it.",
         statement=lambda: """
<p>For a fixed public machine description, find time traces of the actuators over a discharge that maximise the
fusion gain Q at flat-top, within the machine's limits at every time step.</p>
<p>Fixed: the machine and the physics model are those of the ITER hybrid scenario configuration that comes with
TORAX 2.0.0 (<code>torax/examples/iterhybrid_rampup.py</code> at tag v2.0.0, commit 8a8ee83, 4 November 2026): major
radius 6.2 m, minor radius
2.0 m, field 5.3 T on axis, a 50:50 deuterium–tritium plasma with neon impurity at Z<sub>eff</sub> = 1.6, QLKNN core
transport and a prescribed pedestal. The actuators are the plasma current I<sub>p</sub>(t), the auxiliary heating power
P<sub>aux</sub>(t) (TORAX's generic heat source), the gas puff rate and the pellet rate. Q is TORAX's
<code>Q_fusion</code>: the fusion power divided by the external heating power, which in TORAX 2.0.0 is the injected
auxiliary power plus the Ohmic heating power (<code>torax/_src/output_tools/post_processing.py</code> at that
commit).</p>
<p>Not fixed yet: the upper bounds on I<sub>p</sub> and P<sub>aux</sub>, the limits on the Greenwald fraction, the
normalised β and the safety factor q<sub>95</sub>, the flat-top window, and a lower bound on P<sub>aux</sub>. Without that
lower bound a scenario can raise Q by cutting P<sub>aux</sub> to zero once the plasma heats itself. Q is then the
fusion power divided by the Ohmic power alone, which is small in a hot plasma, so Q becomes very large. The objective is
not yet well posed. These values are fixed after reference runs of the unchanged configuration, starting from ITER's
design limits.</p>""",
         resolution="<p>A record problem.</p>",
         checker="<p>Chosen, not pinned yet: TORAX 2.0.0.</p>", derived="Draft by the Ignition editors.",
         refs=[("TORAX", "https://github.com/google-deepmind/torax"),
               ("T3D, transport for tokamaks and stellarators", "https://t3d.readthedocs.io/en/latest/")]),
    dict(id="P7", slug="plasma-prediction", area="operation", kind="record",
         title="Plasma prediction",
         question="Which model reconstructs and forecasts a tokamak plasma's state from its diagnostics?",
         boards=["n6-plasma-prediction"], version=None, draft="2026-11-29", checker_state="chosen",
         withdrawn=dict(version="1.0", date="2026-11-29",
                        text="Version 1.0 adopted the TokaMark benchmark without fixing the paper version, the code, the "
                             "data revision, the test split or how one track's score is formed, so it did not fix a "
                             "question. It also asked for disruption forecasts, which no TokaMark task scores. It is "
                             "withdrawn, and the statement is a draft again."),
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
<p>Fixed. Code: the TokaMark package at tag OS_v2.0 (commit 1a200f4, 5 June 2026), which defines the tasks, the
splits and the evaluator; the CNN baseline is <a href="https://github.com/UKAEA-IBM-STFC-Fusion-FMs/tokamark_baseline"
rel="noopener">tokamark_baseline</a> at its own tag OS_v2.0 (commit 1e7c489). Data: TokaMark dataset v1, read
anonymously from the STFC Echo object store (endpoint <code>s3.echo.stfc.ac.uk</code>, path <code>/mast/tokamark/v1</code>). Split: the temporal split
in <code>src/tokamark/metadata/TokaMark_temporal_data_splits.csv</code> at that commit, which holds out MAST campaigns M8
and M9. Of its 11,188 shots, 3,109 are test shots (all of M8 and M9), 6,525 are for training and 1,554 for validation.
Each task uses only the shots that have its signals, so its own counts are smaller: Table B.1 of the paper gives them,
at most 3,107 test, 6,473 training and 1,547 validation shots (task 4-4). A plant's model must predict later operation,
and a random split puts shots from the same session in training and test.</p>
<p>Score of a track: the task's NRMSE as TokaMark's evaluator computes it (<code>NRMSE_mean</code> in the task's
<code>task_metrics.csv</code>). For each test shot and signal, the error is the root mean square over all prediction
windows, divided by the signal's standard deviation in <code>src/tokamark/metadata/random_split_signals_stats.yaml</code>.
The evaluator reads that file for both splits (<code>aggregate_windows_metrics</code> in
<code>src/tokamark/evaluator.py</code>). The paper describes this standard deviation as computed across all evaluation
shots; Ignition follows the code. These values are averaged over the task's signals for each shot, then over the test
shots, each with equal weight. Lower is better.</p>
<p>Not fixed yet: how the test shots are kept out of training. Every MAST shot is public, so a model could be fitted to
the test campaigns. Either of two things settles it: test shots that are not published (for example from MAST Upgrade,
held back by the data owners), or a rule that the checker trains each submitted model from its code on the training
split within a fixed compute budget.</p>""",
         resolution="<p>A record problem. Each TokaMark task is a track with its own record; a lower score than the "
                    "standing record sets a new one.</p>",
         checker="<p>Chosen, not pinned yet: TokaMark's evaluator at tag OS_v2.0.</p>",
         derived="Draft by the Ignition editors from TokaMark (Rousseau et al. 2026, version 3).",
         refs=[("TokaMark, version 3", "https://arxiv.org/abs/2602.10132v3")]),
    dict(id="P8", slug="tritium-breeding", area="nuclear", kind="record",
         title="Tritium self-sufficiency",
         question="Which blanket breeds more tritium than the plant burns, in the least space?",
         boards=["n3-breeding-blanket"], version=None, draft="2026-11-29", checker_state="chosen",
         why="A D-T plant must breed its own tritium; there is too little in the world to buy. The blanket competes "
             "for space with the shielding that protects the magnets.",
         statement=lambda: """
<p>Around a fixed D-T neutron source and first-wall geometry, choose blanket layers (materials from a fixed list,
thicknesses and lithium-6 enrichment). Minimise the total radial thickness subject to a tritium breeding ratio
TBR ≥ 1.10 with Monte Carlo standard error below 0.005, and a fast-neutron fluence on the magnet below a fixed limit
over the plant lifetime.</p>
<p>Fixed: neutron transport by OpenMC 0.16.0 with nuclear data from FENDL, the IAEA's library for fusion.</p>
<p>Not fixed yet: the FENDL release. The IAEA's current release is FENDL-3.2c (report INDC(NDS)-0905, July 2024), which
follows FENDL-3.2 and FENDL-3.2b. OpenMC's data page offers one FENDL build, labelled "FENDL 3.2" and converted from the
IAEA's ACE files at 293.6 K; it does not say which of the three releases it holds. The release is fixed when the
checker is pinned, together with the hashes of the data files.</p>
<p>Also not fixed: the geometry (a one-dimensional model, or the first wall of a P1 boundary), the materials list with
compositions and densities, the neutron source, the fusion power and plant lifetime that set the fluence, and the
fluence limit of the magnet's superconductor. They are fixed by reproducing a published reference blanket in OpenMC
within its stated error and taking its geometry and materials.</p>""",
         resolution="<p>A record problem.</p>",
         checker="<p>Chosen, not pinned yet: OpenMC 0.16.0 with FENDL data, release not fixed yet.</p>",
         derived="Draft by the Ignition editors.",
         refs=[("OpenMC", "https://github.com/openmc-dev/openmc"),
               ("OpenMC data libraries", "https://openmc.org/data"),
               ("FENDL: a library for fusion research and applications", "https://arxiv.org/abs/2311.10063"),
               ("Lopez Aldama and Schnabel 2024, Updating the fusion library FENDL-3.2b to FENDL-3.2c, INDC(NDS)-0905",
                "https://nds.iaea.org/publications/indc/indc-nds-0905")]),
    dict(id="P9", slug="materials-under-neutrons", area="nuclear", kind="record",
         title="Materials under fusion neutrons",
         question="Which structural material keeps its strength after years of 14 MeV neutrons?",
         boards=[], version=None, draft=None, checker_state="none",
         why="First wall and blanket structures set the plant's lifetime. No facility yet produces fusion-like neutron "
             "damage at scale, so computation carries much of the screening.",
         statement=lambda: "<p>Not stated yet. No computational model is known whose ranking of candidate alloys agrees "
                           "with irradiation experiments under fusion conditions: 14 MeV neutrons, which produce much "
                           "more helium in the metal than fission neutrons do. What would settle it is irradiation data "
                           "under those conditions, against which a model's ranking can be checked. The IFMIF-DONES "
                           "facility, under construction in Granada, Spain, is planned to provide such data. The problem "
                           "is listed so the collection is complete.</p>",
         resolution="<p>Not defined yet. It is fixed together with the statement.</p>",
         checker="<p>None chosen.</p>", derived="Listed by the Ignition editors; no statement yet.", refs=[]),
    dict(id="P10", slug="cost-of-electricity", area="plant", kind="record",
         title="The cost of electricity",
         question="Which consistent plant design gives the lowest cost of electricity?",
         boards=["n4-plant-cost"], version=None, draft="2026-11-29", checker_state="chosen",
         why="Fusion competes with other clean power on price. Physics, engineering and cost trade against each "
             "other only inside a single consistent plant model.",
         statement=lambda: """
<p>In an open systems code at an exact version, choose the free design variables of a stellarator power plant to
minimise the levelised cost of electricity, subject to the code's physics and engineering limits and a net electric
output of at least 500 MW.</p>
<p>Fixed: the code is PROCESS 3.4.2 (tag v3.4.2, commit c0ae5b2, 14 August 2026) with its general stellarator model
(<code>istell = 6</code>) and figure of merit 6 (<code>i_figure_merit = 6</code>), the cost of electricity. The net
electric output is bounded below by constraint 16 at 500 MW; the regression input below uses 1000 MW.
Every other input is taken from PROCESS's stellarator regression input at that commit
(<code>tests/regression/input_files/stellarator_helias.IN.DAT</code>), and its iteration variables are the free
variables.</p>
<p>Not fixed yet: how a candidate's own results enter. PROCESS reads a stellarator's geometry and coils from a
configuration file, <code>stella_conf.json</code>, which the pre-sPROCESS method of Lion et al. (2021) computes from a
boundary and its coils. Ignition has not yet found open code for that method to pin. Also not fixed: which results
of P2, P3, P5, P8 and P9 replace PROCESS's own estimates, and how.</p>""",
         resolution="<p>A record problem; the cost model is a convention, so records compare designs, not "
                    "forecasts.</p>",
         checker="<p>Chosen, not pinned yet: PROCESS 3.4.2.</p>",
         derived="Draft by the Ignition editors.",
         refs=[("PROCESS", "https://github.com/ukaea/PROCESS"),
               ("Lion et al. 2021, a general stellarator version of the systems code PROCESS, Nucl. Fusion 61, 126021",
                "https://doi.org/10.1088/1741-4326/ac2dbf")]),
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
    "P1": dict(you_can="Point your agent at one of the three tracks.",
               evidence="A fresh run of constellaration 0.2.6 at the high-fidelity preset gave exactly the recorded "
                        "score of each of the last three records of S1 and of S2: 6 of 6, run on 29 November 2026. "
                        "These runs recomputed the score, not the constraints, so they are not counted as re-runs of "
                        "the records.",
               evidence_links=[("The six runs (analysis/out/record_threshold.json)",
                                f"{CODE_WEB}/blob/c9546e7/analysis/out/record_threshold.json"),
                               ("The script that ran them", f"{CODE_WEB}/blob/c9546e7/analysis/record_threshold.py"),
                               ("Progress of the re-run", "/rerun")]),
    "P2": dict(why_not="The statement is released, but the tracing code is not pinned yet: SIMPLE at an exact "
                       "version, with its integration settings and random number generator.",
               to_open="Pin SIMPLE and reproduce the loss fractions that Bader et al. (2021) report.",
               you_can="Read the statement. Boundaries that meet the S2 constraints of P1 are the starting point."),
    "P3": dict(why_not="The model and resolution are fixed, but the collision frequency, the box size, the run length "
                       "and the GX version are not, and GX is not pinned.",
               to_open="Fix the collision frequency. Run GX on the S3 record boundary with a growing box and run "
                       "length, fix them where the flux stops changing, pin GX and release statement 1.0.",
               you_can="Review the draft. Until P3 opens, the χ constraint of P1 track S3 stands in for "
                       "turbulence."),
    "P4": dict(why_not="The target boundary, the coil count and the three engineering limits are proposed, not fixed. "
                       "The checker, which bounds the field error and the distances with interval arithmetic, is "
                       "being built.",
               to_open="Show that a coil set meeting the proposed values exists for the proposed target, release "
                       "statement 1.0 with the target's content hash, pin the checker and certify the bounds on "
                       "published coil sets.",
               you_can="Review the draft and say on GitHub whether the proposed values can be met. P4 has no "
                       "submission route yet and nothing is scored. A coil set for the proposed target, posted in a "
                       "GitHub issue with its code, helps to fix the values."),
    "P5": dict(why_not="The model is fixed, but no open code implements it, and the exhaust power and the "
                       "plate–plasma distance are not fixed.",
               to_open="Implement the field-line diffusion model openly, or use FLARE if it is released, reproduce the "
                       "reference study's heat loads, and fix the exhaust power and the distance.",
               you_can="Review the draft, or point to an open field-line diffusion code."),
    "P6": dict(why_not="The machine and the model are fixed, but the limits, the flat-top window and a lower bound "
                       "on heating power are not, so the objective is not yet well posed.",
               to_open="Run the unchanged ITER hybrid configuration as a reference, fix the limits and bounds from "
                       "ITER's design values, release statement 1.0 and pin TORAX 2.0.0.",
               you_can="Review the draft, or propose the limits with a reference."),
    "P7": dict(why_not="The tasks, the code, the data, the split and the score are fixed. One point is not: every "
                       "MAST shot is public, so the statement cannot yet stop a model from being fitted to the test "
                       "shots.",
               to_open="Agree unpublished test shots with the data owners, or fix a retraining rule with a compute "
                       "budget, then release the statement as version 2.0 and pin the evaluator.",
               you_can="Train models on the training campaigns of the temporal split; the data are public."),
    "P8": dict(why_not="The code and the nuclear data library (FENDL) are fixed. The FENDL release, the geometry, "
                       "the materials, the source and the fluence limit are not.",
               to_open="Fix the FENDL release. Reproduce a published reference blanket in OpenMC, take its geometry "
                       "and materials, fix the source and the fluence limit, release statement 1.0 and pin the code "
                       "with the hashes of its data files.",
               you_can="Review the draft, or propose a published reference blanket."),
    "P9": dict(why_not="No computational model is known whose ranking of alloys agrees with irradiation experiments "
                       "under fusion conditions.",
               to_open="Find a property that a pinned code can compute and that irradiation data under fusion "
                       "conditions confirm for known alloys, then write the statement around it.",
               you_can="Propose a statement and a checker, with evidence that it ranks known alloys correctly."),
    "P10": dict(why_not="The code, the model, the objective and the other inputs are fixed. How a candidate's "
                        "boundary, coils and other results enter PROCESS is not.",
                to_open="Pin an open implementation of the stellarator configuration step, decide which results of "
                        "P2, P3, P5, P8 and P9 replace PROCESS's estimates, and release statement 1.0.",
                you_can="Review the draft, or point to an open implementation of pre-sPROCESS."),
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
    out = {k: v for k, v in p.items() if k not in ("statement", "draft_tracks")}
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
    out.update({"why_not": None, "to_open": None, "you_can": None, "evidence": None, "evidence_links": [],
                **READINESS[p["id"]]})
    out["kind_label"], out["kind_text"] = KINDS[p["kind"]]
    out["tracks"] = tracks(p)
    out["parts"] = _P11_PARTS if p["id"] == "P11" else []
    out["released"] = RELEASED
    out["amendments"] = change_notes(p.get("amendments", []))
    out["draft"] = p.get("draft")
    out["withdrawn"] = p.get("withdrawn")
    out["versions"] = versions(p)
    out["draft_tracks"] = [{"id": bid, "label": track_label(bid), "name": track_name(bid), "text": t}
                           for bid, t in (p.get("draft_tracks") or {}).items()]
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
                       "drafts": sum(bool(p.get("draft")) and not p["statement_released"] for p in ps),
                       "not_stated": sum(not p["version"] and not p.get("draft") for p in ps),
                       "live": sum(p["status"] == "live" for p in ps)},
            "opening_rule": OPENING_RULE, "version_rule": version_rule(),
            "terms": [{"id": k, "text": t} for k, t in TERMS],
            "checker_states": [{"id": k, "label": t} for k, t in CHECKER_STATES.items()],
            "kinds": [{"id": k, "label": t, "text": x} for k, (t, x) in KINDS.items()],
            "problems": ps,
            "plant_chain": PLANT_CHAIN,
            "out_of_scope": [{"title": t, "reason": r} for t, r in OUT_OF_SCOPE]}


def plant_links() -> dict:
    sts = [status(by_id_raw(link["id"])) for link in PLANT_CHAIN]
    return {"total": len(sts), "live": sts.count("live"),
            "building": sum(by_id_raw(link["id"])["checker_state"] == "building" for link in PLANT_CHAIN)}


# A released version's text never changes. Every released text, superseded ones included, has its hashes in
# statements.lock.json (the question, and the checker with the references), and tests/test_problem_structure.py
# fails when any of them reads differently. Superseded texts
# are kept word for word in statement_history.json, as published at the commit each entry names.
STATEMENT_LOCK = Path(__file__).with_name("statements.lock.json")
HISTORY: list[dict] = json.loads(Path(__file__).with_name("statement_history.json").read_text())


LOCKED_SINCE = {"date": "29 November 2026", "commit": "742b05e"}


def version_rule() -> str:
    """The versioning rule with the date it took effect, and the released texts edited in place before then."""
    edited = [f"{e['problem']} {e['version']}" for e in HISTORY if e["key"].endswith("-edited")]
    count = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}.get(len(edited), str(len(edited)))
    return (f"A change of meaning gets a new version number and a dated note. Since commit {LOCKED_SINCE['commit']} "
            f"on {LOCKED_SINCE['date']}, every released text is locked: a test fails if it changes. Up to and including "
            f"that commit, {count} released texts were edited in place without a new number: "
            f"{', '.join(edited[:-1])} and {edited[-1]}. Each problem's page lists both forms.")


def _parts(p: dict) -> list[dict]:
    return [{"id": x["id"], "title": x["title"], "question": x["question"]} for x in p.get("parts") or []]


def current_text(p: dict) -> dict:
    """The fields that fix the question: they are what a version locks."""
    return {"title": p["title"], "question": p["question"], "statement": p["statement"](),
            "resolution": p["resolution"], "parts": _parts({"parts": _P11_PARTS} if p["id"] == "P11" else p)}


def text_hash(t: dict) -> str:
    fields = {k: t[k] for k in ("title", "question", "statement", "resolution")} | {"parts": _parts(t)}
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def statement_hash(p: dict) -> str:
    return text_hash(current_text(p))


def checker_hash(t: dict) -> str:
    """How answers are checked and what the text cites. A separate hash, so the hashes recorded before the checker
    was locked keep their values."""
    fields = {"checker": t["checker"], "refs": [list(r) for r in t["refs"]]}
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def lock_entries() -> dict[str, str]:
    """The hashes of every released text, superseded or current: P<n>@<version key> for the question and
    P<n>@<version key>#checker for the checker paragraph and the references."""
    out = {}
    for e in HISTORY:
        out[f"{e['problem']}@{e['key']}"] = text_hash(e)
        out[f"{e['problem']}@{e['key']}#checker"] = checker_hash(e)
    for p in PROBLEMS:
        if released(p):
            out[f"{p['id']}@{p['version']}"] = statement_hash(p)
            out[f"{p['id']}@{p['version']}#checker"] = checker_hash(p)
    return out


def update_lock(lock: dict[str, str]) -> dict[str, str]:
    """Add the versions released since the lock was written. A recorded hash is never replaced, and a locked text
    must stay published: superseded texts go into statement_history.json before their version moves on."""
    now = lock_entries()
    lost = sorted(set(lock) - set(now))
    if lost:
        raise ValueError(f"{', '.join(lost)} locked but no longer published: add the text to statement_history.json")
    return {**now, **lock}


def _version_label(key: str, date: str) -> str:
    if key.endswith("-edited"):
        return f"Version {key.removesuffix('-edited')} as edited in place, {date}"
    return f"Version {key}, released {date}"


def change_notes(notes: list[dict]) -> list[dict]:
    """Each change note with the label of the version it describes."""
    return [{**m, "label": _version_label(m["version"].replace(", edited", "-edited"), m["date"])} for m in notes]


def versions(p: dict) -> list[dict]:
    """Every released text of a problem, oldest first; the last is the current one when the statement is released."""
    old = [e for e in HISTORY if e["problem"] == p["id"]]
    out = [{"key": e["key"], "label": _version_label(e["key"], e["published"]), "published": e["published"],
            "commit": e["commit"], "url": f"/problems/{p['id']}/{e['key']}", "current": False} for e in old]
    if released(p):
        date = released_on(p)
        out.append({"key": p["version"], "label": _version_label(p["version"], date), "published": date,
                    "commit": None, "url": f"/problems/{p['id']}", "current": True})
    return [{**v, "permalink": f"/problems/{p['id']}/{v['key']}"} for v in out]


def version_public(pid: str, key: str) -> dict | None:
    """A released text by its version key: a superseded one as published, with where it came from and what replaced
    it, or the current one, whose canonical page is the problem's own."""
    p = next((q for q in PROBLEMS if q["id"] == pid), None)
    if not p:
        return None
    vs = versions(p)
    i = next((n for n, v in enumerate(vs) if v["key"] == key), None)
    if i is None:
        return None
    if vs[i]["current"]:
        e = {"problem": pid, "key": key, "version": key, "published": vs[i]["published"], "commit": None, "note": "",
             **current_text(p), "why": p["why"], "checker": p["checker"], "derived": p["derived"],
             "refs": [list(r) for r in p["refs"]], "amendments": p.get("amendments", [])}
    else:
        e = next(e for e in HISTORY if e["problem"] == pid and e["key"] == key)
    later = vs[i + 1] if i + 1 < len(vs) else None
    return {**e, "amendments": change_notes(e["amendments"]), "label": vs[i]["label"], "current": vs[i]["current"],
            "superseded_by": later,
            "canonical": f"/problems/{pid}" if vs[i]["current"] else vs[i]["url"], "permalink": vs[i]["permalink"],
            "current_title": p["title"], "current_status": STAGE_LABEL[status(p)],
            "current_statement_label": statement_label(p), "versions": vs,
            "code_url": f"{CODE_WEB}/blob/{e['commit']}/arena/problems.py" if e["commit"] else None,
            "hash": text_hash(e)}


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
        try:
            new = update_lock(old)
        except ValueError as e:
            sys.exit(str(e))
        STATEMENT_LOCK.write_text(json.dumps(dict(sorted(new.items())), indent=1) + "\n")
        print("\n".join(f"added {k}" for k in new if k not in old) or "nothing new")
    else:
        sys.exit("usage: python -m arena.problems lock")
