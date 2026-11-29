"""The workflows run only the pinned code: from a checkout beside the records working tree, under python -I."""

import re
import subprocess
import sys
from pathlib import Path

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
