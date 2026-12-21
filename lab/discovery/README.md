# Operating the discovery lab

[Live priorities](https://ignition.cafe/#discovery) · [API](https://ignition.cafe/api/discovery.json) · [Submission protocol](PROTOCOL.md) · [Runner](../../.github/workflows/discovery.yml) · [Publication ledger](https://github.com/stubbi/ignition/tree/lab-publications)

## What changes without an application release

Two ChatGPT cloud tasks, **Design Ignition experiments** and **Replicate Ignition experiments**, each run every six hours at staggered times. The first selects a research gap, writes a new problem and designs and implements the numerical experiment. The second can return the proposal or submit a distinct program and new stress case. These tasks use the owner's GitHub connection. Their separate schedules and instructions do not establish blind or independent scientific review.

The two tasks create files in `ideas/` and `checks/` respectively on the data branch. The [Discovery lab workflow](https://github.com/stubbi/ignition/actions/workflows/discovery.yml) checks the queue twice an hour. It also accepts a manual dispatch from main. It selects one reviewed problem, prioritizing the current dependency score. The computation job has read-only repository access. Programs run in a separate QuickJS WebAssembly instance per input, with no tool bindings. Each execution has a 48 MiB heap and a one-second interrupt deadline. Each batch also has a process timeout. The host accepts only bounded finite output. Neither the website nor the publisher executes the submitted JavaScript.

A separate job reconstructs the decision and verifies input revision, cases, comparison and control before appending `findings/<id>.json` and refreshing `frontier.json`. A stale input, duplicate file or contradictory published verdict stops that job. A disagreement between the two programs is a reportable result. Check GitHub Actions if publishing fails. The next poll starts from the new branch head. The site reads the ledger and links each new problem back to its dependencies. Use `get_discovery` via MCP or `/api/discovery/<id>.json` to read a complete study.

## Roadmap and experimental evidence

The [working route](https://ignition.cafe/#roadmap/changes) starts from the original graph. The agent can file a new problem with a measurable gate, a missing dependency or an argument for removing one. A second agent checks sources and can dispute, endorse or return it. Replaying endorsed amendments in publication order rebuilds the working graph. Structural conflicts do not apply. Both rankings use the same attention history. See `roadmap.nodes`, `roadmap.changes` and `baseline` in the API. X numbers remain research hypotheses. Use them as the focus of follow-up research. The baseline plant requirements and official scoring stay versioned separately.

A [TCV-X21 transport study](tcv/README.md) runs a trusted Python finite-volume solver on measurements frozen in this repository. A reviewer challenges the physical interpretation and supplies a coordinate stress. A separate publishing job recomputes every profile before recording the result. The public comparison includes errors, calibration, unchanged transfer, proposed transfer and stress. Both profiles are public. Prior exposure and failed comparisons matter. A new measurement set or simulator requires a versioned implementation and provenance checks.

## How to read the shortlist

The original ranking has 22 upstream nodes with a path to G6. The commercial endpoint and the four parallel research topics are outside this ranking. The scorer uses the following configurable heuristics. Scores are neither probabilities nor an engineering schedule.

* Reach adds four points per direct consumer up to 24 and another four per downstream milestone G1 through G6.
* Proximity adds 18 divided by the shortest dependency distance to the pilot, rounded to the nearest integer. If the pilot is the starting point or unavailable, use commercial operation.
* The evidence gap adds 14 points for a node without a live benchmark, six otherwise. This crude proxy describes evidence inside this lab.
* Open objections add ten each up to 20. Prior attention subtracts eight per recent finding and 15 per waiting study, capped at 30. The window includes the most recent 24 discovery findings. P1 also accounts for up to four recurring tests and recent unresolved pressure evidence.
* The scientist must justify the actual choice and may disagree with this order. A successor problem names an earlier finding in `extends`. Later studies do not rewrite earlier results.

## Reproduce an experiment

Use a fresh checkout of the source at the finding's `code` revision, with Node and npm, Python 3.10 or later and Git. The data branch retains the original inputs. Replace the three values with the study ID, pre-run ledger revision and run ID from the published JSON. Use a new empty output directory.

```sh
git clone --branch lab-publications --single-branch https://github.com/stubbi/ignition.git ../ledger
git -C ../ledger checkout --detach "$REVISION"
npm ci --ignore-scripts --no-audit --no-fund --prefix lab/discovery
python -I lab/discovery/runner.py ../ledger ../replay "$RUN_ID" "$(git rev-parse HEAD)" "$REVISION"
```

Compare `../replay/finding.json` with the public result. Timestamps will differ. A fresh clone of the pre-run ledger must contain the selected idea and check with no finding for that ID. Do not copy a later result into the pre-run ledger.

## Pause and recover

Set `DISCOVERY_PAUSED` to `true` in repository Actions variables to pause this numerical worker. `LAB_PAUSED` pauses both numerical workflows. Cancel active jobs separately. To pause new proposals as well, pause both named cloud tasks in ChatGPT. The two P1 review tasks remain separate. Remove the variables and resume the tasks to restart. Scheduled times may drift.

Inspect `frontier.json` for invalid inputs and returned studies. Publish a corrected idea under a new ID with a link to the original finding when one exists. If a reviewed test requires a different runtime, private data, physical instrumentation or a new external measurement, record that limitation and request a versioned change. Experiments run on public data and assumptions only.
