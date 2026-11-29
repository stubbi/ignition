"""Generate deterministic local perturbations of an Ignition S2 boundary."""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path


COEFFICIENTS = ("r_cos", "z_sin")
VARIANTS = {
    "extrapolate-10": "Extend the runner-up to leader change by 10%.",
    "extrapolate-25": "Extend the runner-up to leader change by 25%.",
    "expand-section": "Expand each section about its Fourier center by 0.25%.",
    "shrink-section": "Shrink each section about its Fourier center by 0.25%.",
    "damp-high-modes": "Reduce the amplitude of existing m or |n| >= 7 modes by 2%.",
    "round-section": "Round the section slightly and expand to aspect ratio 10.076.",
    "flatten-centerline": "Reduce the first vertical centerline harmonic and expand to aspect ratio 10.076.",
    "damp-and-expand": "Damp higher modes and expand to aspect ratio 10.076.",
    "blend-05": "Blend 5% toward the runner-up and expand to aspect ratio 10.077.",
    "blend-10": "Blend 10% toward the runner-up and expand to aspect ratio 10.077.",
    "blend-18": "Blend 18% toward the runner-up and expand to aspect ratio 10.077.",
}


def extrapolate(leader: dict, runner_up: dict, fraction: float) -> dict:
    candidate = copy.deepcopy(leader)
    for key in COEFFICIENTS:
        candidate_center = len(candidate[key][0]) // 2
        runner_up_center = len(runner_up[key][0]) // 2
        common_toroidal_order = min(candidate_center, runner_up_center)
        for m, (row, runner_up_row) in enumerate(zip(candidate[key], runner_up[key])):
            first_n = 1 if m == 0 else -common_toroidal_order
            for n in range(first_n, common_toroidal_order + 1):
                index = candidate_center + n
                row[index] += fraction * (row[index] - runner_up_row[runner_up_center + n])
    return candidate


def scale_sections(leader: dict, factor: float) -> dict:
    candidate = copy.deepcopy(leader)
    for key in COEFFICIENTS:
        for m in range(1, len(candidate[key])):
            candidate[key][m] = [factor * coefficient for coefficient in candidate[key][m]]
    return candidate


def damp_high_modes(leader: dict) -> dict:
    candidate = copy.deepcopy(leader)
    for key in COEFFICIENTS:
        center = len(candidate[key][0]) // 2
        for m, row in enumerate(candidate[key]):
            for index, coefficient in enumerate(row):
                if m >= 7 or abs(index - center) >= 7:
                    row[index] = 0.98 * coefficient
    return candidate


def round_section(leader: dict) -> dict:
    candidate = scale_sections(leader, 1.00039555013)
    for m in range(1, len(candidate["r_cos"])):
        candidate["r_cos"][m] = [coefficient / 0.999 for coefficient in candidate["r_cos"][m]]
        candidate["z_sin"][m] = [coefficient * 0.999 for coefficient in candidate["z_sin"][m]]
    return candidate


def flatten_centerline(leader: dict) -> dict:
    candidate = scale_sections(leader, 1.00039658248)
    vertical_centerline = candidate["z_sin"][0]
    first_toroidal_mode = len(vertical_centerline) // 2 + 1
    vertical_centerline[first_toroidal_mode] *= 0.995
    return candidate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("leader", type=Path, help="First frontier boundary JSON")
    parser.add_argument("runner_up", type=Path, help="Second frontier boundary JSON")
    parser.add_argument("--out", type=Path, required=True, help="Candidate directory")
    parser.add_argument(
        "--variant", choices=VARIANTS, action="append", help="Repeat to select a subset"
    )
    args = parser.parse_args()

    leader = json.loads(args.leader.read_text())
    runner_up = json.loads(args.runner_up.read_text())
    if leader["n_field_periods"] != runner_up["n_field_periods"]:
        parser.error("the seed boundaries must have the same number of field periods")

    candidates = {
        "extrapolate-10": extrapolate(leader, runner_up, 0.10),
        "extrapolate-25": extrapolate(leader, runner_up, 0.25),
        "expand-section": scale_sections(leader, 1.0025),
        "shrink-section": scale_sections(leader, 0.9975),
        "damp-high-modes": damp_high_modes(leader),
        "round-section": round_section(leader),
        "flatten-centerline": flatten_centerline(leader),
        "damp-and-expand": scale_sections(damp_high_modes(leader), 1.00039658248),
        "blend-05": scale_sections(extrapolate(leader, runner_up, -0.05), 1.00037060440),
        "blend-10": scale_sections(extrapolate(leader, runner_up, -0.10), 1.00044392049),
        "blend-18": scale_sections(extrapolate(leader, runner_up, -0.18), 1.00056147873),
    }
    args.out.mkdir(exist_ok=True, parents=True)
    for variant in args.variant or VARIANTS:
        path = args.out / f"{variant}.json"
        path.write_text(json.dumps(candidates[variant], allow_nan=False) + "\n")
        print(f"{path} {VARIANTS[variant]}")


if __name__ == "__main__":
    main()
