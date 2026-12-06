"""mypy and pyright check the class keywords of a ``Repository`` statement.

The fixture has one correct repository, two bad ones and nine bad Pydantic
kinds. Each checker reports an error on each bad repository line and none on
the correct repository or the Pydantic kinds. The checkers run without the Protean mypy plugin.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from mypy import api as mypy_api

from tests.ext.test_typed_dispatch import _parse_pyright_report

FIXTURE = Path(__file__).parent / "fixtures" / "repository_keywords.py"
MYPY_CONFIG = (
    Path(__file__).parent.parent / "ext" / "typed_dispatch_mypy_no_plugin_config.ini"
)


def _marked_lines(mark: str) -> dict[int, str]:
    lines = FIXTURE.read_text().splitlines()
    return {number: line for number, line in enumerate(lines, start=1) if mark in line}


def _bad_lines() -> dict[int, str]:
    return _marked_lines("# bad:")


def test_the_fixture_marks_two_bad_lines_and_nine_unchecked_lines():
    assert len(_bad_lines()) == 2
    assert len(_marked_lines("# unchecked:")) == 9


def test_mypy_reports_each_bad_keyword():
    stdout, _, _ = mypy_api.run(
        [
            "--config-file",
            str(MYPY_CONFIG),
            "--no-incremental",
            "--show-error-codes",
            "--no-error-summary",
            str(FIXTURE),
        ]
    )
    error_lines = {
        int(match.group(1))
        for match in re.finditer(r"repository_keywords\.py:(\d+): error:", stdout)
    }

    assert error_lines == set(_bad_lines()), stdout


def test_pyright_reports_each_bad_keyword():
    pyright = shutil.which("pyright")
    if pyright is None:
        pytest.skip("pyright executable not found on PATH")
    proc = subprocess.run(
        [pyright, "--outputjson", str(FIXTURE)],
        capture_output=True,
        text=True,
        check=False,
    )
    report = _parse_pyright_report(proc.stdout)
    assert report is not None, proc.stdout + proc.stderr

    error_lines = {
        diag["range"]["start"]["line"] + 1
        for diag in report["generalDiagnostics"]
        if diag["severity"] == "error"
    }

    assert error_lines == set(_bad_lines()), report["generalDiagnostics"]
