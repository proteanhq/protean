"""The Protean MCP server, which ``protean mcp`` runs over stdio, or over streamable HTTP with ``--http``."""

from __future__ import annotations

from typing import Any

__all__ = ["mcp_registration"]


def mcp_registration() -> dict[str, Any]:
    """Return the ``.mcp.json`` entry a client reads to launch this server.

    The entry launches ``protean mcp`` over stdio, the default transport. A
    client merges it under ``mcpServers.protean``. The function imports no MCP
    SDK, so ``protean dx`` can write the ``.mcp.json`` entry on an install
    without the ``mcp`` extra.
    """
    return {"command": "protean", "args": ["mcp"]}
