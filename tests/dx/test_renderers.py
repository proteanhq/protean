from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from protean.dx.managed_files import ManagedBlock, ManagedJsonKeys, ManagedWholeFile
from protean.dx.pack import PACK_VERSION, load_agents_source
from protean.dx.renderers import (
    AGENTS_TARGET,
    BLOCK_ID,
    CLAUDE_BRIDGE_BODY,
    CLAUDE_BRIDGE_TARGET,
    COPILOT_TARGET,
    CURSOR_TARGET,
    MCP_SERVER_KEY,
    MCP_SERVER_NAME,
    MCP_TARGET,
    OPENCODE_MCP_KEY,
    OPENCODE_SERVER_NAME,
    OPENCODE_TARGET,
    REQUIRED_TARGETS,
    _strip_leading_h1,
    agents_managed_file,
    baseline_managed_files,
    claude_bridge_managed_file,
    copilot_managed_file,
    cursor_managed_file,
    managed_files,
    mcp_json_managed_file,
    opencode_managed_file,
    opencode_registration,
    render_agents_body,
    render_cursor_body,
)
from protean.ir.generators.agents import generate_agents_md
from protean.mcp import mcp_registration

# The renderers are pure functions over package data and never touch a domain.
pytestmark = pytest.mark.no_test_domain

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _h1_lines(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.startswith("# ")]


def test_agents_body_has_exactly_one_h1_stamped_with_the_version() -> None:
    body = render_agents_body("1.2.3")

    headings = _h1_lines(body)
    assert headings == ["# Protean agent guidance (1.2.3)"]
    assert body.startswith("# Protean agent guidance (1.2.3)\n")


def test_agents_body_composes_both_layers() -> None:
    body = render_agents_body(PACK_VERSION)

    # The positive-guidance layer from the packaged AGENTS.md source.
    assert "## Working with Protean" in body
    # The negative hard-rules layer from the diagnostics registry, each rule
    # ending with its diagnostic code in backticks.
    assert "## Do not break these rules" in body
    code_anchors = [line for line in body.split("\n") if line.rstrip().endswith("`)")]
    assert len(code_anchors) > 0, "expected at least one diagnostic-code rule"
    for line in code_anchors:
        assert line.startswith("- **Do not**")


def test_source_fragments_each_have_at_most_one_h1() -> None:
    # ``_strip_leading_h1`` removes only the first H1 of a fragment, so a second
    # H1 would stay in the composed body.
    for fragment in (load_agents_source(), generate_agents_md(version="0.18.0")):
        assert len(_h1_lines(fragment)) <= 1


def test_agents_body_is_deterministic_for_a_version() -> None:
    assert render_agents_body("0.18.0") == render_agents_body("0.18.0")


def test_agents_body_changes_with_the_version() -> None:
    """A refresh relies on this difference to detect and rewrite a stale body."""
    assert render_agents_body("0.18.0") != render_agents_body("0.19.0")


def test_agents_managed_file_shape() -> None:
    managed = agents_managed_file("0.18.0")

    assert isinstance(managed, ManagedBlock)
    assert managed.target == AGENTS_TARGET == "AGENTS.md"
    assert managed.block_id == BLOCK_ID == "protean"
    assert managed.version == "0.18.0"
    assert managed.comment_prefix == "<!-- "
    assert managed.comment_suffix == " -->"
    assert managed.body == render_agents_body("0.18.0")


def test_claude_bridge_is_the_one_line_pointer() -> None:
    managed = claude_bridge_managed_file("0.18.0")

    assert isinstance(managed, ManagedBlock)
    assert managed.target == CLAUDE_BRIDGE_TARGET == "CLAUDE.md"
    assert managed.body == CLAUDE_BRIDGE_BODY == "@AGENTS.md"
    assert managed.version == "0.18.0"


def test_claude_bridge_body_is_version_independent() -> None:
    assert (
        claude_bridge_managed_file("0.18.0").body
        == claude_bridge_managed_file("0.19.0").body
    )


def test_mcp_json_managed_file_shape() -> None:
    managed = mcp_json_managed_file("0.18.0")

    assert isinstance(managed, ManagedJsonKeys)
    assert managed.target == MCP_TARGET == ".mcp.json"
    assert managed.version == "0.18.0"
    assert managed.path == (MCP_SERVER_KEY,) == ("mcpServers",)
    assert managed.managed_keys == (MCP_SERVER_NAME,) == ("protean",)
    assert managed.data[MCP_SERVER_NAME] == mcp_registration()
    assert managed.data["protean"] == {"command": "protean", "args": ["mcp"]}


def test_mcp_registration_imports_without_the_mcp_extra() -> None:
    """Every ``dx install`` runs the renderer, so its registration source imports without the ``mcp`` SDK."""
    code = (
        "import sys, importlib.abc\n"
        "class Block(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, name, path, target=None):\n"
        "        if name == 'mcp' or name.startswith('mcp.'):\n"
        "            raise ImportError('mcp extra blocked for this test')\n"
        "        return None\n"
        "sys.meta_path.insert(0, Block())\n"
        "from protean.mcp import mcp_registration\n"
        "assert mcp_registration() == {'command': 'protean', 'args': ['mcp']}\n"
        "assert 'mcp' not in sys.modules\n"
        "print('sdk-free-ok')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert "sdk-free-ok" in result.stdout


def test_baseline_is_every_required_target_in_managed_files_order() -> None:
    """``protean new`` writes this set and ``protean dx check`` requires it, so both read one list.

    AGENTS.md comes before the CLAUDE.md bridge that points at it.
    """
    baseline = baseline_managed_files("0.18.0")

    assert [f.target for f in baseline] == ["AGENTS.md", "CLAUDE.md"]
    assert {f.target for f in baseline} == set(REQUIRED_TARGETS)
    assert all(f.version == "0.18.0" for f in baseline)
    # Each baseline file equals what ``dx install`` writes for its target.
    rendered = {f.target: f for f in managed_files("0.18.0")}
    assert all(f == rendered[f.target] for f in baseline)


def test_baseline_rejects_a_required_target_with_no_renderer(monkeypatch) -> None:
    # With a shorter set, a project from ``protean new`` would fail its own
    # ``protean dx check``.
    monkeypatch.setattr(
        "protean.dx.renderers.REQUIRED_TARGETS",
        frozenset({AGENTS_TARGET, CLAUDE_BRIDGE_TARGET, "GEMINI.md"}),
    )

    with pytest.raises(ValueError, match="GEMINI.md"):
        baseline_managed_files("0.18.0")


def test_managed_files_returns_canonical_then_per_editor() -> None:
    files = managed_files("0.18.0")

    assert [f.target for f in files] == [
        "AGENTS.md",
        "CLAUDE.md",
        ".mcp.json",
        ".cursor/rules/protean.mdc",
        ".github/copilot-instructions.md",
        "opencode.json",
    ]
    assert all(f.version == "0.18.0" for f in files)


def test_cursor_body_starts_with_the_mdc_frontmatter() -> None:
    # Cursor reads the MDC frontmatter only at the start of the file.
    body = render_cursor_body("0.18.0")

    assert body.startswith(
        "---\n"
        "description: Protean framework guidance for this project\n"
        'globs: "**/*.py"\n'
        "alwaysApply: false\n"
        "---\n"
    )


def test_cursor_body_stamps_the_version_and_carries_the_guidance() -> None:
    body = render_cursor_body("0.18.0")

    assert "<!-- protean:0.18.0 -->" in body
    assert render_agents_body("0.18.0") in body
    assert "## Do not break these rules" in body


def test_cursor_body_changes_with_the_version() -> None:
    """A refresh relies on this difference to detect a stale file."""
    assert render_cursor_body("0.18.0") != render_cursor_body("0.19.0")


def test_cursor_managed_file_is_a_whole_file_target() -> None:
    managed = cursor_managed_file("0.18.0")

    assert isinstance(managed, ManagedWholeFile)
    assert managed.target == CURSOR_TARGET == ".cursor/rules/protean.mdc"
    assert managed.version == "0.18.0"
    assert managed.body.startswith("---\n")
    assert "<!-- protean:0.18.0 -->" in managed.body
    assert "## Do not break these rules" in managed.body


def test_copilot_managed_file_is_a_block_with_the_guidance() -> None:
    managed = copilot_managed_file("0.18.0")

    assert isinstance(managed, ManagedBlock)
    assert managed.target == COPILOT_TARGET == ".github/copilot-instructions.md"
    assert managed.block_id == BLOCK_ID == "protean"
    assert managed.version == "0.18.0"
    assert managed.comment_prefix == "<!-- "
    assert managed.comment_suffix == " -->"
    assert "## Do not break these rules" in managed.body


def test_opencode_registration_is_the_local_launch_shape() -> None:
    assert opencode_registration() == {
        "type": "local",
        "command": ["protean", "mcp"],
        "enabled": True,
    }


def test_opencode_registration_is_a_fresh_dict_each_call() -> None:
    first = opencode_registration()
    first["command"].append("mutated")
    assert opencode_registration()["command"] == ["protean", "mcp"]


def test_opencode_managed_file_shape() -> None:
    managed = opencode_managed_file("0.18.0")

    assert isinstance(managed, ManagedJsonKeys)
    assert managed.target == OPENCODE_TARGET == "opencode.json"
    assert managed.version == "0.18.0"
    assert managed.path == (OPENCODE_MCP_KEY,) == ("mcp",)
    assert managed.managed_keys == (OPENCODE_SERVER_NAME,) == ("protean",)
    assert managed.data[OPENCODE_SERVER_NAME] == {
        "type": "local",
        "command": ["protean", "mcp"],
        "enabled": True,
    }


def test_opencode_shape_differs_from_mcp_json() -> None:
    opencode = opencode_managed_file("0.18.0")
    mcp = mcp_json_managed_file("0.18.0")

    assert opencode.path != mcp.path
    assert opencode.data["protean"] != mcp.data["protean"]


def test_strip_leading_h1_drops_the_heading_and_one_blank_line() -> None:
    assert _strip_leading_h1("# Title\n\nbody\n") == "body\n"


def test_strip_leading_h1_without_trailing_blank() -> None:
    assert _strip_leading_h1("# Title\nbody") == "body"


def test_strip_leading_h1_finds_the_h1_past_leading_blank_lines() -> None:
    # The caller strips leading blank lines.
    assert _strip_leading_h1("\n\n# Title\n\nbody") == "\n\nbody"


def test_strip_leading_h1_leaves_text_without_an_h1_unchanged() -> None:
    text = "no heading here\nsecond line\n"
    assert _strip_leading_h1(text) == text


def test_strip_leading_h1_does_not_touch_an_h2() -> None:
    text = "## Subheading\nbody\n"
    assert _strip_leading_h1(text) == text


def test_repo_mcp_json_matches_what_the_renderer_writes() -> None:
    # When the repo's ``.mcp.json`` differs from the renderer, a user gets two
    # contradictory registration formats. A client that reads the wrong one never
    # finds the server.
    # ``test_mcp_docs_snippet_matches_what_the_renderer_writes`` checks the
    # hand-written snippet in the MCP docs the same way.
    repo_mcp_json = json.loads((_REPO_ROOT / MCP_TARGET).read_text(encoding="utf-8"))

    assert repo_mcp_json[MCP_SERVER_KEY][MCP_SERVER_NAME] == mcp_registration()


def test_mcp_docs_snippet_matches_what_the_renderer_writes() -> None:
    page = (_REPO_ROOT / "docs/reference/cli/runtime/mcp.md").read_text(
        encoding="utf-8"
    )
    snippets = re.findall(r"```json\n(.*?)```", page, flags=re.DOTALL)
    registrations = [
        json.loads(snippet)
        for snippet in snippets
        if MCP_SERVER_KEY in json.loads(snippet)
    ]

    assert registrations, "the MCP reference no longer prints a registration snippet"
    for registration in registrations:
        assert registration[MCP_SERVER_KEY][MCP_SERVER_NAME] == mcp_registration()
