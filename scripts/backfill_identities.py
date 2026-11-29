"""Record the GitHub account of every pull request that landed before identities/github/ existed.

    python scripts/backfill_identities.py --repo ../ignition-records [--dry-run]

For each "Merge pull request #N" commit on main's first-parent line it asks GitHub who opened pull request N,
checks that the login is the handle in every meta.json the merge added, and writes identities/github/<login>.json
with the account's numeric id, as the verifier workflow now does when it lands a pull request. It refuses to
change an id already recorded. Safe to run again: a second run changes nothing. Commits the result unless
--dry-run; it never pushes. Set GITHUB_TOKEN (or GH_TOKEN) to avoid the anonymous rate limit.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from arena import fields  # noqa: E402
from arena.repo import BOT_EMAIL, BOT_NAME, RecordsRepo  # noqa: E402


def pull_author(api: str, records: str, number: int) -> tuple[str, int]:
    import httpx

    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    r = httpx.get(f"{api}/repos/{records}/pulls/{number}", timeout=20,
                  headers={"accept": "application/vnd.github+json", **({"authorization": f"Bearer {tok}"} if tok else {})})
    r.raise_for_status()
    d = r.json()
    login, gid = d["user"]["login"], d["user"]["id"]
    if not d.get("merged") or not fields.LOGIN.fullmatch(login) or not isinstance(gid, int):
        raise ValueError(f"pull request #{number}: not merged, or GitHub returned an unexpected author")
    return login, gid


def backfill(repo: RecordsRepo, records: str, api: str = "https://api.github.com", dry_run: bool = False) -> dict:
    found: dict[str, dict] = {}
    problems = []
    for rec in repo.git("log", "--first-parent", "--merges", "--format=%H%x1f%s", "HEAD").splitlines():
        sha, _, subject = rec.partition("\x1f")
        m = re.fullmatch(r"Merge pull request #(\d{1,9})", subject.strip())
        if not m:
            continue
        n = int(m.group(1))
        added = repo.git("diff", "--name-only", "--diff-filter=A", f"{sha}^1", sha, "--", "submissions/").split()
        handles = {json.loads(repo.git("show", f"{sha}:{p}"))["handle"] for p in added if p.endswith("/meta.json")}
        if not handles:
            continue
        login, gid = pull_author(api, records, n)
        if {h.lower() for h in handles} != {login.lower()}:
            problems.append(f"#{n}: opened by {login}, but its submissions name {sorted(handles)}")
            continue
        e = found.setdefault(login.lower(), {"login": login, "id": gid, "prs": set()})
        if e["id"] != gid:
            problems.append(f"#{n}: {login} has id {gid} here and {e['id']} in another pull request")
            continue
        e["prs"].add(n)
    known = repo.identities()
    changed = []
    for key, e in sorted(found.items()):
        old = known.get(key)
        if old and old["id"] != e["id"]:
            problems.append(f"{e['login']}: recorded as id {old['id']}, GitHub says {e['id']}; left unchanged")
            continue
        prs = set(e["prs"]) | {x for x in ((old or {}).get("first_pull_request"), (old or {}).get("latest_pull_request"))
                               if isinstance(x, int)}
        new = {"login": (old or e)["login"], "id": e["id"], "first_pull_request": min(prs),
               "latest_pull_request": max(prs)}
        if old != new:
            changed.append(new)
            if not dry_run:
                f = repo.path / "identities" / "github" / f"{key}.json"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(new, indent=2) + "\n")
    sha = None
    if changed and not dry_run:
        repo.git("add", "--", "identities/github")
        body = "\n".join(f"- {c['login']}: GitHub id {c['id']}, pull requests #{c['first_pull_request']} to "
                         f"#{c['latest_pull_request']}" for c in changed)
        sha = repo._commit("Record the GitHub accounts of earlier pull requests\n\n"
                           "Each id is the author of the pull request on GitHub; the login matches the handle in "
                           "every submission the pull request added.\n\n" + body, BOT_NAME, BOT_EMAIL, time.time(), time.time())
    return {"changed": changed, "problems": problems, "commit": sha}


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, help="a checkout of the records repository, on main")
    ap.add_argument("--records", default="stubbi/ignition-records", help="owner/name of the records repository")
    ap.add_argument("--api", default=os.environ.get("ARENA_GITHUB_API", "https://api.github.com"))
    ap.add_argument("--dry-run", action="store_true", help="report, write nothing")
    a = ap.parse_args(argv)
    out = backfill(RecordsRepo(a.repo), a.records, a.api.rstrip("/"), a.dry_run)
    print(json.dumps(out, indent=2))
    sys.exit(1 if out["problems"] else 0)


if __name__ == "__main__":
    main()
