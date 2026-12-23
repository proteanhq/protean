import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("dropped", [None, "PROTEAN_ENV"])
def test_a_nested_run_uses_its_own_option(dropped):
    env = {k: v for k, v in os.environ.items() if k not in (dropped, "PYTEST_ADDOPTS")}
    inner = Path(__file__).parent / "nested" / "inner.py"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:randomly",
            "-p",
            "protean",
            str(inner),
            "--protean-env=memory",
        ],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
