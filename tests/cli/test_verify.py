from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.cli.verify import VerifyResult, run_verify

# These tests build their own domains and projects, so the autouse test_domain
# fixture would only build an unused Domain per test.
pytestmark = pytest.mark.no_test_domain

runner = CliRunner()

# ``verify --json`` writes the envelope to stdout and every log line and warning
# to stderr, so ``protean verify --json | jq`` gets clean JSON. Parse
# ``result.stdout``, never ``result.output``. Since click 8.2, ``result.output``
# mixes stdout and stderr in write order. The log lines from domain init and
# check then appear in the JSON.

# Inits, and check reports no findings.
_CLEAN_DOMAIN = "tests/support/domains/test19/domain19.py:domain"
# Inits, and check reports warnings (status "warn").
_WARN_DOMAIN = "tests/support/domains/test25/domain25.py:domain"
# Check reports info findings only (status "info"), which must not fail check.
_INFO_DOMAIN = "tests/support/domains/test27/domain27.py:domain"
# Fails in init() on a misconfigured identity strategy.
_INIT_FAIL_DOMAIN = "tests/support/domains/test26/domain26.py:domain"
# Has warnings, and sets [lint].level="error" so warnings do not fail check.
_LEVEL_ERROR_DOMAIN = "tests/support/domains/test32/domain32.py:domain"
# Sets an invalid [lint].level value.
_BAD_LEVEL_DOMAIN = "tests/support/domains/test34/domain34.py:domain"
# Sets [lint].suppressions to a string where an int belongs.
_BAD_SUPPRESSIONS_DOMAIN = "tests/support/domains/test36/domain36.py:domain"
# Sets lint = 5, so [lint] is not a table.
_BAD_LINT_TABLE_DOMAIN = "tests/support/domains/test37/domain37.py:domain"
# Raises a bare RuntimeError on import. locate_domain wraps only an ImportError
# in NoDomainException.
_IMPORT_RAISES_DOMAIN = "tests/support/domains/test40/domain40.py"
# Its own top-level `import` fails. locate_domain wraps that ImportError in
# NoDomainException, the exception it also raises for "module not found". Only
# "module not found" is a usage error.
_NESTED_IMPORT_ERROR_DOMAIN = "tests/support/domains/test41/domain41.py"


CHILD_CHECKS = Path(__file__).parent / "child_checks"
DOMAINS = Path(__file__).parent / "domains"


def _write_test(directory: Path, body: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "test_sample.py").write_text(body)
    return directory


def _copy_test(directory: Path, name: str) -> Path:
    """Copy ``child_checks/<name>.py`` to ``directory/test_sample.py``."""
    directory.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(CHILD_CHECKS / f"{name}.py", directory / "test_sample.py")
    return directory


class TestVerifyGreen:
    def test_green_project_exits_0(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(tests_dir), "--json"],
        )
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data["data"]["verdict"] == "pass"
        # The verdict alone would also pass when no stage ran.
        assert all(
            data["data"]["stages"][s]["status"] == "pass"
            for s in ("init", "check", "tests")
        )

    def test_json_envelope_has_settled_keys(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(tests_dir), "--json"],
        )
        data = json.loads(result.stdout)
        assert set(data.keys()) == {"version", "status", "data", "diagnostics"}
        assert data["version"] == "0.1.0"
        assert set(data["data"].keys()) == {"verdict", "stages"}
        assert set(data["data"]["stages"].keys()) == {"init", "check", "tests"}
        assert "status" in data["data"]["stages"]["init"]
        assert {"status", "counts", "diagnostics"} <= set(
            data["data"]["stages"]["check"]
        )
        assert {"status", "returncode", "passed", "failed"} <= set(
            data["data"]["stages"]["tests"]
        )
        assert data["data"]["stages"]["tests"]["passed"] == 1
        assert data["data"]["stages"]["tests"]["returncode"] == 0

    def test_human_table_names_each_stage(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(tests_dir)],
        )
        assert result.exit_code == 0
        for stage in ("init", "check", "tests"):
            assert stage in result.stdout
        assert "Overall" in result.stdout
        assert "PASS" in result.stdout


class TestVerifyCheckFailure:
    def test_check_warnings_exit_4(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        result = runner.invoke(
            app,
            ["verify", "-d", _WARN_DOMAIN, "--path", str(empty), "--json"],
        )
        assert result.exit_code == 4, result.output
        data = json.loads(result.stdout)
        assert data["data"]["verdict"] == "fail"
        assert data["data"]["stages"]["check"]["status"] == "fail"
        assert data["data"]["stages"]["check"]["counts"]["warnings"] > 0
        codes = {d["code"] for d in data["data"]["stages"]["check"]["diagnostics"]}
        assert "UNHANDLED_EVENT" in codes

    def test_check_failure_named_in_rich_output(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        result = runner.invoke(
            app,
            ["verify", "-d", _WARN_DOMAIN, "--path", str(empty)],
        )
        assert result.exit_code == 4
        assert "FAIL" in result.stdout
        assert "UNHANDLED_EVENT" in result.stdout

    def test_info_only_domain_does_not_gate(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        result = runner.invoke(
            app,
            ["verify", "-d", _INFO_DOMAIN, "--path", str(tests_dir), "--json"],
        )
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data["data"]["stages"]["check"]["status"] == "pass"
        # The domain has info findings, so the pass does not come from a clean domain.
        assert data["data"]["stages"]["check"]["counts"]["infos"] > 0
        assert data["data"]["stages"]["check"]["counts"]["warnings"] == 0


class TestVerifyTestFailure:
    def test_failing_test_exits_5(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "failing")
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(tests_dir), "--json"],
        )
        assert result.exit_code == 5, result.output
        data = json.loads(result.stdout)
        assert data["data"]["verdict"] == "fail"
        assert data["data"]["stages"]["tests"]["status"] == "fail"
        assert data["data"]["stages"]["tests"]["returncode"] != 0
        assert data["data"]["stages"]["tests"]["failed"] == 1
        assert data["data"]["stages"]["check"]["status"] == "pass"

    def test_check_failure_takes_precedence_over_test_failure(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "failing")
        result = runner.invoke(
            app,
            ["verify", "-d", _WARN_DOMAIN, "--path", str(tests_dir), "--json"],
        )
        assert result.exit_code == 4, result.output
        data = json.loads(result.stdout)
        # Both stages record their failure even though check's code wins.
        assert data["data"]["stages"]["check"]["status"] == "fail"
        assert data["data"]["stages"]["tests"]["status"] == "fail"

    def test_human_table_shows_pytest_output_on_failure(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "failing")
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(tests_dir)],
        )
        assert result.exit_code == 5, result.output
        assert "pytest output:" in result.output


class TestVerifyNoTests:
    def test_no_tests_collected_is_pass(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(empty), "--json"],
        )
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data["data"]["stages"]["tests"]["status"] == "pass"
        # Pytest exits with code 5 when it collects no tests. Verify keeps that code.
        assert data["data"]["stages"]["tests"]["returncode"] == 5
        assert data["data"]["stages"]["tests"]["passed"] == 0


class TestVerifyLoadFailures:
    def test_domain_not_found_exits_2(self):
        result = runner.invoke(app, ["verify", "-d", "nonexistent.module"])
        assert result.exit_code == 2
        # The error line goes to stderr. The compact init row names the error on
        # stdout.
        assert "Error loading Protean domain" in result.stdout
        assert "Traceback" not in result.output

    def test_domain_not_found_json_envelope(self):
        result = runner.invoke(app, ["verify", "-d", "nonexistent.module", "--json"])
        assert result.exit_code == 2
        data = json.loads(result.stdout)
        assert data["status"] == "error"
        assert data["data"]["verdict"] == "fail"
        assert data["data"]["stages"]["init"]["status"] == "fail"
        # A --json consumer sees only stdout, so it reads the message from
        # data.stages.init.error.
        assert "Error loading Protean domain" in data["data"]["stages"]["init"]["error"]
        assert data["data"]["stages"]["check"]["status"] == "skipped"
        assert data["data"]["stages"]["tests"]["status"] == "skipped"
        # data.error holds only a usage error caught before any stage ran. The
        # init stage carries this message.
        assert "error" not in data["data"]

    def test_init_failure_json_envelope_carries_error(self):
        result = runner.invoke(app, ["verify", "-d", _INIT_FAIL_DOMAIN, "--json"])
        assert result.exit_code == 3, result.output
        data = json.loads(result.stdout)
        assert data["status"] == "fail"
        assert data["data"]["stages"]["init"]["status"] == "fail"
        assert "Domain failed to initialize" in data["data"]["stages"]["init"]["error"]

    def test_init_failure_exits_3(self):
        result = runner.invoke(app, ["verify", "-d", _INIT_FAIL_DOMAIN])
        assert result.exit_code == 3
        assert "Domain failed to initialize" in result.stdout
        assert "Traceback" not in result.output

    def test_init_failure_is_distinct_from_not_found(self):
        found_broken = runner.invoke(app, ["verify", "-d", _INIT_FAIL_DOMAIN])
        missing = runner.invoke(app, ["verify", "-d", "nonexistent.module"])
        assert found_broken.exit_code == 3
        assert missing.exit_code == 2
        assert found_broken.exit_code != missing.exit_code

    def test_domain_module_import_error_exits_3(self):
        # Exit 2 means the domain was not found. This domain is found and raises
        # RuntimeError on import.
        result = runner.invoke(app, ["verify", "-d", _IMPORT_RAISES_DOMAIN])
        assert result.exit_code == 3, result.output
        assert "Domain failed to initialize" in result.stdout
        assert "Traceback" not in result.output

    def test_domain_module_import_error_json_envelope(self):
        result = runner.invoke(app, ["verify", "-d", _IMPORT_RAISES_DOMAIN, "--json"])
        assert result.exit_code == 3
        data = json.loads(result.stdout)
        assert data["status"] == "fail"
        assert data["data"]["verdict"] == "fail"
        assert data["data"]["stages"]["init"]["status"] == "fail"
        assert data["data"]["stages"]["check"]["status"] == "skipped"
        assert data["data"]["stages"]["tests"]["status"] == "skipped"

    def test_nested_import_error_exits_3_not_2(self):
        # ``locate_domain`` raises the same ``NoDomainException`` for "module not
        # found", which exits 2.
        result = runner.invoke(app, ["verify", "-d", _NESTED_IMPORT_ERROR_DOMAIN])
        assert result.exit_code == 3, result.output
        assert "Error loading Protean domain" in result.stdout
        assert "While importing" in result.stdout

    def test_nested_import_error_json_envelope(self):
        result = runner.invoke(
            app, ["verify", "-d", _NESTED_IMPORT_ERROR_DOMAIN, "--json"]
        )
        assert result.exit_code == 3
        data = json.loads(result.stdout)
        assert data["data"]["verdict"] == "fail"
        assert data["data"]["stages"]["init"]["status"] == "fail"
        assert data["data"]["stages"]["check"]["status"] == "skipped"
        assert data["data"]["stages"]["tests"]["status"] == "skipped"

    def test_nested_import_error_table_row_is_single_line(self):
        # The ``While importing ...`` message embeds a full
        # ``traceback.format_exc()`` and prints in full above the table. The whole
        # traceback in the init row would break the table layout.
        result = runner.invoke(app, ["verify", "-d", _NESTED_IMPORT_ERROR_DOMAIN])
        assert result.exit_code == 3, result.output
        table_lines = [
            line
            for line in result.stdout.splitlines()
            if line.strip().startswith("init")
        ]
        assert len(table_lines) == 1
        assert "Traceback" not in table_lines[0]


class TestVerifyLintConfig:
    # ``verify`` calls ``Domain.check()`` directly. The IR build in
    # ``Domain.check()`` swallows the ``ConfigurationError`` of a bad ``[lint]``
    # block, so ``verify`` runs the config validation that ``protean check`` runs.

    def test_bad_suppressions_count_exits_4(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        result = runner.invoke(
            app,
            ["verify", "-d", _BAD_SUPPRESSIONS_DOMAIN, "--path", str(empty), "--json"],
        )
        assert result.exit_code == 4, result.output
        data = json.loads(result.stdout)
        assert data["data"]["verdict"] == "fail"
        assert data["data"]["stages"]["check"]["status"] == "fail"
        messages = " ".join(
            e["message"] for e in data["data"]["stages"]["check"]["errors"]
        )
        assert "[lint].suppressions" in messages
        assert "non-negative integer" in messages

    def test_bad_suppressions_named_in_rich_output(self, tmp_path):
        """Covers the branch that renders a check error as ``✗ {message}``."""
        empty = tmp_path / "empty"
        empty.mkdir()
        result = runner.invoke(
            app,
            ["verify", "-d", _BAD_SUPPRESSIONS_DOMAIN, "--path", str(empty)],
        )
        assert result.exit_code == 4
        assert "[lint].suppressions" in result.stdout

    def test_non_table_lint_exits_4(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        result = runner.invoke(
            app,
            ["verify", "-d", _BAD_LINT_TABLE_DOMAIN, "--path", str(empty), "--json"],
        )
        assert result.exit_code == 4, result.output
        data = json.loads(result.stdout)
        messages = " ".join(
            e["message"] for e in data["data"]["stages"]["check"]["errors"]
        )
        assert "[lint]" in messages
        assert "must be a table" in messages

    def test_invalid_lint_level_exits_4(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        result = runner.invoke(
            app,
            ["verify", "-d", _BAD_LEVEL_DOMAIN, "--path", str(empty), "--json"],
        )
        assert result.exit_code == 4, result.output
        data = json.loads(result.stdout)
        messages = " ".join(
            e["message"] for e in data["data"]["stages"]["check"]["errors"]
        )
        assert "[lint].level" in messages


_COMMAND_VERBS_DOMAIN = """
from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()
domain.config["lint"]["command_verbs"] = {verbs!r}


class Stock(Aggregate):
    title = String()
"""


class TestVerifyCommandVerbsConfig:
    @pytest.mark.parametrize(
        "index, bad", list(enumerate(["adjust", [1], [""], ["void-it"]]))
    )
    def test_bad_command_verbs_exit_4(self, tmp_path, index, bad):
        domain_file = tmp_path / f"verify_command_verbs_{index}_1872.py"
        domain_file.write_text(_COMMAND_VERBS_DOMAIN.format(verbs=bad))
        empty = tmp_path / "empty"
        empty.mkdir()
        result = runner.invoke(
            app,
            ["verify", "-d", str(domain_file), "--path", str(empty), "--json"],
        )
        assert result.exit_code == 4, result.output
        errors = json.loads(result.stdout)["data"]["stages"]["check"]["errors"]
        assert [e["code"] for e in errors] == ["INVALID_LINT_CONFIG"]
        assert errors[0]["message"] == (
            "[lint].command_verbs must be a list of non-empty words of ASCII "
            "letters, "
            f"got {bad!r}."
        )


class TestVerifyLintLevel:
    """The check stage uses the ``[lint].level`` floor, default ``warn``, as ``protean check`` does."""

    def test_level_error_opts_out_of_warning_gating(self, tmp_path):
        # A hardcoded warn floor would make this run exit 4.
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        result = runner.invoke(
            app,
            ["verify", "-d", _LEVEL_ERROR_DOMAIN, "--path", str(tests_dir), "--json"],
        )
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data["data"]["stages"]["check"]["status"] == "pass"
        # The domain has warnings, so the pass comes from level="error".
        assert data["data"]["stages"]["check"]["counts"]["warnings"] > 0


class TestVerifyInternals:
    # No end-to-end run reaches the branches of these defensive helpers, so the
    # tests call the helpers directly. The re-run inside ``check()`` has no known
    # trigger.

    def test_errors_gate_even_at_error_level(self):
        from protean.cli.verify import _check_gates

        assert _check_gates({"errors": 1, "warnings": 0, "infos": 0}, "error") is True

    def test_check_crash_is_surfaced_as_exit_4(self):
        from protean.cli.verify import _run_check

        class _BoomDomain:
            config: dict = {}

            def check(self):
                raise RuntimeError("kaboom")

        check_failed, stage = _run_check(_BoomDomain())

        assert check_failed is True
        assert stage["status"] == "fail"
        assert stage["errors"][0]["code"] == "CHECK_FAILED"
        assert "kaboom" in stage["errors"][0]["message"]

    def test_check_detail_marks_each_level(self, capsys):
        from protean.cli.verify import _render_check_detail

        _render_check_detail(
            {
                "diagnostics": [
                    {"level": "error", "code": "E_CODE", "message": "an error"},
                    {"level": "warning", "code": "W_CODE", "message": "a warning"},
                    {"level": "info", "code": "I_CODE", "message": "an info"},
                ]
            }
        )

        lines = capsys.readouterr().out.splitlines()
        assert lines == [
            "    ✗ E_CODE: an error",
            "    ! W_CODE: a warning",
            "    · I_CODE: an info",
        ]


class TestVerifyTestCounts:
    def _tests_stage(self, tests_dir: Path) -> tuple[int, dict[str, Any]]:
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(tests_dir), "--json"],
        )
        return result.exit_code, json.loads(result.stdout)["data"]["stages"]["tests"]

    def test_number_in_failure_message_is_not_the_failed_count(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "number_in_failure_message")

        exit_code, stage = self._tests_stage(tests_dir)

        assert exit_code == 5
        assert stage["failed"] == 1
        assert stage["passed"] == 0
        assert stage["status"] == "fail"
        assert stage["returncode"] == 1

    def test_skip_reason_is_not_the_passed_count(self, tmp_path):
        from protean.cli.verify import _run_tests

        tests_dir = _copy_test(tmp_path / "tests", "number_in_skip_reason")
        (tests_dir / "pytest.ini").write_text("[pytest]\naddopts = -ra\n")

        # The skip reason must reach the output, or this test proves nothing.
        _, output = _run_tests(str(tests_dir), "test")
        assert "0 passed on this platform" in output

        exit_code, stage = self._tests_stage(tests_dir)

        assert exit_code == 0
        assert stage["passed"] == 1
        assert stage["failed"] == 0
        assert stage["status"] == "pass"
        assert stage["returncode"] == 0

    def test_the_child_run_keeps_the_default_order(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "randomly_is_off")
        (tests_dir / "pytest.ini").write_text("[pytest]\naddopts = -ra\n")

        exit_code, stage = self._tests_stage(tests_dir)

        assert exit_code == 0
        assert stage["passed"] == 1

    def test_one_pass_and_one_fail(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "passing_and_failing")

        exit_code, stage = self._tests_stage(tests_dir)

        assert exit_code == 5
        assert stage["passed"] == 1
        assert stage["failed"] == 1
        assert stage["status"] == "fail"
        assert stage["returncode"] == 1

    def test_project_quiet_addopts_still_prints_the_summary(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "passing_and_failing")
        (tests_dir / "pytest.ini").write_text("[pytest]\naddopts = -q\n")

        exit_code, stage = self._tests_stage(tests_dir)

        assert exit_code == 5
        assert stage["passed"] == 1
        assert stage["failed"] == 1
        assert stage["returncode"] == 1

    def test_summary_shaped_stderr_line_is_ignored(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        shutil.copyfile(
            CHILD_CHECKS / "summary_on_stderr_conftest.py", tests_dir / "conftest.py"
        )

        exit_code, stage = self._tests_stage(tests_dir)

        assert exit_code == 0
        assert stage["passed"] == 1
        assert stage["failed"] == 0

    def test_later_stdout_line_ending_in_seconds_is_not_the_summary(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        shutil.copyfile(
            CHILD_CHECKS / "seconds_on_stdout_conftest.py", tests_dir / "conftest.py"
        )

        exit_code, stage = self._tests_stage(tests_dir)

        assert exit_code == 0
        assert stage["passed"] == 1
        assert stage["failed"] == 0

    @pytest.mark.parametrize(
        ("stdout", "expected"),
        [
            ("===== 2 failed, 3 passed in 0.12s =====\n", (3, 2)),
            ("1 passed in 0.07s\nFinished in 3s\n", (1, 0)),
            ("3 passed in 86401.00s (1 day, 0:00:01)\n", (3, 0)),
            ("1 failed, 1 passed in 0.01s\n", (1, 1)),
            ("==== 4 passed in 62.00s (0:01:02) ====\n", (4, 0)),
            ("no tests ran in 0.01s\n", (0, 0)),
            ("1 error in 0.10s\n", (0, 0)),
            ("collecting ...\nsomething went wrong\n", (0, 0)),
            ("", (0, 0)),
            ("1 passed, 2 xfailed in 0.1s\n", (1, 0)),
            ("1 passed, 1 xpassed in 0.1s\n", (1, 0)),
            (
                (
                    "FAILED test_x.py::test_a - 99 failed\n"
                    "SKIPPED [1] test_x.py:3: 0 passed\n"
                    "1 failed, 7 passed in 0.20s\n"
                ),
                (7, 1),
            ),
            (
                (
                    "\x1b[31m\x1b[1m1 failed\x1b[0m, \x1b[32m5 passed\x1b[0m"
                    "\x1b[31m in 0.10s\x1b[0m\n"
                ),
                (5, 1),
            ),
        ],
    )
    def test_parse_counts_reads_the_summary_line(self, stdout, expected):
        from protean.cli.verify import _parse_counts

        assert _parse_counts(stdout) == expected


class TestVerifyUsageErrors:
    def test_path_not_a_directory_exits_2(self, tmp_path):
        missing = tmp_path / "does" / "not" / "exist"
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(missing), "--json"],
        )
        assert result.exit_code == 2, result.output
        assert "Traceback" not in result.output
        data = json.loads(result.stdout)
        assert data["status"] == "error"
        assert data["data"]["verdict"] == "fail"
        assert all(
            data["data"]["stages"][s]["status"] == "skipped"
            for s in ("init", "check", "tests")
        )
        # No stage ran to carry this error, so it goes on data.error. Without it a
        # --json consumer would have only the exit code.
        assert "--path is not a directory" in data["data"]["error"]

    def test_path_is_a_file_exits_2(self, tmp_path):
        a_file = tmp_path / "not_a_dir.txt"
        a_file.write_text("hi")
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(a_file)],
        )
        assert result.exit_code == 2
        assert "Traceback" not in result.output
        # Only the guard before the subprocess prints this message. Without the
        # guard, the subprocess raises NotADirectoryError. Stdout holds only the
        # stage table, with every stage SKIPPED.
        assert "--path is not a directory" in result.stderr
        assert "--path is not a directory" not in result.stdout

    def test_empty_domain_arg_exits_2(self, tmp_path, monkeypatch):
        """``-d ""`` with PROTEAN_DOMAIN unset exits 2 with no AssertionError.

        With an empty ``--domain`` and no ``PROTEAN_DOMAIN``, ``derive_domain``
        searches for a ``domain.py`` in the working directory and on
        ``sys.path``. This test hides every cached or discoverable one, so the
        result does not depend on the tests that ran before it.
        """
        monkeypatch.delenv("PROTEAN_DOMAIN", raising=False)
        monkeypatch.chdir(tmp_path)
        for name in ("domain", "subdomain"):
            monkeypatch.delitem(sys.modules, name, raising=False)
        clean_path = [
            entry
            for entry in sys.path
            if not (
                os.path.isfile(os.path.join(entry or ".", "domain.py"))
                or os.path.isfile(os.path.join(entry or ".", "subdomain.py"))
            )
        ]
        monkeypatch.setattr(sys, "path", clean_path)

        result = runner.invoke(
            app,
            ["verify", "-d", "", "--path", str(tmp_path)],
        )
        assert result.exit_code == 2
        assert "Traceback" not in result.output
        assert "No domain found" in result.stdout

    def test_bracketed_domain_name_survives_rich_markup(self):
        """A domain-not-found message that contains ``[...]`` prints intact.

        The module name in the error can hold brackets. Both the early
        ``[red]...[/red]`` line on stderr and the compact table row on stdout
        must keep it. Unescaped, ``rich`` reads ``[bogus]`` as a markup tag and
        strips it.
        """
        result = runner.invoke(app, ["verify", "-d", "[bogus]"])
        assert result.exit_code == 2
        assert "Could not import '[bogus]'" in result.stdout
        assert "[bogus]" in result.stderr
        assert result.output.count("[bogus]") == 2  # early error line + table row


class TestVerifySubprocessEnv:
    def test_parent_env_vars_are_scrubbed_from_child(self, tmp_path, monkeypatch):
        # A leaked VIRTUAL_ENV can point the tests at the wrong source tree.
        monkeypatch.setenv("VIRTUAL_ENV", "/tmp/bogus-venv-should-not-leak")
        monkeypatch.setenv("PROTEAN_ENV", "leaked")
        monkeypatch.setenv("PROTEAN_DEBUG", "1")
        # The child gets ``--env`` in place of the parent's PROTEAN_ENV.
        tests_dir = _copy_test(tmp_path / "tests", "env_scrubbed")
        result = runner.invoke(
            app,
            [
                "verify",
                "-d",
                _CLEAN_DOMAIN,
                "--path",
                str(tests_dir),
                "--env",
                "memory",
                "--json",
            ],
        )
        # If verify did not scrub the vars, the child test asserts False → the
        # tests stage fails → exit 4.
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data["data"]["stages"]["tests"]["status"] == "pass"
        assert data["data"]["stages"]["tests"]["passed"] == 1

    def test_src_layout_is_importable_in_child(self, tmp_path):
        # The package name is unique, so only the ``src`` entry on the child's
        # PYTHONPATH can make the import succeed.
        project = tmp_path / "proj"
        pkg = project / "src" / "verify_srclayout_pkg"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("")
        (pkg / "thing.py").write_text("VALUE = 42\n")
        _copy_test(project / "tests", "import_from_src")
        result = runner.invoke(
            app,
            ["verify", "-d", _CLEAN_DOMAIN, "--path", str(project), "--json"],
        )
        # Without the src prepend the import fails → collection error → exit 4.
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data["data"]["stages"]["tests"]["status"] == "pass"
        assert data["data"]["stages"]["tests"]["passed"] == 1


def _write_env_recording_domain(tmp_path: Path) -> tuple[str, Path]:
    """Write a domain module that records its import-time ``PROTEAN_ENV``.

    The module name is unique per test, so ``sys.modules`` never holds an
    earlier import under the same name.

    Returns:
        The ``--domain`` spec and the file the module writes the value to.
    """
    module_name = f"verify_env_domain_{tmp_path.name.replace('-', '_')}"
    module = tmp_path / f"{module_name}.py"
    shutil.copyfile(DOMAINS / "env_recording.py", module)
    return f"{module}:domain", module.with_suffix(".env")


def _child_env_test(expected: str) -> str:
    return (
        "import os\n"
        "def test_child_env():\n"
        f"    assert os.environ['PROTEAN_ENV'] == {expected!r}\n"
    )


class TestVerifyEnv:
    def test_env_option_applies_to_init_and_tests(self, tmp_path, monkeypatch):
        monkeypatch.delenv("PROTEAN_ENV", raising=False)
        domain, record = _write_env_recording_domain(tmp_path)
        tests_dir = _write_test(tmp_path / "tests", _child_env_test("memory"))
        result = runner.invoke(
            app,
            [
                "verify",
                "-d",
                domain,
                "--path",
                str(tests_dir),
                "--env",
                "memory",
                "--json",
            ],
        )
        assert result.exit_code == 0, result.output
        assert record.read_text() == "memory"
        data = json.loads(result.stdout)
        assert data["data"]["stages"]["tests"]["passed"] == 1

    def test_shell_exported_env_is_ignored(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "memory")
        domain, record = _write_env_recording_domain(tmp_path)
        tests_dir = _write_test(tmp_path / "tests", _child_env_test("test"))
        result = runner.invoke(
            app,
            ["verify", "-d", domain, "--path", str(tests_dir), "--json"],
        )
        assert result.exit_code == 0, result.output
        assert record.read_text() == "test"
        data = json.loads(result.stdout)
        assert data["data"]["stages"]["tests"]["passed"] == 1
        assert os.environ["PROTEAN_ENV"] == "memory"

    def test_callers_env_is_restored(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "prior")
        domain, record = _write_env_recording_domain(tmp_path)
        tests_dir = _write_test(tmp_path / "tests", _child_env_test("memory"))
        result = run_verify(domain, str(tests_dir), env="memory")
        assert result.exit_code == 0, result.tests_output
        assert record.read_text() == "memory"
        assert os.environ["PROTEAN_ENV"] == "prior"

    def test_absent_env_stays_absent(self, tmp_path, monkeypatch):
        monkeypatch.delenv("PROTEAN_ENV", raising=False)
        domain, record = _write_env_recording_domain(tmp_path)
        tests_dir = _write_test(tmp_path / "tests", _child_env_test("memory"))
        result = run_verify(domain, str(tests_dir), env="memory")
        assert result.exit_code == 0, result.tests_output
        assert record.read_text() == "memory"
        assert "PROTEAN_ENV" not in os.environ

    def test_already_imported_domain_keeps_its_first_env(self, tmp_path, monkeypatch):
        # The second call reuses the domain module in ``sys.modules``, so init
        # and check keep the first call's config.
        monkeypatch.delenv("PROTEAN_ENV", raising=False)
        domain, record = _write_env_recording_domain(tmp_path)
        first = run_verify(
            domain,
            str(_write_test(tmp_path / "first", _child_env_test("memory"))),
            env="memory",
        )
        assert first.exit_code == 0, first.tests_output
        second = run_verify(
            domain,
            str(_write_test(tmp_path / "second", _child_env_test("other"))),
            env="other",
        )
        assert second.exit_code == 0, second.tests_output
        assert record.read_text() == "memory"
        assert second.stages["tests"]["passed"] == 1

    @pytest.mark.parametrize(
        "domain, code",
        [(_INIT_FAIL_DOMAIN, 3), ("no_such_module_for_verify_env", 2)],
        ids=["init-fails", "domain-not-found"],
    )
    @pytest.mark.parametrize("prior", ["prior", None], ids=["present", "absent"])
    def test_env_is_restored_on_early_return(
        self, tmp_path, monkeypatch, domain, code, prior
    ):
        if prior is None:
            monkeypatch.delenv("PROTEAN_ENV", raising=False)
        else:
            monkeypatch.setenv("PROTEAN_ENV", prior)
        result = run_verify(domain, str(tmp_path), env="memory")
        assert result.exit_code == code
        assert os.environ.get("PROTEAN_ENV") == prior

    def test_env_is_restored_when_a_stage_raises(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROTEAN_ENV", "prior")
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        verify_module = sys.modules["protean.cli.verify"]

        def exploding_run_tests(path: str, env: str) -> Any:
            assert os.environ["PROTEAN_ENV"] == "memory"
            raise RuntimeError("tests stage blew up")

        monkeypatch.setattr(verify_module, "_run_tests", exploding_run_tests)
        with pytest.raises(RuntimeError, match="tests stage blew up"):
            run_verify(_CLEAN_DOMAIN, str(tests_dir), env="memory")
        assert os.environ["PROTEAN_ENV"] == "prior"

    def test_env_beats_protean_env_in_pytest_options(self, tmp_path, monkeypatch):
        monkeypatch.delenv("PROTEAN_ENV", raising=False)
        monkeypatch.setenv("PYTEST_ADDOPTS", "-p no:randomly --protean-env memory")
        tests_dir = _write_test(tmp_path / "tests", _child_env_test("test"))
        (tests_dir / "pytest.ini").write_text(
            "[pytest]\naddopts = --protean-env memory\n"
        )
        result = run_verify(_CLEAN_DOMAIN, str(tests_dir))
        assert result.exit_code == 0, result.tests_output
        assert result.stages["tests"]["passed"] == 1

    @pytest.mark.parametrize(
        "name, value",
        [
            ("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1"),
            ("PYTEST_ADDOPTS", "-p no:protean"),
            ("PYTEST_ADDOPTS", "-p protean --protean-env=test"),
            ("PYTEST_ADDOPTS", "-n1 --protean-env=test"),
        ],
    )
    def test_env_applies_however_the_project_loads_the_plugin(
        self, tmp_path, monkeypatch, name, value
    ):
        monkeypatch.setenv(name, value)
        tests_dir = _copy_test(tmp_path / "tests", "env_scrubbed")
        result = run_verify(_CLEAN_DOMAIN, str(tests_dir), env="memory")
        assert result.exit_code == 0, result.tests_output
        assert result.stages["tests"]["passed"] == 1

    def test_env_applies_when_a_conftest_registers_the_plugin(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
        monkeypatch.setenv("PYTEST_ADDOPTS", "--protean-env=test")
        tests_dir = _copy_test(tmp_path / "tests", "env_scrubbed")
        shutil.copyfile(CHILD_CHECKS / "registers_plugin.py", tests_dir / "conftest.py")
        result = run_verify(_CLEAN_DOMAIN, str(tests_dir), env="memory")
        assert result.exit_code == 0, result.tests_output
        assert result.stages["tests"]["passed"] == 1

    def test_a_plugin_that_sets_protean_env_changes_the_tests_stage(
        self, tmp_path, monkeypatch
    ):
        tests_dir = _copy_test(tmp_path / "tests", "env_scrubbed")
        shutil.copy(CHILD_CHECKS / "sets_env_plugin.py", tmp_path)
        monkeypatch.setenv("PYTHONPATH", str(tmp_path))
        monkeypatch.setenv("PYTEST_ADDOPTS", "-p sets_env_plugin --protean-env=test")
        result = run_verify(_CLEAN_DOMAIN, str(tests_dir), env="test")
        assert result.exit_code == 0, result.tests_output
        assert result.stages["tests"]["passed"] == 1

    @pytest.mark.parametrize(
        "addopts",
        ["", "-n1", "-p no:protean"],
        ids=["one-process", "xdist", "plugin-off"],
    )
    def test_a_pytest_run_the_tests_start_uses_its_own_option(
        self, tmp_path, monkeypatch, addopts
    ):
        monkeypatch.setenv("PYTEST_ADDOPTS", addopts)
        tests_dir = _copy_test(tmp_path / "tests", "starts_pytest")
        (tests_dir / "nested").mkdir()
        shutil.copyfile(
            CHILD_CHECKS / "env_scrubbed.py", tests_dir / "nested" / "inner.py"
        )
        result = run_verify(_CLEAN_DOMAIN, str(tests_dir), env="test")
        assert result.exit_code == 0, result.tests_output
        assert result.stages["tests"]["passed"] == 2

    def test_surrounding_spaces_are_stripped_from_env(self, tmp_path, monkeypatch):
        monkeypatch.delenv("PROTEAN_ENV", raising=False)
        domain, record = _write_env_recording_domain(tmp_path)
        tests_dir = _write_test(tmp_path / "tests", _child_env_test("memory"))
        result = run_verify(domain, str(tests_dir), env=" memory ")
        assert result.exit_code == 0, result.tests_output
        assert record.read_text() == "memory"
        assert result.stages["tests"]["passed"] == 1

    @pytest.mark.parametrize("blank", ["", "  "], ids=["empty", "whitespace"])
    def test_blank_env_is_a_usage_error(self, tmp_path, monkeypatch, blank):
        monkeypatch.setenv("PROTEAN_ENV", "prior")
        domain, record = _write_env_recording_domain(tmp_path)
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        result = runner.invoke(
            app,
            [
                "verify",
                "-d",
                domain,
                "--path",
                str(tests_dir),
                "--env",
                blank,
                "--json",
            ],
        )
        assert result.exit_code == 2, result.output
        data = json.loads(result.stdout)
        assert data["status"] == "error"
        assert data["data"]["error"] == "--env must not be blank"
        # Rejected before init: the domain module was never imported.
        assert not record.exists()
        assert os.environ["PROTEAN_ENV"] == "prior"


def _generate_scaffold(tmp_path: Path) -> Path:
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    result = runner.invoke(
        app,
        ["new", "scaffolded", "-o", str(out), "--defaults", "--skip-setup"],
    )
    assert result.exit_code == 0, f"protean new failed: {result.output}"
    return out / "scaffolded"


def _subprocess_env(project: Path) -> dict[str, str]:
    """Return the environment the scaffold test harness uses for an uninstalled project."""
    src = str(project / "src")
    existing = os.environ.get("PYTHONPATH", "")
    env = {
        **os.environ,
        "PYTHONPATH": src + os.pathsep + existing if existing else src,
    }
    env.pop("VIRTUAL_ENV", None)
    env.pop("PROTEAN_ENV", None)
    env.pop("PROTEAN_DEBUG", None)
    return env


def _parse_verify_json(stdout: str) -> dict[str, Any]:
    """Parse the JSON envelope ``protean verify --json`` prints.

    The function skips stray stdout output, such as a warning, before or after
    the JSON object.
    """
    start = stdout.find("{")
    assert start != -1, f"no JSON object in verify stdout:\n{stdout}"
    try:
        envelope, _ = json.JSONDecoder().raw_decode(stdout, start)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"invalid JSON envelope from verify:\n{stdout}") from exc
    assert isinstance(envelope, dict), (
        f"verify JSON envelope must be an object, got {type(envelope).__name__}: "
        f"{stdout}"
    )
    return envelope


class TestVerifyOnRealScaffold:
    """Run `protean verify` as a subprocess on a project ``protean new`` generates.

    The subprocess makes init, check and the project's own pytest suite run
    against the generated tree, as in the scaffold-start tests.
    """

    def test_scaffold_verifies_green(self, tmp_path):
        project = _generate_scaffold(tmp_path)

        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "protean",
                "verify",
                "-d",
                "src/scaffolded/domain.py:scaffolded",
                "--path",
                ".",
                "--json",
            ],
            cwd=project,
            env=_subprocess_env(project),
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )

        assert completed.returncode == 0, (
            "`protean verify` must pass on a freshly generated project:\n"
            f"{completed.stdout}\n{completed.stderr}"
        )
        envelope = _parse_verify_json(completed.stdout)
        assert envelope["status"] == "pass"
        stages = envelope["data"]["stages"]
        assert envelope["data"]["verdict"] == "pass"
        for stage in ("init", "check", "tests"):
            assert stages[stage]["status"] == "pass", (
                f"`protean verify` stage {stage!r} must pass: {envelope}"
            )
        assert stages["tests"]["returncode"] == 0
        assert stages["tests"]["passed"] >= 1, (
            "`protean verify` must run at least one real test, not report "
            f"green on an empty suite: {envelope}"
        )


class TestRunVerifyCore:
    # ``protean new --from-model`` calls ``run_verify``. It returns the verdict and
    # exit code the ``verify`` command emits, prints nothing and never raises
    # ``typer.Exit``. The command tests above check the exit codes of the wrapper.

    def test_green_project_returns_pass_no_error_line(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "passing")
        result = run_verify(_CLEAN_DOMAIN, str(tests_dir))
        assert isinstance(result, VerifyResult)
        assert result.exit_code == 0
        assert result.status == "pass"
        assert result.error_line == ""
        assert all(
            result.stages[s]["status"] == "pass" for s in ("init", "check", "tests")
        )

    def test_init_failure_returns_code_3_without_raising(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        result = run_verify(_INIT_FAIL_DOMAIN, str(empty))
        assert result.exit_code == 3
        assert result.status == "fail"
        assert result.stages["init"]["status"] == "fail"
        assert "Domain failed to initialize" in result.error_line
        assert result.stages["check"]["status"] == "skipped"
        assert result.stages["tests"]["status"] == "skipped"

    def test_check_failure_returns_code_4(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        result = run_verify(_WARN_DOMAIN, str(empty))
        assert result.exit_code == 4
        assert result.status == "fail"
        assert result.stages["check"]["status"] == "fail"
        assert result.stages["check"]["counts"]["warnings"] > 0
        # The error line is set only when verify stops before check.
        assert result.error_line == ""

    def test_tests_failure_returns_code_5(self, tmp_path):
        tests_dir = _copy_test(tmp_path / "tests", "failing")
        result = run_verify(_CLEAN_DOMAIN, str(tests_dir))
        assert result.exit_code == 5
        assert result.status == "fail"
        assert result.stages["tests"]["status"] == "fail"
        assert result.stages["tests"]["failed"] == 1
        assert result.stages["check"]["status"] == "pass"

    def test_bad_path_is_a_usage_error_with_envelope_error(self, tmp_path):
        missing = tmp_path / "does-not-exist"
        result = run_verify(_CLEAN_DOMAIN, str(missing))
        assert result.exit_code == 2
        # The command writes envelope_error to ``data.error``.
        assert result.status == "error"
        assert "--path is not a directory" in result.error_line
        assert result.envelope_error == result.error_line
        assert result.stages["init"]["status"] == "skipped"
