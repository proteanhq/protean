"""The query dispatch fixtures run through mypy in strict mode and pyright in standard mode.

mypy runs twice, with the Protean plugin and without it. The typed dispatch
ADR (ADR-0043) states that the feature works without the plugin. The run
without the plugin checks that claim. The run with the plugin checks that the
plugin accepts the generic query base.

pyright is a dev dependency. CI does not run it. The pyright test skips only
when the executable is absent.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from mypy import api as mypy_api

FIXTURES_DIR = Path(__file__).parent / "fixtures"
_MYPY_PLUGIN_CONFIG = Path(__file__).parent / "typed_dispatch_mypy_config.ini"
_MYPY_NO_PLUGIN_CONFIG = (
    Path(__file__).parent / "typed_dispatch_mypy_no_plugin_config.ini"
)

# Each fixture's reveals, in the order the fixture writes them.
_EXPECTED_REVEALS = {
    "typed_query_dispatch.py": ["OrderSummary", "Any"],
    "decorator_query_dispatch.py": ["Any"],
}


def _run_mypy(config: Path, fixture: str) -> tuple[list[str], list[str]]:
    """Return the revealed types and errors of one strict mypy run on ``fixture``."""
    result = mypy_api.run(
        [
            "--config-file",
            str(config),
            "--no-incremental",
            "--show-error-codes",
            "--no-error-summary",
            "--hide-error-context",
            str(FIXTURES_DIR / fixture),
        ]
    )
    stdout = result[0].strip()
    lines = stdout.splitlines() if stdout else []

    revealed: list[str] = []
    errors: list[str] = []
    for line in lines:
        match = re.search(r'Revealed type is "([^"]+)"', line)
        if match:
            # mypy qualifies a local class with its module name.
            revealed.append(match.group(1).rsplit(".", 1)[-1])
        elif ": error:" in line:
            errors.append(line)
    return revealed, errors


def _parse_pyright_report(stdout: str) -> dict | None:
    """Return the ``--outputjson`` report in pyright's stdout, or None when it holds none.

    The `pyright` PyPI package launches the checker through a node shim. On a
    cold cache the shim first prints its platform probe as a Python repr, such
    as ``{'x86': False, 'risc': False, 'lts': False}``. ``json.loads`` on the
    whole stream then fails on a run where pyright answered correctly. The whole
    test matrix then has to run again.
    """
    decoder = json.JSONDecoder()
    for index, char in enumerate(stdout):
        if char != "{":
            continue
        try:
            candidate, _ = decoder.raw_decode(stdout[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict) and "generalDiagnostics" in candidate:
            return candidate
    return None


def _run_pyright(fixture: str) -> tuple[list[str], list[str]]:
    """Return the revealed types and errors of one pyright run on ``fixture``."""
    pyright = shutil.which("pyright")
    if pyright is None:
        pytest.skip("pyright executable not found on PATH")

    proc = subprocess.run(
        [pyright, "--outputjson", str(FIXTURES_DIR / fixture)],
        capture_output=True,
        text=True,
        check=False,
    )
    report = _parse_pyright_report(proc.stdout)
    if report is None:
        raise AssertionError(
            f"pyright did not emit JSON:\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )

    revealed: list[str] = []
    errors: list[str] = []
    for diag in report["generalDiagnostics"]:
        message = diag["message"]
        match = re.search(r'Type of ".*" is "([^"]+)"', message)
        if match:
            revealed.append(match.group(1))
        elif diag["severity"] == "error":
            errors.append(message)
    return revealed, errors


_FIXTURES = pytest.mark.parametrize(
    "fixture", list(_EXPECTED_REVEALS), ids=[name[:-3] for name in _EXPECTED_REVEALS]
)


class TestTypedDispatchMypy:
    @_FIXTURES
    @pytest.mark.parametrize(
        "config",
        [_MYPY_NO_PLUGIN_CONFIG, _MYPY_PLUGIN_CONFIG],
        ids=["no-plugin", "with-plugin"],
    )
    def test_typed_query_resolves_result_type(self, config: Path, fixture: str) -> None:
        revealed, errors = _run_mypy(config, fixture)
        assert not errors, f"mypy reported errors: {errors}"
        assert revealed == _EXPECTED_REVEALS[fixture], revealed


class TestTypedDispatchPyright:
    @_FIXTURES
    def test_typed_query_resolves_result_type(self, fixture: str) -> None:
        revealed, errors = _run_pyright(fixture)
        assert not errors, f"pyright reported errors: {errors}"
        assert revealed == _EXPECTED_REVEALS[fixture], revealed


class TestPyrightReportParsing:
    def test_plain_json_stream(self) -> None:
        report = _parse_pyright_report('{"generalDiagnostics": [], "version": "1.1"}')
        assert report is not None
        assert report["version"] == "1.1"

    def test_node_probe_line_ahead_of_the_report(self) -> None:
        # What the node shim prints on a cold cache: a Python repr, not JSON.
        stdout = (
            "{'x86': False, 'risc': False, 'lts': False}\n{\"generalDiagnostics\": []}"
        )
        report = _parse_pyright_report(stdout)
        assert report == {"generalDiagnostics": []}

    def test_json_object_without_diagnostics_is_not_the_report(self) -> None:
        stdout = '{"version": "1.1"}\n{"generalDiagnostics": [{"severity": "error"}]}'
        report = _parse_pyright_report(stdout)
        assert report is not None
        assert report["generalDiagnostics"] == [{"severity": "error"}]

    def test_stream_with_no_report_returns_none(self) -> None:
        assert _parse_pyright_report("pyright: command failed\n") is None
