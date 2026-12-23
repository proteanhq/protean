import os
import subprocess
import sys
from pathlib import Path


def test_a_nested_run_uses_its_own_option():
    env = {k: v for k, v in os.environ.items() if k != "PROTEAN_ENV"}
    inner = Path(__file__).parent / "nested" / "inner.py"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:randomly",
            str(inner),
            "--protean-env=memory",
        ],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
