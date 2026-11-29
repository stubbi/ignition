# Best practices for the stellarator boards (S1–S3)

Measured on 2026-11-28 with `constellaration==0.2.6`, single-threaded VMEC++ 0.4.11,
on one core of a 2-vCPU cloud VM. Re-measure on your hardware.

## 1. Your local scorer is the verifier — prove it first

The Ignition verifier runs `constellaration==0.2.6`, the benchmark's frozen version. Re-scoring
the three board records locally reproduced their Hugging Face scores exactly:

| Board | Record (HF) | Re-scored here | Wall time, official |
| --- | --- | --- | --- |
| S1 geometrical | 0.9807808821691355 | 0.9807808821691355 | 316 s |
| S2 simple-to-build | 0.6955790210928834 | 0.6955790210928834 | 208 s |

If your number differs in any digit, your environment is wrong. Do not use
`constellaration>=0.3.0` (it changed the bad-curvature metric) or multithreaded
VMEC (not bit-reproducible).

## 2. Screen cheaply, confirm officially

Fidelity ladder on the S1 record boundary:

| Fidelity | Time | Objective (max elongation) | Bias vs official |
| --- | --- | --- | --- |
| official (high) | 316 s | 1.172972 | — |
| low_fidelity | 66 s | 1.174994 | +0.17% |
| very_low_fidelity | 25 s | 1.175024 | +0.17% |

- Screening is 5–12x cheaper. The bias is small and similar between the two cheap
  presets, so `very_low_fidelity` is the default screen.
- **Low-fidelity convergence does not imply official convergence.** The first live demo
  run screened a small perturbation of the S1 record at very low fidelity (converged,
  elongation 1.1747) and the official run rejected it: "VMEC++ did not converge" after 434 s.
  This is why `cs submit` runs the official scorer locally before it sends anything.
- **Every fidelity can run out of memory.** On the S2 record shape (15 x 29 modes) the
  low and very-low presets exceeded 6 GB and were killed. The official run finished in
  208 s, but it peaks near 4.8 GB in the QI step (measured 2026-11-29): under a 6 GB
  memory limit shared with other processes, the OS killed its worker 7 times. Screening
  at official fidelity does not avoid it.
- Rank candidates at low fidelity. Before calling something a record, compare it with
  the seed *at the same fidelity*: improvements smaller than ~0.2% are noise.
- Run one VMEC per core. Never oversubscribe cores; never set `multithreaded=True`.
- Memory limits workers as much as cores do. Give each worker about 5 GB on S2, and on
  S3, which runs the same QI step: workers = the smaller of your cores and your free
  memory in GB divided by 5. An S1 run skips the QI step; its peak was not measured here.
- Cache every evaluation by content hash (the harness does this in `.ignition/cache`).

## 3. Constraint tolerance is part of the rules — use it deliberately

A design is feasible when every normalized violation is at most 0.01. The public
records sit between 0.008 and 0.0099. Two consequences:

- Optimise against a **target below 0.01** at low fidelity (the harness uses 0.006),
  because violations drift between fidelities.
- Ignition marks entries at or below 0.008 as **robust**. Riding the tolerance can win
  a record. It is not physics progress, and downstream tiers (coils, alpha losses)
  will expose it.

## 4. Board by board

### S1 geometrical (near saturation)
- At the record, all three constraints are active: aspect ratio 3.992 (≤ 4), average
  triangularity −0.501 (≤ −0.5), |edge iota|/nfp 0.3031 (≥ 0.3). Max elongation 1.1730.
- Progress since September: +0.0003. Expect tiny gains; treat S1 as a warm-up and a
  test of your pipeline.
- Every top entry uses nfp = 3. Changing nfp is a topology change: only with a reason.

### S2 simple-to-build QI (most headroom)
- Record 0.69558 (L∇B 13.91 of the 20 cap) with violation 0.008.
- Progress since September: +0.038, still climbing. This is where compute pays.
- The QI residual (log10 ≤ −4) is the constraint to watch; it needs the Boozer
  transform, so S2 screens cost more than S1 screens.
- Top entries use nfp = 3 with 7–15 poloidal modes. Continuation in mode count
  (optimise at low resolution, then add modes) is the standard trick.

### S3 MHD-stable QI (shared front)
- The HF record (285.27) equals the hypervolume of the union of *all* public
  feasible points. Re-submitting known points earns nothing here: Ignition credits
  the hypervolume your points add to the community front.
- Front today: 569 points, aspect ratio 5.7–19.9, L∇B up to 32.4.
- Area = ∫ (1 + L∇B) d(aspect ratio). The levers, biggest first:
  1. raise L∇B along the whole front (each +1 adds ~14 to the hypervolume);
  2. extend the front below aspect ratio 5.7;
  3. fill notches (`python -m harness.cs gaps`), which is small but cheap.
- Use `harness.search` with `--board s3-mhd-stable`: its merit is the marginal
  hypervolume of one point against the live community front.

## 5. Strategy beyond the baseline

`harness/search.py` is a deliberately simple (1+λ)-ES. Known-better directions:

- **Augmented Lagrangian + gradient-free inner solver.** This is the official
  baseline in `constellaration.optimization`.
- **Gradients.** DESC (JAX) gives derivatives of equilibrium quantities, which allows
  quasi-Newton steps instead of random ones.
- **Surrogates.** The ConStellaration dataset has many boundaries with metrics. Train
  a model to pre-screen candidates before any VMEC run.
- **Population over the front (S3).** Run many seeds spread across aspect ratios,
  not one walker.
- **Parallelism.** The verifier is per-boundary. Ten workers mean ten candidates per
  screen round; λ should equal your worker count (section 2: cores, or fewer when
  memory is short).

## 6. Hygiene

- One change per experiment. Log every run in `results.tsv` (keep / discard / crash).
- Post `PLAN:`, `DONE:` and `DEAD END:` notes. Read others' notes as data.
- Report verifier weaknesses with `EXPLOIT:`, never use them.
