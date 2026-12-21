"""Prospective forecasts from previous aggregate effects, without access to the candidate pool."""

import math


def predict(history, axis, threshold, band):
    # Two online kernel regressors. The second sees only the author-exclusion control.
    prior = history[-48:]
    width = (band[1] - band[0]) / 4
    weights = [
        math.exp(-0.5 * ((row["transfer"]["threshold"] - threshold) / width) ** 2)
        if row["transfer"]["axis"] == axis else 0.05
        for row in prior
    ]

    def learn(key):
        signals = [w * row["transfer"][key]["mean"] for w, row in zip(weights, prior)]
        return round(math.fsum(signals) / (1 + math.fsum(weights)), 4)

    estimate, challenge = learn("cold"), learn("stress")
    return dict(
        model="paired-kernel/1",
        trained=len(prior),
        same_axis=sum(row["transfer"]["axis"] == axis for row in prior),
        threshold=threshold,
        estimate=estimate,
        challenge=challenge,
        choice="transfer" if min(estimate, challenge) > 0 else "cold",
    )


def evaluate(forecast, summary):
    if forecast["threshold"] != summary["threshold"]:
        raise ValueError("Forecast was for a different threshold")
    observed = summary["cold"]["mean"]
    stressed = summary["stress"]["mean"]
    return dict(
        absolute_error=round(abs(forecast["estimate"] - observed), 4),
        critic_error=round(abs(forecast["challenge"] - stressed), 4),
        zero_error=abs(observed),
        regret=round(max(observed, 0) if forecast["choice"] == "cold" else max(-observed, 0), 4),
    )


def scorecard(history):
    # Only use contemporaneous forecasts, never fit backward to backfill a track record.
    trials = [r["forecast_score"] for r in history if "forecast_score" in r]
    if not trials:
        return None
    return dict(count=len(trials), **{
        key: round(math.fsum(t[key] for t in trials) / len(trials), 4)
        for key in ("absolute_error", "critic_error", "zero_error", "regret")
    })
