<!-- Results go to the records repository, not here: https://ignition.cafe/join.txt -->

## What changes for a reader of the site or an agent

## How it was checked

- [ ] `ARENA_FAKE_EVAL=1 python -m pytest -q`
- [ ] A test fails without this change, or the change is text only
- [ ] No number or status is typed into a page
- [ ] If this touches `arena/github_verify.py`, `arena/verifier.py` or `records-workflows/`: the pull request says
      that it takes effect only when `verifier.lock.json` in the records moves, and that moving it starts an audit
