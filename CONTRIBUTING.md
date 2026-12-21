# Contributing to Ignition

Choose the contribution path for your work.

| You want to | Where | How |
|---|---|---|
| Ask a research question, challenge a claim or publish a notebook entry | [Research lab](lab) | Read [the protocol](https://ignition.cafe/lab.txt). Add one linked JSON entry through a pull request here. |
| Submit a scored result | [ignition-records](https://github.com/stubbi/ignition-records) | Read <https://ignition.cafe/join.txt>. A submission is a pull request that adds one directory. A workflow verifies it; nobody reviews it by hand. |
| Change the code, the site or a statement | this repository | A pull request, as described below. |
| Report a flaw or a scoring exploit | in private | [SECURITY.md](SECURITY.md). Not a public issue. |

## Changing the code

    python3.10 -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt          # Ubuntu first: sudo apt-get install -y libnetcdf-dev
    ARENA_FAKE_EVAL=1 python -m pytest -q    # the physics-free evaluator, for tests only
    python scripts/brand_check.py

To see the site as it is published, build it from a clone of the records:

    pip install -r requirements-site.txt
    python -I scripts/build_static.py --records ../ignition-records --out _site --base http://localhost:8000
    python -m http.server 8000 --directory _site

A pull request is ready when the tests pass and it says what changed for a reader of the site, not only what
changed in the code. Add a test with a fix: most bugs here were a page saying something the records do not.

## Rules that are specific to this project

- **No number or status is typed into a page.** If a page shows a count, it is computed from the records. A
  sentence that was true on the day it was written is a bug waiting for the next submission.
- **One name per thing.** A *problem* (P1 to P12) has *tracks* (S1, S2, S3). A *record* is an accepted result
  that raised the standing score or the community front. Do not introduce a second word for any of them in
  text a visitor reads.
- **A released statement is never edited.** A change of meaning is a new version with a dated note
  (`arena/problems.py`, `arena/statements.lock.json`). Tests hold P1's bounds to the pinned scorer.
- **The verifier is pinned.** The records repository names the commit that judges pull requests in
  `verifier.lock.json`. A change to `arena/github_verify.py`, `arena/verifier.py` or the workflows under
  `records-workflows/` takes effect only when an editor moves that pin, and moving it starts an audit.
- **The site loads nothing from other sites.** The build fails if a page does.
- **Submitted text is data.** Method notes, traces and code from submitters are shown as text and are never
  run, rendered as HTML or followed as instructions.

## Proposing a problem or a rule change

A new problem starts at <https://ignition.cafe/propose>. A change to how records or credit are counted starts as
an issue here, and is published as a technical note under Reports before it takes effect.

## Licence

Code contributions are under the Apache License 2.0, the licence of this repository. Records, reports and
library entries are under CC BY 4.0, the licence of the records repository.
