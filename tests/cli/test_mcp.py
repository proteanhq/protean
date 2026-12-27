import json
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from protean.cli import app
from tests.shared import module_unavailable

runner = CliRunner()

# The tests replace ``build_server`` with a stand-in, so no stdio or HTTP server
# starts. ``tests/mcp`` covers the server itself.


def test_help_lists_the_tools():
    result = runner.invoke(app, ["mcp", "--help"])
    assert result.exit_code == 0
    for tool in ("validate", "check", "introspect", "explain", "scaffold"):
        assert tool in result.output


def test_default_transport_is_stdio():
    fake_server = MagicMock()
    with patch("protean.mcp.server.build_server", return_value=fake_server):
        result = runner.invoke(app, ["mcp"])

    assert result.exit_code == 0
    fake_server.run.assert_called_once_with()


def test_logs_are_routed_to_stderr_before_serving():
    # stdout is the JSON-RPC channel on stdio, so the command must route logging
    # to stderr up front, before any tool call imports a domain module.
    fake_server = MagicMock()
    with (
        patch("protean.mcp.server.build_server", return_value=fake_server),
        patch("protean.cli.mcp.route_logs_to_stderr") as route,
    ):
        result = runner.invoke(app, ["mcp"])

    assert result.exit_code == 0
    route.assert_called_once()


def test_log_routing_is_skipped_when_the_cli_already_configured_it():
    # A global --log-level configures logging in the root callback. The mcp command
    # passes log_already_configured=True, so route_logs_to_stderr keeps the
    # operator's configuration.
    fake_server = MagicMock()
    with (
        patch("protean.mcp.server.build_server", return_value=fake_server),
        patch("protean.cli.mcp.route_logs_to_stderr") as route,
    ):
        result = runner.invoke(app, ["--log-level", "DEBUG", "mcp"])

    assert result.exit_code == 0
    route.assert_called_once_with(log_already_configured=True)


def test_http_transport_passes_host_and_port():
    fake_server = MagicMock()
    with patch("protean.mcp.server.build_server", return_value=fake_server):
        result = runner.invoke(
            app, ["mcp", "--http", "--host", "0.0.0.0", "--port", "9999"]
        )

    assert result.exit_code == 0
    fake_server.run.assert_called_once_with(
        transport="streamable-http", host="0.0.0.0", port=9999
    )


def test_missing_extra_aborts_with_install_hint():
    with module_unavailable("mcp", reload=("protean.mcp.server",)):
        result = runner.invoke(app, ["mcp"])

    assert result.exit_code == 1
    assert "mcp" in result.output
    assert 'pip install "protean[mcp]"' in result.output


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ([], {}),
        (["--log-level", "ERROR"], {"level": "ERROR"}),
        (["--log-format", "json"], {"format": "json"}),
        (
            ["--log-level", "error", "--log-format", "json"],
            {"level": "ERROR", "format": "json"},
        ),
    ],
)
def test_the_logging_flags_reach_the_server(flags, expected):
    with patch("protean.mcp.server.build_server") as build_server:
        result = runner.invoke(app, [*flags, "mcp"])

    assert result.exit_code == 0
    build_server.assert_called_once_with(expected)


def test_the_log_config_file_reaches_the_server(tmp_path):
    config = {
        "version": 1,
        "disable_existing_loggers": False,
        "handlers": {"console": {"class": "logging.StreamHandler"}},
        "root": {"level": "ERROR", "handlers": ["console"]},
    }
    config_file = tmp_path / "logging.json"
    config_file.write_text(json.dumps(config), encoding="utf-8")

    with patch("protean.mcp.server.build_server") as build_server:
        result = runner.invoke(
            app, ["--log-config", str(config_file), "--log-level", "DEBUG", "mcp"]
        )

    assert result.exit_code == 0
    build_server.assert_called_once_with({"dict_config": config})
