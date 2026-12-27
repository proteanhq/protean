import asyncio
import importlib.util
import json
import logging
import os
import py_compile
import shutil
import sys
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from protean import __version__
from protean.mcp import tools
from protean.mcp.server import _as_tool, build_server

DOMAINS = Path(__file__).parent / "domains"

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


@pytest.mark.no_test_domain
@pytest.mark.parametrize("tool_name", ["validate", "check", "introspect"])
def test_each_read_tool_returns_its_own_result(tool_name, tmp_path):
    module = tmp_path / "mcp_result_2859.py"
    shutil.copyfile(DOMAINS / "edited_account.py", module)

    path = f"{module}:domain"

    result = asyncio.run(build_server().call_tool(tool_name, {"domain": path}))

    direct = getattr(tools, tool_name)(path)
    assert result.structured_content.keys() == direct.keys()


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


def _dict_config(stream="ext://sys.stderr"):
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
        "root": {"level": "INFO", "handlers": ["console"]},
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
        shutil.copyfile(DOMAINS / "logging_domain.py", module)
        return f"{module}:domain"

    @pytest.fixture
    def filter_module(self, tmp_path_factory, monkeypatch):
        # The path of a module that ``_filter_config`` names, outside the
        # directory of the domain.
        directory = tmp_path_factory.mktemp("filters")
        monkeypatch.syspath_prepend(str(directory))
        return directory / "mcp_filter_2859.py"

    def _filter_config(self):
        config = _dict_config()
        config["filters"] = {"project": {"()": "mcp_filter_2859.Tag"}}
        config["handlers"]["console"]["filters"] = ["project"]
        return {"dict_config": config}

    @pytest.fixture
    def factory_config(self, filter_module, monkeypatch):
        # The dictConfig holds the filter class itself, as a program that calls
        # ``build_server`` can pass it.
        shutil.copyfile(DOMAINS / "logging_filter.py", filter_module)
        spec = importlib.util.spec_from_file_location(filter_module.stem, filter_module)
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, module)
        spec.loader.exec_module(module)

        settings = self._filter_config()
        settings["dict_config"]["filters"]["project"]["()"] = module.Tag
        return settings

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

    def test_the_level_and_the_format_apply_together(self, domain_path, capfd):
        lines = self._stderr_lines(
            capfd, domain_path, {"level": "WARNING", "format": "json"}
        )

        assert json.loads(self._line_with(lines, STDLIB_WARNING))
        assert not [line for line in lines if STDLIB_INFO in line]

    @pytest.mark.parametrize("log_kwargs", [None, {}])
    def test_no_flag_shows_an_info_line(self, log_kwargs, domain_path, capfd):
        lines = self._stderr_lines(capfd, domain_path, log_kwargs)

        line = self._line_with(lines, STDLIB_INFO)
        # Development resolves to the console format.
        assert not line.startswith("{")

    def test_no_flag_reads_the_level_from_the_environment(
        self, domain_path, capfd, monkeypatch
    ):
        monkeypatch.setenv("PROTEAN_LOG_LEVEL", "ERROR")

        lines = self._stderr_lines(capfd, domain_path, None)

        assert not [line for line in lines if "_2859" in line]

    def test_no_flag_reads_the_format_from_the_environment(
        self, domain_path, capfd, monkeypatch
    ):
        monkeypatch.setenv("PROTEAN_ENV", "production")

        lines = self._stderr_lines(capfd, domain_path, None)

        record = json.loads(self._line_with(lines, STDLIB_WARNING))
        assert record["event"] == STDLIB_WARNING

    def test_a_filter_module_that_prints_at_import_stays_off_stdout(
        self, domain_path, filter_module, capfd
    ):
        shutil.copyfile(DOMAINS / "logging_filter.py", filter_module)

        # ``_stderr_lines`` asserts that stdout is empty.
        lines = self._stderr_lines(capfd, domain_path, self._filter_config())

        self._line_with(lines, "FILTER_IMPORT_2859")
        assert "TAG_A" in self._line_with(lines, STDLIB_WARNING)

    def test_the_module_of_a_callable_setting_stays_off_stdout(
        self, domain_path, factory_config, capfd
    ):
        # ``_stderr_lines`` asserts that stdout is empty.
        lines = self._stderr_lines(capfd, domain_path, factory_config)

        self._line_with(lines, "FILTER_IMPORT_2859")
        assert "TAG_A" in self._line_with(lines, STDLIB_WARNING)

    def test_a_callable_setting_whose_module_breaks_is_a_tool_error(
        self, domain_path, filter_module, factory_config
    ):
        server = build_server(factory_config)
        filter_module.write_text("this is not python(\n", encoding="utf-8")

        with pytest.raises(
            ToolError, match=r"Error configuring logging: .*was never closed"
        ):
            asyncio.run(server.call_tool("check", {"domain": domain_path}))

    @pytest.mark.parametrize("tool", ["check", "validate", "introspect"])
    @pytest.mark.parametrize("setting", ["local factory", "open stream"])
    def test_a_setting_that_cannot_be_pickled_is_a_tool_error(
        self, setting, tool, domain_path
    ):
        def local_factory():
            return logging.StreamHandler()

        config = _dict_config()
        if setting == "local factory":
            config["handlers"]["console"] = {"()": local_factory}
        else:
            config["handlers"]["console"]["stream"] = sys.__stderr__
        server = build_server({"dict_config": config})

        with pytest.raises(
            ToolError, match="Error configuring logging: a setting cannot be pickled"
        ):
            asyncio.run(server.call_tool(tool, {"domain": domain_path}))

    def test_a_same_size_edit_to_a_filter_module_is_seen(
        self, domain_path, filter_module, capfd
    ):
        # The stale ``.pyc`` matches the edited source's size and mtime, so only
        # a load that skips the bytecode cache sees the edit.
        shutil.copyfile(DOMAINS / "logging_filter.py", filter_module)
        py_compile.compile(str(filter_module), doraise=True)
        written = filter_module.stat()
        shutil.copyfile(DOMAINS / "logging_filter_same_size.py", filter_module)
        os.utime(filter_module, ns=(written.st_atime_ns, written.st_mtime_ns))
        assert filter_module.stat().st_size == written.st_size

        lines = self._stderr_lines(capfd, domain_path, self._filter_config())

        assert "TAG_B" in self._line_with(lines, STDLIB_WARNING)

    def test_a_client_cannot_change_the_logging(self, domain_path, capfd):
        lines = self._stderr_lines(
            capfd, domain_path, {"level": "ERROR"}, log_kwargs={"level": "DEBUG"}
        )

        assert not [line for line in lines if "_2859" in line]

    def test_a_filter_module_that_breaks_after_the_server_starts_is_a_tool_error(
        self, domain_path, filter_module
    ):
        shutil.copyfile(DOMAINS / "logging_filter.py", filter_module)
        server = build_server(self._filter_config())
        filter_module.write_text("this is not python(\n", encoding="utf-8")

        with pytest.raises(
            ToolError,
            match=r"Error configuring logging: .*'project'.*was never closed",
        ):
            asyncio.run(server.call_tool("check", {"domain": domain_path}))

    def test_a_logging_error_without_a_cause_is_a_tool_error(self, domain_path):
        server = build_server({"dict_config": {"version": 2}})

        with pytest.raises(ToolError) as exc_info:
            asyncio.run(server.call_tool("check", {"domain": domain_path}))

        assert str(exc_info.value).endswith(
            "Error configuring logging: Unsupported version: 2"
        )

    def test_a_filter_module_that_calls_sys_exit_is_a_logging_error(
        self, domain_path, filter_module
    ):
        shutil.copyfile(DOMAINS / "sys_exit_domain.py", filter_module)
        server = build_server(self._filter_config())

        with pytest.raises(
            ToolError,
            match=r"Error configuring logging: the code called sys\.exit\(3\)",
        ):
            asyncio.run(server.call_tool("check", {"domain": domain_path}))
