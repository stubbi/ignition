"""The workflows run only the pinned code: from a checkout beside the records working tree, under python -I."""

import json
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


def test_every_action_is_pinned_to_a_commit():
    for wf in ALL_WORKFLOWS:
        for _, job, steps in _steps(wf):
            for st in steps:
                if "uses" in st:
                    assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", st["uses"]), (wf.name, job, st["uses"])


def _on(doc):
    return doc.get("on", doc.get(True))


def test_notes_are_computed_on_main_without_a_key_and_the_model_is_opt_in():
    notes = ROOT / "records-workflows" / "record-notes.yml"
    for wf in ALL_WORKFLOWS + sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        assert wf == notes or "ANTHROPIC_API_KEY" not in wf.read_text(), wf.name
    doc = yaml.safe_load(notes.read_text())
    on = _on(doc)
    assert set(on) == {"workflow_run", "schedule", "workflow_dispatch"}, "no push, no pull request"
    assert on["workflow_run"]["workflows"] == ["Verify submissions", "Import from Hugging Face",
                                              "Re-run imported history"], "a re-run changes facts too"
    assert set(on["workflow_dispatch"]["inputs"]) == {"id"}, "every run does every record that needs a note"
    assert doc["permissions"] == {}
    jobs = doc["jobs"]
    assert set(jobs) == {"computed", "model"}
    for name, job in jobs.items():
        assert "github.ref == 'refs/heads/main'" in job["if"], name
        assert job["permissions"] == {"contents": "write"} and job["concurrency"]["group"] == "records-main"
        for st in job["steps"]:
            run = st.get("run") or ""
            assert "secrets." not in run and "$ANTHROPIC_API_KEY" not in run and "${ANTHROPIC_API_KEY" not in run, st
            assert "${{ inputs." not in run, "inputs reach the shell as variables, never as code"
            assert "cache" not in (st.get("with") or {}), "no cache shared with pull request jobs"
            if str(st.get("uses", "")).startswith("actions/checkout@") and (st.get("with") or {}).get("path") == "records":
                assert st["with"].get("ref") == "main", "the records, and with them the pin, come from main"
        push = next(st for st in job["steps"] if "push origin HEAD:main" in (st.get("run") or ""))
        assert "env" not in push and push["if"].startswith("always()") and "pull --rebase" in push["run"]
    computed, model = jobs["computed"], jobs["model"]
    assert "vars.NOTES_MODEL_CHOOSES != 'true'" in computed["if"] and "vars.NOTES_MODEL_CHOOSES == 'true'" in model["if"]
    assert "environment" not in computed and "secrets" not in json.dumps(computed).replace("secrets.SITE_DISPATCH_TOKEN", "")
    assert model["environment"] == "record-notes"
    assert model["env"] == {"HAS_KEY": "${{ secrets.ANTHROPIC_API_KEY != '' }}"}, "only whether a key exists"
    readers = [st for st in model["steps"] if "ANTHROPIC_API_KEY" in json.dumps(st.get("env") or {})]
    assert len(readers) == 1 and readers[0]["env"]["ANTHROPIC_API_KEY"] == "${{ secrets.ANTHROPIC_API_KEY }}"


def test_no_job_near_pull_requests_can_start_or_cancel_workflows():
    for wf in ALL_WORKFLOWS:
        doc = yaml.safe_load(wf.read_text())
        for name, job in doc["jobs"].items():
            assert "actions" not in (job.get("permissions") or {}) or job["permissions"]["actions"] != "write", \
                (wf.name, name)
        assert "gh workflow run" not in wf.read_text(), wf.name


def _push_script(job: str) -> str:
    doc = yaml.safe_load((ROOT / "records-workflows" / "record-notes.yml").read_text())
    return next(st["run"] for st in doc["jobs"][job]["steps"] if "push origin HEAD:main" in (st.get("run") or ""))


def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.x", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


def _run_push(script: str, records: Path, tmp_path: Path):
    shim = tmp_path / "bin"
    shim.mkdir(exist_ok=True)
    (shim / "sleep").write_text("#!/bin/sh\nexit 0\n")
    (shim / "sleep").chmod(0o755)
    out = tmp_path / "output"
    out.write_text("")
    env = {"PATH": f"{shim}:/usr/bin:/bin", "RECORDS": str(records), "GITHUB_OUTPUT": str(out), "HOME": str(tmp_path)}
    p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], env=env,
                       capture_output=True, text=True, timeout=60)
    return p, out.read_text()


@pytest.mark.parametrize("job", ["computed", "model"])
def test_the_push_step_fails_when_the_notes_did_not_reach_main(tmp_path, job):
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    _git(tmp_path, "clone", "-q", str(remote), "records")
    records = tmp_path / "records"
    (records / "a").write_text("a")
    _git(records, "add", "a")
    _git(records, "commit", "-q", "-m", "a")
    _git(records, "push", "-q", "origin", "HEAD:main")
    script = _push_script(job)
    p, out = _run_push(script, records, tmp_path)
    assert p.returncode == 0 and "pushed=true" not in out, "nothing to push is not a failure"
    (records / "notes").write_text("n")
    _git(records, "add", "notes")
    _git(records, "commit", "-q", "-m", "Notes: 1 written")
    hook = remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho refused >&2\nexit 1\n")
    hook.chmod(0o755)
    p, out = _run_push(script, records, tmp_path)
    assert p.returncode == 1 and "pushed=true" not in out, p.stdout + p.stderr
    assert "not pushed" in p.stdout + p.stderr
    hook.unlink()
    p, out = _run_push(script, records, tmp_path)
    assert p.returncode == 0 and "pushed=true" in out, p.stdout + p.stderr
    assert _git(remote, "log", "-1", "--format=%s", "main").strip() == "Notes: 1 written"
