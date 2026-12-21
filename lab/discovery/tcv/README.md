# TCV-X21 · Can a fitted heat footprint transfer when the field reverses?

This compares **inferred parallel heat flux at the low-field-side target** on the mapped outer midplane radius. Neither surface-normal wall loading nor a stellarator geometry is measured here. No deduction about a plate lifetime or a plant operating limit follows.

## Source and reuse

D. Sales de Oliveira, T. Body, D. Galassi, C. Theiler and the TCV-X21 team, [TCV-X21 experimental dataset](https://github.com/SPCData/TCV-X21/tree/9a0a5eb13e2f0ff34494c31a66a3d32b042ddd7d/1.experimental_data), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See Oliveira, Body et al., [Validation of edge turbulence codes against the TCV-X21 diverted L-mode reference case](https://arxiv.org/abs/2109.01618), sections 3.3 and 5.2, equation 12 and table 4. The data authors do not endorse this work.

The [derived data](profiles.json) retain only LFS-IR/observables/q_parallel. Convert Rsep_omp from cm to mm, and value and error from W/m² to MW/m². Keep all rows with finite coordinates, measurements and positive finite error. Original zero-based omitted indices and file digests are included. There are 95 forward and 104 reversed points. The errors reflect variation between camera frames. Nearby samples can be correlated. The public field profiles are distinct aggregate conditions, not 199 independent discharges.

To reproduce the subset, run from the project root using Python 3.10+ and netCDF4 1.7.2. The importer checks hashes and units. Normal runs use the frozen file offline.

```sh
python lab/discovery/tcv/extract.py > /tmp/ignition-tcv.json
cmp /tmp/ignition-tcv.json lab/discovery/tcv/profiles.json
```

## Model and checks

Set normalized parallel travel time τ from 0 to 1. Transport the excess heat footprint across the field with ∂u/∂τ = (S²/4) ∂²u/∂x². Launch u(x,0) = A exp(−x/λ) for x ≥ 0, zero to the left. Shift the sampled coordinate by r₀ and add a constant background. Lengths use mm. S describes the combined effect of transport and flight time. It does not identify a diffusivity in m²/s. The impulse response is Gaussian. Its convolution with the launch profile gives the Eich form in the cited paper.

Fit the kernel to one direction only. Solve nonnegative amplitude and background by least squares at each trial shape. Search λ from 1 to 12, S from 0.8 to 6 and r₀ from −6 to 6 with a grid then 14 levels of coordinate refinement. The experiment selects uniform or inverse squared reported error weights. Freeze the fitted parameters. The unchanged transfer is always reported as the baseline. A proposed change rescales λ and S, preserves Aλ and shifts r₀. The reviewer separately perturbs r₀.

The prediction comes from a finite-volume march on [−80,100] mm with zero flux ends, exact initial cell averages, two backward Euler half steps then Crank–Nicolson. Interpolate to each measured coordinate. Compare meshes of 0.10 and 0.05 mm with 60 and 120 time steps. Withhold an experimental decision if peak-normalized mesh change reaches 0.5%, disagreement with the infinite-domain kernel reaches 0.2%, relative discrete integral drift reaches 10⁻⁸ or the normalized solution goes below −10⁻¹⁰. These are numerical checks. The publisher reconstructs the predictions, data digest and verdict from the same pinned study.

## Interpretation

Report unweighted RMSE and the root mean square of (prediction − measurement) divided pointwise by reported error. A comparison meets the lab's screening rule if the latter is at most 2 and the absolute relative peak error is at most 20%. Both peaks use the sampled coordinates. Calibration must pass first. Then test the opposite field with no refitting and repeat with the reviewer's shift. Limits are local research choices, not confidence levels or published engineering criteria. Model and fitting uncertainty are not included. Field direction can also change the incident power and transport. A miss does not isolate a cause.

Both profiles and their published fits are public. The split tests transfer only within the algorithm. Report previous exposure, especially for follow-ups. A new device, prospective shots, geometry, radiation, drifts, neutrals and a more complete edge model would be needed to support extrapolation. This reduced diffusion solver cannot replace a plasma turbulence simulation.
