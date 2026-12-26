"""The `protean mcp` command."""

from typing import Annotated, Any

import typer

from protean.cli._helpers import (
    CTX_LOG_CONFIGURED,
    CTX_LOG_DICT_CONFIG,
    abort_for_missing_dependency,
    handle_cli_exceptions,
    log_flag_overrides,
)
from protean.cli.result import route_logs_to_stderr
from protean.utils.logging import get_logger

logger = get_logger(__name__)


def _child_log_kwargs(parent_obj: dict[str, Any]) -> dict[str, Any]:
    """Return the ``configure_logging`` arguments the global logging flags resolve to."""
    dict_config = parent_obj.get(CTX_LOG_DICT_CONFIG)
    if dict_config is not None:
        return {"dict_config": dict_config}
    return log_flag_overrides(parent_obj)


@handle_cli_exceptions("mcp")
def mcp(
    ctx: typer.Context,
    http: Annotated[
        bool,
        typer.Option(
            help=(
                "Serve over streamable HTTP instead of stdio. stdio is the "
                "default and needs no host/port."
            )
        ),
    ] = False,
    host: Annotated[
        str,
        typer.Option(
            help=(
                "Host to bind to for --http. Defaults to loopback (127.0.0.1); "
                "the server is unauthenticated, so pass 0.0.0.0 only on a "
                "trusted network behind an authenticating proxy."
            )
        ),
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to bind to for --http")] = 8000,
) -> None:
    """Run the Protean MCP server, which gives a coding agent the framework's tools.

    The server offers validate, check, introspect, explain and scaffold over the
    Model Context Protocol. The installed framework answers each tool call. The
    server runs on stdio by default, so an MCP client can launch it directly.
    Pass --http to serve over streamable HTTP.
    """
    # On stdio, stdout carries the JSON-RPC frames. Logging moves to stderr before
    # any tool call imports a domain module. A log at import, check or init then
    # cannot corrupt a frame. A configuration from --log-config, --log-level or
    # --log-format stays in place.
    parent_obj = ctx.obj or {}
    route_logs_to_stderr(
        log_already_configured=bool(parent_obj.get(CTX_LOG_CONFIGURED))
    )

    # The MCP SDK comes with the optional protean[mcp] extra. The import stays
    # lazy so `protean --help` never loads the SDK.
    try:
        from protean.mcp.server import build_server  # noqa: PLC0415
    except ImportError as exc:
        abort_for_missing_dependency("mcp", "'protean mcp'", exc)

    # ``validate``, ``check`` and ``introspect`` load the domain in a new process,
    # which inherits none of the logging set up above.
    server = build_server(_child_log_kwargs(parent_obj))

    if http:
        logger.info("mcp.serving", transport="streamable-http", host=host, port=port)
        server.run(transport="streamable-http", host=host, port=port)
    else:
        server.run()
