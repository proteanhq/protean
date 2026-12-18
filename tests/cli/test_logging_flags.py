import json
import logging
import os
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from protean.cli import app
from tests.shared import change_working_directory_to, close_support_domains

runner = CliRunner()

# Rich/Typer styles the offending option name in error panels. Stripping ANSI
# escape codes keeps the substring assertions passing when CI forces color.
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


@pytest.fixture(autouse=True)
def _reset_path():
    original_path = sys.path[:]
    cwd = Path.cwd()
    yield
    close_support_domains()
    sys.path[:] = original_path
    os.chdir(cwd)


class TestLogLevelFlag:
    def test_log_level_flag_applies_to_server(self):
        change_working_directory_to("test7")

        with patch("protean.cli.Engine") as MockEngine:
            mock_engine = MockEngine.return_value
            mock_engine.exit_code = 0

            result = runner.invoke(
                app,
                ["--log-level", "DEBUG", "server", "--domain", "publishing7.py"],
            )

            assert result.exit_code == 0
            assert logging.getLogger().level == logging.DEBUG

    def test_log_level_warning(self):
        change_working_directory_to("test7")

        with patch("protean.cli.Engine") as MockEngine:
            mock_engine = MockEngine.return_value
            mock_engine.exit_code = 0

            result = runner.invoke(
                app,
                ["--log-level", "WARNING", "server", "--domain", "publishing7.py"],
            )

            assert result.exit_code == 0
            assert logging.getLogger().level == logging.WARNING

    def test_log_level_invalid_value(self):
        result = runner.invoke(app, ["--log-level", "BOGUS", "server"])

        assert result.exit_code != 0
        assert "Invalid log level" in result.output

    def test_log_level_case_insensitive(self):
        change_working_directory_to("test7")

        with patch("protean.cli.Engine") as MockEngine:
            mock_engine = MockEngine.return_value
            mock_engine.exit_code = 0

            result = runner.invoke(
                app,
                ["--log-level", "debug", "server", "--domain", "publishing7.py"],
            )

            assert result.exit_code == 0
            assert logging.getLogger().level == logging.DEBUG


class TestLogFormatFlag:
    def test_log_format_json_configures_json(self):
        import structlog

        change_working_directory_to("test7")
        # The structlog chain checked below then comes from this invocation.
        structlog.reset_defaults()

        with patch("protean.cli.Engine") as MockEngine:
            mock_engine = MockEngine.return_value
            mock_engine.exit_code = 0

            result = runner.invoke(
                app,
                [
                    "--log-format",
                    "json",
                    "server",
                    "--domain",
                    "publishing7.py",
                ],
            )

            assert result.exit_code == 0
            formatter = logging.getLogger().handlers[0].formatter
            assert isinstance(
                formatter.processors[-1], structlog.processors.JSONRenderer
            )
            processors = structlog.get_config()["processors"]
            assert (
                processors[-1] is structlog.stdlib.ProcessorFormatter.wrap_for_formatter
            )

    def test_log_format_invalid_value(self):
        result = runner.invoke(app, ["--log-format", "xml", "server"])

        assert result.exit_code != 0
        assert "Invalid log format" in result.output


class TestLogConfigFlag:
    @pytest.mark.no_test_domain
    def test_log_config_file_applied(self, tmp_path):
        change_working_directory_to("test7")

        # The dictConfig includes a handler, so Domain.init() sees root.handlers
        # and skips auto-configuration.
        custom_config = {
            "version": 1,
            "disable_existing_loggers": False,
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "level": "CRITICAL",
                    "stream": "ext://sys.stderr",
                },
            },
            "root": {"level": "CRITICAL", "handlers": ["console"]},
        }
        config_file = tmp_path / "log_config.json"
        config_file.write_text(json.dumps(custom_config))

        with patch("protean.cli.Engine") as MockEngine:
            mock_engine = MockEngine.return_value
            mock_engine.exit_code = 0

            result = runner.invoke(
                app,
                [
                    "--log-config",
                    str(config_file),
                    "server",
                    "--domain",
                    "publishing7.py",
                ],
            )

            assert result.exit_code == 0
            assert logging.getLogger().level == logging.CRITICAL

    def test_log_config_nonexistent_file(self):
        result = runner.invoke(
            app,
            ["--log-config", "/nonexistent/path.json", "server"],
        )

        assert result.exit_code != 0

    def test_log_config_oserror_on_read(self, tmp_path):
        # The file exists, so Typer's exists=True check passes. The patched
        # read_text then fails as it would on a permission error.
        config_file = tmp_path / "config.json"
        config_file.write_text("{}")

        with patch.object(
            type(config_file),
            "read_text",
            side_effect=PermissionError("Permission denied"),
        ):
            result = runner.invoke(
                app,
                ["--log-config", str(config_file), "server"],
            )

        assert result.exit_code == 2
        assert "Unable to read log config" in result.output

    def test_log_config_invalid_json(self, tmp_path):
        config_file = tmp_path / "bad.json"
        config_file.write_text("{ not valid json !!!")

        result = runner.invoke(
            app,
            ["--log-config", str(config_file), "server"],
        )

        assert result.exit_code == 2
        assert "Invalid JSON in log config" in result.output


class TestRemovedDebugFlag:
    def test_debug_flag_rejected(self):
        """``--log-level DEBUG`` replaces ``--debug``."""
        change_working_directory_to("test7")

        with patch("protean.cli.Engine") as MockEngine:
            mock_engine = MockEngine.return_value
            mock_engine.exit_code = 0

            result = runner.invoke(
                app,
                ["server", "--domain", "publishing7.py", "--debug"],
            )

            assert result.exit_code == 2
            assert re.search(
                r"No such option:? '?--debug'?", _ANSI_RE.sub("", result.output)
            )

    def test_env_log_level_debug_replaces_debug_flag(self):
        """PROTEAN_LOG_LEVEL=DEBUG sets the server bootstrap to DEBUG.

        The docs name this env var as the ``--debug`` replacement for multi-worker
        and reload runs. The bootstrap honors it instead of forcing
        INFO, so the supervisor's log listener passes worker DEBUG records through.
        """
        change_working_directory_to("test7")

        with (
            patch("protean.cli.Engine") as MockEngine,
            patch.dict(os.environ, {"PROTEAN_LOG_LEVEL": "DEBUG"}),
        ):
            mock_engine = MockEngine.return_value
            mock_engine.exit_code = 0

            result = runner.invoke(app, ["server", "--domain", "publishing7.py"])

            assert result.exit_code == 0
            assert logging.getLogger().level == logging.DEBUG

    def test_bootstrap_defaults_to_info_without_env(self, monkeypatch):
        monkeypatch.delenv("PROTEAN_LOG_LEVEL", raising=False)

        # The domain fails to load, so the command stops before the domain's own
        # logging configuration replaces the bootstrap handlers.

        result = runner.invoke(app, ["server", "--domain", "foobar"])

        assert result.exit_code != 0
        assert logging.getLogger().level == logging.INFO


class TestGlobalFlagsInHelpText:
    @staticmethod
    def _strip_ansi(text: str) -> str:
        return _ANSI_RE.sub("", text)

    def test_help_shows_log_level(self):
        result = runner.invoke(app, ["--help"])
        assert "--log-level" in self._strip_ansi(result.output)

    def test_help_shows_log_format(self):
        result = runner.invoke(app, ["--help"])
        assert "--log-format" in self._strip_ansi(result.output)

    def test_help_shows_log_config(self):
        result = runner.invoke(app, ["--help"])
        assert "--log-config" in self._strip_ansi(result.output)
