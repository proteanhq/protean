import atexit
import os
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from tests.shared import (
    change_working_directory_to,
    close_support_domains,
    module_unavailable,
)

runner = CliRunner()


@pytest.fixture(autouse=True)
def _close_loaded_domains():
    """Close the domain each test loads, so the next load can claim its folder."""
    yield
    close_support_domains()


@pytest.fixture(autouse=True)
def _close_shells(monkeypatch):
    """Close every IPython shell a test starts when that test ends.

    Each ``InteractiveShellEmbed`` registers an atexit hook that resets the
    shell. The reset runs a full ``gc.collect()``. Hooks left to run at exit
    keep every shell and its domain alive for the whole session. They then
    collect the leftover heap once per shell, which adds about a second per
    shell to the suite's exit.
    """
    try:
        from IPython.terminal.embed import (  # noqa: T100  # protean shell embeds IPython on purpose
            InteractiveShellEmbed,
        )
    except ImportError:
        yield
        return

    created: list[InteractiveShellEmbed] = []
    real_init = InteractiveShellEmbed.__init__

    def tracking_init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        created.append(self)

    monkeypatch.setattr(InteractiveShellEmbed, "__init__", tracking_init)

    yield

    for shell in created:
        atexit.unregister(shell.atexit_operations)
        shell.atexit_operations()
    InteractiveShellEmbed.clear_instance()


def test_shell_without_shell_extra_reports_actionable_error():
    """The import guard runs before the domain loads, so the test needs no domain."""
    with module_unavailable("IPython"):
        result = runner.invoke(app, ["shell"])

    assert result.exit_code == 1
    assert "IPython" in result.output
    assert 'pip install "protean[shell]"' in result.output


class TestShellCommand:
    @pytest.fixture(autouse=True)
    def reset_path(self):
        original_path = sys.path[:]
        cwd = Path.cwd()

        yield

        sys.path[:] = original_path
        os.chdir(cwd)

    def test_shell_command_success(self):
        change_working_directory_to("test7")

        args = ["shell", "--domain", "publishing7.py"]

        result = runner.invoke(app, args)

        assert result.exit_code == 0

    def test_shell_command_with_no_explicit_domain_and_domain_py_file(self):
        change_working_directory_to("test10")

        args = ["shell"]

        result = runner.invoke(app, args)

        assert result.exit_code == 0

    def test_shell_command_with_no_explicit_domain_and_subdomain_py_file(self):
        change_working_directory_to("test11")

        args = ["shell"]

        result = runner.invoke(app, args)

        assert result.exit_code == 0

    def test_shell_command_with_domain_attribute_name_as_domain(self):
        change_working_directory_to("test1")

        args = ["shell", "--domain", "basic"]

        result = runner.invoke(app, args)

        assert result.exit_code == 0

    def test_shell_command_with_domain_attribute_name_as_subdomain(self):
        change_working_directory_to("test12")

        args = ["shell", "--domain", "foo12"]

        result = runner.invoke(app, args)

        assert result.exit_code == 0

    def test_shell_command_raises_no_domain_exception_when_no_domain_is_found(self):
        args = ["shell", "--domain", "foobar"]

        result = runner.invoke(app, args, catch_exceptions=False)
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert "Aborted" in result.output

    def test_shell_command_aborts_when_derive_domain_returns_none(self):
        from unittest.mock import patch

        with patch("protean.cli.shell.derive_domain", return_value=None):
            result = runner.invoke(app, ["shell", "--domain", "dummy"])
            assert result.exit_code == 1
            assert "Aborted" in result.output

    def test_shell_command_with_traverse_option(self):
        change_working_directory_to("test7")

        args = ["shell", "--domain", "publishing7.py", "--traverse"]

        result = runner.invoke(app, args)

        assert "Traversing directory to load all modules..." in result.stdout
