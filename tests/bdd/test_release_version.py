"""scripts/next_version.sh decides the version CI tags on each merge to main."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "next_version.sh"


def _repo(tmp_path, version, tags, on_head=False):
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "next_version.sh")
    (tmp_path / "VERSION").write_text(version + "\n")
    run = lambda *cmd: subprocess.run(cmd, cwd=tmp_path, check=True, capture_output=True, text=True)
    run("git", "init", "-q")
    commit = ("git", "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m")
    run(*commit, "released")
    for tag in tags:
        run("git", "tag", tag)
    if not on_head:
        run(*commit, "unreleased")       # the commit being released has no tag yet
    return subprocess.run(["bash", "scripts/next_version.sh"], cwd=tmp_path, capture_output=True, text=True)


@pytest.mark.parametrize("version,tags,expected", [
    ("2.0.39", ["v2.0.38", "v2.0.39"], "2.0.40"),        # normal release: patch + 1
    ("2.0.39", ["v2.0.9", "v2.0.10", "v2.0.41"], "2.0.42"),  # VERSION lags behind; numeric, not text, order
    ("2.1.0", ["v2.0.41"], "2.1.0"),                      # VERSION raised in a PR starts a new line
    ("2.1.0", ["v2.0.41", "v2.1.0"], "2.1.1"),            # ...and is bumped from then on
    ("3.0.0", [], "3.0.0"),                               # first release ever
    ("2.0.39", ["v2.0.39", "nightly", "v2"], "2.0.40"),   # non-release tags are ignored
])
def test_next_version(tmp_path, version, tags, expected):
    result = _repo(tmp_path, version, tags)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected


def test_malformed_version_file_fails(tmp_path):
    result = _repo(tmp_path, "two", [])
    assert result.returncode != 0 and "MAJOR.MINOR.PATCH" in result.stderr


def test_rerun_on_an_already_released_commit_reuses_its_version(tmp_path):
    """Re-running the workflow must not give one commit two versions."""
    assert _repo(tmp_path, "2.0.39", ["v2.0.39", "v2.0.40"], on_head=True).stdout.strip() == "2.0.40"
