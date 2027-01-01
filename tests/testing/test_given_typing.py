"""mypy and pyright give ``given()`` the result class of its first argument."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.no_test_domain

CALLS = Path(__file__).parent / "typed_given" / "calls.py"
MYPY_CONFIG = (
    Path(__file__).resolve().parents[1] / "ext" / "class_form_mypy_no_plugin_config.ini"
)


def _expected() -> dict[int, str]:
    lines = enumerate(CALLS.read_text().splitlines(), start=1)
    return {n: line.split("# expect: ")[1] for n, line in lines if "# expect: " in line}


def test_mypy_reveals_the_result_class():
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "mypy",
            f"--config-file={MYPY_CONFIG}",
            "--no-pretty",
            str(CALLS),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    revealed = re.findall(
        r':(\d+): note: Revealed type is "protean\.testing\.(\w+)"', result.stdout
    )

    assert len(_expected()) == 5
    assert {int(line): name for line, name in revealed} == _expected()
    assert result.returncode == 0, result.stdout


@pytest.mark.skipif(shutil.which("pyright") is None, reason="pyright is not installed")
def test_pyright_reveals_the_result_class():
    result = subprocess.run(
        ["pyright", "--outputjson", "--pythonpath", sys.executable, str(CALLS)],
        capture_output=True,
        text=True,
        check=False,
    )
    report = json.loads(result.stdout[result.stdout.index("{") :])
    revealed = {
        item["range"]["start"]["line"] + 1: item["message"].split('"')[-2]
        for item in report["generalDiagnostics"]
        if item["severity"] == "information"
    }

    assert revealed == _expected()
    assert report["summary"]["errorCount"] == 0
