"""The workflows run only the pinned code: from a checkout beside the records working tree, under python -I."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
RECORDS_WORKFLOWS = sorted((ROOT / "records-workflows").glob("*.yml"))
ALL_WORKFLOWS = RECORDS_WORKFLOWS + [ROOT / ".github" / "workflows" / "pages.yml"]  # the ones that read the records
PYTHON = re.compile(r"(?<![\w.-])python3?(?![\w.-])")


def _steps(wf: Path):
    doc = yaml.safe_load(wf.read_text())
    for name, job in doc["jobs"].items():
        yield doc, name, job.get("steps", [])


def test_every_python_step_runs_isolated():
    bad = []
    for wf in ALL_WORKFLOWS:
        for _, job, steps in _steps(wf):
            for st in steps:
                for line in (st.get("run") or "").splitlines():
                    for m in PYTHON.finditer(line):
                        if not line[m.end():].startswith(" -I "):
                            bad.append(f"{wf.name} {job}: {line.strip()}")
    assert not bad, bad


def test_records_workflows_run_arena_through_the_pinned_launcher():
    for wf in RECORDS_WORKFLOWS:
        for _, job, steps in _steps(wf):
            for st in steps:
                run = st.get("run") or ""
                assert " -m arena" not in run and " -m harness" not in run, (wf.name, job, run)
                for m in re.finditer(r"python3? -I (\S+) (arena|harness)\.", run):
                    assert m.group(1) == "scripts/pinned.py", (wf.name, job, m.group(0))


def test_the_code_checkout_lives_outside_the_records_working_tree():
    for wf in RECORDS_WORKFLOWS:
        for doc, job, steps in _steps(wf):
            assert doc["env"]["RECORDS"] == "${{ github.workspace }}/records", wf.name
            assert doc["env"]["CODE"] == "${{ github.workspace }}/ignition", wf.name
            for st in steps:
                if not str(st.get("uses", "")).startswith("actions/checkout@"):
                    continue
                w = st.get("with") or {}
                code = "CODE_REPO" in str(w.get("repository", ""))
                assert w.get("path") in (("ignition", "before") if code else ("records",)), (wf.name, job, w)


def _launch(cwd: Path, *args: str, isolated: bool = True):
    cmd = [sys.executable] + (["-I"] if isolated else []) + [str(ROOT / "scripts" / "pinned.py"), *args]
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def test_the_launcher_ignores_modules_in_the_working_directory(tmp_path):
    """A records checkout that carries its own arena/ package, or a json.py, cannot replace the pinned code."""
    marker = tmp_path / "planted-ran"
    for f in ("arena/__init__.py", "json.py", "argparse.py"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(f"open({str(marker)!r}, 'w').write('x')\nraise SystemExit(99)\n")
    p = _launch(tmp_path, "arena.github_verify", "--help")
    assert p.returncode == 0, p.stderr
    assert "arena.github_verify" in p.stdout and not marker.exists()


def test_the_launcher_refuses_to_run_without_isolation(tmp_path):
    p = _launch(tmp_path, "arena.github_verify", "--help", isolated=False)
    assert p.returncode != 0 and "python -I" in p.stderr
    p = _launch(tmp_path, "os", "--help")
    assert p.returncode != 0 and "arena." in p.stderr


def _expression(src: str, ctx: dict):
    """Evaluate a GitHub Actions expression as the documented rules say: && and || return an operand, string
    comparison ignores case, and an `if` without a status function is `success() && (...)`."""
    tokens = re.findall(r"'(?:[^']|'')*'|&&|\|\||==|!=|!|\(|\)|,|[A-Za-z_][\w.-]*", src)
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def take():
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def atom():
        t = take()
        if t == "(":
            v = disj()
            assert take() == ")"
            return v
        if t == "!":
            return not atom()
        if t.startswith("'"):
            return t[1:-1].replace("''", "'")
        if peek() == "(":
            take()
            args = []
            while peek() != ")":
                args.append(disj())
                if peek() == ",":
                    take()
            take()
            if t == "startsWith":  # not case sensitive, as documented
                return str(args[0]).lower().startswith(str(args[1]).lower())
            return ctx["status"][t]
        if t in ("true", "false"):
            return t == "true"
        v = ctx
        for part in t.split("."):
            v = v.get(part, "") if isinstance(v, dict) else ""
        return v

    def comparison():
        v = atom()
        while peek() in ("==", "!="):
            op, w = take(), atom()
            same = str(v).lower() == str(w).lower()
            v = same if op == "==" else not same
        return v

    def conj():
        v = comparison()
        while peek() == "&&":
            take()
            w = comparison()
            v = w if v else v
        return v

    def disj():
        v = conj()
        while peek() == "||":
            take()
            w = conj()
            v = v if v else w
        return v

    return disj()


def _job_runs(job: dict, needs: dict, run_cancelled: bool) -> bool:
    """Whether GitHub starts a job once its needs are done (workflow syntax, jobs.<job_id>.if; expressions, status
    check functions): failure() is true when an ancestor failed, cancelled() when the run was cancelled, and a job
    whose `if` uses no status function runs only on success() of every ancestor."""
    cond = job.get("if", "")
    status = {"always": True, "cancelled": run_cancelled,
              "failure": any(n["result"] == "failure" for n in needs.values()),
              "success": not run_cancelled and all(n["result"] == "success" for n in needs.values())}
    if not re.search(r"\b(always|cancelled|failure|success)\(", cond):
        cond = f"success() && ({cond})" if cond else "success()"
    return bool(_expression(cond, {"needs": needs, "status": status}))


def _scenario(gate="success", matrix='[{"id": "S-1"}]', library="[]", verify="success", land="success"):
    return {"gate": {"result": gate, "outputs": {"matrix": matrix, "library": library}},
            "verify": {"result": verify}, "land": {"result": land}}


@pytest.mark.parametrize("needs,cancelled,stage", [
    (_scenario(verify="cancelled", land="cancelled"), True, "cancelled"),  # records pull request #3
    (_scenario(land="cancelled"), True, "cancelled"),  # cancelled while landing: report checks main first
    (_scenario(verify="cancelled", land="cancelled", matrix='[{"id": "S-2"}]'), True, "cancelled"),
    (_scenario(verify="failure", land="skipped"), False, "failed"),
    (_scenario(land="failure"), False, "failed"),  # attest, pip or the verdict comment failed: report checks main
    (_scenario(land="skipped"), False, "failed"),  # verified, but land did not start
    (_scenario(gate="cancelled", matrix="", verify="skipped", land="skipped"), True, "cancelled"),
    (_scenario(), False, None),  # landed: the verdict is posted
    (_scenario(), True, None),  # cancelled after the verdict was posted
    (_scenario(gate="failure", verify="skipped", land="skipped"), False, None),  # refused
    (_scenario(matrix="[]", verify="skipped", land="skipped"), False, None),  # nothing to verify
])
def test_the_report_job_ends_every_run_with_a_final_status(needs, cancelled, stage):
    import yaml

    from arena import github_verify as gv

    job = yaml.safe_load((ROOT / "records-workflows" / "verify.yml").read_text())["jobs"]["report"]
    assert set(job["needs"]) == set(needs)
    runs = _job_runs(job, needs, cancelled)
    assert runs == (stage is not None), (needs, cancelled)
    if runs:
        step = next(s for s in job["steps"] if "--stage report" in (s.get("run") or ""))
        got = {k: _expression(step["env"][k].removeprefix("${{").removesuffix("}}"), {"needs": needs, "status": {}})
               for k in ("VERIFY", "LAND")}
        assert gv.final_stage(got["VERIFY"], got["LAND"])[0] == stage


def test_a_push_that_fails_says_why_on_the_pull_request():
    _, merge = _land_step("Land the approved files")
    assert "git push origin HEAD:main ||" in merge["run"] and "cannot land:" in merge["run"].split("git push")[1]


def _land_step(name_part: str) -> tuple[int, dict]:
    import yaml

    steps = yaml.safe_load((ROOT / "records-workflows" / "verify.yml").read_text())["jobs"]["land"]["steps"]
    return next((i, st) for i, st in enumerate(steps) if name_part in st.get("name", ""))


def _event(repo: str, ref: str) -> dict:
    return {"github": {"repository": "stubbi/ignition-records",
                       "event": {"pull_request": {"head": {"ref": ref, "repo": {"full_name": repo}}}}}}


@pytest.mark.parametrize("repo,ref,runs", [
    ("stubbi/ignition-records", "submit/s2-simple-to-build/S-d4bb65522d70", True),
    ("alice/ignition-records", "submit/s2-simple-to-build/S-0123456789ab", False),  # a fork: never touched
    ("stubbi/ignition-records", "main", False),
    ("stubbi/ignition-records", "library/arxiv-20261129", False),
])
def test_land_deletes_only_a_submit_branch_of_this_repository(repo, ref, runs):
    close, _ = _land_step("Close the pull request")
    i, step = _land_step("Delete")
    assert i == close + 1, "the branch goes once the pull request is closed"
    assert bool(_expression(step["if"], {**_event(repo, ref), "status": {}})) is runs


def _origin_with(tmp_path, branches: dict[str, str]) -> tuple[Path, dict[str, str]]:
    """A bare origin and a clone of it as the land job has it; branches: name -> "verified" or "moved"."""
    def git(cwd, *a):
        return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                              capture_output=True, text=True).stdout.strip()

    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "origin.git")], check=True)
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(tmp_path / "records")], check=True,
                   capture_output=True)
    rec = tmp_path / "records"
    git(rec, "commit", "-q", "--allow-empty", "-m", "verified")
    shas = {"verified": git(rec, "rev-parse", "HEAD")}
    git(rec, "push", "-q", "origin", "HEAD:refs/heads/main")
    for name, state in branches.items():
        git(rec, "push", "-q", "origin", f"HEAD:refs/heads/{name}")
        if state == "moved":
            git(rec, "commit", "-q", "--allow-empty", "-m", "pushed after the verdict")
            git(rec, "push", "-q", "origin", f"HEAD:refs/heads/{name}")
            git(rec, "reset", "-q", "--hard", shas["verified"])
    return rec, shas


@pytest.mark.parametrize("branch,state,deleted", [
    ("submit/s2-simple-to-build/S-d4bb65522d70", "verified", True),
    ("submit/s2-simple-to-build/S-d4bb65522d70", "moved", False),  # the author pushed again: keep their commit
    ("Submit/s2-simple-to-build/S-d4bb65522d70", "verified", False),  # startsWith ignores case; the script does not
])
def test_the_delete_step_removes_the_branch_only_at_the_verified_commit(tmp_path, branch, state, deleted):
    _, step = _land_step("Delete")
    rec, shas = _origin_with(tmp_path, {branch: state})
    env = {**os.environ, "RECORDS": str(rec), "HEAD_SHA": shas["verified"], "BRANCH": branch}
    p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], env=env,
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    left = subprocess.run(["git", "-C", str(tmp_path / "origin.git"), "branch", "--format=%(refname:short)"],
                          capture_output=True, text=True, check=True).stdout.split()
    assert (branch not in left) is deleted and "main" in left, (left, p.stdout, p.stderr)


def test_long_jobs_leave_runners_for_site_builds_and_short_jobs():
    """The account runs 20 jobs at once. The backfill (re-run and audit share one group), the verifier slots and one
    reproduce run hold at most 18, as rerun.yml says: site builds, CI, and the gate, land and report jobs of pull
    requests always have 2."""
    import yaml

    from arena import github_verify as gv

    names = ("rerun", "audit", "verify", "reproduce")
    wf = {n: yaml.safe_load((ROOT / "records-workflows" / f"{n}.yml").read_text()) for n in names}
    assert wf["rerun"]["concurrency"]["group"] == wf["audit"]["concurrency"]["group"], "one backfill at a time"
    assert wf["reproduce"]["concurrency"]["group"] == "reproduce", "one reproduce run at a time"
    backfill = max(wf[n]["jobs"]["verify"]["strategy"]["max-parallel"] for n in ("rerun", "audit"))
    reproduce = wf["reproduce"]["jobs"]["run"]["strategy"]["max-parallel"]
    verify = wf["verify"]["jobs"]["verify"]
    assert verify["concurrency"]["group"] == "verify-slot-${{ matrix.sub.slot }}" and verify["concurrency"]["queue"] == "max"
    assert backfill + gv.SLOTS + reproduce <= 18, (backfill, gv.SLOTS, reproduce)
    assert f"hold at most 18: this backfill or the audit (one\n# group, {backfill})" in (ROOT / "records-workflows" /
                                                                                       "rerun.yml").read_text()


def test_a_job_says_it_started_only_once_it_has_its_slot_and_keeps_the_token_to_that_step():
    import yaml

    wf = yaml.safe_load((ROOT / "records-workflows" / "verify.yml").read_text())
    assert "started" not in wf["jobs"], "a job that starts before the verifier jobs cannot know they have a slot"
    steps = wf["jobs"]["verify"]["steps"]
    say = next(i for i, st in enumerate(steps) if "--stage started" in (st.get("run") or ""))
    assert all("uses" in st and "checkout" in st["uses"] for st in steps[:say])
    assert [i for i, st in enumerate(steps) if "github.token" in json.dumps(st)] == [say]
