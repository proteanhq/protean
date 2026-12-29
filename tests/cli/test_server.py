import os
import re
import sys
from pathlib import Path
from unittest.mock import ANY, MagicMock, patch

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.exceptions import NoDomainException
from protean.server.engine import Engine
from protean.server.supervisor import _worker_entry
from tests.shared import change_working_directory_to, close_support_domains

runner = CliRunner()

# Rich and Typer style the option name in error panels, and CI forces colour,
# so the tests strip ANSI codes before they match substrings.
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class TestServerCommand:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()

        yield

        close_support_domains()
        sys.path[:] = original_path
        os.chdir(cwd)

    def test_server_with_invalid_domain(self):
        """Test that the server command fails when domain is not provided."""
        args = ["server", "--domain", "foobar"]
        result = runner.invoke(app, args)
        assert result.exit_code != 0
        assert isinstance(result.exception, SystemExit)
        assert "Aborted" in result.output

    def test_server_with_valid_domain(self):
        change_working_directory_to("test7")

        with patch.object(Engine, "run", return_value=None) as mock_run:
            args = ["server", "--domain", "publishing7.py"]
            result = runner.invoke(app, args)

            assert result.exit_code == 0
            mock_run.assert_called_once()

    def test_server_initializes_domain(self):
        change_working_directory_to("test7")

        mock_domain = MagicMock()
        mock_domain.config = {}
        mock_domain.has_outbox = False
        mock_domain.brokers = {"default": MagicMock()}

        with patch(
            "protean.cli.derive_domain", return_value=mock_domain
        ) as mock_derive_domain:
            with patch("protean.server.engine.Engine.run") as mock_engine_run:
                args = ["server", "--domain", "publishing7.py"]
                result = runner.invoke(app, args)

                assert result.exit_code == 0
                mock_derive_domain.assert_called_once_with("publishing7.py")
                mock_engine_run.assert_called_once()

    def test_server_start_successfully(self):
        change_working_directory_to("test7")

        args = ["shell", "--domain", "publishing7.py"]

        result = runner.invoke(app, args)

        assert result.exit_code == 0

    def test_server_handles_no_domain_exception(self):
        with patch(
            "protean.cli.derive_domain",
            side_effect=NoDomainException("Domain not found"),
        ):
            args = ["server", "--domain", "invalid_domain.py"]
            result = runner.invoke(app, args)

            assert result.exit_code != 0
            assert "Error loading Protean domain: Domain not found" in result.output
            assert isinstance(result.exception, SystemExit)

    def test_server_runs_in_test_mode(self):
        change_working_directory_to("test7")

        with patch("protean.cli.Engine") as MockEngine:
            mock_engine_instance = MockEngine.return_value
            mock_engine_instance.exit_code = 0

            args = ["server", "--domain", "publishing7.py", "--test-mode"]
            result = runner.invoke(app, args)

            assert result.exit_code == 0
            mock_engine_instance.run.assert_called_once()
            MockEngine.assert_called_once_with(ANY, test_mode=True)

    def test_server_debug_flag_removed(self):
        change_working_directory_to("test7")

        args = ["server", "--domain", "publishing7.py", "--debug"]
        result = runner.invoke(app, args)

        # Click exits 2 on a usage error. The CLI returns another non-zero code for
        # a domain-load failure.
        assert result.exit_code == 2
        assert re.search(
            r"No such option:? '?--debug'?", _ANSI_RE.sub("", result.output)
        )

    def test_server_raises_system_exit_on_error_in_run(self):
        change_working_directory_to("test7")

        with patch("protean.cli.Engine.run", side_effect=SystemExit(1)):
            args = ["server", "--domain", "publishing7.py"]
            result = runner.invoke(app, args)

            assert result.exit_code == 1
            assert isinstance(result.exception, SystemExit)

    def test_server_raises_typer_exit_on_non_zero_exit_code_in_run(self):
        change_working_directory_to("test7")

        expected_exit_code = 42

        mock_engine = MagicMock()
        mock_engine.exit_code = expected_exit_code

        with patch("protean.cli.Engine", return_value=mock_engine):
            args = ["server", "--domain", "publishing7.py"]
            result = runner.invoke(app, args)

            assert result.exit_code == expected_exit_code
            assert isinstance(result.exception, SystemExit)

    def test_server_aborts_with_zero_workers(self):
        args = ["server", "--domain", "publishing7.py", "--workers", "0"]
        result = runner.invoke(app, args)
        assert result.exit_code != 0
        assert "Error: --workers must be >= 1" in result.output

    def test_server_aborts_with_negative_workers(self):
        args = ["server", "--domain", "publishing7.py", "--workers", "-1"]
        result = runner.invoke(app, args)
        assert result.exit_code != 0
        assert "Error: --workers must be >= 1" in result.output

    def test_server_multi_worker_invokes_supervisor(self):
        change_working_directory_to("test7")

        with patch("protean.server.supervisor.Supervisor") as MockSupervisor:
            mock_supervisor = MockSupervisor.return_value
            mock_supervisor.exit_code = 0

            args = ["server", "--domain", "publishing7.py", "--workers", "2"]
            result = runner.invoke(app, args)

            assert result.exit_code == 0
            MockSupervisor.assert_called_once_with(
                domain_path="publishing7.py",
                num_workers=2,
                test_mode=False,
                acknowledge_event_store_risk=False,
                log_level=None,
                log_format=None,
                log_config=None,
            )
            mock_supervisor.run.assert_called_once()

    def test_server_multi_worker_exit_code_propagated(self):
        change_working_directory_to("test7")

        with patch("protean.server.supervisor.Supervisor") as MockSupervisor:
            mock_supervisor = MockSupervisor.return_value
            mock_supervisor.exit_code = 3

            args = ["server", "--domain", "publishing7.py", "--workers", "2"]
            result = runner.invoke(app, args)

            assert result.exit_code == 3

    def test_server_multi_worker_refuses_event_store_domain(self):
        change_working_directory_to("test31")

        # Supervisor is patched, so a missing guard would still look like a success.
        # The guard has to stop the command before it builds Supervisor.
        with patch("protean.server.supervisor.Supervisor") as MockSupervisor:
            args = ["server", "--domain", "event_store_domain.py", "--workers", "2"]
            result = runner.invoke(app, args)

            assert result.exit_code != 0
            assert "OrderEventHandler" in result.output
            assert "single-writer" in result.output
            assert "--allow-event-store-multiworker" in result.output
            MockSupervisor.assert_not_called()

    def test_server_multi_worker_event_store_override_proceeds(self):
        change_working_directory_to("test31")

        with patch("protean.server.supervisor.Supervisor") as MockSupervisor:
            mock_supervisor = MockSupervisor.return_value
            mock_supervisor.exit_code = 0

            args = [
                "server",
                "--domain",
                "event_store_domain.py",
                "--workers",
                "2",
                "--allow-event-store-multiworker",
            ]
            result = runner.invoke(app, args)

            assert result.exit_code == 0
            MockSupervisor.assert_called_once_with(
                domain_path="event_store_domain.py",
                num_workers=2,
                test_mode=False,
                acknowledge_event_store_risk=True,
                log_level=None,
                log_format=None,
                log_config=None,
            )
            mock_supervisor.run.assert_called_once()

    def test_server_multi_worker_stream_domain_proceeds(self):
        change_working_directory_to("test31_stream")

        with patch("protean.server.supervisor.Supervisor") as MockSupervisor:
            mock_supervisor = MockSupervisor.return_value
            mock_supervisor.exit_code = 0

            args = ["server", "--domain", "stream_domain.py", "--workers", "2"]
            result = runner.invoke(app, args)

            assert result.exit_code == 0
            MockSupervisor.assert_called_once_with(
                domain_path="stream_domain.py",
                num_workers=2,
                test_mode=False,
                acknowledge_event_store_risk=False,
                log_level=None,
                log_format=None,
                log_config=None,
            )
            mock_supervisor.run.assert_called_once()

    def test_server_multi_worker_defer_guard_init_failures(self):
        """Guard init failures are deferred to workers, matching Supervisor."""
        mock_domain = MagicMock()
        mock_domain.init.side_effect = RuntimeError("db unavailable")

        with patch("protean.cli.derive_domain", return_value=mock_domain):
            with patch("protean.server.supervisor.Supervisor") as MockSupervisor:
                mock_supervisor = MockSupervisor.return_value
                mock_supervisor.exit_code = 0

                args = ["server", "--domain", "publishing7.py", "--workers", "2"]
                result = runner.invoke(app, args)

                assert result.exit_code == 0
                MockSupervisor.assert_called_once_with(
                    domain_path="publishing7.py",
                    num_workers=2,
                    test_mode=False,
                    acknowledge_event_store_risk=False,
                    log_level=None,
                    log_format=None,
                    log_config=None,
                )
                mock_supervisor.run.assert_called_once()
                mock_domain.close.assert_not_called()

    def test_server_single_worker_event_store_domain_unaffected(self):
        change_working_directory_to("test31")

        with patch.object(Engine, "run", return_value=None) as mock_run:
            args = ["server", "--domain", "event_store_domain.py"]
            result = runner.invoke(app, args)

            assert result.exit_code == 0
            mock_run.assert_called_once()

    def test_server_reload_invokes_reloader(self):
        change_working_directory_to("test7")

        with patch("protean.server.reloader.Reloader") as MockReloader:
            mock_reloader = MockReloader.return_value
            mock_reloader.exit_code = 0

            args = ["server", "--domain", "publishing7.py", "--reload"]
            result = runner.invoke(app, args)

            assert result.exit_code == 0
            MockReloader.assert_called_once_with(
                domain_path="publishing7.py",
                test_mode=False,
                log_level=None,
                log_format=None,
                log_config=None,
            )
            mock_reloader.run.assert_called_once()

    def test_server_reload_exit_code_propagated(self):
        change_working_directory_to("test7")

        with patch("protean.server.reloader.Reloader") as MockReloader:
            mock_reloader = MockReloader.return_value
            mock_reloader.exit_code = 5

            args = ["server", "--domain", "publishing7.py", "--reload"]
            result = runner.invoke(app, args)

            assert result.exit_code == 5

    def test_server_reload_forwards_test_mode(self):
        change_working_directory_to("test7")

        with patch("protean.server.reloader.Reloader") as MockReloader:
            mock_reloader = MockReloader.return_value
            mock_reloader.exit_code = 0

            args = [
                "server",
                "--domain",
                "publishing7.py",
                "--reload",
                "--test-mode",
            ]
            result = runner.invoke(app, args)

            assert result.exit_code == 0
            MockReloader.assert_called_once_with(
                domain_path="publishing7.py",
                test_mode=True,
                log_level=None,
                log_format=None,
                log_config=None,
            )

    def test_server_reload_rejects_debug_flag(self):
        change_working_directory_to("test7")

        with patch("protean.server.reloader.Reloader") as MockReloader:
            args = [
                "server",
                "--domain",
                "publishing7.py",
                "--reload",
                "--debug",
            ]
            result = runner.invoke(app, args)

            assert result.exit_code == 2
            assert re.search(
                r"No such option:? '?--debug'?", _ANSI_RE.sub("", result.output)
            )
            MockReloader.assert_not_called()

    def test_server_reload_rejects_multiple_workers(self):
        args = [
            "server",
            "--domain",
            "publishing7.py",
            "--reload",
            "--workers",
            "2",
        ]
        result = runner.invoke(app, args)

        assert result.exit_code != 0
        assert "--reload cannot be combined with --workers > 1" in result.output

    def test_server_reload_missing_watchfiles_aborts(self):
        change_working_directory_to("test7")

        import builtins
        import sys

        real_import = builtins.__import__

        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "watchfiles" or name.startswith("watchfiles."):
                raise ModuleNotFoundError(
                    "No module named 'watchfiles'", name="watchfiles"
                )
            return real_import(name, globals, locals, fromlist, level)

        # Drop the cached reloader module, so the re-import runs
        # ``from watchfiles import ...`` again and the fake import fails it
        # with ``name='watchfiles'``.
        cached_reloader = sys.modules.pop("protean.server.reloader", None)
        try:
            with patch("builtins.__import__", side_effect=fake_import):
                args = ["server", "--domain", "publishing7.py", "--reload"]
                result = runner.invoke(app, args)

            assert result.exit_code != 0
            assert "watchfiles" in result.output
        finally:
            if cached_reloader is not None:
                sys.modules["protean.server.reloader"] = cached_reloader

    def test_server_reload_reraises_unrelated_import_errors(self):
        change_working_directory_to("test7")

        # The missing module is ``some_other_pkg``, so the CLI re-raises the
        # original error and prints no install hint.
        masked = {
            "protean.server.reloader": None,
            "some_other_pkg": None,
        }

        def fake_import(name, *args, **kwargs):
            if name == "protean.server.reloader":
                raise ModuleNotFoundError(
                    "No module named 'some_other_pkg'", name="some_other_pkg"
                )
            return real_import(name, *args, **kwargs)

        import builtins

        real_import = builtins.__import__

        with (
            patch.dict("sys.modules", masked),
            patch("builtins.__import__", side_effect=fake_import),
        ):
            args = ["server", "--domain", "publishing7.py", "--reload"]
            result = runner.invoke(app, args)

            assert result.exit_code != 0
            assert "watchfiles" not in result.output
            assert isinstance(result.exception, ModuleNotFoundError)

    def test_single_worker_reads_drain_timeout_from_config(self):
        change_working_directory_to("test_drain")

        captured = {}

        def fake_run(self):
            captured["drain_timeout"] = self.drain_timeout

        with patch.object(Engine, "run", fake_run):
            args = ["server", "--domain", "drain_domain.py"]
            result = runner.invoke(app, args)

        assert result.exit_code == 0
        # ``tests/support/domains/test_drain/domain.toml`` sets ``drain_timeout = 3``.
        assert captured["drain_timeout"] == 3.0

    def test_worker_entry_reads_drain_timeout_from_config(self):
        change_working_directory_to("test_drain")

        captured = {}

        def fake_run(self):
            captured["drain_timeout"] = self.drain_timeout

        with patch.object(Engine, "run", fake_run):
            with pytest.raises(SystemExit) as exc_info:
                _worker_entry(
                    "drain_domain.py",
                    test_mode=True,
                    worker_id=0,
                )

        assert exc_info.value.code == 0
        # Each worker reads the same ``domain.toml`` key as the single-worker path.
        assert captured["drain_timeout"] == 3.0
