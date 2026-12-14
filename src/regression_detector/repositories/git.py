"""The git repository the Suites live in: which commit a Run evaluated."""

import subprocess
from pathlib import Path

GIT_TIMEOUT_SECONDS = 10


def source_commit(directory: Path) -> str | None:
    """The commit checked out in the git repository holding `directory`.

    None outside a repository, in one without commits, or where git isn't
    installed: a Run outside version control still runs, without a commit.
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", "HEAD"],  # noqa: S607 (git from the PATH, as a developer runs it)
            cwd=directory,
            capture_output=True,
            text=True,
            check=False,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None
