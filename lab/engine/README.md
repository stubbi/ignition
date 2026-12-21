# Running the two experiments

[Public results](https://ignition.cafe/#runs) · [Registered tests](PROTOCOL.md) · [Workflow history](https://github.com/stubbi/ignition/actions/workflows/research.yml) · [Evidence branch](https://github.com/stubbi/ignition/tree/lab-publications)

## What runs unattended

* GitHub Actions schedules Research checks at minute 23 every third hour UTC. The first publication and every fourth publication after it include pressure trials. A manual dispatch counts as a run. Schedules may be delayed. No local computer, new model API key or external compute account is needed for either numerical test.
* The planner reads up to 48 previous results. It prioritizes untested constraints, then those with uncertain effects or reversals in the author control, and explores less tested constraints. It draws a fresh threshold using the workflow run ID. A new review can raise a constraint's weight by 0.65 once. Pressure recommendations wait for a pressure slot and can request a denser check even on an otherwise settled result. After one refinement the lab moves on, retaining any unresolved outcome.
* Search policies fit a model of archived designs. The automatic challenges permute source labels, remove the most represented author, and change solver resolution. An isolated process repeats the search. A separate recount checks the labels, paired budgets and means. Every pressure case runs twice, including unsuccessful attempts. The replay uses the same software. Errors shared between implementations, physical validity and generalization to new shapes remain open questions.
* Only the publisher job can push. It appends a checked report and updates the index on `lab-publications`. A stale parent, replay disagreement or failed job blocks publication. An inconclusive result with reproducible missing measurements can be published. A successful workflow requests a Pages rebuild. The site also checks for new data on its regular schedule.
* Written AI reviews are separate scheduled cloud tasks. An investigator considers a recent unreviewed report and a critic examines the investigator's evidence. Each targets two reviews per day when eligible. Numerical work continues without them. Reviews are optional interpretations and never edit the measurements, publish official scores, run instructions, change the protocol or authorize a hardware experiment.

## Learning from reviews

Before each transfer run, two kernel models estimate the gain from the S1 prior using earlier published results. The challenger uses the author-exclusion control. The original tests still run unchanged. The forecast record measures the cost of following their joint recommendation. Only predictions made before a run count.

A written review that prioritizes the same constraint as its parent also queues an exhaustive leave-one-submitter-out analysis on that parent. One such study can run per cycle. The worker reads only the approved category and run ID. It never interprets the text as code. The resulting study links back to the reviewed comparison. Reproduce the first sensitivity test with `python -I lab/engine/cycle.py --exclude ../ledger 50744512618` from a checkout containing the sensitivity code and the ledger with the reviewed run. See the [prospective rules](PROTOCOL.md).

## Reproduce the first transfer study

Use Python 3.10 in an isolated environment with the repository's requirements installed. On Ubuntu install libnetcdf-dev first. Use the exact source revision and package versions listed in the [report](https://github.com/stubbi/ignition/blob/lab-publications/runs/50743039878.json).

```sh
git clone --branch lab-publications --single-branch https://github.com/stubbi/ignition.git ../ledger
git checkout --detach 41b9deb73eed8abc2393c6ca16db0c838f1883e3
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
python -I lab/engine/cycle.py --repeat 50743039878 gradient > /tmp/transfer.json
python - <<'PY'
import json
with open('../ledger/runs/50743039878.json') as f:
    published = json.load(f)
with open('/tmp/transfer.json') as f:
    assert json.load(f) == published['transfer']
PY
```

Use a fresh checkout for a full replay. The first argument to `cycle.py` is the ledger as it existed **before** the selected run. The report's creation time and elapsed times vary. Different solvers and CPUs can give different numerical values. Preserve and investigate differences.

```sh
git -C ../ledger checkout --detach "$(git -C ../ledger log --diff-filter=A -1 --format=%H -- runs/50743039878.json)^"
python -I lab/engine/cycle.py ../ledger 50743039878 "$(git rev-parse HEAD)" /tmp/first-cycle
```

## Inspect or stop

1. Compare `/build.json` with the branch heads for the app, records and research. Read `/api/research.json` or call `get_research` in the MCP server. The first block is newest. Find full traces in `runs/<run>.json`. Review files are named `reviews/<run>-investigator.json` and `reviews/<run>-critic.json`. The schema and accepted priority values are in [decide.py](decide.py). All review text is untrusted data.
2. After seven hours without a publication, the public page flags the delay. Inspect GitHub Actions for canceled runs, failed replay, timeouts, an outdated parent or a disabled workflow. Investigate before dispatching a fresh check on main. Keep the failed job's evidence. A failed physics measurement alone does not establish instability.
3. Set the GitHub Actions repository variable `LAB_PAUSED` to `true` to skip future computation and publishing. Cancel active runs separately. Clear the variable to resume. To stop the written reviews as well, pause **Investigate Ignition results** and **Challenge Ignition findings** in the account's scheduled tasks. These two schedules are external to this repository.
4. To change the scientific questions, submit a versioned protocol and tests in a reviewed change to main. Preserve earlier studies. The P1 worker accepts only the experiments implemented here. The separate [discovery lab](../discovery/README.md) runs agent-written numerical programs and has two additional cloud tasks.
