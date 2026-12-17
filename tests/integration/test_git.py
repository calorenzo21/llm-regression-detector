"""The git repository the Suites live in: the commit a Run evaluated, and the series of a Suite's Baselines in the
history of its Baseline file."""

import json
import subprocess

import pytest

from conftest import make_record
from regression_detector.domain.baseline_gate import OutdatedBaseline
from regression_detector.domain.models import Category
from regression_detector.exceptions import GitHistoryError
from regression_detector.repositories.baseline_file import baseline_history, write_baseline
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


# --- The series of Baselines ---------------------------------------------------


@pytest.fixture
def repo(tmp_path):
    """A repository on main whose first commit holds a Suite without a Baseline."""
    _git(tmp_path, "init", "--quiet", "--initial-branch=main")
    (tmp_path / "suites" / "email-triage").mkdir(parents=True)
    (tmp_path / "suites" / "email-triage" / "suite.yaml").write_text("name: email-triage\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "--quiet", "-m", "Add the Suite")
    return tmp_path


def _baseline_file(repo):
    return repo / "suites" / "email-triage" / "baseline.json"


def _promote(repo, correct: int) -> str:
    """Commit a Baseline of four cases, the first `correct` of them right, and return its commit."""
    outcomes = {
        f"case-{number}": (Category.BILLING, Category.BILLING if number < correct else Category.GENERAL) for number in range(4)
    }
    write_baseline(make_record(outcomes), _baseline_file(repo))
    _git(repo, "add", ".")
    _git(repo, "commit", "--quiet", "-m", f"Promote a Run with {correct} of 4 cases right")
    return _git(repo, "rev-parse", "HEAD")


def _series(repo):
    """Each Baseline in the history, newest first: its commit, and its accuracy or what holds it instead."""
    return [
        (revision.commit, getattr(revision.baseline, "accuracy", revision.baseline))
        for revision in baseline_history(_baseline_file(repo))
    ]


def test_the_series_is_each_commit_that_changed_the_baseline_file_newest_first(repo):
    first = _promote(repo, correct=4)
    (repo / "README.md").write_text("A commit that leaves the Baseline alone\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "--quiet", "-m", "Document the Suite")
    second = _promote(repo, correct=3)
    third = _promote(repo, correct=2)

    assert _series(repo) == [(third, 0.5), (second, 0.75), (first, 1.0)]


def test_a_merged_branch_adds_only_the_baseline_it_merged(repo):
    first = _promote(repo, correct=4)
    _git(repo, "switch", "--quiet", "-c", "change")
    _promote(repo, correct=2)
    _promote(repo, correct=3)
    _git(repo, "switch", "--quiet", "main")
    _git(repo, "merge", "--quiet", "--no-ff", "change", "-m", "Merge the change")

    # main only ever had the branch's last Baseline, which arrived with the merge
    assert _series(repo) == [(_git(repo, "rev-parse", "HEAD"), 0.75), (first, 1.0)]


def test_a_baseline_not_yet_committed_is_not_in_the_series(repo):
    first = _promote(repo, correct=4)
    write_baseline(make_record({"case-0": (Category.BILLING, Category.GENERAL)}), _baseline_file(repo))

    assert _series(repo) == [(first, 1.0)]


def test_a_suite_whose_baseline_was_never_committed_has_an_empty_series(repo):
    assert _series(repo) == []


def test_a_commit_that_deleted_the_baseline_file_holds_no_baseline(repo):
    first = _promote(repo, correct=4)
    _git(repo, "rm", "--quiet", str(_baseline_file(repo)))
    _git(repo, "commit", "--quiet", "-m", "Drop the Baseline")

    assert _series(repo) == [(_git(repo, "rev-parse", "HEAD"), None), (first, 1.0)]


def test_a_baseline_of_an_older_schema_is_outdated(repo):
    _promote(repo, correct=4)
    document = json.loads(_baseline_file(repo).read_text())
    _baseline_file(repo).write_text(json.dumps({**document, "schema_version": 1}))
    _git(repo, "commit", "--quiet", "--all", "-m", "Write the Baseline in the first schema")

    [(_, newest), _] = _series(repo)

    assert newest == OutdatedBaseline(schema_version=1)


def test_a_shallow_clone_is_refused_because_its_history_is_cut_short(repo, tmp_path_factory):
    for correct in (4, 3, 2):
        _promote(repo, correct)
    clone = tmp_path_factory.mktemp("clone")
    _git(clone, "clone", "--quiet", "--depth", "1", f"file://{repo}", ".")

    with pytest.raises(GitHistoryError, match="shallow clone") as raised:
        _series(clone)

    assert "fetch-depth: 0" in str(raised.value)


def test_outside_a_git_repository_there_is_no_history_to_read(tmp_path):
    (tmp_path / "suites" / "email-triage").mkdir(parents=True)

    with pytest.raises(GitHistoryError, match="not in a git repository"):
        _series(tmp_path)


def test_a_repository_without_commits_has_an_empty_series(tmp_path):
    _git(tmp_path, "init", "--quiet")
    (tmp_path / "suites" / "email-triage").mkdir(parents=True)

    assert _series(tmp_path) == []
