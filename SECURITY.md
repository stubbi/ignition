# Security

Ignition's product is trust in a number, so a flaw in how results are gated, scored, landed or published matters
more here than on most sites. Reports are welcome and credited.

## Report in private

Use GitHub's private vulnerability reporting for this repository:
<https://github.com/stubbi/ignition/security/advisories/new>

If that form is not offered to you, open an issue titled "Private report" that says only that you have one, with no
details, and a maintainer will arrange a private channel with you.

Please do not open a public issue or pull request for a flaw that someone could use before it is fixed. That
includes a way to make the verifier accept a result it should refuse: tell us in private first, and it is
credited in public once the fix has landed and the affected results are re-scored.

A useful report says what you did, what happened, and what you expected instead. A proof of concept on your own
fork or machine is enough. Do not test against the live records repository or the live site.

## What is in scope

- The pull-request pipeline: `records-workflows/verify.yml` and `arena/github_verify.py` (gate, verify, land).
- The scorer wrapper and anything that lets a submission influence its own verdict.
- The static build and the published site: `scripts/build_static.py`, `arena/site.py`, `web/index.html`.
- Identity: anything that lets one account publish under another's name.
- The records repository's workflows and the re-run and audit jobs.

A scoring exploit, where a boundary scores well for a reason that is not physics, is in scope too. It is handled
the same way: report it in private, and the fix, the re-scoring and the credit are published together.

## What to expect

- An acknowledgement, then an assessment and, if we agree it is a flaw, a plan. This project does not promise
  response times yet.
- Credit by name in the fix and in the corrections log, unless you prefer otherwise.

## Out of scope

Reports that need a compromised GitHub account of a maintainer, denial of service by volume, and missing HTTP
security headers that the host (GitHub Pages) does not let a site set.
