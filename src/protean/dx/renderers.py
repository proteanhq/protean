"""Renderers for the agent guidance and MCP files that ``protean dx`` writes."""

from __future__ import annotations

from typing import Any

from protean.dx.managed_files import (
    ManagedBlock,
    ManagedFile,
    ManagedJsonKeys,
    ManagedWholeFile,
)
from protean.dx.pack import load_agents_source
from protean.ir.generators.agents import generate_agents_md
from protean.mcp import mcp_registration

__all__ = [
    "AGENTS_TARGET",
    "BLOCK_ID",
    "CLAUDE_BRIDGE_BODY",
    "CLAUDE_BRIDGE_TARGET",
    "COPILOT_TARGET",
    "CURSOR_TARGET",
    "MCP_SERVER_KEY",
    "MCP_SERVER_NAME",
    "MCP_TARGET",
    "OPENCODE_MCP_KEY",
    "OPENCODE_SERVER_NAME",
    "OPENCODE_TARGET",
    "REQUIRED_TARGETS",
    "agents_managed_file",
    "baseline_managed_files",
    "claude_bridge_managed_file",
    "copilot_managed_file",
    "cursor_managed_file",
    "managed_files",
    "mcp_json_managed_file",
    "opencode_managed_file",
    "opencode_registration",
    "render_agents_body",
    "render_cursor_body",
]

# Other tools' blocks in the same file use other ids, so they stay untouched
# (ADR-0037).
AGENTS_TARGET = "AGENTS.md"
CLAUDE_BRIDGE_TARGET = "CLAUDE.md"
BLOCK_ID = "protean"

# ``protean new`` writes these targets. ``protean dx check`` always verifies them.
# The user picks the editors. The check verifies any other target only after the
# user installs it. Naming a target here changes both commands in one edit.
REQUIRED_TARGETS = frozenset({AGENTS_TARGET, CLAUDE_BRIDGE_TARGET})

# An MCP client reads servers from the top-level ``mcpServers`` key. Protean writes
# only ``mcpServers.protean`` and leaves every other server the user configured
# unchanged (ADR-0037).
# The repo's own ``.mcp.json`` and the snippet in the MCP reference carry the same
# key, and the renderer tests pin all three together.
MCP_TARGET = ".mcp.json"
MCP_SERVER_KEY = "mcpServers"
MCP_SERVER_NAME = "protean"

CURSOR_TARGET = ".cursor/rules/protean.mdc"
COPILOT_TARGET = ".github/copilot-instructions.md"
OPENCODE_TARGET = "opencode.json"

# opencode nests MCP servers under a top-level ``mcp`` object.
OPENCODE_MCP_KEY = "mcp"
OPENCODE_SERVER_NAME = "protean"

_COMMENT_PREFIX = "<!-- "
_COMMENT_SUFFIX = " -->"

# The bridge carries no version, so its body stays the same across upgrades.
CLAUDE_BRIDGE_BODY = "@AGENTS.md"


def _strip_leading_h1(text: str) -> str:
    """Return *text* without its leading ``# `` H1 line and one blank line after it."""
    lines = text.split("\n")
    index = 0
    while index < len(lines) and lines[index].strip() == "":
        index += 1
    if index < len(lines) and lines[index].startswith("# "):
        del lines[index]
        if index < len(lines) and lines[index].strip() == "":
            del lines[index]
    return "\n".join(lines)


def render_agents_body(version: str) -> str:
    """Compose the AGENTS.md managed-block body for *version*.

    The packaged source tells an agent what to do. The hard-rules section tells an
    agent what to avoid. The body has one H1 as long as each fragment carries at
    most one. ``test_source_fragments_each_have_at_most_one_h1`` checks the
    fragments. The result depends only on *version*: the pack source is static
    package data, and the hard-rules section reads no timestamp.
    """
    source = _strip_leading_h1(load_agents_source()).strip("\n")
    rules = _strip_leading_h1(generate_agents_md(version=version)).strip("\n")
    return f"# Protean agent guidance ({version})\n\n{source}\n\n{rules}"


def _markdown_block(target: str, version: str, body: str) -> ManagedBlock:
    return ManagedBlock(
        target=target,
        version=version,
        block_id=BLOCK_ID,
        body=body,
        comment_prefix=_COMMENT_PREFIX,
        comment_suffix=_COMMENT_SUFFIX,
    )


def agents_managed_file(version: str) -> ManagedBlock:
    """Return the managed block for the project's ``AGENTS.md``."""
    return _markdown_block(AGENTS_TARGET, version, render_agents_body(version))


def claude_bridge_managed_file(version: str) -> ManagedBlock:
    """Return the managed block for the project's ``CLAUDE.md`` bridge.

    ``protean dx`` records *version* for ``CLAUDE.md`` in the state file
    ``.protean/dx-state.json``.
    """
    return _markdown_block(CLAUDE_BRIDGE_TARGET, version, CLAUDE_BRIDGE_BODY)


def mcp_json_managed_file(version: str) -> ManagedJsonKeys:
    """Return the managed-JSON-keys request for the project's ``.mcp.json``.

    Manages only the ``mcpServers.protean`` key-path, so an existing ``.mcp.json``
    keeps every other server. The value comes from
    :func:`~protean.mcp.mcp_registration` and stays the same across versions. The
    request carries *version*, so on an upgrade the state file
    ``.protean/dx-state.json`` records the new version for it.
    """
    return ManagedJsonKeys(
        target=MCP_TARGET,
        version=version,
        data={MCP_SERVER_NAME: mcp_registration()},
        path=(MCP_SERVER_KEY,),
    )


# Cursor reads MDC frontmatter only at the start of the file. A managed-block
# marker line cannot come before it, so ``dx`` owns the whole file. ``globs``
# limits the rule to Python files, because Cursor reads AGENTS.md for the
# always-on guidance.
_CURSOR_FRONTMATTER = (
    "---\n"
    "description: Protean framework guidance for this project\n"
    'globs: "**/*.py"\n'
    "alwaysApply: false\n"
    "---\n"
)


def render_cursor_body(version: str) -> str:
    """Compose the whole ``.cursor/rules/protean.mdc`` file for *version*.

    A version bump changes the stamp comment in the file, so ``dx check`` reports
    the file as stale. The result depends only on *version*.
    """
    stamp = f"<!-- protean:{version} -->"
    body = render_agents_body(version)
    return f"{_CURSOR_FRONTMATTER}{stamp}\n\n{body}\n"


def cursor_managed_file(version: str) -> ManagedWholeFile:
    """Return the whole-file request for the project's ``.cursor/rules/protean.mdc``.

    ``dx`` owns the whole file, so a hand edit anywhere in it is a conflict.
    """
    return ManagedWholeFile(
        target=CURSOR_TARGET,
        version=version,
        body=render_cursor_body(version),
    )


def copilot_managed_file(version: str) -> ManagedBlock:
    """Return the managed block for the project's ``.github/copilot-instructions.md``.

    The guidance goes in an HTML-comment managed block, as in AGENTS.md. The user's
    own Copilot instructions in the file stay untouched.
    """
    return _markdown_block(COPILOT_TARGET, version, render_agents_body(version))


def opencode_registration() -> dict[str, Any]:
    """Return the opencode configuration that starts Protean's MCP server.

    The shape differs from the ``.mcp.json`` registration. Each call returns a new
    dict, so a caller cannot change a shared default.
    """
    return {"type": "local", "command": ["protean", "mcp"], "enabled": True}


def opencode_managed_file(version: str) -> ManagedJsonKeys:
    """Return the managed-JSON-keys request for the project's ``opencode.json``.

    Manages only the ``mcp.protean`` key-path, so an existing ``opencode.json``
    keeps every other opencode key and every other MCP server. opencode reads
    AGENTS.md itself, so it gets no separate instruction file. The registration
    stays the same across versions. The request carries *version*, so on an upgrade
    the state file ``.protean/dx-state.json`` records the new version for it.
    """
    return ManagedJsonKeys(
        target=OPENCODE_TARGET,
        version=version,
        data={OPENCODE_SERVER_NAME: opencode_registration()},
        path=(OPENCODE_MCP_KEY,),
    )


def managed_files(version: str) -> tuple[ManagedFile, ...]:
    """Return each managed file ``protean dx`` writes for *version*, in fixed order."""
    return (
        agents_managed_file(version),
        claude_bridge_managed_file(version),
        mcp_json_managed_file(version),
        cursor_managed_file(version),
        copilot_managed_file(version),
        opencode_managed_file(version),
    )


def baseline_managed_files(version: str) -> tuple[ManagedFile, ...]:
    """Return the managed files every project must carry.

    ``protean new`` writes the files that :data:`REQUIRED_TARGETS` names.
    ``protean dx check`` requires the same files.
    The order follows :func:`managed_files`, so AGENTS.md comes before the
    CLAUDE.md bridge that points at it.

    Raises:
        ValueError: If a name in :data:`REQUIRED_TARGETS` has no renderer.
    """
    baseline = tuple(f for f in managed_files(version) if f.target in REQUIRED_TARGETS)
    if len(baseline) != len(REQUIRED_TARGETS):
        missing = sorted(REQUIRED_TARGETS - {f.target for f in baseline})
        raise ValueError(f"No renderer for required dx target(s): {', '.join(missing)}")
    return baseline
