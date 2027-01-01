"""Run mypy in a process of its own."""

import subprocess
import sys
from collections.abc import Sequence


def run_mypy(arguments: Sequence[str]) -> tuple[str, str, int]:
    """Return the standard output, standard error and exit code of one mypy run."""
    # ``mypy.api.run`` builds inside the calling process, and a test worker that
    # makes several builds keeps gigabytes until it ends.
    completed = subprocess.run(
        [sys.executable, "-m", "mypy", *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.stdout, completed.stderr, completed.returncode
