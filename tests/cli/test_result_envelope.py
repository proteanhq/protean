from __future__ import annotations

import json
import shutil
import sys
import threading
from pathlib import Path

import pytest
from jsonschema import ValidationError, validate
from typer.testing import CliRunner

from protean.cli import app
from protean.cli import result as result_module
from protean.cli.result import (
    ENVELOPE_VERSION,
    EXIT_FAILURE,
    EXIT_OK,
    EXIT_USAGE,
    build_envelope,
    describe_exception,
    load_envelope_schema,
    print_error,
    stdout_to_stderr,
)

# The tests build their own domains and projects, so the autouse test domain
# fixture would only add an unused Domain per test.
pytestmark = pytest.mark.no_test_domain

runner = CliRunner()

_CLEAN_DOMAIN = "tests/support/domains/test19/domain19.py:domain"
# A domain whose check reports warnings (findings failure).
_WARN_DOMAIN = "tests/support/domains/test25/domain25.py:domain"
# A domain with a structural error surfaced by ``check`` (findings failure).
_CHECK_ERR_DOMAIN = "tests/support/domains/test26/domain26.py:domain"

HERE = Path(__file__).parent


@pytest.fixture(scope="module")
def schema() -> dict:
    return load_envelope_schema()


def _sole_json_object(stdout: str) -> dict:
    """Decode ``stdout`` as exactly one JSON object with nothing after it.

    A log line leaked before the object, or a second object after it, fails the
    decode.
    """
    decoder = json.JSONDecoder()
    obj, end = decoder.raw_decode(stdout.lstrip())
    assert stdout.lstrip()[end:].strip() == "", (
        f"stdout carried more than one JSON object:\n{stdout!r}"
    )
    assert isinstance(obj, dict), f"stdout was not a JSON object: {stdout!r}"
    return obj


class _UnprintableError(Exception):
    def __str__(self) -> str:
        raise ValueError("__str__ fails")


class TestDescribeException:
    def test_names_the_type_and_message(self):
        assert describe_exception(RuntimeError("boom")) == "RuntimeError: boom"

    def test_names_only_the_type_for_an_empty_message(self):
        assert describe_exception(RuntimeError()) == "RuntimeError"

    def test_names_only_the_type_when_str_raises(self):
        assert describe_exception(_UnprintableError()) == "_UnprintableError"


class TestPrintError:
    def test_keeps_a_long_message_on_one_line(self, capsys, monkeypatch):
        # The suite sets ``COLUMNS=1000``, so narrow the console to make rich
        # wrap a line that ``soft_wrap`` does not protect.
        monkeypatch.setattr(result_module._ERR_CONSOLE, "_width", 40)
        message = ("the domain failed to load " * 5).strip()
        assert len(message) > 40

        print_error(message)

        captured = capsys.readouterr()
        assert captured.err == f"Error: {message}\n"
        assert captured.out == ""


class TestEnvelopeHelpers:
    def test_build_envelope_has_the_four_contract_keys(self):
        env = build_envelope(
            status="pass",
            data={"anything": 1},
            diagnostics=[],
        )
        assert env == {
            "version": ENVELOPE_VERSION,
            "status": "pass",
            "data": {"anything": 1},
            "diagnostics": [],
        }

    def test_build_envelope_copies_diagnostics(self):
        diags = [{"code": "X", "level": "warning", "message": "m"}]
        env = build_envelope(status="fail", data={}, diagnostics=diags)
        diags.append({"code": "Y", "level": "info", "message": "n"})
        assert len(env["diagnostics"]) == 1

    def test_exit_constants_are_the_convention(self):
        assert (EXIT_OK, EXIT_FAILURE, EXIT_USAGE) == (0, 1, 2)

    def test_a_built_envelope_validates(self, schema):
        env = build_envelope(
            status="fail",
            data={"detail": "here"},
            diagnostics=[{"code": "C", "level": "error", "message": "boom"}],
        )
        validate(env, schema)

    def test_missing_top_level_key_is_rejected(self, schema):
        bad = {"version": "0.1.0", "status": "pass", "diagnostics": []}
        with pytest.raises(ValidationError):
            validate(bad, schema)

    def test_unknown_status_is_rejected(self, schema):
        bad = build_envelope(status="pass", data={}, diagnostics=[])
        bad["status"] = "warn"  # The schema's status enum has no "warn".
        with pytest.raises(ValidationError):
            validate(bad, schema)

    def test_extra_top_level_key_is_rejected(self, schema):
        bad = build_envelope(status="pass", data={}, diagnostics=[])
        bad["extra"] = "nope"
        with pytest.raises(ValidationError):
            validate(bad, schema)

    def test_non_object_data_is_rejected(self, schema):
        bad = build_envelope(status="pass", data={}, diagnostics=[])
        bad["data"] = "not an object"
        with pytest.raises(ValidationError):
            validate(bad, schema)

    @pytest.mark.parametrize(
        "diag",
        [
            {"level": "error", "message": "m"},
            {"code": "C", "message": "m"},
            {"code": "C", "level": "error"},
            {"code": "", "level": "error", "message": "m"},
            {"code": "C", "level": "fatal", "message": "m"},
        ],
    )
    def test_malformed_diagnostic_is_rejected(self, schema, diag):
        bad = build_envelope(status="fail", data={}, diagnostics=[diag])
        with pytest.raises(ValidationError):
            validate(bad, schema)


class TestCheckEnvelopeConformance:
    def test_clean_domain_validates_and_passes(self, schema):
        result = runner.invoke(app, ["check", "-d", _CLEAN_DOMAIN, "-f", "json"])
        assert result.exit_code == EXIT_OK
        env = _sole_json_object(result.stdout)
        validate(env, schema)
        assert env["status"] == "pass"
        assert env["data"]["counts"]["errors"] == 0
        assert env["diagnostics"] == []

    def test_warn_domain_validates_and_fails(self, schema):
        result = runner.invoke(app, ["check", "-d", _WARN_DOMAIN, "-f", "json"])
        assert result.exit_code == EXIT_FAILURE
        env = _sole_json_object(result.stdout)
        validate(env, schema)
        assert env["status"] == "fail"
        assert len(env["diagnostics"]) > 0
        assert any(d["level"] == "warning" for d in env["diagnostics"])

    def test_error_domain_validates_and_fails(self, schema):
        result = runner.invoke(app, ["check", "-d", _CHECK_ERR_DOMAIN, "-f", "json"])
        assert result.exit_code == EXIT_FAILURE
        env = _sole_json_object(result.stdout)
        validate(env, schema)
        assert env["status"] == "fail"
        assert env["data"]["counts"]["errors"] > 0

    def test_load_failure_validates_with_error_status(self, schema):
        result = runner.invoke(app, ["check", "-d", "nonexistent.module", "-f", "json"])
        assert result.exit_code == EXIT_USAGE
        env = _sole_json_object(result.stdout)
        validate(env, schema)
        assert env["status"] == "error"
        # The error path emits the envelope in place of a Rich red line, so stdout
        # carries no markup.
        assert "[red]" not in result.stdout
        assert "Error loading Protean domain" in env["data"]["error"]


class TestVerifyEnvelopeConformance:
    def _write_tests(self, tmp_path: Path) -> Path:
        tests_dir = tmp_path / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(
            HERE / "child_checks" / "passing.py", tests_dir / "test_sample.py"
        )
        return tests_dir

    def test_green_validates_and_passes(self, schema, tmp_path):
        tests_dir = self._write_tests(tmp_path)
        result = runner.invoke(
            app, ["verify", "-d", _CLEAN_DOMAIN, "--path", str(tests_dir), "--json"]
        )
        assert result.exit_code == EXIT_OK
        env = _sole_json_object(result.stdout)
        validate(env, schema)
        assert env["status"] == "pass"
        assert env["data"]["verdict"] == "pass"

    def test_check_failure_validates_and_fails(self, schema, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        result = runner.invoke(
            app, ["verify", "-d", _WARN_DOMAIN, "--path", str(empty), "--json"]
        )
        assert result.exit_code == 4
        env = _sole_json_object(result.stdout)
        validate(env, schema)
        assert env["status"] == "fail"
        # The check-stage diagnostics surface at the envelope's top level.
        assert len(env["diagnostics"]) > 0

    def test_usage_error_validates_with_error_status(self, schema):
        result = runner.invoke(app, ["verify", "-d", "nonexistent.module", "--json"])
        assert result.exit_code == EXIT_USAGE
        env = _sole_json_object(result.stdout)
        validate(env, schema)
        assert env["status"] == "error"
        assert "[red]" not in result.stdout


class TestMachineOutputCleanStdout:
    def test_check_json_stdout_is_one_object_with_error_suppressed(self):
        result = runner.invoke(app, ["check", "-d", "nonexistent.module", "-f", "json"])
        _sole_json_object(result.stdout)
        # Under --json the CLI prints no Rich red line to stdout or stderr, so
        # stdout carries only the envelope.
        assert "[red]" not in result.stdout

    def test_check_rich_load_error_goes_to_stderr_not_stdout(self):
        result = runner.invoke(app, ["check", "-d", "nonexistent.module"])
        assert result.exit_code == EXIT_USAGE
        assert result.stdout.strip() == ""
        assert "Error loading Protean domain" in result.stderr

    def test_check_warn_json_stdout_is_pure(self):
        # Init and check may log on this path.
        result = runner.invoke(app, ["check", "-d", _WARN_DOMAIN, "-f", "json"])
        env = _sole_json_object(result.stdout)
        assert env["status"] == "fail"

    def test_check_json_stdout_clean_when_domain_logs(self, tmp_path, schema):
        marker = "LEAKY_LOG_LINE_1329"
        dom = tmp_path / "logging_domain.py"
        shutil.copyfile(HERE / "domains" / "check_logs_on_import.py", dom)
        result = runner.invoke(app, ["check", "-d", f"{dom}:domain", "-f", "json"])
        env = _sole_json_object(result.stdout)
        validate(env, schema)
        assert marker not in result.stdout
        # Protean routes its console handler to stderr. The log line has to reach
        # it, or the assertion above proves nothing.
        assert marker in result.stderr


class TestRouteLogsToStderrRespectsLogConfig:
    """``check`` and ``verify`` skip ``configure_logging()`` when ``CTX_LOG_CONFIGURED`` is set.

    An unguarded ``route_logs_to_stderr`` rebuilds the root logger's handlers.
    That rebuild discards the ``--log-config``, ``--log-level`` or
    ``--log-format`` setup that the CLI callback applied. ``server`` and ``observatory`` use the same guard.
    """

    @staticmethod
    def _log_config_path(tmp_path: Path) -> Path:
        path = tmp_path / "logconf.json"
        path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "disable_existing_loggers": False,
                    "handlers": {"custom": {"class": "logging.NullHandler"}},
                    "root": {"handlers": ["custom"], "level": "DEBUG"},
                }
            )
        )
        return path

    def test_check_with_log_config_does_not_reconfigure(self, tmp_path, monkeypatch):
        import protean.utils.logging as logging_module

        calls = []
        monkeypatch.setattr(
            logging_module,
            "configure_logging",
            lambda *a, **kw: calls.append((a, kw)),
        )
        log_config = self._log_config_path(tmp_path)
        result = runner.invoke(
            app,
            [
                "--log-config",
                str(log_config),
                "check",
                "-d",
                "nonexistent.module",
                "-f",
                "json",
            ],
        )
        assert result.exit_code == EXIT_USAGE
        # The CLI callback binds its own call at import time, so the spy sees only
        # the lazily imported call in route_logs_to_stderr.
        assert calls == []

    def test_verify_with_log_config_does_not_reconfigure(self, tmp_path, monkeypatch):
        import protean.utils.logging as logging_module

        calls = []
        monkeypatch.setattr(
            logging_module,
            "configure_logging",
            lambda *a, **kw: calls.append((a, kw)),
        )
        log_config = self._log_config_path(tmp_path)
        result = runner.invoke(
            app,
            [
                "--log-config",
                str(log_config),
                "verify",
                "-d",
                "nonexistent.module",
                "--json",
            ],
        )
        assert result.exit_code == EXIT_USAGE
        assert calls == []

    def test_verify_without_log_config_still_configures(self, monkeypatch):
        import protean.utils.logging as logging_module

        calls = []
        monkeypatch.setattr(
            logging_module,
            "configure_logging",
            lambda *a, **kw: calls.append((a, kw)),
        )
        result = runner.invoke(app, ["verify", "-d", "nonexistent.module", "--json"])
        assert result.exit_code == EXIT_USAGE
        assert len(calls) == 1


class TestStdoutToStderr:
    def test_a_write_inside_the_block_reaches_stderr(self, capsys):
        with stdout_to_stderr():
            print("inside")
        print("outside")

        captured = capsys.readouterr()
        assert captured.out == "outside\n"
        assert captured.err == "inside\n"

    def test_stdout_is_restored_after_a_normal_exit(self):
        original = sys.stdout
        with stdout_to_stderr():
            assert sys.stdout is sys.stderr
        assert sys.stdout is original

    def test_stdout_is_restored_when_the_body_raises(self):
        original = sys.stdout
        with pytest.raises(RuntimeError, match="boom"):
            with stdout_to_stderr():
                raise RuntimeError("boom")
        assert sys.stdout is original

    def test_overlapping_blocks_in_two_threads_restore_stdout(self):
        # Without serialization, thread B saves the stderr that thread A put in
        # place and restores it after A has exited, leaving stdout on stderr.
        original = sys.stdout
        a_inside = threading.Event()
        a_left = threading.Event()
        b_inside = threading.Event()

        def first():
            with stdout_to_stderr():
                a_inside.set()
                # With the lock, B cannot enter, so this waits out the timeout.
                b_inside.wait(timeout=0.3)
            a_left.set()

        def second():
            a_inside.wait()
            with stdout_to_stderr():
                b_inside.set()
                a_left.wait(timeout=5)

        threads = [threading.Thread(target=first), threading.Thread(target=second)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        assert sys.stdout is original

    def test_a_nested_block_in_the_same_thread_does_not_deadlock(self, capsys):
        with stdout_to_stderr():
            with stdout_to_stderr():
                print("nested")
        print("outside")

        captured = capsys.readouterr()
        assert captured.out == "outside\n"
        assert captured.err == "nested\n"
