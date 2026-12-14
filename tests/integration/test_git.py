"""The commit a Run evaluated, read from the git repository its Suite lives in."""

import subprocess

from regression_detector.repositories.git import source_commit


def _git(directory, *args):
    # A throwaway repository: no signing, no hooks, and an author of its own
    config = [
        *("-c", "user.name=Test", "-c", "user.email=test@example.com"),
        *("-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"),
    ]
    return subprocess.run(["git", *config, *args], cwd=directory, check=True, capture_output=True, text=True).stdout.strip()


def test_the_source_commit_is_the_commit_checked_out(tmp_path):
    _git(tmp_path, "init", "--quiet")
    _git(tmp_path, "commit", "--allow-empty", "--quiet", "-m", "First")
    suite = tmp_path / "suites" / "email-triage"
    suite.mkdir(parents=True)

    assert source_commit(suite) == _git(tmp_path, "rev-parse", "HEAD")


def test_outside_a_git_repository_there_is_no_source_commit(tmp_path):
    assert source_commit(tmp_path) is None


def test_a_repository_without_commits_has_no_source_commit(tmp_path):
    _git(tmp_path, "init", "--quiet")

    assert source_commit(tmp_path) is None
