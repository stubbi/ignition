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


# --- the verifier pin: read from the records checkout, validated, and checked against what was checked out ---------

SHA_A, SHA_B = "a" * 40, "0123456789abcdef0123456789abcdef01234567"


RECORDS_WF = ROOT / "records-workflows"


def _pin_step(wf: Path) -> dict:
    pins = [s for _doc, _job, steps in _steps(wf) for s in steps if s.get("id") == "pin"]
    assert len(pins) == 1, wf.name
    return pins[0]


def _run_step(step: dict, workspace: Path, env: dict) -> tuple[subprocess.CompletedProcess, dict]:
    """Run a step's script as GitHub does for `run:` on Linux (bash -e), from the workspace root, and read its outputs."""
    out = workspace / "github_output"
    out.write_text("")
    summary = workspace / "summary.md"
    e = {"PATH": __import__("os").environ["PATH"], "HOME": str(workspace), "GITHUB_OUTPUT": str(out),
         "GITHUB_STEP_SUMMARY": str(summary), "RECORDS": str(workspace / "records"), "CODE": str(workspace / "ignition"),
         **env}
    p = subprocess.run(["bash", "--noprofile", "--norc", "-e", "-c", step["run"]], cwd=workspace, env=e,
                       capture_output=True, text=True)
    outputs = dict(line.split("=", 1) for line in out.read_text().splitlines() if "=" in line)
    return p, outputs


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def _records(workspace: Path, lock: str | None) -> Path:
    """The layout every workflow uses: the records in records/, nothing but that at the workspace root."""
    rec = workspace / "records"
    rec.mkdir(parents=True)
    if lock is not None:
        (rec / "verifier.lock.json").write_text(lock)
    return rec


def test_every_workflow_reads_the_pin_from_the_records_checkout(tmp_path):
    """The audit read verifier.lock.json from the workspace root, where it is not, wrote an empty ref and went on:
    twelve jobs then ran the default branch while the lock named another commit (issue #1)."""
    for i, wf in enumerate(sorted(RECORDS_WF.glob("*.yml"))):
        ws = tmp_path / f"ok{i}"
        _records(ws, '{"code": "https://github.com/stubbi/ignition", "ref": "%s", "note": "x"}' % SHA_B)
        p, outputs = _run_step(_pin_step(wf), ws, {"BEFORE": "0" * 40})
        assert p.returncode == 0 and outputs.get("ref") == SHA_B, (wf.name, p.stderr)
        assert not (ws / "verifier.lock.json").exists(), "the lock is in records/, never at the workspace root"


def test_a_missing_or_broken_pin_stops_the_job_before_any_checkout(tmp_path):
    bad = {"missing": None, "not json": "{ref: nope", "no ref": '{"code": "x"}', "null": '{"ref": null}',
           "number": '{"ref": 742}', "a branch": '{"ref": "main"}', "short": '{"ref": "742b05e"}',
           "upper case": '{"ref": "%s"}' % SHA_B.upper(), "padded": '{"ref": " %s"}' % SHA_B,
           "injection": '{"ref": "%s\\nref=%s"}' % (SHA_A, SHA_B), "empty": '{"ref": ""}', "list": '{"ref": ["%s"]}' % SHA_B}
    for i, wf in enumerate(sorted(RECORDS_WF.glob("*.yml"))):
        for j, (case, lock) in enumerate(bad.items()):
            ws = tmp_path / f"bad{i}_{j}"
            _records(ws, lock)
            p, outputs = _run_step(_pin_step(wf), ws, {"BEFORE": "0" * 40})
            assert p.returncode != 0, (wf.name, case, "the step must fail")
            assert "ref" not in outputs, (wf.name, case, "and must not hand a ref to the checkout")


def test_the_audit_finds_the_pin_before_the_push_or_runs_in_full(tmp_path):
    step = _pin_step(RECORDS_WF / "audit.yml")
    rec = _records(tmp_path, '{"ref": "%s"}' % SHA_A)
    _git(rec, "init", "-q")
    _git(rec, "add", "-A"), _git(rec, "commit", "-q", "-m", "pin a")
    before = _git(rec, "rev-parse", "HEAD")
    (rec / "verifier.lock.json").write_text('{"ref": "%s"}' % SHA_B)
    _git(rec, "commit", "-q", "-am", "pin b")
    p, outputs = _run_step(step, tmp_path, {"BEFORE": before})
    assert p.returncode == 0 and outputs == {"ref": SHA_B, "old": SHA_A}, p.stderr
    for no_earlier_pin in ("0" * 40, "f" * 40, ""):  # a first push, an unknown commit, no event
        p, outputs = _run_step(step, tmp_path, {"BEFORE": no_earlier_pin})
        assert p.returncode == 0 and outputs == {"ref": SHA_B, "old": ""}, (no_earlier_pin, p.stderr)
    (rec / "verifier.lock.json").write_text('{"ref": "main"}')
    _git(rec, "commit", "-q", "-am", "an earlier pin that names no commit")
    broken = _git(rec, "rev-parse", "HEAD")
    (rec / "verifier.lock.json").write_text('{"ref": "%s"}' % SHA_B)
    p, outputs = _run_step(step, tmp_path, {"BEFORE": broken})
    assert p.returncode == 0 and outputs == {"ref": SHA_B, "old": ""}, "an unreadable earlier pin means a full audit"


def test_every_checkout_of_the_code_is_checked_against_the_pin(tmp_path):
    """Whatever a pin step did, no job goes on with code that is not the commit the lock names."""
    code = tmp_path / "ignition"
    code.mkdir()
    (code / "f").write_text("x")
    _git(code, "init", "-q"), _git(code, "add", "-A"), _git(code, "commit", "-q", "-m", "c")
    head = _git(code, "rev-parse", "HEAD")
    seen = 0
    for wf in sorted(RECORDS_WF.glob("*.yml")):
        doc = yaml.safe_load(wf.read_text())
        for job, spec in doc["jobs"].items():
            steps = spec["steps"]
            for k, s in enumerate(steps):
                w = s.get("with") or {}
                if not str(s.get("uses", "")).startswith("actions/checkout@") or w.get("path") not in ("ignition", "before"):
                    continue
                nxt = steps[k + 1]
                assert nxt.get("env", {}).get("WANT") == w["ref"], (wf.name, job, "the check names the ref it checked out")
                assert nxt.get("if") == s.get("if"), (wf.name, job, "and runs exactly when the checkout does")
                where = "$CODE" if w["path"] == "ignition" else "before"
                assert f'git -C "{where}" rev-parse HEAD' in nxt["run"], (wf.name, job)
                seen += 1
                if w["path"] == "ignition":
                    ok, _ = _run_step(nxt, tmp_path, {"WANT": head})
                    assert ok.returncode == 0, (wf.name, job, ok.stderr)
                    for wrong in ("", SHA_B, head[:7], "main"):
                        p, _ = _run_step(nxt, tmp_path, {"WANT": wrong})
                        assert p.returncode != 0 and "::error::" in p.stdout, (wf.name, job, wrong)
    assert seen == 17, "sixteen checkouts of the pinned code and the audit's one of the earlier pin"


def test_a_receipt_names_the_commit_that_ran_and_never_another(monkeypatch):
    from arena import rerun

    here = rerun.code_commit()
    assert here == _git(ROOT, "rev-parse", "HEAD"), "the tests run from a checkout of the repository"
    monkeypatch.delenv("IGN_VERIFIER_REF", raising=False)
    assert rerun._verifier_info()["commit"] == here and rerun._verifier_info()["ref"] is None
    monkeypatch.setenv("IGN_VERIFIER_REF", here)
    assert rerun._verifier_info()["ref"] == here == rerun._verifier_info()["commit"]
    for wrong in ("", SHA_B):  # the empty ref the audit used to write, and a commit that is not the one running
        monkeypatch.setenv("IGN_VERIFIER_REF", wrong)
        try:
            rerun._verifier_info()
        except SystemExit as e:
            assert here in str(e)
        else:
            raise AssertionError("a receipt was about to name a verifier that did not run")
