"""mypy and pyright check the class keywords of a ``Repository`` statement.

The fixture has one correct repository, two bad ones and nine bad Pydantic
kinds. Each checker reports an error on each bad repository line and none on
the correct repository or the Pydantic kinds. The checkers run without the Protean mypy plugin.

A second fixture holds ``timestamp()`` declarations. Each checker reports the
call with no ``on`` and the call with an unknown ``on``, and accepts a
constructor call that passes no time-role field.

A third fixture holds ``auto()`` declarations. Each checker reports the calls that
pass ``increment``.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.ext.test_typed_dispatch import _parse_pyright_report
from tests.support.mypy_process import run_mypy

FIXTURE = Path(__file__).parent / "fixtures" / "repository_keywords.py"
TIMESTAMP_FIXTURE = Path(__file__).parent / "fixtures" / "timestamp_keywords.py"
AUTO_FIXTURE = Path(__file__).parent / "fixtures" / "auto_keywords.py"
MYPY_CONFIG = (
    Path(__file__).parent.parent / "ext" / "typed_dispatch_mypy_no_plugin_config.ini"
)


def _marked_lines(mark: str, fixture: Path = FIXTURE) -> dict[int, str]:
    lines = fixture.read_text().splitlines()
    return {number: line for number, line in enumerate(lines, start=1) if mark in line}


def _bad_lines() -> dict[int, str]:
    return _marked_lines("# bad:")


def test_the_fixture_marks_two_bad_lines_and_nine_unchecked_lines():
    assert len(_bad_lines()) == 2
    assert len(_marked_lines("# unchecked:")) == 9


def _mypy_error_lines(fixture: Path) -> tuple[set[int], str]:
    stdout, _, _ = run_mypy(
        [
            "--config-file",
            str(MYPY_CONFIG),
            "--no-incremental",
            "--show-error-codes",
            "--no-error-summary",
            str(fixture),
        ]
    )
    pattern = rf"{re.escape(fixture.name)}:(\d+): error:"
    return {int(match.group(1)) for match in re.finditer(pattern, stdout)}, stdout


def _pyright_error_lines(fixture: Path) -> tuple[set[int], object]:
    pyright = shutil.which("pyright")
    if pyright is None:
        pytest.skip("pyright executable not found on PATH")
    proc = subprocess.run(
        [pyright, "--outputjson", str(fixture)],
        capture_output=True,
        text=True,
        check=False,
    )
    report = _parse_pyright_report(proc.stdout)
    assert report is not None, proc.stdout + proc.stderr
    lines = {
        diag["range"]["start"]["line"] + 1
        for diag in report["generalDiagnostics"]
        if diag["severity"] == "error"
    }
    return lines, report["generalDiagnostics"]


class TestTimestampDeclarations:
    def test_the_fixture_marks_two_bad_lines(self):
        assert len(_marked_lines("# bad:", TIMESTAMP_FIXTURE)) == 2

    def test_mypy_reports_each_bad_call_and_accepts_the_constructor(self):
        error_lines, stdout = _mypy_error_lines(TIMESTAMP_FIXTURE)

        assert error_lines == set(_marked_lines("# bad:", TIMESTAMP_FIXTURE)), stdout

    def test_pyright_reports_each_bad_call_and_accepts_the_constructor(self):
        error_lines, diagnostics = _pyright_error_lines(TIMESTAMP_FIXTURE)

        assert error_lines == set(_marked_lines("# bad:", TIMESTAMP_FIXTURE)), (
            diagnostics
        )


class TestAutoDeclarations:
    def test_the_fixture_marks_two_bad_lines(self):
        assert len(_marked_lines("# bad:", AUTO_FIXTURE)) == 2

    def test_mypy_reports_each_call_with_increment(self):
        error_lines, stdout = _mypy_error_lines(AUTO_FIXTURE)

        assert error_lines == set(_marked_lines("# bad:", AUTO_FIXTURE)), stdout

    def test_pyright_reports_each_call_with_increment(self):
        error_lines, diagnostics = _pyright_error_lines(AUTO_FIXTURE)

        assert error_lines == set(_marked_lines("# bad:", AUTO_FIXTURE)), diagnostics


def test_mypy_reports_each_bad_keyword():
    error_lines, stdout = _mypy_error_lines(FIXTURE)

    assert error_lines == set(_bad_lines()), stdout


def test_pyright_reports_each_bad_keyword():
    error_lines, diagnostics = _pyright_error_lines(FIXTURE)

    assert error_lines == set(_bad_lines()), diagnostics
