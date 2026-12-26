import asyncio
import json
import shutil
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from protean import __version__
from protean.mcp import tools
from protean.mcp.server import _as_tool, build_server

EXPECTED_TOOLS = {"validate", "check", "introspect", "explain", "scaffold"}


def _tools_by_name():
    server = build_server()
    return {tool.name: tool for tool in asyncio.run(server.list_tools())}


def test_server_is_stamped_with_the_framework_version():
    server = build_server()
    assert server.name == "protean"
    assert server.version == __version__
    assert server.instructions


def test_server_exposes_exactly_the_five_tools():
    assert set(_tools_by_name()) == EXPECTED_TOOLS


@pytest.mark.parametrize(
    "tool_name, expected_params",
    [
        ("validate", {"domain"}),
        ("check", {"domain"}),
        ("introspect", {"domain"}),
        ("explain", {"code"}),
        ("scaffold", {"element", "name", "project", "apply"}),
    ],
)
def test_each_tool_declares_its_input_schema(tool_name, expected_params):
    tool = _tools_by_name()[tool_name]
    properties = set((tool.input_schema or {}).get("properties", {}))
    assert properties == expected_params
    # The tool function's docstring reaches the client as the description.
    assert tool.description


def test_a_tool_call_round_trips_to_the_function():
    server = build_server()
    result = asyncio.run(server.call_tool("explain", {"code": "UNHANDLED_EVENT"}))
    assert result.is_error is False
    assert result.structured_content["code"] == "UNHANDLED_EVENT"


def test_a_caller_facing_error_becomes_a_tool_error():
    server = build_server()
    # call_tool re-raises the ToolError. Over the wire, the kernel renders it as
    # an error result that the model sees.
    with pytest.raises(ToolError, match="Unknown diagnostic code"):
        asyncio.run(server.call_tool("explain", {"code": "NOPE"}))


def test_the_authored_tools_declare_an_output_schema():
    # validate and explain return a fixed shape typed as TypedDicts, so the SDK
    # gives the client a structured output contract for them.
    by_name = _tools_by_name()
    for name in ("validate", "explain"):
        schema = by_name[name].output_schema
        assert schema and schema.get("properties"), name


def test_the_wrapper_only_translates_mcp_tool_error():
    # An McpToolError becomes a ToolError that the model sees. Any other
    # exception passes through unchanged, so the SDK logs it as a crash.
    def raises_mcp():
        raise tools.McpToolError("caller-facing")

    def raises_other():
        raise ValueError("real bug")

    with pytest.raises(ToolError, match="caller-facing"):
        _as_tool(raises_mcp)()

    with pytest.raises(ValueError, match="real bug"):
        _as_tool(raises_other)()


STRUCTLOG_WARNING = "STRUCTLOG_WARNING_2859"
STDLIB_WARNING = "STDLIB_WARNING_2859"
STDLIB_INFO = "STDLIB_INFO_2859"


def _dict_config(stream="ext://sys.stderr", **root):
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"marked": {"format": "CFGMARK %(message)s"}},
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "marked",
                "stream": stream,
            }
        },
        "root": {"level": "INFO", "handlers": ["console"], **root},
    }


@pytest.mark.no_test_domain
class TestReadToolsApplyTheServerLogging:
    """The process a read tool starts logs with the settings given to ``build_server``.

    ``capfd`` captures at the descriptor level, so it sees what that process
    writes.
    """

    @pytest.fixture(autouse=True)
    def development_environment(self, monkeypatch):
        # The ``test`` environment resolves to WARNING, which would hide the INFO line.
        monkeypatch.setenv("PROTEAN_ENV", "development")
        monkeypatch.delenv("PROTEAN_LOG_LEVEL", raising=False)

    @pytest.fixture
    def domain_path(self, tmp_path):
        module = tmp_path / "mcp_logging_2859.py"
        shutil.copyfile(Path(__file__).parent / "domains" / "logging_domain.py", module)
        return f"{module}:domain"

    def _stderr_lines(self, capfd, domain_path, settings, tool="check", **arguments):
        server = build_server(settings)
        capfd.readouterr()
        result = asyncio.run(
            server.call_tool(tool, {"domain": domain_path, **arguments})
        )
        assert result.is_error is False
        captured = capfd.readouterr()
        assert captured.out == ""
        return captured.err.splitlines()

    def _line_with(self, lines, message):
        matches = [line for line in lines if message in line]
        assert len(matches) == 1, lines
        return matches[0]

    @pytest.mark.parametrize("tool", ["check", "validate", "introspect"])
    def test_the_level_filters_import_time_warnings(self, tool, domain_path, capfd):
        shown = self._stderr_lines(capfd, domain_path, {"level": "WARNING"}, tool)
        self._line_with(shown, STRUCTLOG_WARNING)
        self._line_with(shown, STDLIB_WARNING)
        assert not [line for line in shown if STDLIB_INFO in line]

        hidden = self._stderr_lines(capfd, domain_path, {"level": "ERROR"}, tool)
        assert not [line for line in hidden if "_2859" in line]

    @pytest.mark.parametrize("tool", ["check", "validate", "introspect"])
    @pytest.mark.parametrize("stream", ["ext://sys.stderr", "ext://sys.stdout"])
    def test_a_dict_config_formats_import_time_lines(
        self, stream, tool, domain_path, capfd
    ):
        # A handler on ``sys.stdout`` also writes to stderr, because stdout
        # carries the JSON-RPC messages.
        log_kwargs = {"dict_config": _dict_config(stream)}

        lines = self._stderr_lines(capfd, domain_path, log_kwargs, tool)

        for message in (STRUCTLOG_WARNING, STDLIB_WARNING, STDLIB_INFO):
            assert self._line_with(lines, message).startswith("CFGMARK ")

    def test_the_json_format_writes_json_lines(self, domain_path, capfd):
        lines = self._stderr_lines(capfd, domain_path, {"format": "json"})

        for message in (STRUCTLOG_WARNING, STDLIB_WARNING):
            record = json.loads(self._line_with(lines, message))
            assert record["event"] == message
            assert record["level"] == "warning"

    @pytest.mark.parametrize("log_kwargs", [None, {}])
    def test_no_flag_shows_an_info_line(self, log_kwargs, domain_path, capfd):
        lines = self._stderr_lines(capfd, domain_path, log_kwargs)

        self._line_with(lines, STDLIB_INFO)

    def test_a_client_cannot_change_the_logging(self, domain_path, capfd):
        lines = self._stderr_lines(
            capfd, domain_path, {"level": "ERROR"}, log_kwargs={"level": "DEBUG"}
        )

        assert not [line for line in lines if "_2859" in line]

    def test_a_logging_setup_that_fails_is_a_tool_error(
        self, domain_path, tmp_path, monkeypatch
    ):
        # The filter module breaks after the server has started.
        (tmp_path / "mcp_broken_filter_2859.py").write_text(
            "this is not python(\n", encoding="utf-8"
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        config = _dict_config(filters=["broken"])
        config["filters"] = {"broken": {"()": "mcp_broken_filter_2859.Filter"}}
        server = build_server({"dict_config": config})

        with pytest.raises(
            ToolError,
            match=r"Error configuring logging: .*'broken'.*was never closed",
        ):
            asyncio.run(server.call_tool("check", {"domain": domain_path}))
