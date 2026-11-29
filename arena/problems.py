"""The Ignition Problems: the canonical list of computational problems between today's experiments
and a fusion power plant, in the order of the plant. Each has a formal statement, a status, a
resolution criterion and, once it is live, a pinned checker with one or more tracks (boards).

Statements are versioned. A change of meaning is an amendment with a new version and a dated entry
in `amendments`; the text of a released version is never edited in place. The numbers in the live
statement are rendered from arena/boards.py, and tests/test_problems.py checks those against the
pinned constellaration source, so the statement, the checker and the reference code cannot drift.
"""

from __future__ import annotations

from .boards import BOARDS, CATALOG

RELEASED = "2026-11-28"
AREAS = [
    ("confinement", "Confinement", "Shape a magnetic field that holds a burning plasma."),
    ("magnets", "Magnets", "Build the field with coils that can be manufactured."),
    ("exhaust", "Exhaust", "Take the heat and helium out without destroying the wall."),
    ("operation", "Operation", "Run the machine: reach the operating point and stay there."),
    ("nuclear", "Nuclear", "Breed the tritium and survive the neutrons."),
    ("plant", "Plant", "Turn fusion power into electricity at a price."),
    ("foundations", "Foundations", "Settle the mathematics the designs rely on."),
]

_BOUNDARY = """
<p>A candidate is a stellarator-symmetric plasma boundary Γ with <var>N</var><sub>fp</sub> field periods, written as a
Fourier series in the poloidal angle θ and the toroidal angle φ:</p>
<p class="eq">R(θ, φ) = Σ<sub>m=0..M</sub> Σ<sub>n=−N..N</sub> R<sub>mn</sub> cos(mθ − <var>N</var><sub>fp</sub> nφ)<br>
Z(θ, φ) = Σ<sub>m=0..M</sub> Σ<sub>n=−N..N</sub> Z<sub>mn</sub> sin(mθ − <var>N</var><sub>fp</sub> nφ)</p>
<p>with <var>N</var><sub>fp</sub> ∈ {1, …, 10}, M, N ≤ 20, R<sub>0n</sub> = 0 for n &lt; 0 and Z<sub>0n</sub> = 0 for n ≤ 0
(format <code>stellarator-boundary.v1</code>).</p>
<p>The field is the fixed-boundary ideal-MHD equilibrium inside Γ computed by VMEC++ at the
<code>high_fidelity</code> preset, with pressure p(s) = 1 − s in VMEC units (near vacuum), zero net toroidal current
and edge toroidal flux Φ = πa², where a is the minor radius of Γ and s the normalised toroidal flux.</p>
<table class="formal"><thead><tr><th>Symbol</th><th>Quantity, as computed by <code>constellaration.forward_model</code> 0.2.6</th></tr></thead><tbody>
<tr><td>A</td><td>Aspect ratio of Γ.</td></tr>
<tr><td>e<sub>max</sub></td><td>Largest elongation of a cross-section of Γ over all toroidal angles.</td></tr>
<tr><td>δ̄</td><td>Average triangularity over the two symmetry planes φ = 0 and φ = π/<var>N</var><sub>fp</sub>, with δ = (δ<sub>top</sub> + δ<sub>bottom</sub>)/2 and δ<sub>top</sub> = 2(R<sub>0</sub> − R<sub>Zmax</sub>)/(R<sub>max</sub> − R<sub>min</sub>).</td></tr>
<tr><td>ι̂</td><td>Edge rotational transform per field period, |ι(s = 1)| / <var>N</var><sub>fp</sub>.</td></tr>
<tr><td>Δ</td><td>Edge mirror ratio (B<sub>max</sub> − B<sub>min</sub>)/(B<sub>max</sub> + B<sub>min</sub>) on s = 1.</td></tr>
<tr><td>Q</td><td>Quasi-isodynamicity residual on s = 1 in Boozer coordinates, the sum of squared residuals of Goodman et al., J. Plasma Phys. 89, 905890504 (2023).</td></tr>
<tr><td>L<sub>∇B</sub></td><td>Minimum over Γ of the normalised magnetic gradient scale length (Kappel, Landreman and Malhotra, arXiv:2309.11342), times <var>N</var><sub>fp</sub>.</td></tr>
<tr><td>W</td><td>Vacuum magnetic well (∂<sub>s</sub>V(0) − ∂<sub>s</sub>V(1)) / ∂<sub>s</sub>V(0), V the enclosed volume.</td></tr>
<tr><td>χ</td><td>Flux compression in regions of bad curvature on s = 0.49, 101 field lines: a geometric proxy for turbulent transport.</td></tr>
</tbody></table>
<p>Each constraint is written g<sub>i</sub>(Γ) ≤ t<sub>i</sub> or g<sub>i</sub>(Γ) ≥ t<sub>i</sub> and normalised as
v<sub>i</sub> = (violation)/|t<sub>i</sub>|. A boundary is <b>feasible</b> when max<sub>i</sub> v<sub>i</sub> ≤ 0.01. A run that
does not converge or exceeds the time limit is infeasible.</p>"""


def _constraint_rows(bid: str) -> str:
    b = BOARDS[bid]
    sym = {"aspect_ratio": "A", "average_triangularity": "δ̄", "edge_rotational_transform_over_n_field_periods": "ι̂",
           "log10_qi": "log<sub>10</sub> Q", "edge_magnetic_mirror_ratio": "Δ", "max_elongation": "e<sub>max</sub>",
           "flux_compression_in_regions_of_bad_curvature": "χ", "vacuum_well": "W"}
    rows = []
    for c in b.constraints:
        s = sym.get(c.metric, c.name)
        rows.append(f"<li>{s} {'≤' if c.sense == '<=' else '≥'} {c.target:g}"
                    + (" (normalised by 0.1)" if c.metric == "vacuum_well" else "") + "</li>")
    return "<ul>" + "".join(rows) + "</ul>"


def _p1_tracks() -> str:
    return f"""
<h4>Track S1, geometric (warm-up)</h4>
<p>Minimise e<sub>max</sub> subject to</p>{_constraint_rows("s1-geometrical")}
<p>Score 1 − clip((e<sub>max</sub> − 1)/9, 0, 1) for a feasible boundary, else 0. The QI residual is not computed on this track.</p>
<h4>Track S2, simple to build</h4>
<p>Maximise L<sub>∇B</sub> subject to</p>{_constraint_rows("s2-simple-to-build")}
<p>Score clip(L<sub>∇B</sub>/20, 0, 1) for a feasible boundary, else 0.</p>
<h4>Track S3, MHD-stable trade-off</h4>
<p>Find a finite set 𝒳 of boundaries whose feasible members maximise the hypervolume dominated by the points
(−L<sub>∇B</sub>, A), both minimised, with reference point (1, 20). Constraints for each member:</p>{_constraint_rows("s3-mhd-stable")}
<p>Ignition scores the community's union of all accepted sets and credits a submission (at most
{BOARDS["s3-mhd-stable"].max_boundaries} boundaries) with the hypervolume it adds to that union.</p>"""


def _status(board_ids: list[str]) -> str:
    if any(b in BOARDS for b in board_ids):
        return "live"
    sts = [c["status"] for c in CATALOG if c["id"] in board_ids]
    return "checker" if "building" in sts else ("designed" if sts else "draft")


PROBLEMS: list[dict] = [
    dict(id="P1", slug="quasi-isodynamic-boundary", area="confinement", kind="record",
         title="A quasi-isodynamic plasma boundary",
         question="Which plasma boundary gives a confining field that is quasi-isodynamic, stable and buildable?",
         boards=["s1-geometrical", "s2-simple-to-build", "s3-mhd-stable"], version="1.0",
         why="The boundary fixes the confining field of a stellarator. Quasi-isodynamic fields confine fusion-born "
             "alpha particles, carry little bootstrap current and need no plasma current, so they can run in steady "
             "state without disruptions. W7-X showed the approach works; a power plant needs better shapes that "
             "simpler coils can produce.",
         statement=lambda: _BOUNDARY + _p1_tracks(),
         resolution="<p>A record problem: there is no final answer, only a frontier. A submission sets a record when "
                    "its score beats the standing record (S1, S2) or adds hypervolume to the community front (S3), "
                    "and the record is confirmed by an independent re-run. A record whose largest normalised violation "
                    "is at most 0.008 is marked robust.</p><p>On S1 and S2, a boundary closer than 1e-6 minor radii "
                    "to a design already in the records is the same design, however its coefficients are written. "
                    "It cannot set a record. The distance compares the surfaces themselves, so padding with tiny "
                    "modes, round-off, rotation or a mirror image change nothing.</p>",
         checker="<p><code>constellaration==0.2.6</code> with VMEC++ at the high-fidelity preset, single-threaded, one "
                 "boundary at a time, as on the ConStellaration leaderboard; scores are bit-identical to it. Every "
                 "record is re-run in a fresh process before it is accepted; a random tenth of other verdicts is "
                 "audited the same way. Receipts carry the input and output hashes and the software versions.</p>",
         derived="Constraint values are read from <code>constellaration/problems.py</code> 0.2.6 "
                 "(GeometricalProblem, SimpleToBuildQIStellarator, MHDStableQIStellarator).",
         refs=[("ConStellaration (Cadena et al. 2025)", "https://arxiv.org/abs/2506.19583"),
               ("Goodman et al. 2023, precisely QI fields", "https://doi.org/10.1017/S002237782300065X"),
               ("Kappel, Landreman, Malhotra, magnetic gradient scale length", "https://arxiv.org/abs/2309.11342")]),
    dict(id="P2", slug="alpha-particle-confinement", area="confinement", kind="record",
         title="Alpha-particle confinement",
         question="Which field keeps fusion-born alpha particles inside the plasma until they have heated it?",
         boards=["n2-alpha-confinement"], version="0.9 draft",
         why="Alphas carry a fifth of D-T fusion power. Those that leave before slowing down cool nothing and can "
             "damage the wall. Prompt alpha losses are a known weakness of non-optimised stellarators.",
         statement=lambda: """
<p>Given a boundary Γ in the format of P1, scale its equilibrium to reactor size (minor radius a<sub>r</sub> and
volume-averaged field B<sub>r</sub>). Launch N alpha particles at 3.5 MeV with isotropic pitch, uniformly in
volume on the flux surface s = s<sub>0</sub>, and follow collisionless guiding-centre orbits for a time T. Minimise
the fraction f<sub>α</sub> of particles that cross s = 1 before T.</p>
<p>The constraints of track S2 of P1 apply to Γ. The numbers a<sub>r</sub>, B<sub>r</sub>, s<sub>0</sub>, N, T and the
random seed are fixed in release 1.0 with the checker.</p>""",
         resolution="<p>A record problem with statistics: f<sub>α</sub> is a binomial estimate, so a new record must "
                    "beat the standing one by more than twice the combined standard error.</p>",
         checker="<p>Designed, not pinned: guiding-centre tracing with a fixed seed in a pinned code.</p>",
         derived="Draft by the Ignition editors.", refs=[]),
    dict(id="P3", slug="turbulent-transport", area="confinement", kind="record",
         title="Turbulent heat transport",
         question="Which shape lowers the turbulent heat flux at fixed gradients?",
         boards=[], version="0.5 draft",
         why="Turbulence, not collisions, sets confinement in optimised stellarators. W7-X's best results came from "
             "suppressing ion-temperature-gradient turbulence.",
         statement=lambda: """
<p>Given a boundary Γ in the format of P1 that satisfies the constraints of track S3, minimise the time-averaged
ion heat flux Q<sub>i</sub>, in gyro-Bohm units, from nonlinear gyrokinetic simulations in flux tubes on the
surface s = 0.5 at fixed normalised gradients a/L<sub>T</sub> and a/L<sub>n</sub>.</p>
<p>The gyrokinetic model, resolution, gradients and the averaging window are fixed with the checker. Until then
the χ constraint of track S3 is the proxy.</p>""",
         resolution="<p>A record problem; a record must hold under a second simulation at doubled resolution.</p>",
         checker="<p>No checker yet. The open question is the cheapest model whose ranking agrees with full "
                 "gyrokinetics.</p>",
         derived="Draft by the Ignition editors.", refs=[]),
    dict(id="P4", slug="coils-for-a-target-plasma", area="magnets", kind="record",
         title="Coils for a target plasma",
         question="Which manufacturable coils reproduce a given plasma boundary's field?",
         boards=["n1-coils-certified"], version="0.9 draft",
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
<p>subject to a minimum coil–coil distance d<sub>cc</sub>, a minimum coil–plasma distance d<sub>cs</sub>, a maximum
curvature κ<sub>max</sub> and a maximum total length L<sub>max</sub>, all in units of the minor radius of Γ.</p>
<p>The numbers N<sub>c</sub>, d<sub>cc</sub>, d<sub>cs</sub>, κ<sub>max</sub> and L<sub>max</sub> are fixed in release 1.0
of this statement together with the checker, aligned with the engineering requirements of the CoilStellaration
benchmark so results can be compared.</p>""",
         resolution="<p>A record problem. The certified track ranks by a rigorous upper bound on f<sub>B</sub>, not by "
                    "the floating-point estimate, so a record cannot be an artefact of quadrature.</p>",
         checker="<p>In progress: SIMSOPT geometry; f<sub>B</sub> and the distances bounded with interval arithmetic "
                 "over the Biot–Savart integral and the curve parametrisation. Until it is pinned, no scores are kept.</p>",
         derived="Draft by the Ignition editors; requirement types follow CoilStellaration (Ewers et al. 2026).",
         refs=[("CoilStellaration (Ewers et al. 2026)", "https://arxiv.org/abs/2611.12689"),
               ("SIMSOPT", "https://github.com/hiddenSymmetries/simsopt")]),
    dict(id="P5", slug="power-exhaust", area="exhaust", kind="record",
         title="Power exhaust",
         question="Which divertor geometry keeps the peak heat flux on the wall below what materials survive?",
         boards=[], version="0.5 draft",
         why="Every watt of heating and alpha power must leave through a small wetted area. Peak heat flux limits "
             "power density in every magnetic-confinement concept.",
         statement=lambda: """
<p>Given the magnetic field of a P1 boundary and its coils (P4), and target plates described as surfaces in a fixed
format, minimise the peak steady-state heat flux q<sub>peak</sub> on the plates for an exhaust power P<sub>sep</sub>
crossing the last closed flux surface, subject to a minimum distance between plates and plasma.</p>
<p>The transport model (field-line diffusion or a fluid edge code), P<sub>sep</sub> and the plate format are fixed with
the checker.</p>""",
         resolution="<p>A record problem.</p>",
         checker="<p>No checker yet.</p>", derived="Draft by the Ignition editors.",
         refs=[("Stellarator island divertor shape optimisation", "https://arxiv.org/abs/2602.24049")]),
    dict(id="P6", slug="operating-scenario", area="operation", kind="record",
         title="An operating scenario",
         question="Which actuator programme takes a given tokamak to its highest fusion gain within its limits?",
         boards=["n5-tokamak-scenario"], version="0.9 draft",
         why="A machine is only as good as the path to its operating point. Ramp-up, heating and fuelling decide "
             "whether the plasma reaches burn or disrupts on the way.",
         statement=lambda: """
<p>For a fixed public machine description (geometry, field, heating systems and their limits), find time traces of
heating power, plasma current and fuelling over a discharge that maximise the fusion gain Q at flat-top in the
core transport simulator, subject to the Greenwald density fraction, normalised beta and safety-factor limits at
every time step.</p>
<p>The machine description, transport model and limits are fixed with the checker.</p>""",
         resolution="<p>A record problem.</p>",
         checker="<p>Designed: TORAX at a pinned version.</p>", derived="Draft by the Ignition editors.",
         refs=[("TORAX", "https://github.com/google-deepmind/torax")]),
    dict(id="P7", slug="plasma-prediction", area="operation", kind="record",
         title="Plasma prediction and disruptions",
         question="Which model predicts a tokamak plasma's next state and its disruptions from its diagnostics?",
         boards=["n6-plasma-prediction"], version="1.0",
         why="Control needs prediction. A disruption in a power plant can damage the machine, so forecasting it in "
             "time is a safety requirement.",
         statement=lambda: """
<p>The tasks, inputs, outputs, splits and metrics are those of the TokaMark benchmark on the FAIR-MAST data
(14 tasks on 39 harmonised signals from 11,573 MAST shots). A submission is a model evaluated by the TokaMark
evaluation code on the official test split; each task is a track.</p>""",
         resolution="<p>A record problem per task.</p>",
         checker="<p>Designed: TokaMark's released evaluation code at a pinned commit.</p>",
         derived="Statement adopted from TokaMark (Rousseau et al. 2026).",
         refs=[("TokaMark", "https://arxiv.org/abs/2602.10132")]),
    dict(id="P8", slug="tritium-breeding", area="nuclear", kind="record",
         title="Tritium self-sufficiency",
         question="Which blanket breeds more tritium than the plant burns, in the least space?",
         boards=["n3-breeding-blanket"], version="0.9 draft",
         why="A D-T plant must breed its own tritium; there is too little in the world to buy. The blanket competes "
             "for space with the shielding that protects the magnets.",
         statement=lambda: """
<p>Around a fixed D-T neutron source and first-wall geometry, choose blanket layers (materials from a fixed list,
thicknesses and lithium-6 enrichment). Minimise the total radial thickness subject to a tritium breeding ratio
TBR ≥ 1.10 with Monte Carlo standard error below 0.005, and a fast-neutron fluence on the magnet below a fixed
limit over the plant lifetime.</p>
<p>Geometry, materials list, nuclear data library and the fluence limit are fixed with the checker.</p>""",
         resolution="<p>A record problem.</p>",
         checker="<p>Designed: OpenMC at a pinned version with a pinned nuclear data library.</p>",
         derived="Draft by the Ignition editors.", refs=[("OpenMC", "https://github.com/openmc-dev/openmc")]),
    dict(id="P9", slug="materials-under-neutrons", area="nuclear", kind="record",
         title="Materials under fusion neutrons",
         question="Which structural material keeps its strength after years of 14 MeV neutrons?",
         boards=[], version="0.1",
         why="First wall and blanket structures set the plant's lifetime. No facility yet produces fusion-like "
             "neutron damage at scale, so computation carries much of the screening.",
         statement=lambda: "<p>Not stated yet. No computational checker exists whose ranking of candidate alloys is "
                           "trusted to agree with irradiation experiments. The problem is listed so the collection "
                           "is complete; proposals for a statement and a checker are welcome.</p>",
         resolution="<p>Open.</p>", checker="<p>None.</p>", derived="Placeholder.", refs=[]),
    dict(id="P10", slug="cost-of-electricity", area="plant", kind="record",
         title="The cost of electricity",
         question="Which consistent plant design gives the lowest cost of electricity?",
         boards=["n4-plant-cost"], version="0.9 draft",
         why="Fusion competes with other clean power on price. Physics, engineering and cost trade against each "
             "other only inside a single consistent plant model.",
         statement=lambda: """
<p>In an open systems code at a pinned version, choose the free design variables of a power plant to minimise the
levelised cost of electricity subject to the code's physics and engineering limits and a net electric output of at
least 500 MW. Every input not chosen by the solver is fixed in the checker release.</p>""",
         resolution="<p>A record problem; the cost model is a convention, so records compare designs, not "
                    "forecasts.</p>",
         checker="<p>Designed: an open systems code (candidate: PROCESS) at a pinned version.</p>",
         derived="Draft by the Ignition editors.", refs=[]),
    dict(id="P11", slug="grad-conjecture-small-n", area="foundations", kind="decisive",
         title="Grad's conjecture at stellarator periods",
         question="Do smooth equilibria with nested pressure surfaces and only N-fold symmetry exist for N = 2, …, 5?",
         boards=["lean-grad-small-n"], version="1.0",
         why="Stellarator design assumes smooth 3D equilibria with nested surfaces exist. Grad conjectured in 1967 "
             "that, with non-constant pressure, they need a continuous symmetry. Counterexamples now exist for "
             "large N; real stellarators have N between 2 and 5.",
         statement=lambda: """
<p>For N ∈ {2, 3, 4, 5}, decide whether there exist a solid torus T ⊂ ℝ³ with smooth boundary and a smooth vector
field B and a smooth non-constant function p on the closure of T such that</p>
<p class="eq">(∇ × B) × B = ∇p and ∇·B = 0 in T, &nbsp; B·n = 0 on ∂T,</p>
<p>the level sets of p are nested tori that foliate T outside one closed curve, and the group of Euclidean
isometries g with g(T) = T, g<sub>*</sub>B = B and p ∘ g = p is exactly the cyclic group generated by a rotation by
2π/N about a fixed axis.</p>
<p>Part (b): the same with |B| &gt; 0 on the closure of T.</p>
<p>Gómez-Serrano, Liehr and Taylor (2026) prove existence for every sufficiently large N with a Lean 4 certificate;
in their construction B vanishes on a circular axis. Landreman (2026) and Issan, Citrin, Landreman and Tracey
(2026) give explicit families that are checked numerically and symbolically but not certified.</p>""",
         resolution="<p>Decisive. Solved for a given N when a construction or an impossibility proof is certified in "
                    "Lean 4 against the audited statement core, with no axioms beyond the language's three standard "
                    "ones. Part (a) and part (b) are separate prizes of honour.</p>",
         checker="<p>In progress: Lean 4 with Mathlib at a pinned version; the statement core is audited by humans "
                 "and frozen before proofs are accepted.</p>",
         derived="Statement by the Ignition editors from the cited papers; open for review.",
         refs=[("Gómez-Serrano, Liehr, Taylor 2026", "https://arxiv.org/abs/2609.24739"),
               ("Landreman 2026", "https://arxiv.org/abs/2609.26742"),
               ("Issan, Citrin, Landreman, Tracey 2026", "https://arxiv.org/abs/2610.07304"),
               ("Grad 1967, Toroidal containment of a plasma", "https://doi.org/10.1063/1.1761965")]),
    dict(id="P12", slug="quasisymmetry-in-a-volume", area="foundations", kind="decisive",
         title="Quasisymmetry in a volume",
         question="Can a non-axisymmetric magnetohydrostatic equilibrium be exactly quasisymmetric on every surface?",
         boards=["lean-quasisymmetry"], version="1.0",
         why="Quasisymmetric stellarators are designed as if exact quasisymmetry in a volume were possible. Near-axis "
             "theory suggests it is overdetermined; optimisers reach it only approximately. The answer tells "
             "designers what to aim for.",
         statement=lambda: """
<p>Decide whether there exist a solid torus T and a smooth solution (B, p) of (∇ × B) × B = ∇p, ∇·B = 0 in T with
B·n = 0 on ∂T, with nested toroidal flux surfaces foliating T outside a magnetic axis and |B| &gt; 0, such that the
solution has no continuous Euclidean symmetry and |B| is quasisymmetric on every flux surface: in Boozer
coordinates (ψ, θ, φ), |B| = f(ψ, Mθ − Nφ) for fixed integers M and N ≠ 0.</p>
<p>Constant pressure (force-free or vacuum fields) counts. Approximate quasisymmetry, or exact
quasisymmetry on a single surface, does not.</p>""",
         resolution="<p>Decisive. Solved by a construction or an impossibility proof, certified in Lean 4 against the "
                    "audited statement core.</p>",
         checker="<p>Designed: Lean 4 with Mathlib; the Boozer-coordinate definition is part of the audited core.</p>",
         derived="Statement by the Ignition editors; open for review.",
         refs=[("Sengupta et al., KdV solitons and quasisymmetry", "https://arxiv.org/abs/2302.13924"),
               ("Garren and Boozer 1991, existence of quasihelically symmetric stellarators",
                "https://doi.org/10.1063/1.859835")]),
]

OUT_OF_SCOPE = [
    ("Inertial-fusion target design", "Radiation-hydrodynamics codes and target physics are dual-use and export "
                                      "controlled. Ignition does not host problems that need them."),
    ("Reverse engineering of closed codes", "Problems use open codes or publish their checker. Ignition does not "
                                             "host work that recreates proprietary or controlled software."),
]


def public(p: dict) -> dict:
    out = {k: v for k, v in p.items() if k != "statement"}
    out["statement"] = p["statement"]()
    out["status"] = _status(p["boards"])
    out["released"] = RELEASED
    out["area_title"] = dict((a, t) for a, t, _ in AREAS)[p["area"]]
    return out


def all_public() -> dict:
    return {"released": RELEASED, "areas": [{"id": a, "title": t, "summary": s} for a, t, s in AREAS],
            "problems": [public(p) for p in PROBLEMS],
            "out_of_scope": [{"title": t, "reason": r} for t, r in OUT_OF_SCOPE]}


def by_id(pid: str) -> dict | None:
    pid = pid.upper() if pid.lower().startswith("p") and pid[1:].isdigit() else pid
    return next((public(p) for p in PROBLEMS if p["id"] == pid or p["slug"] == pid), None)


def for_board(bid: str) -> dict | None:
    return next((public(p) for p in PROBLEMS if bid in p["boards"]), None)
