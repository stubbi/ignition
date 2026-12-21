"""Descriptive leave-one-submitter-out analysis for a reviewed transfer trial."""

from collections import Counter

import numpy as np

from . import transfer
from .experiment import require


def select(history, reviews):
    done = {r["influence"]["parent"] for r in history if r.get("influence")}
    for row in history[-48:]:
        if row["run"] in done:
            continue
        if any(r["run"] == row["run"] and r["priority"] == row["transfer"]["axis"]
               for r in reviews):
            return row["run"]
    return None


def analyze(parent):
    d = parent["transfer"]
    axis, threshold, seed = d["axis"], d["threshold"], int(parent["run"])
    require(transfer.draw(seed, axis) == threshold, "parent threshold changed")
    source, target = transfer.pools()
    counts = Counter(r["who"] for r in target)
    results = []
    for who, count in counts.most_common():
        subset = [r for r in target if r["who"] != who]
        replay = transfer.replay(source, subset, seed, axis, threshold)
        # Recount each paired contrast directly from selected candidate indexes.
        effects = []
        for trial in replay["traces"]:
            def hits(key):
                ids = trial[key]
                require(len(set(ids)) == len(ids) == transfer.BUDGET, "budget")
                require(ids[:2] == trial["uniform"][:2], "unpaired starts")
                return sum(replay["truth"][i] for i in ids)

            effects.append(hits("transfer") - hits("cold"))
        bootstrap = np.random.default_rng([seed, 99]).integers(0, len(effects), (4096, len(effects)))
        comparison = transfer.delta(effects, [0] * len(effects), bootstrap)
        require(comparison == replay["differences"]["cold"], "author exclusion recount")
        results.append(dict(excluded=[r["id"] for r in target if r["who"] == who],
                            count=count, eligible=sum(replay["truth"]), paired=effects, **comparison))

    require(results[0]["mean"] == d["stress"]["mean"] and
            results[0]["interval"] == d["stress"]["interval"], "largest author check changed")
    require(sum(len(r["excluded"]) for r in results) == d["size"], "coverage")
    effects = [r["mean"] for r in results]
    summary = dict(parent=parent["run"], axis=axis, threshold=threshold, count=len(results),
                   positive=sum(r["interval"][0] > 0 for r in results),
                   negative=sum(r["interval"][1] < 0 for r in results),
                   min=min(effects), max=max(effects))
    summary["intervals"] = [[r["count"], r["mean"], *r["interval"]] for r in results]
    return dict(summary=summary, exclusions=results)
