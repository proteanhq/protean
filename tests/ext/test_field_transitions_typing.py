"""The ``field_transitions`` fixture runs through mypy with the plugin and pyright in standard mode.

Both checkers report one error on each wrong declaration and none on the
correct ones, a declaration with ``frozen=True`` beside the map included. The pyright test skips only when the executable is absent.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.ext.test_typed_dispatch import _parse_pyright_report
from tests.support.mypy_process import run_mypy

FIXTURE = Path(__file__).parent / "fixtures" / "field_transitions.py"
_MYPY_CONFIG = Path(__file__).parent / "mypy_plugin_test_config.ini"


def _fixture_line(marker: str) -> int:
    """Return the 1-based line number of the field declared under class ``marker``."""
    for number, line in enumerate(FIXTURE.read_text().splitlines(), start=1):
        if line.startswith(f"class {marker}("):
            return number + 1
    raise AssertionError(f"class {marker} not found in {FIXTURE}")


_WRONG_TARGET_LINE = _fixture_line("WrongTarget")
_WRONG_KEY_LINE = _fixture_line("WrongKey")
# The declaration spans lines. mypy reports the line of the field name, and
# pyright the line of the map below it.
_WRONG_FROZEN_TARGET_LINE = _fixture_line("WrongFrozenTarget")


def _mypy_error_lines() -> list[int]:
    result = run_mypy(
        [
            "--config-file",
            str(_MYPY_CONFIG),
            "--no-incremental",
            "--show-error-codes",
            "--no-error-summary",
            "--hide-error-context",
            str(FIXTURE),
        ]
    )
    return [
        int(line.split(":")[1])
        for line in result[0].strip().splitlines()
        if ": error:" in line
    ]


def _pyright_error_lines() -> list[int]:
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
    if report is None:
        raise AssertionError(
            f"pyright did not emit JSON:\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )
    # pyright numbers lines from 0.
    return [
        diag["range"]["start"]["line"] + 1
        for diag in report["generalDiagnostics"]
        if diag["severity"] == "error"
    ]


def test_mypy_flags_each_wrong_map_once() -> None:
    assert sorted(_mypy_error_lines()) == [
        _WRONG_TARGET_LINE,
        _WRONG_KEY_LINE,
        _WRONG_FROZEN_TARGET_LINE,
    ]


def test_pyright_flags_each_wrong_map_once() -> None:
    assert sorted(_pyright_error_lines()) == [
        _WRONG_TARGET_LINE,
        _WRONG_KEY_LINE,
        _WRONG_FROZEN_TARGET_LINE + 1,
    ]
