"""The ways to start the CLI from a shell: the console script the Docker image and CI call, and `python -m`.

Typer's runner can't reach an entry point, so these tests start a real
process, with no fake transport under it. They only ask for `--help`,
which makes no request.
"""

import subprocess
import sys
from pathlib import Path

import pytest

CONSOLE_SCRIPT = Path(sys.executable).parent / "regression-detector"


@pytest.mark.parametrize(
    "command",
    [[str(CONSOLE_SCRIPT)], [sys.executable, "-m", "regression_detector"], [sys.executable, "-m", "regression_detector.cli"]],
    ids=["console script", "python -m regression_detector", "python -m regression_detector.cli"],
)
def test_each_entry_point_starts_the_cli(command):
    result = subprocess.run([*command, "--help"], capture_output=True, text=True, check=False, timeout=60)

    assert result.returncode == 0, result.stderr
    assert "compare-baseline" in result.stdout
