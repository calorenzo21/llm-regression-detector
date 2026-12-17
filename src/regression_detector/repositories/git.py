"""The git repository the Suites live in: which commit a Run evaluated, and the history of a Suite's file."""

import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..exceptions import GitHistoryError

GIT_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class FileRevision:
    """A commit that changed a file, when it was committed, and the file's content there."""

    commit: str
    committed_at: datetime
    # None where the commit deleted the file
    content: str | None


def source_commit(directory: Path) -> str | None:
    """The commit checked out in the git repository holding `directory`.

    None outside a repository, in one without commits, or where git isn't
    installed: a Run outside version control still runs, without a commit.
    """
    try:
        result = _git(directory, "rev-parse", "--verify", "--quiet", "HEAD")
    except GitHistoryError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def file_history(path: Path) -> Iterator[FileRevision]:
    """Each commit that changed the file at `path`, newest first, with the file's content there.

    It follows HEAD's first parents: on main, a merged pull request is one
    commit, holding the file as the merge left it, and the versions the
    branch had before are left out. A change not yet committed is not in it.
    Each version is read as the iteration reaches it.

    Raises GitHistoryError outside a git repository, in a shallow clone,
    whose history is cut short, or when git can't run.
    """
    directory, name = path.parent, path.name
    shallow = _git(directory, "rev-parse", "--is-shallow-repository")
    if shallow.returncode != 0:
        raise GitHistoryError(
            f"{directory} is not in a git repository, so {path} has no history to read ({shallow.stderr.strip()})."
        )
    if shallow.stdout.strip() == "true":
        raise GitHistoryError(
            f"{directory} is in a shallow clone, so the history of {path} is cut short. Fetch the whole history: "
            "fetch-depth: 0 in actions/checkout, or git fetch --unshallow."
        )
    if _git(directory, "rev-parse", "--verify", "--quiet", "HEAD").returncode != 0:
        # A repository without commits
        return
    log = _git(directory, "log", "--first-parent", "--format=%H %cI", "--", name)
    if log.returncode != 0:
        raise GitHistoryError(f"Could not read the history of {path}: {log.stderr.strip()}")
    for line in log.stdout.splitlines():
        commit, _, committed_at = line.partition(" ")
        shown = _git(directory, "show", f"{commit}:./{name}")
        yield FileRevision(
            commit=commit,
            committed_at=datetime.fromisoformat(committed_at),
            content=shown.stdout if shown.returncode == 0 else None,
        )


def _git(directory: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git in `directory`. Raises GitHistoryError when it can't run: it isn't installed, or it took too long."""
    try:
        return subprocess.run(  # noqa: S603 (the arguments are this module's own, never a user's)
            ["git", *args],  # noqa: S607 (git from the PATH, as a developer runs it)
            cwd=directory,
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise GitHistoryError(f"Could not run git in {directory}: {error}") from error
