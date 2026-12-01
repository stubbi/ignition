"""Exercise the monthly workflow's publication tail against real Git repositories."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / "records-workflows/monthly-report.yml"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture()
def publication(tmp_path, monkeypatch):
    # Keep local/global hook and signing preferences out of these disposable repos.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    repo = tmp_path / "records"
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    git(repo, "config", "user.name", "Workflow test")
    git(repo, "config", "user.email", "workflow@example.invalid")
    (repo / "reports").mkdir()
    report = repo / "reports/report.md"
    report.write_text("Existing report\n")
    git(repo, "add", "reports")
    git(repo, "commit", "-m", "Initial report")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "origin", "main")
    git(repo, "checkout", "-b", "report/2026-11")
    marker = tmp_path / "gh-calls"
    binaries = tmp_path / "bin"
    binaries.mkdir()
    gh = binaries / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s\n" "$*" >> "$GH_CALLS"\n')
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(binaries) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("GH_CALLS", str(marker))
    workflow = yaml.safe_load(WORKFLOW.read_text())
    script = workflow["jobs"]["draft"]["steps"][-1]["run"]
    tail = script[script.index("git add reports"):]

    def run():
        return subprocess.run(["bash", "-e", "-o", "pipefail", "-c",
                               'month=2026-11; branch="report/$month"\n' + tail],
                              cwd=repo, capture_output=True, text=True)

    return repo, remote, report, marker, run


def test_unchanged_report_succeeds_without_push_or_pr(publication):
    repo, remote, _, marker, run = publication
    before = git(repo, "rev-parse", "HEAD")
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert git(repo, "rev-parse", "HEAD") == before
    assert not git(remote, "for-each-ref", "refs/heads/report/")
    assert not marker.exists()


def test_changed_report_is_committed_pushed_and_proposed(publication):
    repo, remote, report, marker, run = publication
    report.write_text("Updated report\n")
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert git(remote, "rev-parse", "refs/heads/report/2026-11") == git(repo, "rev-parse", "HEAD")
    assert git(remote, "show", "refs/heads/report/2026-11:reports/report.md") == "Updated report"
    assert "pr create --title State of fusion, 2026-11 (draft)" in marker.read_text()


def test_commit_failure_is_not_treated_as_unchanged(publication):
    repo, remote, report, marker, run = publication
    report.write_text("Updated report\n")
    hook = repo / ".git/hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 23\n")
    hook.chmod(0o755)
    result = run()
    assert result.returncode != 0
    assert not git(remote, "for-each-ref", "refs/heads/report/")
    assert not marker.exists()


def test_push_failure_does_not_open_a_pr(publication):
    _, remote, report, marker, run = publication
    report.write_text("Updated report\n")
    hook = remote / "hooks/pre-receive"
    hook.write_text("#!/bin/sh\nexit 23\n")
    hook.chmod(0o755)
    result = run()
    assert result.returncode != 0
    assert not git(remote, "for-each-ref", "refs/heads/report/")
    assert not marker.exists()


def test_existing_remote_draft_exits_before_generation(publication, monkeypatch):
    repo, remote, _, marker, _ = publication
    git(repo, "push", "origin", "report/2026-11")
    before = git(repo, "rev-parse", "HEAD")
    date = Path(os.environ["PATH"].split(os.pathsep)[0]) / "date"
    date.write_text("#!/bin/sh\necho 2026-11\n")
    date.chmod(0o755)
    monkeypatch.setenv("RECORDS", str(repo))
    # Any attempt to generate instead of taking the existing-branch exit must fail.
    monkeypatch.setenv("CODE", str(repo / "missing-code"))
    script = yaml.safe_load(WORKFLOW.read_text())["jobs"]["draft"]["steps"][-1]["run"]
    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "draft for 2026-11 exists" in result.stdout
    assert git(repo, "rev-parse", "HEAD") == before
    assert git(remote, "rev-parse", "refs/heads/report/2026-11") == before
    assert not marker.exists()
