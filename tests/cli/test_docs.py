import sys
from unittest.mock import patch

from typer.testing import CliRunner

from protean.cli.docs import app


def test_main():
    runner = CliRunner()
    result = runner.invoke(app)

    # `no_args_is_help=True` prints the help and exits with code 2.
    assert result.exit_code == 2


def test_callback_function():
    runner = CliRunner()
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0


@patch("protean.cli.docs.subprocess.call")
def test_preview_command(mock_subprocess_call):
    runner = CliRunner()
    result = runner.invoke(app, ["preview"])

    mock_subprocess_call.assert_called_once_with(
        [
            sys.executable,
            "-m",
            "mkdocs",
            "serve",
            "--livereload",
            "--dev-addr=0.0.0.0:8000",
        ]
    )
    assert result.exit_code == 0


@patch("protean.cli.docs.subprocess.call")
def test_preview_command_keyboard_interrupt(mock_subprocess_call):
    mock_subprocess_call.side_effect = KeyboardInterrupt()

    runner = CliRunner()
    result = runner.invoke(app, ["preview"])

    mock_subprocess_call.assert_called_once_with(
        [
            sys.executable,
            "-m",
            "mkdocs",
            "serve",
            "--livereload",
            "--dev-addr=0.0.0.0:8000",
        ]
    )
    assert result.exit_code == 0
